"""Private workspace-bound SQLite storage for Timeline."""

from contextlib import contextmanager
import os
from pathlib import Path
import sqlite3

from cerebro.mutation_sqlite import connect as protected_connect
from uuid import UUID, uuid4

from cerebro.mutation import before_change
from cerebro.core.modules import _child, _package_file, _publish_file, _read_file, ensure_module_enabled
from cerebro.core.profiles import _check_file, _database_present, _read_registration, _workspace_directory
from cerebro.module_sdk import ModuleError

FILENAME = "timeline.sqlite3"
SCHEMA_VERSION = 1

_OUTBOX_REVISION = (
    "INSERT INTO graph_outbox VALUES (NEW.id, lower(hex(randomblob(16)))) "
    "ON CONFLICT(entity_uid) DO UPDATE SET revision=excluded.revision;"
)
SCHEMA = {
    "timeline_metadata": "CREATE TABLE timeline_metadata (singleton INTEGER PRIMARY KEY CHECK (singleton = 1), "
                         "database_id TEXT NOT NULL, profile_id TEXT NOT NULL, workspace_root TEXT NOT NULL, "
                         "owner_uid INTEGER NOT NULL)",
    "entities": "CREATE TABLE entities (id TEXT PRIMARY KEY NOT NULL, "
                "kind TEXT NOT NULL CHECK (kind IN ('timeline', 'branch', 'event')), "
                "timeline_id TEXT REFERENCES entities(id), parent_id TEXT REFERENCES entities(id), "
                "branch_id TEXT REFERENCES entities(id), title TEXT NOT NULL CHECK (title <> ''), description TEXT, "
                "status TEXT CHECK (status IN ('active', 'paused', 'completed', 'cancelled')), "
                "started_at TEXT, ended_at TEXT, occurred_at TEXT, created_at TEXT NOT NULL, "
                "updated_at TEXT NOT NULL, deleted_at TEXT, "
                "CHECK ((kind='timeline' AND timeline_id IS NULL AND parent_id IS NULL AND branch_id IS NULL "
                "AND occurred_at IS NULL AND status IS NOT NULL) OR "
                "(kind='branch' AND timeline_id IS NOT NULL AND branch_id IS NULL AND occurred_at IS NULL "
                "AND status IS NULL AND started_at IS NULL AND ended_at IS NULL) OR "
                "(kind='event' AND timeline_id IS NOT NULL AND parent_id IS NULL AND occurred_at IS NOT NULL "
                "AND status IS NULL AND started_at IS NULL AND ended_at IS NULL)))",
    "entities_timeline": "CREATE INDEX entities_timeline ON entities(timeline_id, kind, deleted_at, id)",
    "entities_parent": "CREATE INDEX entities_parent ON entities(parent_id, deleted_at)",
    "entities_branch": "CREATE INDEX entities_branch ON entities(branch_id, deleted_at)",
    "entities_chronology": "CREATE INDEX entities_chronology ON entities(timeline_id, occurred_at, id) "
                           "WHERE kind='event' AND deleted_at IS NULL",
    "entities_identity_immutable": "CREATE TRIGGER entities_identity_immutable BEFORE UPDATE OF id, kind, "
                                   "timeline_id, created_at ON entities WHEN NEW.id IS NOT OLD.id "
                                   "OR NEW.kind IS NOT OLD.kind OR NEW.timeline_id IS NOT OLD.timeline_id "
                                   "OR NEW.created_at IS NOT OLD.created_at "
                                   "BEGIN SELECT RAISE(ABORT, 'Timeline identity and ownership are immutable'); END",
    "entities_no_delete": "CREATE TRIGGER entities_no_delete BEFORE DELETE ON entities "
                          "BEGIN SELECT RAISE(ABORT, 'Use Timeline soft deletion'); END",
    "graph_outbox": "CREATE TABLE graph_outbox (entity_uid TEXT PRIMARY KEY NOT NULL REFERENCES entities(id), "
                    "revision TEXT NOT NULL)",
    "entities_graph_insert": f"CREATE TRIGGER entities_graph_insert AFTER INSERT ON entities BEGIN {_OUTBOX_REVISION} END",
    "entities_graph_update": f"CREATE TRIGGER entities_graph_update AFTER UPDATE ON entities BEGIN {_OUTBOX_REVISION} END",
}


def _validate(db, binding):
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version > SCHEMA_VERSION:
        raise ModuleError("Timeline database requires a newer Timeline module.", "timeline_schema_unsupported")
    objects = dict(db.execute("SELECT name, sql FROM sqlite_schema WHERE name NOT GLOB 'sqlite_*'"))
    if version != SCHEMA_VERSION or objects != SCHEMA:
        raise ModuleError("Timeline database schema is incompatible.", "invalid_timeline_schema")
    rows = db.execute("SELECT database_id, profile_id, workspace_root, owner_uid FROM timeline_metadata").fetchall()
    if len(rows) != 1 or rows[0][1:] != binding:
        raise ModuleError("Timeline database belongs to another workspace or owner.", "timeline_profile_mismatch")
    identifier = rows[0][0]
    try:
        parsed = UUID(identifier)
        if parsed.version != 4 or str(parsed) != identifier:
            raise ValueError("Invalid database UUID")
    except (AttributeError, TypeError, ValueError) as exc:
        raise ModuleError("Timeline database identity is invalid.", "invalid_timeline_schema") from exc


