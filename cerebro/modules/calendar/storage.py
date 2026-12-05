"""Private workspace-bound SQLite storage for Calendar."""

from contextlib import contextmanager
import os
from pathlib import Path
import sqlite3

from cerebro.mutation_sqlite import connect as protected_connect
import unicodedata
from uuid import UUID, uuid4

from cerebro.mutation import before_change
from cerebro.core.modules import _child, _package_file, _publish_file, _read_file, ensure_module_enabled
from cerebro.core.profiles import _check_file, _database_present, _read_registration, _workspace_directory
from cerebro.module_sdk import ModuleError

from . import EVENT_TYPES

FILENAME = "calendar.sqlite3"
SCHEMA_VERSION = 1

_OUTBOX_REVISION = (
    "INSERT INTO graph_outbox VALUES (NEW.id, lower(hex(randomblob(16)))) "
    "ON CONFLICT(entity_uid) DO UPDATE SET revision=excluded.revision;"
)
SCHEMA = {
    "calendar_metadata": "CREATE TABLE calendar_metadata (singleton INTEGER PRIMARY KEY CHECK (singleton = 1), "
                      "database_id TEXT NOT NULL, profile_id TEXT NOT NULL, workspace_root TEXT NOT NULL, "
                      "owner_uid INTEGER NOT NULL)",
    "events": (
        "CREATE TABLE events (id TEXT PRIMARY KEY NOT NULL, title TEXT NOT NULL CHECK (title <> ''), "
        "description TEXT, "
        f"event_type TEXT NOT NULL CHECK (event_type IN ({', '.join(repr(kind) for kind in EVENT_TYPES)})), "
        "all_day INTEGER NOT NULL CHECK (all_day IN (0, 1)), "
        "start_at TEXT, end_at TEXT, start_date TEXT, end_date TEXT, timezone TEXT, location TEXT, "
        "created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT, "
        "CHECK ((all_day = 1 AND start_at IS NULL AND end_at IS NULL "
        "AND start_date IS NOT NULL AND end_date IS NOT NULL AND start_date < end_date AND timezone IS NULL) OR "
        "(all_day = 0 AND start_at IS NOT NULL AND (end_at IS NULL OR start_at < end_at) "
        "AND start_date IS NULL AND end_date IS NULL)))"
    ),
    "calendar_timed_start": "CREATE INDEX calendar_timed_start ON events(start_at, id) "
                            "WHERE deleted_at IS NULL AND all_day = 0",
    "calendar_timed_end": "CREATE INDEX calendar_timed_end ON events(end_at, start_at, id) "
                          "WHERE deleted_at IS NULL AND all_day = 0",
    "calendar_date_start": "CREATE INDEX calendar_date_start ON events(start_date, id) "
                           "WHERE deleted_at IS NULL AND all_day = 1",
    "calendar_date_end": "CREATE INDEX calendar_date_end ON events(end_date, start_date, id) "
                         "WHERE deleted_at IS NULL AND all_day = 1",
    "calendar_visible_type": "CREATE INDEX calendar_visible_type ON events(event_type, id) WHERE deleted_at IS NULL",
    "calendar_trash_page": "CREATE INDEX calendar_trash_page ON events(deleted_at DESC, id) WHERE deleted_at IS NOT NULL",
    "calendar_identity_immutable": "CREATE TRIGGER calendar_identity_immutable BEFORE UPDATE OF id, created_at ON events "
                                   "WHEN NEW.id IS NOT OLD.id OR NEW.created_at IS NOT OLD.created_at "
                                   "BEGIN SELECT RAISE(ABORT, 'Calendar event identity and creation time are immutable'); END",
    "calendar_no_delete": "CREATE TRIGGER calendar_no_delete BEFORE DELETE ON events "
                          "BEGIN SELECT RAISE(ABORT, 'Use Calendar event soft deletion'); END",
    "graph_outbox": "CREATE TABLE graph_outbox (entity_uid TEXT PRIMARY KEY NOT NULL REFERENCES events(id), "
                    "revision TEXT NOT NULL)",
    "calendar_graph_insert": f"CREATE TRIGGER calendar_graph_insert AFTER INSERT ON events BEGIN {_OUTBOX_REVISION} END",
    "calendar_graph_update": f"CREATE TRIGGER calendar_graph_update AFTER UPDATE ON events BEGIN {_OUTBOX_REVISION} END",
}


def _casefold(value):
    return unicodedata.normalize("NFC", value.casefold()) if value is not None else ""


