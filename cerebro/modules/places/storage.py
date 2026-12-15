"""Private, versioned Places storage within a registered workspace."""

from contextlib import contextmanager
import os
from pathlib import Path
import sqlite3

from uuid import uuid4

from cerebro.mutation_sqlite import connect as protected_connect

from cerebro.mutation import before_change
from cerebro.core.modules import _child, _package_file, _publish_file, _read_file, ensure_module_enabled
from cerebro.core.profiles import _check_file, _database_present, _read_registration, _workspace_directory
from cerebro.module_sdk import ModuleError

FILENAME = "places.sqlite3"
SCHEMA_VERSION = 1
_OUTBOX = ("INSERT INTO graph_outbox VALUES (NEW.id, lower(hex(randomblob(16)))) "
           "ON CONFLICT(entity_uid) DO UPDATE SET revision=excluded.revision;")
SCHEMA = {
    "places_metadata": "CREATE TABLE places_metadata (singleton INTEGER PRIMARY KEY CHECK (singleton=1), "
                       "profile_id TEXT NOT NULL, workspace_root TEXT NOT NULL, owner_uid INTEGER NOT NULL)",
    "places": "CREATE TABLE places (id TEXT PRIMARY KEY NOT NULL, name TEXT NOT NULL CHECK (name <> ''), "
              "address TEXT, city TEXT, latitude REAL, longitude REAL, description TEXT, notes TEXT, "
              "created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT, "
              "CHECK ((latitude IS NULL AND longitude IS NULL) OR "
              "(latitude IS NOT NULL AND longitude IS NOT NULL AND latitude BETWEEN -90 AND 90 "
              "AND longitude BETWEEN -180 AND 180)))",
    "places_identity": "CREATE TRIGGER places_identity BEFORE UPDATE OF id, created_at ON places "
                       "WHEN NEW.id IS NOT OLD.id OR NEW.created_at IS NOT OLD.created_at "
                       "BEGIN SELECT RAISE(ABORT, 'Place identity is immutable'); END",
    "places_retained": "CREATE TRIGGER places_retained BEFORE DELETE ON places "
                       "BEGIN SELECT RAISE(ABORT, 'Use recoverable Place deletion'); END",
    "graph_outbox": "CREATE TABLE graph_outbox (entity_uid TEXT PRIMARY KEY NOT NULL REFERENCES places(id), "
                    "revision TEXT NOT NULL)",
    "places_graph_insert": f"CREATE TRIGGER places_graph_insert AFTER INSERT ON places BEGIN {_OUTBOX} END",
    "places_graph_update": f"CREATE TRIGGER places_graph_update AFTER UPDATE ON places BEGIN {_OUTBOX} END",
}


def _initialize(db, binding):
    for statement in SCHEMA.values():
        db.execute(statement)
    db.execute("INSERT INTO places_metadata VALUES (1, ?, ?, ?)", binding)
    db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")


def _validate(db, binding):
    version = db.execute("PRAGMA user_version").fetchone()[0]
    objects = dict(db.execute("SELECT name, sql FROM sqlite_schema WHERE name NOT GLOB 'sqlite_*'"))
    if version != SCHEMA_VERSION or objects != SCHEMA:
        raise ModuleError("Unsupported or damaged Places database schema.", "invalid_places_schema")
    rows = list(map(tuple, db.execute("SELECT profile_id, workspace_root, owner_uid FROM places_metadata")))
    if rows != [binding]:
        raise ModuleError("Places belongs to another workspace or owner.", "places_profile_mismatch")


