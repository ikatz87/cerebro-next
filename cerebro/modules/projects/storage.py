"""Private, versioned Projects storage within a registered workspace."""

from contextlib import contextmanager
from datetime import UTC, datetime
import os
from pathlib import Path
import sqlite3

from cerebro.mutation_sqlite import connect as protected_connect
from uuid import uuid4

from cerebro.mutation import before_change
from cerebro.core.modules import _child, _package_file, _publish_file, _read_file, _replace_file, ensure_module_enabled
from cerebro.core.profiles import _check_file, _database_present, _read_registration, _workspace_directory
from cerebro.module_sdk import ModuleError

from .fields import ProjectStatus, ProjectType, RecordType
from .revision_storage import REVISION_SCHEMA, append_revision


FILENAME = "projects.sqlite3"
SCHEMA_VERSION = 4
_SCHEMA_V1 = {
    "projects_metadata": "CREATE TABLE projects_metadata ("
                         "singleton INTEGER PRIMARY KEY CHECK (singleton = 1), "
                         "profile_id TEXT NOT NULL, workspace_root TEXT NOT NULL, owner_uid INTEGER NOT NULL)",
    "projects": "CREATE TABLE projects (id TEXT PRIMARY KEY NOT NULL, "
                "name TEXT NOT NULL CHECK (name <> ''), description TEXT, "
                f"project_type TEXT CHECK (project_type IN ({', '.join(repr(value.value) for value in ProjectType)})), "
                f"status TEXT NOT NULL CHECK (status IN ({', '.join(repr(value.value) for value in ProjectStatus)})), "
                "local_path TEXT, repository_url TEXT, documentation_path TEXT, goal TEXT, notes TEXT, "
                "created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT)",
    "projects_identity_immutable": "CREATE TRIGGER projects_identity_immutable "
                                   "BEFORE UPDATE OF id, created_at ON projects "
                                   "WHEN NEW.id IS NOT OLD.id OR NEW.created_at IS NOT OLD.created_at "
                                   "BEGIN SELECT RAISE(ABORT, 'Project identity is immutable'); END",
    "projects_prevent_purge": "CREATE TRIGGER projects_prevent_purge BEFORE DELETE ON projects "
                              "BEGIN SELECT RAISE(ABORT, 'Use recoverable Project deletion'); END",
}
_RECORD_SCHEMA = {
    "project_records": "CREATE TABLE project_records (id TEXT PRIMARY KEY NOT NULL, "
                       "project_id TEXT NOT NULL REFERENCES projects(id), "
                       f"record_type TEXT NOT NULL CHECK (record_type IN ({', '.join(repr(value.value) for value in RecordType)})), "
                       "title TEXT NOT NULL CHECK (title <> ''), content TEXT NOT NULL CHECK (content <> ''), "
                       "source TEXT, created_by TEXT, "
                       "created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT)",
    "project_records_order_idx": "CREATE INDEX project_records_order_idx "
                                 "ON project_records(project_id, created_at DESC, id ASC)",
    "project_records_type_idx": "CREATE INDEX project_records_type_idx "
                                "ON project_records(project_id, record_type, created_at DESC, id ASC)",
    "project_records_active_idx": "CREATE INDEX project_records_active_idx "
                                  "ON project_records(project_id, created_at DESC, id ASC) WHERE deleted_at IS NULL",
    "project_records_trash_idx": "CREATE INDEX project_records_trash_idx "
                                 "ON project_records(project_id, created_at DESC, id ASC) WHERE deleted_at IS NOT NULL",
    "project_records_identity_immutable": "CREATE TRIGGER project_records_identity_immutable "
                                          "BEFORE UPDATE OF id, project_id, created_at, created_by ON project_records "
                                          "WHEN NEW.id IS NOT OLD.id OR NEW.project_id IS NOT OLD.project_id "
                                          "OR NEW.created_at IS NOT OLD.created_at OR NEW.created_by IS NOT OLD.created_by "
                                          "BEGIN SELECT RAISE(ABORT, 'Project record identity is immutable'); END",
    "project_records_prevent_purge": "CREATE TRIGGER project_records_prevent_purge BEFORE DELETE ON project_records "
                                     "BEGIN SELECT RAISE(ABORT, 'Use recoverable record deletion'); END",
}
_SCHEMA_V2 = {**_SCHEMA_V1, **_RECORD_SCHEMA}
_SCHEMA_V3 = {**_SCHEMA_V2, **REVISION_SCHEMA}
_OUTBOX_REVISION = (
    "INSERT INTO graph_outbox VALUES (NEW.id, lower(hex(randomblob(16)))) "
    "ON CONFLICT(entity_uid) DO UPDATE SET revision=excluded.revision;"
)
_GRAPH_SCHEMA = {
    "graph_outbox": "CREATE TABLE graph_outbox (entity_uid TEXT PRIMARY KEY NOT NULL REFERENCES projects(id), "
                    "revision TEXT NOT NULL)",
    "projects_graph_insert": f"CREATE TRIGGER projects_graph_insert AFTER INSERT ON projects BEGIN {_OUTBOX_REVISION} END",
    "projects_graph_update": f"CREATE TRIGGER projects_graph_update AFTER UPDATE ON projects BEGIN {_OUTBOX_REVISION} END",
}
SCHEMA = {**_SCHEMA_V3, **_GRAPH_SCHEMA}
_SCHEMAS = {1: _SCHEMA_V1, 2: _SCHEMA_V2, 3: _SCHEMA_V3, 4: SCHEMA}
_RELEASED_SKILL_HASHES = {
    "c14d171fd34994f2dd0055f7c1b980cbb647800db600ab7d299de2dee4e41089",
    "4b8443e7570d28c18df8f09351560f9baa7fc5689a260c6c6a25bfb0bd0da077",  # P1
    "34300ca0d5f6a0c281332f10d496ce769d2e5220a74e7d3d35baf0ceeb0b68f5",  # P2
    "3301cd217ae0afa36e8b7c8df703a8ee2866fc5e07600b16a3af1a79c73729d7",  # P3
}


