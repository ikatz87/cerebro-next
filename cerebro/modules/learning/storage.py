"""Private SQLite access using Cerebro's existing workspace boundary."""

from contextlib import contextmanager
import os
from pathlib import Path
import sqlite3

from cerebro.mutation_sqlite import connect as protected_connect
from uuid import UUID, uuid4

from cerebro.mutation import before_change
from cerebro.core.modules import _child
from cerebro.core.profiles import (
    ProfileError, _check_file, _database_present, _read_registration, _workspace_directory, resolve_workspace,
)
from .migrations import (
    CONCEPT_AREA_SCHEMA, CONCEPT_QUALITY_SCHEMA, CONCEPT_SCHEMA, KNOWLEDGE_AREA_SCHEMA, LEDGER_SQL, METADATA_SQL,
    EVIDENCE_SCHEMA, PROGRESS_SCHEMA, SCHEMA_VERSION, SESSION_SCHEMA,
    check_integrity, migrate, utc_now, validate_history,
)
from .models import LearningStatus


FILENAME = "learning.sqlite3"
# Retain each shipped definition so older schemas can be validated before upgrade.
FOUNDATION_SCHEMA = {"learning_metadata": METADATA_SQL, "schema_migrations": LEDGER_SQL}
SCHEMAS = {
    1: FOUNDATION_SCHEMA,
    2: {**FOUNDATION_SCHEMA, **CONCEPT_SCHEMA},
    3: {**FOUNDATION_SCHEMA, **CONCEPT_QUALITY_SCHEMA},
    4: {**FOUNDATION_SCHEMA, **CONCEPT_QUALITY_SCHEMA, **KNOWLEDGE_AREA_SCHEMA},
    5: {**FOUNDATION_SCHEMA, **CONCEPT_QUALITY_SCHEMA, **KNOWLEDGE_AREA_SCHEMA, **CONCEPT_AREA_SCHEMA},
}
SCHEMAS[6] = {**SCHEMAS[5], **PROGRESS_SCHEMA}
SCHEMAS[7] = {**SCHEMAS[6], **SESSION_SCHEMA}
SCHEMAS[8] = {**SCHEMAS[7], **EVIDENCE_SCHEMA}


def _sidecars(directory_fd):
    present = False
    for suffix in ("-journal", "-wal", "-shm"):
        try:
            info = os.stat(FILENAME + suffix, dir_fd=directory_fd, follow_symlinks=False)
        except FileNotFoundError:
            continue
        _check_file(info)
        present = True
    return present


@contextmanager
def _database_file(directory_fd, install, sidecars_present):
    if _database_present(directory_fd, filename=FILENAME):
        yield FILENAME, False
        return
    if sidecars_present:
        raise ProfileError("Learning database is missing but SQLite sidecars remain; no recovery was attempted.",
                           "invalid_learning_schema")
    if not install:
        raise ProfileError("Learning database is missing; run cerebro modules install learning.", "module_not_installed")

    # A killed process must not leave an empty file at the live database path.
    # Only publish after SQLite commits and closes the initialized database.
    staging = f".learning-init-{uuid4()}.sqlite3"
    before_change()
    fd = os.open(staging, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600, dir_fd=directory_fd)
    os.close(fd)
    try:
        yield staging, True
        if _database_present(directory_fd, filename=FILENAME):
            raise ProfileError("Learning database appeared during initialization.", "unsafe_database")
        os.rename(staging, FILENAME, src_dir_fd=directory_fd, dst_dir_fd=directory_fd)
        os.fsync(directory_fd)
    finally:
        for name in (staging, staging + "-journal"):
            try:
                os.unlink(name, dir_fd=directory_fd)
            except FileNotFoundError:
                pass


@contextmanager
def database(root: Path, *, install=False, write=False):
    """Pin and lock one registered workspace; status never creates missing data."""
    root = resolve_workspace(root)
    try:
        with _workspace_directory(root, write=write or install) as (canonical, workspace_fd):
            registration = _read_registration(workspace_fd, canonical)
            with _child(workspace_fd, "learning", create=install, missing=not install) as directory_fd:
                if directory_fd is None:
                    raise ProfileError("Learning is not installed; run cerebro modules install learning.", "module_not_installed")
                sidecars_present = _sidecars(directory_fd)
                with _database_file(directory_fd, install, sidecars_present) as (filename, created):
                    mode = "rw" if install or write else "ro"
                    with _connect(directory_fd, filename, mode) as connection:
                        yield connection, canonical, registration, created, directory_fd
    except sqlite3.Error as exc:
        raise ProfileError("Learning database is unavailable, corrupt, locked, or incompatible; no reset was attempted.",
                           "learning_database_error") from exc


@contextmanager
def _connect(directory_fd, filename, mode):
    info = os.stat(filename, dir_fd=directory_fd, follow_symlinks=False)
    _check_file(info)
    # Read-only SQLite may create WAL sidecars before any PRAGMA.
    # Reject unsupported WAL format from its bounded header first.
    header_fd = os.open(filename, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd)
    try:
        pinned = os.fstat(header_fd)
        _check_file(pinned)
        if (info.st_dev, info.st_ino) != (pinned.st_dev, pinned.st_ino):
            raise ProfileError("Learning database changed while opening.", "unsafe_database")
        header = os.read(header_fd, 100)
        if header.startswith(b"SQLite format 3\x00") and header[18:20] != b"\x01\x01":
            raise ProfileError("Learning requires DELETE journal format; no repair was attempted.",
                               "invalid_learning_schema")
    finally:
        os.close(header_fd)
    connection = protected_connect(
        f"file:/proc/self/fd/{directory_fd}/{filename}?mode={mode}",
        uri=True, timeout=5, sidecar_code="learning_database_error",
    )
    try:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA trusted_schema=OFF")
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA recursive_triggers=ON")
        if mode == "ro":
            connection.execute("PRAGMA query_only=ON")
        after = os.stat(filename, dir_fd=directory_fd, follow_symlinks=False)
        if (info.st_dev, info.st_ino) != (after.st_dev, after.st_ino):
            raise ProfileError("Learning database changed while opening.", "unsafe_database")
        yield connection
    finally:
        connection.close()


