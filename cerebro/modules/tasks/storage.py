"""Private workspace-bound SQLite storage for Tasks."""

from contextlib import contextmanager
import os
from pathlib import Path
import sqlite3

from cerebro.mutation_sqlite import connect as protected_connect
from uuid import UUID, uuid4

from cerebro.mutation import before_change
from cerebro.core.modules import (
    _child, _package_file, _publish_file, _read_file, ensure_module_enabled, module_preparation_pending,
)
from cerebro.core.profiles import _check_file, _database_present, _read_registration, _workspace_directory
from cerebro.module_sdk import ModuleError

FILENAME = "tasks.sqlite3"
SCHEMA_VERSION = 2

_OUTBOX_REVISION = (
    "INSERT INTO graph_outbox VALUES (NEW.id, lower(hex(randomblob(16)))) "
    "ON CONFLICT(entity_uid) DO UPDATE SET revision=excluded.revision;"
)
SCHEMA_V1 = {
    "tasks_metadata": "CREATE TABLE tasks_metadata (singleton INTEGER PRIMARY KEY CHECK (singleton = 1), "
                      "database_id TEXT NOT NULL, profile_id TEXT NOT NULL, workspace_root TEXT NOT NULL, "
                      "owner_uid INTEGER NOT NULL)",
    "tasks": "CREATE TABLE tasks (id TEXT PRIMARY KEY NOT NULL, title TEXT NOT NULL CHECK (title <> ''), "
             "description TEXT, priority TEXT NOT NULL CHECK (priority IN ('low', 'normal', 'high')), "
             "activity_key TEXT, due_at TEXT, started_at TEXT, completed_at TEXT, created_at TEXT NOT NULL, "
             "updated_at TEXT NOT NULL, deleted_at TEXT, CHECK (completed_at >= started_at))",
    "tasks_visible_page": "CREATE INDEX tasks_visible_page ON tasks(created_at DESC, id) WHERE deleted_at IS NULL",
    "tasks_active_page": "CREATE INDEX tasks_active_page ON tasks(created_at DESC, id) "
                         "WHERE deleted_at IS NULL AND completed_at IS NULL",
    "tasks_finished_page": "CREATE INDEX tasks_finished_page ON tasks(created_at DESC, id) "
                           "WHERE deleted_at IS NULL AND completed_at IS NOT NULL",
    "tasks_trash_page": "CREATE INDEX tasks_trash_page ON tasks(created_at DESC, id) WHERE deleted_at IS NOT NULL",
    "tasks_completion": "CREATE INDEX tasks_completion ON tasks(completed_at) "
                        "WHERE deleted_at IS NULL AND completed_at IS NOT NULL",
    "tasks_activity": "CREATE INDEX tasks_activity ON tasks(activity_key, completed_at) WHERE deleted_at IS NULL",
    "tasks_identity_immutable": "CREATE TRIGGER tasks_identity_immutable BEFORE UPDATE OF id, created_at ON tasks "
                                "WHEN NEW.id IS NOT OLD.id OR NEW.created_at IS NOT OLD.created_at "
                                "BEGIN SELECT RAISE(ABORT, 'Task identity and creation time are immutable'); END",
    "tasks_no_delete": "CREATE TRIGGER tasks_no_delete BEFORE DELETE ON tasks "
                       "BEGIN SELECT RAISE(ABORT, 'Use task soft deletion'); END",
    "graph_outbox": "CREATE TABLE graph_outbox (entity_uid TEXT PRIMARY KEY NOT NULL REFERENCES tasks(id), "
                    "revision TEXT NOT NULL)",
    "tasks_graph_insert": f"CREATE TRIGGER tasks_graph_insert AFTER INSERT ON tasks BEGIN {_OUTBOX_REVISION} END",
    "tasks_graph_update": f"CREATE TRIGGER tasks_graph_update AFTER UPDATE ON tasks BEGIN {_OUTBOX_REVISION} END",
}