@contextmanager
def _database_file(directory_fd, install):
    present = _database_present(directory_fd, filename=FILENAME)
    for suffix in ("-journal", "-wal", "-shm"):
        if _database_present(directory_fd, filename=FILENAME + suffix) and (not present or suffix != "-journal"):
            raise ModuleError("Unexpected Timeline SQLite sidecar. Inspect the database before retrying.",
                              "invalid_timeline_schema")
    if present:
        yield FILENAME, False
        return
    if not install:
        raise ModuleError("Run cerebro modules install timeline to initialize the database.", "module_not_installed")

    staged = f".timeline-init-{uuid4().hex}.sqlite3"
    before_change()
    fd = os.open(staged, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600, dir_fd=directory_fd)
    try:
        yield staged, True
        os.fsync(fd)
        if _database_present(directory_fd, filename=FILENAME):
            raise ModuleError("Timeline database appeared during initialization. Retry installation.", "unsafe_database")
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
            raise ModuleError("Timeline requires a valid SQLite database in rollback journal format.",
                              "invalid_timeline_schema")
        mode = "rw" if write else "ro"
        db = protected_connect(
            f"file:/proc/self/fd/{directory_fd}/{filename}?mode={mode}",
            uri=True, timeout=5, sidecar_code="timeline_database_error",
        )
        try:
            opened = os.stat(filename, dir_fd=directory_fd, follow_symlinks=False)
            _check_file(opened)
            if (opened.st_dev, opened.st_ino) != (pinned.st_dev, pinned.st_ino):
                raise ModuleError("Timeline database changed while opening. Retry the operation.", "unsafe_database")
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA foreign_keys=ON")
            if write:
                db.execute("PRAGMA synchronous=FULL")
            yield db
        finally:
            db.close()
    finally:
        os.close(fd)


@contextmanager
def database(root, write=False, install=False, *, preflight=False, graph_delivery=False):
    """Hold the workspace lock and provide one validated source transaction."""
    try:
        with _workspace_directory(root, write=write or install) as (canonical, workspace_fd):
            registration = _read_registration(workspace_fd, canonical)
            # Installation synchronizes the committed snapshot before activation.
            if not (install or preflight or graph_delivery):
                ensure_module_enabled(canonical, "timeline", require_receipt=True)
            with _child(workspace_fd, "timeline", create=install) as directory_fd:
                with _database_file(directory_fd, install) as (filename, created):
                    writable = write or install
                    with _connect(directory_fd, filename, write=writable, created=created) as db, db:
                        db.execute("BEGIN IMMEDIATE" if writable else "BEGIN")
                        binding = (registration["profile_id"], str(canonical), os.getuid())
                        if created:
                            for statement in SCHEMA.values():
                                db.execute(statement)
                            db.execute("INSERT INTO timeline_metadata VALUES (1, ?, ?, ?, ?)", (str(uuid4()), *binding))
                            db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
                        _validate(db, binding)
                        if (install or preflight) and (
                            db.execute("PRAGMA quick_check").fetchall() != [("ok",)]
                            or db.execute("PRAGMA foreign_key_check").fetchone() is not None
                        ):
                            raise ModuleError("Timeline database failed an integrity check.", "timeline_database_error")
                        db.row_factory = sqlite3.Row
                        yield db
    except sqlite3.Error as exc:
        raise ModuleError("Timeline database is unavailable, corrupt, locked, or incompatible.",
                          "timeline_database_error") from exc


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


def install_timeline(root):
    with database(root, install=True):
        return {"module": "timeline", "schema_version": SCHEMA_VERSION}


def graph_available(root):
    """Detect Graph storage without initializing or following links."""
    with _workspace_directory(root) as (_, workspace_fd):
        return _database_present(workspace_fd, filename="graph.sqlite3")


def seed_skill(root, _legacy_skills):
    catalog = Path(__file__).resolve().parents[1] / "catalog/timeline/SKILL.md"
    with _workspace_directory(root, write=True) as (_, workspace_fd):
        with _child(workspace_fd, "timeline") as module_fd, _child(module_fd, "skills", create=True) as skill_fd:
            if _read_file(skill_fd, "skill.md", missing=True) is None:
                _publish_file(skill_fd, "skill.md", _package_file(catalog))


def read_skill(root):
    with database(root), _workspace_directory(root) as (_, workspace_fd):
        with _child(workspace_fd, "timeline") as module_fd, _child(module_fd, "skills", missing=True) as skill_fd:
            record = _read_file(skill_fd, "skill.md", missing=True) if skill_fd is not None else None
            if record is None:
                raise ModuleError("Timeline skill is missing. Run cerebro modules install timeline.", "skill_not_found")
            try:
                return record[0].decode("utf-8")
            except UnicodeError as exc:
                raise ModuleError("Timeline skill must be UTF-8 Markdown.", "invalid_skill") from exc
