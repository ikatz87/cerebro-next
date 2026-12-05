"""Private workspace-bound SQLite storage for Assets."""

from contextlib import contextmanager
import os
import sqlite3

from cerebro.mutation_sqlite import connect as protected_connect
from uuid import UUID, uuid4

from cerebro.mutation import before_change
from cerebro.core.modules import _child
from cerebro.core.profiles import (
    _check_file, _database_present, _read_registration, _workspace_directory,
)
from cerebro.module_sdk import ModuleError

FILENAME = "assets.sqlite3"
SCHEMA_VERSION = 4
SCHEMA_V1 = {
    "assets_metadata": "CREATE TABLE assets_metadata (schema_version INTEGER NOT NULL, database_id TEXT NOT NULL, profile_id TEXT NOT NULL, workspace_root TEXT NOT NULL, owner_uid INTEGER NOT NULL)",
    "asset_types": "CREATE TABLE asset_types (id TEXT PRIMARY KEY, name TEXT NOT NULL COLLATE NOCASE UNIQUE, description TEXT, created_at TEXT NOT NULL)",
    "assets": "CREATE TABLE assets (id TEXT PRIMARY KEY, name TEXT NOT NULL, type_id TEXT NOT NULL REFERENCES asset_types(id), manufacturer TEXT, model TEXT, serial_number TEXT, location TEXT, description TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT)",
    "assets_name_idx": "CREATE INDEX assets_name_idx ON assets(name COLLATE NOCASE)",
    "assets_type_idx": "CREATE INDEX assets_type_idx ON assets(type_id)",
    "assets_id_immutable": "CREATE TRIGGER assets_id_immutable BEFORE UPDATE OF id ON assets WHEN NEW.id IS NOT OLD.id BEGIN SELECT RAISE(ABORT, 'Asset identity is immutable'); END",
    "asset_types_id_immutable": "CREATE TRIGGER asset_types_id_immutable BEFORE UPDATE OF id ON asset_types WHEN NEW.id IS NOT OLD.id BEGIN SELECT RAISE(ABORT, 'Asset Type identity is immutable'); END",
}


SCHEMA_V2_ADDITIONS = {
    "assets_id_type_idx": "CREATE UNIQUE INDEX assets_id_type_idx ON assets(id,type_id)",
    "asset_fields": "CREATE TABLE asset_fields (id TEXT PRIMARY KEY NOT NULL, type_id TEXT NOT NULL REFERENCES asset_types(id), name TEXT NOT NULL, data_type TEXT NOT NULL CHECK (data_type IN ('text','integer','boolean','date')), description TEXT, created_at TEXT NOT NULL, UNIQUE(type_id,name), UNIQUE(id,type_id))",
    "asset_field_values": "CREATE TABLE asset_field_values (asset_id TEXT NOT NULL, field_id TEXT NOT NULL, type_id TEXT NOT NULL, value TEXT NOT NULL, PRIMARY KEY(asset_id,field_id), FOREIGN KEY(asset_id,type_id) REFERENCES assets(id,type_id), FOREIGN KEY(field_id,type_id) REFERENCES asset_fields(id,type_id))",
    "asset_field_values_lookup_idx": "CREATE INDEX asset_field_values_lookup_idx ON asset_field_values(field_id,value)",
}
SCHEMA_V2 = {**SCHEMA_V1, **SCHEMA_V2_ADDITIONS}
_OUTBOX_REVISION = (
    "INSERT INTO graph_outbox VALUES (NEW.id, lower(hex(randomblob(16)))) "
    "ON CONFLICT(entity_uid) DO UPDATE SET revision=excluded.revision;"
)
SCHEMA_V3_ADDITIONS = {
    "graph_outbox": "CREATE TABLE graph_outbox (entity_uid TEXT PRIMARY KEY NOT NULL REFERENCES assets(id), "
                    "revision TEXT NOT NULL)",
    "assets_graph_insert": f"CREATE TRIGGER assets_graph_insert AFTER INSERT ON assets BEGIN {_OUTBOX_REVISION} END",
    "assets_graph_update": f"CREATE TRIGGER assets_graph_update AFTER UPDATE ON assets BEGIN {_OUTBOX_REVISION} END",
}
SCHEMA_V3 = {**SCHEMA_V2, **SCHEMA_V3_ADDITIONS}
_GROUP_COLUMN = "group_id TEXT REFERENCES asset_groups(id)"
_GROUP_OUTBOX_REVISION = _OUTBOX_REVISION.replace("graph_outbox", "group_graph_outbox")
SCHEMA_V4_ADDITIONS = {
    "asset_groups": "CREATE TABLE asset_groups (id TEXT PRIMARY KEY NOT NULL, name TEXT NOT NULL, "
                    "name_key TEXT NOT NULL, description TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, "
                    "deleted_at TEXT)",
    "asset_groups_active_name_idx": "CREATE UNIQUE INDEX asset_groups_active_name_idx "
                                    "ON asset_groups(name_key) WHERE deleted_at IS NULL",
    "asset_groups_recency_idx": "CREATE INDEX asset_groups_recency_idx ON asset_groups(deleted_at,updated_at DESC,id)",
    "asset_groups_identity_immutable": "CREATE TRIGGER asset_groups_identity_immutable "
                                       "BEFORE UPDATE OF id,created_at ON asset_groups "
                                       "WHEN NEW.id IS NOT OLD.id OR NEW.created_at IS NOT OLD.created_at "
                                       "BEGIN SELECT RAISE(ABORT, 'Asset Group identity is immutable'); END",
    "asset_groups_no_hard_delete": "CREATE TRIGGER asset_groups_no_hard_delete BEFORE DELETE ON asset_groups "
                                   "BEGIN SELECT RAISE(ABORT, 'Asset Groups must be soft-deleted'); END",
    "group_graph_outbox": "CREATE TABLE group_graph_outbox (entity_uid TEXT PRIMARY KEY NOT NULL "
                          "REFERENCES asset_groups(id), revision TEXT NOT NULL)",
    "asset_groups_graph_insert": "CREATE TRIGGER asset_groups_graph_insert AFTER INSERT ON asset_groups "
                                 f"BEGIN {_GROUP_OUTBOX_REVISION} END",
    "asset_groups_graph_update": "CREATE TRIGGER asset_groups_graph_update AFTER UPDATE ON asset_groups "
                                 f"BEGIN {_GROUP_OUTBOX_REVISION} END",
    "assets_recency_idx": "CREATE INDEX assets_recency_idx ON assets(deleted_at,updated_at DESC,id)",
    "assets_group_idx": "CREATE INDEX assets_group_idx ON assets(group_id,deleted_at,updated_at DESC,id)",
}
SCHEMA = {
    **SCHEMA_V3,
    "assets": SCHEMA_V3["assets"].removesuffix(")") + f", {_GROUP_COLUMN})",
    **SCHEMA_V4_ADDITIONS,
}
_SCHEMAS = {1: SCHEMA_V1, 2: SCHEMA_V2, 3: SCHEMA_V3, 4: SCHEMA}