@contextmanager
def _database_file(directory_fd, install):
    present = _database_present(directory_fd, filename=FILENAME)
    for suffix in ("-journal", "-wal", "-shm"):
        if _database_present(directory_fd, filename=FILENAME + suffix) and (not present or suffix != "-journal"):
            raise ModuleError("Unexpected Places SQLite sidecar. Inspect the database before retrying.",
                              "invalid_places_schema")
    if present:
        yield FILENAME, False
        return
    if not install:
        raise ModuleError("Run cerebro init to initialize the database.", "module_not_installed")

    staged = f".places-init-{uuid4().hex}.sqlite3"
    before_change()
    fd = os.open(staged, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600, dir_fd=directory_fd)
    try:
        yield staged, True
        os.fsync(fd)
        if _database_present(directory_fd, filename=FILENAME):
            raise ModuleError("Places database appeared during initialization. Retry installation.", "unsafe_database")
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
            raise ModuleError("Places requires a valid SQLite database in rollback journal format.",
                              "invalid_places_schema")
        mode = "rw" if write else "ro"
        db = protected_connect(
            f"file:/proc/self/fd/{directory_fd}/{filename}?mode={mode}",
            uri=True, timeout=5, sidecar_code="places_database_error",
        )
        try:
            opened = os.stat(filename, dir_fd=directory_fd, follow_symlinks=False)
            _check_file(opened)
            if (opened.st_dev, opened.st_ino) != (pinned.st_dev, pinned.st_ino):
                raise ModuleError("Places database changed while opening. Retry the operation.", "unsafe_database")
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
def transaction(root, *, write=False, install=False, preflight=False, graph_delivery=False):
    """Hold the workspace lock and commit each operation as a single transaction."""
    try:
        with _workspace_directory(root, write=write or install) as (canonical, workspace_fd):
            registration = _read_registration(workspace_fd, canonical)
            # The installer delivers the committed snapshot before activation.
            if not (install or preflight or graph_delivery):
                ensure_module_enabled(canonical, "places", require_receipt=True)
            with _child(workspace_fd, "places", create=install) as directory_fd:
                with _database_file(directory_fd, install) as (filename, created):
                    writable = write or install
                    with _connect(directory_fd, filename, write=writable, created=created) as db, db:
                        db.execute("BEGIN IMMEDIATE" if writable else "BEGIN")
                        binding = (registration["profile_id"], str(canonical), os.getuid())
                        if created:
                            _initialize(db, binding)
                        _validate(db, binding)
                        if (install or preflight) and (
                            db.execute("PRAGMA quick_check").fetchall() != [("ok",)]
                            or db.execute("PRAGMA foreign_key_check").fetchone() is not None
                        ):
                            raise ModuleError("Places database failed an integrity check.", "places_database_error")
                        db.row_factory = sqlite3.Row
                        yield db
    except sqlite3.Error as exc:
        raise ModuleError("Places database is unavailable, corrupt, locked, or incompatible.",
                          "places_database_error") from exc


def preflight_install(root):
    """Check preserved data before changing installation metadata."""
    try:
        with transaction(root, preflight=True):
            return True
    except ModuleError as exc:
        if exc.code == "module_not_installed":
            return True
        if getattr(exc.__cause__, "sqlite_errorcode", None) == sqlite3.SQLITE_READONLY_ROLLBACK:
            return False
        raise


def install_places(root):
    with transaction(root, install=True):
        return {"module": "places", "schema_version": SCHEMA_VERSION}


def seed_skill(root, _legacy_skills):
    catalog = Path(__file__).resolve().parents[1] / "catalog/places/SKILL.md"
    with _workspace_directory(root, write=True) as (_, workspace_fd):
        with _child(workspace_fd, "places") as module_fd, _child(module_fd, "skills", create=True) as skill_fd:
            if _read_file(skill_fd, "skill.md", missing=True) is None:
                _publish_file(skill_fd, "skill.md", _package_file(catalog))


def read_skill(root):
    with transaction(root), _workspace_directory(root) as (_, workspace_fd):
        with _child(workspace_fd, "places") as module_fd, _child(module_fd, "skills", missing=True) as skill_fd:
            record = _read_file(skill_fd, "skill.md", missing=True) if skill_fd is not None else None
            if record is None:
                raise ModuleError("Places skill is missing. Run cerebro init.", "skill_not_found")
            try:
                return record[0].decode("utf-8")
            except UnicodeError as exc:
                raise ModuleError("Places skill must be UTF-8 Markdown.", "invalid_skill") from exc
