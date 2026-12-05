"""Pinned workspace-local SQLite access and durable initialization."""

from contextlib import contextmanager
from hashlib import sha256
import os
from pathlib import Path
import sqlite3

from cerebro.mutation_sqlite import connect as protected_connect
from uuid import uuid4

from cerebro.mutation import before_change
from cerebro.core.modules import _child, _package_file, _publish_file, _read_file
from cerebro.core.profiles import _check_file, _database_present, _read_registration, _workspace_directory
from cerebro.module_sdk import ModuleError

from .integrity import inspect_finances
from .migrations import SCHEMAS, SCHEMA_VERSION, check_integrity, initialize, upgrade, validate_schema


FILENAME = "bills.sqlite3"
_PREVIOUS_SKILL_SHA256 = {
    "f25d2a9aecf72e05716cb0df5fa1ee9f64e868597f0f749b91ea6956b639fd16",  # B1
    "c68bc80d281dac5899f788ef083b94d19eb5b940752d7169999c4165f2e806e7",  # B2
    "d435af2bb2fd0afb445d4a6f05aa593f4b3618d3f514b977f874bf7f7cb9b88f",  # B3
    "8ec29c3535e4d5828c7e1d3b7afbd1b5f43010ef8e177e27fa797496fbf101da",  # B4
}


def _check_sidecars(directory_fd, present):
    for suffix in ("-journal", "-wal", "-shm"):
        try:
            info = os.stat(FILENAME + suffix, dir_fd=directory_fd, follow_symlinks=False)
        except FileNotFoundError:
            continue
        _check_file(info)
        if not present or suffix != "-journal":
            raise ModuleError("Unexpected Bills SQLite sidecar; inspect the database before retrying.",
                              "invalid_bills_schema")


@contextmanager
def _database_name(directory_fd, install):
    present = _database_present(directory_fd, filename=FILENAME)
    _check_sidecars(directory_fd, present)
    if present:
        yield FILENAME, False
        return
    if not install:
        raise ModuleError("Run cerebro modules install bills to initialize the database.", "module_not_installed")

    staging = f".bills-init-{uuid4()}.sqlite3"
    before_change()
    fd = os.open(staging, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600, dir_fd=directory_fd)
    try:
        yield staging, True
        os.fsync(fd)
        if _database_present(directory_fd, filename=FILENAME):
            raise ModuleError("Bills database appeared during initialization.", "unsafe_database")
        os.rename(staging, FILENAME, src_dir_fd=directory_fd, dst_dir_fd=directory_fd)
        os.fsync(directory_fd)
    finally:
        os.close(fd)
        for name in (staging, staging + "-journal"):
            try:
                os.unlink(name, dir_fd=directory_fd)
            except FileNotFoundError:
                pass


@contextmanager
def _connect(directory_fd, filename, mode):
    fd = os.open(filename, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd)
    try:
        pinned = os.fstat(fd)
        _check_file(pinned)
        header = os.read(fd, 100)
        # Opening a WAL database for reading can create sidecars before PRAGMAs.
        if header.startswith(b"SQLite format 3\x00") and header[18:20] != b"\x01\x01":
            raise ModuleError("Bills requires SQLite DELETE journal format.", "invalid_bills_schema")
        connection = protected_connect(
            f"file:/proc/self/fd/{directory_fd}/{filename}?mode={mode}",
            uri=True, timeout=5, sidecar_code="bills_database_error",
        )
        try:
            opened = os.stat(filename, dir_fd=directory_fd, follow_symlinks=False)
            _check_file(opened)
            if (opened.st_dev, opened.st_ino) != (pinned.st_dev, pinned.st_ino):
                raise ModuleError("Bills database changed while opening.", "unsafe_database")
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA trusted_schema=OFF")
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA recursive_triggers=ON")
            if mode == "ro":
                connection.execute("PRAGMA query_only=ON")
            else:
                connection.execute("PRAGMA synchronous=FULL")
            yield connection
        finally:
            connection.close()
    finally:
        os.close(fd)


def _metadata(connection, canonical, registration):
    rows = connection.execute("SELECT * FROM bills_metadata").fetchall()
    if len(rows) != 1 or tuple(rows[0])[2:] != (registration["profile_id"], str(canonical), os.getuid()):
        raise ModuleError("Bills database belongs to another workspace or owner.", "bills_profile_mismatch")
    return dict(rows[0])