def _schema_error(message="Assets database schema is incompatible.", code="invalid_assets_schema"):
    raise ModuleError(message, code)


def _validate(db, canonical, registration, *, allow_upgrade=False):
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version > SCHEMA_VERSION:
        _schema_error("Assets database was created by a newer version.", "assets_schema_unsupported")
    if version not in _SCHEMAS:
        _schema_error()
    actual = {row["name"]: row["sql"] for row in db.execute(
        "SELECT name,sql FROM sqlite_schema WHERE name NOT GLOB 'sqlite_*'")}
    if actual != _SCHEMAS[version]:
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
    if row["schema_version"] != version:
        _schema_error()
    if (row["profile_id"], row["workspace_root"], row["owner_uid"]
            ) != (registration["profile_id"], str(canonical), os.getuid()):
        raise ModuleError("Assets database belongs to another workspace or owner.", "assets_profile_mismatch")

    if version < SCHEMA_VERSION and not allow_upgrade:
        raise ModuleError(f"Assets schema v{version} requires an upgrade. Run 'cerebro modules install assets'.",
                          "assets_upgrade_required")
    return version


def _initialize(db, canonical, registration, empty):
    with db:
        db.execute("BEGIN IMMEDIATE")
        if empty:
            for statement in SCHEMA.values():
                db.execute(statement)
            db.execute(
                "INSERT INTO assets_metadata VALUES (?,?,?,?,?)",
                (SCHEMA_VERSION, str(uuid4()), registration["profile_id"], str(canonical), os.getuid()),
            )
        else:
            version = _validate(db, canonical, registration, allow_upgrade=True)
            if version == SCHEMA_VERSION:
                return
            if version == 1:
                for statement in SCHEMA_V2_ADDITIONS.values():
                    db.execute(statement)
            if version < 3:
                for statement in SCHEMA_V3_ADDITIONS.values():
                    db.execute(statement)
                db.execute("INSERT INTO graph_outbox SELECT id, lower(hex(randomblob(16))) FROM assets")
            # Adding a nullable FK keeps existing rows and their outbox revisions untouched.
            db.execute(f"ALTER TABLE assets ADD COLUMN {_GROUP_COLUMN}")
            for statement in SCHEMA_V4_ADDITIONS.values():
                db.execute(statement)
            db.execute("UPDATE assets_metadata SET schema_version=?", (SCHEMA_VERSION,))
        db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
        _validate(db, canonical, registration)


def _sidecars(directory_fd, *, database_present):
    sidecars = {suffix for suffix in ("-journal", "-wal", "-shm")
                if _database_present(directory_fd, filename=FILENAME + suffix)}
    if sidecars and not database_present:
        _schema_error("Assets database is missing but SQLite sidecars exist.")
    return sidecars