# Keep the original column order and place the new column before the table constraint.
DUE_DATE_COLUMN = (
    "due_date TEXT CHECK (due_date IS NULL OR (due_at IS NULL AND length(due_date) = 10 "
    "AND substr(due_date, 1, 4) <> '0000' AND date(due_date, '+0 days') IS due_date))"
)
SCHEMA = {
    **SCHEMA_V1,
    "tasks": SCHEMA_V1["tasks"].replace("deleted_at TEXT,", f"deleted_at TEXT, {DUE_DATE_COLUMN},"),
}
SCHEMAS = {1: SCHEMA_V1, 2: SCHEMA}


def _validate(db, binding):
    """Recognize exact historical snapshots for Recovery and read-only inspection."""
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version > SCHEMA_VERSION:
        raise ModuleError("Tasks database requires a newer Tasks module.", "tasks_schema_unsupported")
    objects = db.execute("SELECT name, sql FROM sqlite_schema WHERE name NOT GLOB 'sqlite_*'").fetchall()
    expected = SCHEMAS.get(version)
    if expected is None or len(objects) != len(expected) or dict(objects) != expected:
        raise ModuleError("Tasks database schema is incompatible.", "invalid_tasks_schema")
    rows = db.execute(
        "SELECT database_id, singleton, profile_id, workspace_root, owner_uid FROM tasks_metadata"
    ).fetchall()
    if len(rows) != 1 or rows[0][1:] != (1, *binding):
        raise ModuleError("Tasks database belongs to another workspace or owner.", "tasks_profile_mismatch")
    identifier = rows[0][0]
    try:
        parsed = UUID(identifier)
        if parsed.version != 4 or str(parsed) != identifier:
            raise ValueError("Invalid database UUID")
    except (AttributeError, TypeError, ValueError) as exc:
        raise ModuleError("Tasks database identity is invalid.", "invalid_tasks_schema") from exc
    return version


@contextmanager
def _database_file(directory_fd, install):
    present = _database_present(directory_fd, filename=FILENAME)
    for suffix in ("-journal", "-wal", "-shm"):
        if _database_present(directory_fd, filename=FILENAME + suffix) and (not present or suffix != "-journal"):
            raise ModuleError("Unexpected Tasks SQLite sidecar. Inspect the database before retrying.",
                              "invalid_tasks_schema")
    if present:
        yield FILENAME, False
        return
    if not install:
        raise ModuleError("Run cerebro modules install tasks to initialize the database.", "module_not_installed")

    staged = f".tasks-init-{uuid4().hex}.sqlite3"
    before_change()
    fd = os.open(staged, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600, dir_fd=directory_fd)
    try:
        yield staged, True
        os.fsync(fd)
        if _database_present(directory_fd, filename=FILENAME):
            raise ModuleError("Tasks database appeared during initialization. Retry installation.", "unsafe_database")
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
            raise ModuleError("Tasks requires a valid SQLite database in rollback journal format.",
                              "invalid_tasks_schema")
        mode = "rw" if write else "ro"
        db = protected_connect(
            f"file:/proc/self/fd/{directory_fd}/{filename}?mode={mode}",
            uri=True, timeout=5, sidecar_code="tasks_database_error",
        )
        try:
            opened = os.stat(filename, dir_fd=directory_fd, follow_symlinks=False)
            _check_file(opened)
            if (opened.st_dev, opened.st_ino) != (pinned.st_dev, pinned.st_ino):
                raise ModuleError("Tasks database changed while opening. Retry the operation.", "unsafe_database")
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA foreign_keys=ON")
            if write:
                db.execute("PRAGMA synchronous=FULL")
            yield db
        finally:
            db.close()
    finally:
        os.close(fd)


def _require_current_registration(root):
    """Never let normal use or outbox delivery complete an interrupted migration."""
    from cerebro.core.graph.storage import database as graph_database

    with graph_database(root, create=False) as (graph, *_):
        row = graph.execute("SELECT module_schema_version FROM graph_modules WHERE module_name='tasks'").fetchone()
        if row is None or row[0] != SCHEMA_VERSION:
            raise ModuleError(
                "Tasks Graph registration is incomplete. Inspect cerebro workspace migrate --module tasks --preview.",
                "tasks_registration_pending",
            )