@contextmanager
def transaction(root, *, write=False, install=False, allow_older=False, audit=False, preflight=False):
    """Use an explicit transaction under the same lock as the module installer."""
    try:
        with _workspace_directory(root, write=write or install) as (canonical, workspace_fd):
            registration = _read_registration(workspace_fd, canonical)
            if not (install or preflight):
                from cerebro.core.modules import ensure_module_active
                ensure_module_active(canonical, "bills")
            with _child(workspace_fd, "bills", create=install) as directory_fd:
                with _database_name(directory_fd, install) as (filename, created):
                    mode = "rw" if write or install else "ro"
                    with _connect(directory_fd, filename, mode) as connection, connection:
                        connection.execute("BEGIN IMMEDIATE" if mode == "rw" else "BEGIN")
                        if created:
                            initialize(connection, database_id=str(uuid4()), profile_id=registration["profile_id"],
                                       root=canonical, owner_uid=os.getuid())
                        try:
                            version = validate_schema(connection)
                        except ModuleError as exc:
                            if audit and exc.code == "invalid_bills_schema":
                                _audit_invalid_schema(connection, canonical, registration, exc)
                            raise
                        metadata = _metadata(connection, canonical, registration)
                        previous = 0 if created else version
                        if version < SCHEMA_VERSION:
                            if install:
                                check_integrity(connection, version)
                                upgrade(connection, version)
                                version = validate_schema(connection)
                            elif not allow_older:
                                raise ModuleError("Run cerebro modules install bills to upgrade this workspace.",
                                                  "bills_upgrade_required")
                        yield connection, metadata, version, previous
    except sqlite3.Error as exc:
        raise ModuleError("Bills database is unavailable, corrupt, locked, or incompatible.",
                          "bills_database_error") from exc


def preflight_install(root):
    """Validate retained data before changing the activation receipt."""
    try:
        with transaction(root, allow_older=True, preflight=True) as (db, _, version, _):
            check_integrity(db, version)
            return version == SCHEMA_VERSION
    except ModuleError as exc:
        if exc.code == "module_not_installed":
            return True
        if getattr(exc.__cause__, "sqlite_errorcode", None) == sqlite3.SQLITE_READONLY_ROLLBACK:
            return False
        raise


def _status(metadata, version):
    return {"module": "bills", "available": True, "initialized": True,
            "database_id": metadata["database_id"], "profile_id": metadata["profile_id"],
            "database": str(Path(metadata["workspace_root"]) / ".cerebro/bills" / FILENAME),
            "schema_version": version, "supported_schema_version": SCHEMA_VERSION,
            "migrations_valid": True, "integrity": "ok"}


def install_storage(root):
    with transaction(root, install=True) as (db, metadata, version, previous):
        check_integrity(db)
        return {**_status(metadata, version), "status": "already_installed" if previous else "installed",
                "root": metadata["workspace_root"],
                "schema_upgrade": {"from": previous, "to": version, "applied": previous != version}}


def read_status(db, metadata, version):
    issues = inspect_finances(db)
    if issues:
        raise ModuleError("Bills database integrity check failed.", "bills_integrity_error",
                          details={"integrity": "error", "verification_complete": True, "issues": issues})
    return {**_status(metadata, version), "verification_complete": True, "issues": []}


def _audit_invalid_schema(db, canonical, registration, error):
    """Collect issues if known tables survived changes to indexes or the migration ledger."""
    expected = {name: sql for name, sql in SCHEMAS[-1].items() if sql.startswith("CREATE TABLE")}
    actual = dict(db.execute("SELECT name, sql FROM sqlite_schema WHERE type='table' AND name NOT GLOB 'sqlite_*'"))
    if actual == expected:
        _metadata(db, canonical, registration)
        error.details = {"issues": inspect_finances(db)}


def seed_skill(root, _legacy_skills):
    with _workspace_directory(root, write=True) as (canonical, workspace_fd):
        _read_registration(workspace_fd, canonical)
        with _child(workspace_fd, "bills") as module_fd, _child(module_fd, "skills", create=True) as skill_fd:
            record = _read_file(skill_fd, "skill.md", missing=True)
            if record is None or sha256(record[0]).hexdigest() in _PREVIOUS_SKILL_SHA256:
                catalog = Path(__file__).resolve().parents[1] / "catalog/bills/SKILL.md"
                _publish_file(skill_fd, "skill.md", _package_file(catalog), replace=record is not None)


def read_skill(root):
    with _workspace_directory(root) as (_, workspace_fd):
        with _child(workspace_fd, "bills") as module_fd, _child(module_fd, "skills", missing=True) as skill_fd:
            record = _read_file(skill_fd, "skill.md", missing=True) if skill_fd is not None else None
            if record is None:
                raise ModuleError("Bills skill is missing; reinstall Bills to restore it.", "skill_not_found")
            try:
                return record[0].decode("utf-8")
            except UnicodeError as exc:
                raise ModuleError("Bills skill must be UTF-8 Markdown.", "invalid_skill") from exc