@contextmanager
def database(root, write=False, install=False, *, graph_delivery=False):
    # Graph delivery can run under the disabled marker during installation.
    # It opens only existing, current-schema storage and never initializes it.
    try:
        with _workspace_directory(root, write=write or install) as (canonical, workspace_fd):
            registration = _read_registration(workspace_fd, canonical)
            if not (install or graph_delivery):
                from cerebro.core.modules import ensure_module_enabled
                ensure_module_enabled(canonical, "assets")
            with _child(workspace_fd, "assets", create=install) as directory_fd:
                present = _database_present(directory_fd, filename=FILENAME)
                if not present and not install:
                    raise ModuleError("Install Assets before using it.", "module_not_installed")
                sidecars = _sidecars(directory_fd, database_present=present)
                created = not present
                filename = FILENAME
                if created:
                    # Publish only after SQLite commits and closes. A process
                    # interruption leaves the live database path untouched.
                    filename = f".initializing-{uuid4().hex}-{FILENAME}"
                    before_change()
                    descriptor = os.open(filename, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                                         0o600, dir_fd=directory_fd)
                    os.close(descriptor)
                try:
                    info = os.stat(filename, dir_fd=directory_fd, follow_symlinks=False)
                    _check_file(info)
                    fd = os.open(filename, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd)
                    try:
                        pinned = os.fstat(fd)
                        _check_file(pinned)
                        if (info.st_dev, info.st_ino) != (pinned.st_dev, pinned.st_ino):
                            raise ModuleError("Assets database changed while opening.", "unsafe_database")
                        header = os.read(fd, 100)
                        empty = not header and install and (created or "-journal" in sidecars)
                        if not empty and (not header.startswith(b"SQLite format 3\x00") or header[18:20] != b"\x01\x01"):
                            raise ModuleError("Invalid Assets database file.", "invalid_assets_schema")
                    finally:
                        os.close(fd)
                    mode = "rw" if write else "ro"
                    db = protected_connect(
                        f"file:/proc/self/fd/{directory_fd}/{filename}?mode={mode}",
                        uri=True, timeout=5, sidecar_code="assets_database_error",
                    )
                    try:
                        db.row_factory = sqlite3.Row
                        db.execute("PRAGMA trusted_schema=OFF")
                        db.execute("PRAGMA foreign_keys=ON")
                        after = os.stat(filename, dir_fd=directory_fd, follow_symlinks=False)
                        if (info.st_dev, info.st_ino) != (after.st_dev, after.st_ino):
                            raise ModuleError("Assets database changed while opening.", "unsafe_database")
                        if install:
                            _initialize(db, canonical, registration, empty)
                        else:
                            _validate(db, canonical, registration)
                        with db:
                            yield db
                    finally:
                        db.close()
                    if created:
                        if _database_present(directory_fd, filename=FILENAME):
                            raise ModuleError("Assets database appeared during initialization; retry.", "assets_database_error")
                        os.rename(filename, FILENAME, src_dir_fd=directory_fd, dst_dir_fd=directory_fd)
                        os.fsync(directory_fd)
                except BaseException:
                    if created:
                        try:
                            os.unlink(filename, dir_fd=directory_fd)
                        except FileNotFoundError:
                            pass
                    raise
    except sqlite3.Error as exc:
        raise ModuleError("Assets database is unavailable or incompatible; existing data was not reset.", "assets_database_error") from exc


def preflight_install(root):
    # Existing databases must validate or migrate before changing their receipt.
    # Fresh installations publish the disabled marker before creating storage.
    with _workspace_directory(root) as (_, workspace_fd):
        with _child(workspace_fd, "assets", missing=True) as directory_fd:
            if directory_fd is None:
                return True
            present = _database_present(directory_fd, filename=FILENAME)
            if not present:
                _sidecars(directory_fd, database_present=False)
            return not present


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
    with _workspace_directory(root, write=True) as (canonical, workspace_fd):
        with _child(workspace_fd, "assets") as module_fd, _child(module_fd, "skills", create=True) as skill_fd:
            prior = _read_file(skill_fd, "skill.md", missing=True)
            if prior is None or sha256(prior[0]).hexdigest() in _RELEASED_SKILL_HASHES:
                _publish_file(skill_fd, "skill.md", content, replace=prior is not None)


_RELEASED_SKILL_HASHES = {
    "8f3eff6e42bbbb2238274006eed3aced976738102b9a82799384e0aa7c3e0558",
    "1314f065e95d44134feb9dcbf055b010a5d8e5d848c20d6e8a84844db0cd8c2f",
    "f15d6c999e77a1735ae30b4254d1fbed636628519f6688c4c8516ddad756dd43",
    "b262b0c2c90197a449a6e70475206c13520445e66f48832dc8bfa85f28bdcdca",
    "6dec61d04d7feeabeb8a2f6b7edb2923ec42cbc62c24a5954bbf8c885d628682",
    "ed43dd1669cd2ca24d2f2e443cd7a3df38e34a14b92dc30eba7d92747a0d4b36",
    "8f3eff6e42bbbb2238274006eed3aced976738102b9a82799384e0aa7c3e0558",
    "1314f065e95d44134feb9dcbf055b010a5d8e5d848c20d6e8a84844db0cd8c2f",
    "f15d6c999e77a1735ae30b4254d1fbed636628519f6688c4c8516ddad756dd43",
}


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