def _initialize(db, binding):
    for statement in SCHEMA.values():
        db.execute(statement)
    db.execute("INSERT INTO projects_metadata VALUES (1, ?, ?, ?)", binding)
    db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")


def _validate(db, binding):
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version > SCHEMA_VERSION:
        raise ModuleError("Projects database requires a newer Projects module.", "projects_schema_unsupported")
    objects = dict(db.execute("SELECT name, sql FROM sqlite_schema WHERE name NOT GLOB 'sqlite_*'"))
    if objects != _SCHEMAS.get(version):
        raise ModuleError("Projects database schema is incompatible.", "invalid_projects_schema")
    stored_binding = db.execute("SELECT profile_id, workspace_root, owner_uid FROM projects_metadata").fetchall()
    if stored_binding != [binding]:
        raise ModuleError("Projects database belongs to another workspace or owner.", "projects_profile_mismatch")
    return version


def _migrate_v1(db):
    for statement in _RECORD_SCHEMA.values():
        db.execute(statement)
    db.execute("PRAGMA user_version=2")


def _migrate_v2(db):
    for statement in REVISION_SCHEMA.values():
        db.execute(statement)
    stamp = datetime.now(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")
    for (record_id,) in db.execute("SELECT id FROM project_records ORDER BY id"):
        append_revision(db, record_id, "migration_baseline", created_at=stamp)
    db.execute("PRAGMA user_version=3")


def _migrate_v3(db):
    for statement in _GRAPH_SCHEMA.values():
        db.execute(statement)
    db.execute("INSERT INTO graph_outbox SELECT id, lower(hex(randomblob(16))) FROM projects")
    db.execute("PRAGMA user_version=4")


@contextmanager
def _database_file(directory_fd, install):
    present = _database_present(directory_fd, filename=FILENAME)
    for suffix in ("-journal", "-wal", "-shm"):
        if _database_present(directory_fd, filename=FILENAME + suffix) and (not present or suffix != "-journal"):
            raise ModuleError("Unexpected Projects SQLite sidecar.", "invalid_projects_schema")
    if present:
        yield FILENAME, False
        return
    if not install:
        raise ModuleError("Run cerebro modules install projects to initialize the database.", "module_not_installed")

    staged = f".projects-init-{uuid4().hex}.sqlite3"
    before_change()
    fd = os.open(staged, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600, dir_fd=directory_fd)
    try:
        yield staged, True
        os.fsync(fd)
        if _database_present(directory_fd, filename=FILENAME):
            raise ModuleError("Projects database appeared during initialization. Retry installation.", "unsafe_database")
        os.rename(staged, FILENAME, src_dir_fd=directory_fd, dst_dir_fd=directory_fd)
        os.fsync(directory_fd)
    finally:
        os.close(fd)
        for name in (staged, staged + "-journal"):
            try:
                os.unlink(name, dir_fd=directory_fd)
            except FileNotFoundError:
                pass


@contextmanager
def _connect(directory_fd, filename, *, write, created):
    fd = os.open(filename, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd)
    try:
        pinned = os.fstat(fd)
        _check_file(pinned)
        header = os.read(fd, 100)
        if not created and (not header.startswith(b"SQLite format 3\x00") or header[18:20] != b"\x01\x01"):
            raise ModuleError("Projects requires SQLite rollback journal format.", "invalid_projects_schema")
        mode = "rw" if write else "ro"
        db = protected_connect(
            f"file:/proc/self/fd/{directory_fd}/{filename}?mode={mode}",
            uri=True, timeout=5, sidecar_code="projects_database_error",
        )
        try:
            opened = os.stat(filename, dir_fd=directory_fd, follow_symlinks=False)
            _check_file(opened)
            if not os.path.samestat(pinned, opened):
                raise ModuleError("Projects database changed while opening. Retry the operation.", "unsafe_database")
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA recursive_triggers=ON")
            db.execute("PRAGMA foreign_keys=ON")
            if write:
                db.execute("PRAGMA synchronous=FULL")
            yield db
        finally:
            db.close()
    finally:
        os.close(fd)


@contextmanager
def transaction(root, *, write=False, install=False, preflight=False, graph_delivery=False, graph_write=False):
    """Use a single transaction under the shared workspace lock."""
    try:
        with _workspace_directory(root, write=write or install) as (canonical, workspace_fd):
            registration = _read_registration(workspace_fd, canonical)
            if not (install or preflight or graph_delivery):
                ensure_module_enabled(canonical, "projects", require_receipt=True)
            with _child(workspace_fd, "projects", create=install) as directory_fd:
                with _database_file(directory_fd, install) as (filename, created):
                    writable = write or install or graph_delivery
                    with _connect(directory_fd, filename, write=writable, created=created) as db, db:
                        db.execute("BEGIN IMMEDIATE" if writable else "BEGIN")
                        binding = (registration["profile_id"], str(canonical), os.getuid())
                        if created:
                            _initialize(db, binding)
                        version = _validate(db, binding)
                        if install and version < 3:
                            if version == 1:
                                _migrate_v1(db)
                            _migrate_v2(db)
                            version = 3
                        if version == 3 and (install or graph_delivery or graph_write):
                            _migrate_v3(db)
                            version = _validate(db, binding)
                        elif version < 3 and not preflight:
                            raise ModuleError("Run cerebro modules install projects to upgrade the Projects database.",
                                              "projects_schema_upgrade_required")
                        if (install or preflight) and (
                            db.execute("PRAGMA quick_check").fetchall() != [("ok",)]
                            or db.execute("PRAGMA foreign_key_check").fetchone() is not None
                        ):
                            raise ModuleError("Projects database failed its integrity check.", "projects_database_error")
                        db.row_factory = sqlite3.Row
                        yield db
    except sqlite3.Error as exc:
        raise ModuleError("Projects database is unavailable, corrupt, locked, or incompatible.",
                          "projects_database_error") from exc


def preflight_install(root):
    """Check preserved data before changing installation metadata."""
    try:
        with transaction(root, preflight=True) as db:
            return db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    except ModuleError as exc:
        if exc.code == "module_not_installed":
            return True
        if getattr(exc.__cause__, "sqlite_errorcode", None) == sqlite3.SQLITE_READONLY_ROLLBACK:
            return False
        raise


def install_projects(root):
    with transaction(root, install=True):
        return {"module": "projects", "schema_version": SCHEMA_VERSION}


def seed_skill(root, _legacy_skills):
    catalog = Path(__file__).resolve().parents[1] / "catalog/projects/SKILL.md"
    with _workspace_directory(root, write=True) as (_, workspace_fd):
        with _child(workspace_fd, "projects") as module_fd, _child(module_fd, "skills", create=True) as skill_fd:
            record = _read_file(skill_fd, "skill.md", missing=True)
            if record is None:
                _publish_file(skill_fd, "skill.md", _package_file(catalog))
            elif record[1][2] in _RELEASED_SKILL_HASHES:
                _replace_file(skill_fd, "skill.md", _package_file(catalog))


def read_skill(root):
    with transaction(root), _workspace_directory(root) as (_, workspace_fd):
        with _child(workspace_fd, "projects") as module_fd, _child(module_fd, "skills", missing=True) as skill_fd:
            record = _read_file(skill_fd, "skill.md", missing=True) if skill_fd is not None else None
            if record is None:
                raise ModuleError("Projects skill is missing. Run cerebro modules install projects.", "skill_not_found")
            try:
                return record[0].decode("utf-8")
            except UnicodeError as exc:
                raise ModuleError("Projects skill must be UTF-8 Markdown.", "invalid_skill") from exc
