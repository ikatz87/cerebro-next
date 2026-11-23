"""Private workspace-bound SQLite storage for Assets."""

from contextlib import contextmanager
import os
import sqlite3
from uuid import UUID, uuid4

from cerebro.core.modules import _child
from cerebro.core.profiles import (
    _check_file, _database_present, _read_registration, _workspace_directory,
)
from cerebro.module_sdk import ModuleError

FILENAME = "assets.sqlite3"
SCHEMA_VERSION = 1
SCHEMA = {
    "assets_metadata": "CREATE TABLE assets_metadata (schema_version INTEGER NOT NULL, database_id TEXT NOT NULL, profile_id TEXT NOT NULL, workspace_root TEXT NOT NULL, owner_uid INTEGER NOT NULL)",
    "asset_types": "CREATE TABLE asset_types (id TEXT PRIMARY KEY, name TEXT NOT NULL COLLATE NOCASE UNIQUE, description TEXT, created_at TEXT NOT NULL)",
    "assets": "CREATE TABLE assets (id TEXT PRIMARY KEY, name TEXT NOT NULL, type_id TEXT NOT NULL REFERENCES asset_types(id), manufacturer TEXT, model TEXT, serial_number TEXT, location TEXT, description TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT)",
    "assets_name_idx": "CREATE INDEX assets_name_idx ON assets(name COLLATE NOCASE)",
    "assets_type_idx": "CREATE INDEX assets_type_idx ON assets(type_id)",
    "assets_id_immutable": "CREATE TRIGGER assets_id_immutable BEFORE UPDATE OF id ON assets WHEN NEW.id IS NOT OLD.id BEGIN SELECT RAISE(ABORT, 'Asset identity is immutable'); END",
    "asset_types_id_immutable": "CREATE TRIGGER asset_types_id_immutable BEFORE UPDATE OF id ON asset_types WHEN NEW.id IS NOT OLD.id BEGIN SELECT RAISE(ABORT, 'Asset Type identity is immutable'); END",
}


def _schema_error(message="Assets database schema is incompatible.", code="invalid_assets_schema"):
    raise ModuleError(message, code)


def _validate(db, canonical, registration):
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version > SCHEMA_VERSION:
        _schema_error("Assets database was created by a newer version.", "assets_schema_unsupported")
    if version != SCHEMA_VERSION:
        _schema_error()
    actual = {row["name"]: row["sql"] for row in db.execute(
        "SELECT name,sql FROM sqlite_schema WHERE name NOT GLOB 'sqlite_*'")}
    if actual != SCHEMA:
        _schema_error()
    if db.execute("PRAGMA quick_check").fetchone()[0] != "ok" or db.execute("PRAGMA foreign_key_check").fetchone():
        _schema_error("Assets database failed an integrity check.", "assets_database_error")
    metadata = db.execute("SELECT * FROM assets_metadata").fetchall()
    if len(metadata) != 1:
        _schema_error()
    row = metadata[0]
    try:
        UUID(row["database_id"])
        UUID(row["profile_id"])
    except (ValueError, TypeError, AttributeError) as exc:
        raise ModuleError("Assets database metadata is invalid.", "invalid_assets_schema") from exc
    if (row["schema_version"], row["profile_id"], row["workspace_root"], row["owner_uid"]
            ) != (SCHEMA_VERSION, registration["profile_id"], str(canonical), os.getuid()):
        raise ModuleError("Assets database belongs to another workspace or owner.", "assets_profile_mismatch")