def _validate(db, binding):
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version > SCHEMA_VERSION:
        raise ModuleError("Calendar database requires a newer Calendar module.", "calendar_schema_unsupported")
    objects = dict(db.execute("SELECT name, sql FROM sqlite_schema WHERE name NOT GLOB 'sqlite_*'"))
    if version != SCHEMA_VERSION or objects != SCHEMA:
        raise ModuleError("Calendar database schema is incompatible.", "invalid_calendar_schema")
    rows = db.execute("SELECT database_id, profile_id, workspace_root, owner_uid FROM calendar_metadata").fetchall()
    if len(rows) != 1 or rows[0][1:] != binding:
        raise ModuleError("Calendar database belongs to another workspace or owner.", "calendar_profile_mismatch")
    identifier = rows[0][0]
    try:
        parsed = UUID(identifier)
        if parsed.version != 4 or str(parsed) != identifier:
            raise ValueError("Invalid database UUID")
    except (AttributeError, TypeError, ValueError) as exc:
        raise ModuleError("Calendar database identity is invalid.", "invalid_calendar_schema") from exc


@contextmanager
def _database_file(directory_fd, install):
    present = _database_present(directory_fd, filename=FILENAME)
    for suffix in ("-journal", "-wal", "-shm"):
        if _database_present(directory_fd, filename=FILENAME + suffix) and (not present or suffix != "-journal"):
            raise ModuleError("Unexpected Calendar SQLite sidecar. Inspect the database before retrying.",
                              "invalid_calendar_schema")
    if present:
        yield FILENAME, False
        return
    if not install:
        raise ModuleError("Run cerebro modules install calendar to initialize the database.", "module_not_installed")

    staged = f".calendar-init-{uuid4().hex}.sqlite3"
    before_change()
    fd = os.open(staged, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600, dir_fd=directory_fd)
    try:
        yield staged, True
        os.fsync(fd)
        if _database_present(directory_fd, filename=FILENAME):
            raise ModuleError("Calendar database appeared during initialization. Retry installation.", "unsafe_database")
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
            raise ModuleError("Calendar requires a valid SQLite database in rollback journal format.",
                              "invalid_calendar_schema")
        mode = "rw" if write else "ro"
        db = protected_connect(
            f"file:/proc/self/fd/{directory_fd}/{filename}?mode={mode}",
            uri=True, timeout=5, sidecar_code="calendar_database_error",
        )
        try:
            opened = os.stat(filename, dir_fd=directory_fd, follow_symlinks=False)
            _check_file(opened)
            if (opened.st_dev, opened.st_ino) != (pinned.st_dev, pinned.st_ino):
                raise ModuleError("Calendar database changed while opening. Retry the operation.", "unsafe_database")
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
                ensure_module_enabled(canonical, "calendar", require_receipt=True)
            with _child(workspace_fd, "calendar", create=install) as directory_fd:
                with _database_file(directory_fd, install) as (filename, created):
                    writable = write or install
                    with _connect(directory_fd, filename, write=writable, created=created) as db, db:
                        db.execute("BEGIN IMMEDIATE" if writable else "BEGIN")
                        binding = (registration["profile_id"], str(canonical), os.getuid())
                        if created:
                            for statement in SCHEMA.values():
                                db.execute(statement)
                            db.execute("INSERT INTO calendar_metadata VALUES (1, ?, ?, ?, ?)", (str(uuid4()), *binding))
                            db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
                        _validate(db, binding)
                        if (install or preflight) and (
                            db.execute("PRAGMA quick_check").fetchall() != [("ok",)]
                            or db.execute("PRAGMA foreign_key_check").fetchone() is not None
                        ):
                            raise ModuleError("Calendar database failed an integrity check.", "calendar_database_error")
                        db.row_factory = sqlite3.Row
                        db.create_function("calendar_casefold", 1, _casefold, deterministic=True)
                        yield db
    except sqlite3.Error as exc:
        raise ModuleError("Calendar database is unavailable, corrupt, locked, or incompatible.",
                          "calendar_database_error") from exc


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


def install_calendar(root):
    with database(root, install=True):
        return {"module": "calendar", "schema_version": SCHEMA_VERSION}


def graph_available(root):
    """Detect optional Graph storage without initializing it."""
    with _workspace_directory(root) as (_, workspace_fd):
        return _database_present(workspace_fd, filename="graph.sqlite3")


def seed_skill(root, _legacy_skills):
    catalog = Path(__file__).resolve().parents[1] / "catalog/calendar/SKILL.md"
    with _workspace_directory(root, write=True) as (_, workspace_fd):
        with _child(workspace_fd, "calendar") as module_fd, _child(module_fd, "skills", create=True) as skill_fd:
            if _read_file(skill_fd, "skill.md", missing=True) is None:
                _publish_file(skill_fd, "skill.md", _package_file(catalog))


def read_skill(root):
    with database(root), _workspace_directory(root) as (_, workspace_fd):
        with _child(workspace_fd, "calendar") as module_fd, _child(module_fd, "skills", missing=True) as skill_fd:
            record = _read_file(skill_fd, "skill.md", missing=True) if skill_fd is not None else None
            if record is None:
                raise ModuleError("Calendar skill is missing. Run cerebro modules install calendar.", "skill_not_found")
            try:
                return record[0].decode("utf-8")
            except UnicodeError as exc:
                raise ModuleError("Calendar skill must be UTF-8 Markdown.", "invalid_skill") from exc