def _metadata(connection, canonical, registration):
    row = connection.execute("SELECT * FROM learning_metadata").fetchall()
    if len(row) != 1:
        raise ProfileError("Learning database identity is missing or invalid.", "learning_profile_mismatch")
    data = dict(row[0])
    if (data["singleton"] != 1 or data["profile_id"] != registration["profile_id"]
            or data["workspace_root"] != str(canonical) or data["owner_uid"] != os.getuid()):
        raise ProfileError("Learning database belongs to another workspace or owner.", "learning_profile_mismatch")
    try:
        identifier = UUID(data["database_id"])
        if identifier.version != 4 or str(identifier) != data["database_id"] or not data["created_at"]:
            raise ValueError("Invalid identity")
    except (ValueError, TypeError, AttributeError) as exc:
        raise ProfileError("Learning database identifier is invalid.", "learning_profile_mismatch") from exc
    return data


def _validate_schema(connection):
    expected = SCHEMAS.get(connection.execute("PRAGMA user_version").fetchone()[0])
    actual = {row["name"]: row["sql"] for row in connection.execute(
        "SELECT name, sql FROM sqlite_schema WHERE name NOT GLOB 'sqlite_*'"
    )}
    if actual != expected or connection.execute("PRAGMA journal_mode").fetchone()[0] != "delete":
        raise ProfileError("Learning database schema is invalid; no repair was attempted.", "invalid_learning_schema")


def backup_database(connection, directory_fd, purpose):
    """Create a verified, private SQLite snapshot for migration or Graph repair."""
    filename = f"learning-before-{purpose}-{uuid4()}.sqlite3"
    before_change()
    fd = os.open(filename, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600, dir_fd=directory_fd)
    try:
        target = sqlite3.connect(f"file:/proc/self/fd/{directory_fd}/{filename}?mode=rw", uri=True)
        try:
            target.execute("PRAGMA foreign_keys=ON")
            target.execute("PRAGMA trusted_schema=OFF")
            connection.backup(target)
            check_integrity(target)
        finally:
            target.close()
        os.fsync(fd)
        os.fsync(directory_fd)
    finally:
        os.close(fd)
    return filename


def _validate_existing_database(connection, canonical, registration):
    version = validate_history(connection)
    _validate_schema(connection)
    _metadata(connection, canonical, registration)
    return version


def preflight_install(root: Path) -> bool:
    """Check a retained database through the normal read-only storage boundary."""
    try:
        with database(root) as (connection, canonical, registration, _, _):
            with connection:
                connection.execute("BEGIN")
                _validate_existing_database(connection, canonical, registration)
    except ProfileError as exc:
        if getattr(exc.__cause__, "sqlite_errorcode", None) == sqlite3.SQLITE_READONLY_ROLLBACK:
            return False
        if exc.code != "module_not_installed":
            raise
    return True


def install_storage(root: Path):
    with database(root, install=True) as (connection, canonical, registration, created, directory_fd):
        previous_version = 0 if created else _validate_existing_database(connection, canonical, registration)

        def initialize(db):
            db.execute("INSERT INTO learning_metadata VALUES (1, ?, ?, ?, ?, ?)",
                       (str(uuid4()), registration["profile_id"], str(canonical), os.getuid(), utc_now()))

        def validate(db):
            _validate_schema(db)
            _metadata(db, canonical, registration)

        version = migrate(connection, initialize=initialize, validate=validate,
                          backup=lambda version: backup_database(connection, directory_fd, f"v{version}"))
        return {"status": "installed" if created else "already_installed", "module": "learning",
                "root": str(canonical), "profile_id": registration["profile_id"],
                "database": str(canonical / ".cerebro/learning" / FILENAME),
                "schema_upgrade": {"from": previous_version, "to": version, "applied": previous_version != version}}


@contextmanager
def transaction(root: Path, *, write=False, graph_delivery=False):
    """Open an existing current-schema database under a coherent transaction."""
    with database(root, write=write) as (connection, canonical, registration, _, _):
        if not graph_delivery:
            from cerebro.core.modules import ensure_module_active
            ensure_module_active(canonical, "learning")
        with connection:
            connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            version = validate_history(connection)
            if version != SCHEMA_VERSION:
                raise ProfileError(
                    "Learning database needs an upgrade; run cerebro modules install learning.",
                    "learning_upgrade_required",
                    details={"schema_version": version, "supported_schema_version": SCHEMA_VERSION},
                )
            _validate_schema(connection)
            metadata = _metadata(connection, canonical, registration)
            yield connection, metadata


def read_status(root: Path) -> LearningStatus:
    with transaction(root) as (connection, metadata):
        check_integrity(connection)
        return {"module": "learning", "available": True, "initialized": True,
                "database_id": metadata["database_id"], "profile_id": metadata["profile_id"],
                "database": str(Path(metadata["workspace_root"]) / ".cerebro/learning" / FILENAME),
                "schema_version": SCHEMA_VERSION, "supported_schema_version": SCHEMA_VERSION,
                "migrations_valid": True, "integrity": "ok"}