@contextmanager
def database(root, write=False, install=False):
    try:
        if not install:
            from cerebro.core.modules import ensure_module_enabled
            ensure_module_enabled(root, "assets")
        with _workspace_directory(root) as (canonical, workspace_fd):
            registration = _read_registration(workspace_fd, canonical)
            with _child(workspace_fd, "assets", create=install) as directory_fd:
                present = _database_present(directory_fd, filename=FILENAME)
                if not present and not install:
                    raise ModuleError("Install Assets before using it.", "module_not_installed")
                created = False
                if not present:
                    try:
                        descriptor = os.open(FILENAME, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                                             0o600, dir_fd=directory_fd)
                    except FileExistsError:
                        raise ModuleError("Assets database appeared during initialization; retry.", "assets_database_error")
                    os.close(descriptor)
                    created = True
                try:
                    info = os.stat(FILENAME, dir_fd=directory_fd, follow_symlinks=False)
                    _check_file(info)
                    for suffix in ("-journal", "-wal", "-shm"):
                        try:
                            _check_file(os.stat(FILENAME + suffix, dir_fd=directory_fd, follow_symlinks=False))
                        except FileNotFoundError:
                            pass
                    fd = os.open(FILENAME, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd)
                    try:
                        pinned = os.fstat(fd)
                        _check_file(pinned)
                        if (info.st_dev, info.st_ino) != (pinned.st_dev, pinned.st_ino):
                            raise ModuleError("Assets database changed while opening.", "unsafe_database")
                        header = os.read(fd, 100)
                        if not created and (not header.startswith(b"SQLite format 3\x00") or header[18:20] != b"\x01\x01"):
                            raise ModuleError("Invalid Assets database file.", "invalid_assets_schema")
                    finally:
                        os.close(fd)
                    db = sqlite3.connect(f"file:/proc/self/fd/{directory_fd}/{FILENAME}?mode=rw", uri=True, timeout=5)
                    db.row_factory = sqlite3.Row
                    db.execute("PRAGMA trusted_schema=OFF")
                    db.execute("PRAGMA foreign_keys=ON")
                    db.execute("PRAGMA query_only=OFF" if write or created else "PRAGMA query_only=ON")
                    if created:
                        with db:
                            for statement in SCHEMA.values():
                                db.execute(statement)
                            db.execute(
                                "INSERT INTO assets_metadata VALUES (?,?,?,?,?)",
                                (SCHEMA_VERSION, str(uuid4()), registration["profile_id"], str(canonical), os.getuid()),
                            )
                            db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
                    after = os.stat(FILENAME, dir_fd=directory_fd, follow_symlinks=False)
                    if (info.st_dev, info.st_ino) != (after.st_dev, after.st_ino):
                        raise ModuleError("Assets database changed while opening.", "unsafe_database")
                    _validate(db, canonical, registration)
                    try:
                        yield db
                        if write:
                            db.commit()
                    except BaseException:
                        if write:
                            db.rollback()
                        raise
                    finally:
                        db.close()
                except BaseException:
                    if created:
                        try:
                            os.unlink(FILENAME, dir_fd=directory_fd)
                        except FileNotFoundError:
                            pass
                    raise
    except sqlite3.Error as exc:
        raise ModuleError("Assets database is unavailable or incompatible; existing data was not reset.", "assets_database_error") from exc


def install_assets(root):
    with database(root, write=True, install=True) as db:
        metadata = db.execute("SELECT profile_id,database_id FROM assets_metadata").fetchone()
        return {"module": "assets", "schema_version": SCHEMA_VERSION, "profile_id": metadata["profile_id"],
                "database_id": metadata["database_id"], "status": "installed"}


def seed_skill(root, _legacy_skills):
    from hashlib import sha256
    from pathlib import Path
    from cerebro.core.modules import _publish_file, _read_file
    from cerebro.core.profiles import _workspace_directory

    catalog = Path(__file__).resolve().parents[1] / "catalog/assets/SKILL.md"
    content = catalog.read_bytes()
    with _workspace_directory(root) as (canonical, workspace_fd):
        with _child(workspace_fd, "assets") as module_fd, _child(module_fd, "skills", create=True) as skill_fd:
            prior = _read_file(skill_fd, "skill.md", missing=True)
            if prior is None or sha256(prior[0]).hexdigest() == _INITIAL_SKILL_HASH:
                _publish_file(skill_fd, "skill.md", content, replace=prior is not None)


_INITIAL_SKILL_HASH = ""


def read_skill(root):
    from cerebro.core.modules import _child, _read_file
    from cerebro.core.profiles import _workspace_directory

    with _workspace_directory(root) as (_, workspace_fd):
        with _child(workspace_fd, "assets") as module_fd, _child(module_fd, "skills") as skill_fd:
            record = _read_file(skill_fd, "skill.md", missing=True)
            if record is None:
                raise ModuleError("Assets skill is missing.", "skill_not_found")
            try:
                return record[0].decode("utf-8")
            except UnicodeError as exc:
                raise ModuleError("Assets skill must be UTF-8 Markdown.", "invalid_skill") from exc