@contextmanager
def database(root, write=False, install=False, *, preflight=False, graph_delivery=False, preview=False):
    """Hold the workspace lock and provide one validated source transaction."""
    if preview and (write or install or preflight or graph_delivery):
        raise ModuleError("Tasks migration preview requires a read-only session.", "invalid_arguments")
    try:
        with _workspace_directory(root, write=write or install) as (canonical, workspace_fd):
            registration = _read_registration(workspace_fd, canonical)
            # Installation synchronizes the committed snapshot before activation.
            if not (install or preflight or graph_delivery):
                ensure_module_enabled(canonical, "tasks", require_receipt=True)
            with _child(workspace_fd, "tasks", create=install) as directory_fd:
                with _database_file(directory_fd, install) as (filename, created):
                    writable = write or install
                    with _connect(directory_fd, filename, write=writable, created=created) as db, db:
                        db.execute("BEGIN IMMEDIATE" if writable else "BEGIN")
                        binding = (registration["profile_id"], str(canonical), os.getuid())
                        if created:
                            for statement in SCHEMA.values():
                                db.execute(statement)
                            db.execute("INSERT INTO tasks_metadata VALUES (1, ?, ?, ?, ?)", (str(uuid4()), *binding))
                            db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
                        version = _validate(db, binding)
                        if version != SCHEMA_VERSION and not preview:
                            raise ModuleError(
                                "Tasks schema 1 requires explicit migration. Inspect it with "
                                "cerebro workspace migrate --module tasks --preview.", "migration_required",
                            )
                        # Initial delivery creates the registration before the receipt becomes active.
                        if not (preview or install or (
                            (preflight or graph_delivery) and module_preparation_pending(canonical, "tasks")
                        )):
                            _require_current_registration(canonical)
                        check = "PRAGMA integrity_check" if preview else "PRAGMA quick_check"
                        if (install or preflight or preview) and (
                            db.execute(check).fetchall() != [("ok",)]
                            or db.execute("PRAGMA foreign_key_check").fetchone() is not None
                        ):
                            raise ModuleError("Tasks database failed an integrity check.", "tasks_database_error")
                        db.row_factory = sqlite3.Row
                        yield db
    except sqlite3.Error as exc:
        raise ModuleError("Tasks database is unavailable, corrupt, locked, or incompatible.",
                          "tasks_database_error") from exc


def preflight_install(root):
    """Check preserved storage before changing the installation receipt."""
    try:
        with database(root, preflight=True):
            return True
    except ModuleError as exc:
        if exc.code == "module_not_installed":
            return True
        if getattr(exc.__cause__, "sqlite_errorcode", None) == sqlite3.SQLITE_READONLY_ROLLBACK:
            return False
        raise


def install_tasks(root):
    with database(root, install=True):
        return {"module": "tasks", "schema_version": SCHEMA_VERSION}


def seed_skill(root, _legacy_skills):
    catalog = Path(__file__).resolve().parents[1] / "catalog/tasks/SKILL.md"
    with _workspace_directory(root, write=True) as (_, workspace_fd):
        with _child(workspace_fd, "tasks") as module_fd, _child(module_fd, "skills", create=True) as skill_fd:
            if _read_file(skill_fd, "skill.md", missing=True) is None:
                _publish_file(skill_fd, "skill.md", _package_file(catalog))


def read_skill(root):
    with database(root), _workspace_directory(root) as (_, workspace_fd):
        with _child(workspace_fd, "tasks") as module_fd, _child(module_fd, "skills", missing=True) as skill_fd:
            record = _read_file(skill_fd, "skill.md", missing=True) if skill_fd is not None else None
            if record is None:
                raise ModuleError("Tasks skill is missing. Run cerebro modules install tasks.", "skill_not_found")
            try:
                return record[0].decode("utf-8")
            except UnicodeError as exc:
                raise ModuleError("Tasks skill must be UTF-8 Markdown.", "invalid_skill") from exc
