"""Explicitly enabled example module; never part of production discovery.

The module owns SQLite storage and delivery revisions. It imports only the public
SDK and the shared workspace filesystem boundary, never Graph storage internals.
"""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import sqlite3
from uuid import uuid4

from cerebro.module_sdk import Entity, ModuleDeclaration, ModuleRegistration, ResolvedEntity, synchronize
from cerebro.core.profiles import (
    ProfileError, _check_directory, _check_file, _read_registration, _workspace_directory,
)


KEY = "example_inventory"


SCHEMA_SQL = """
            CREATE TABLE items(
                local_id TEXT PRIMARY KEY, entity_uid TEXT UNIQUE NOT NULL,
                name TEXT NOT NULL, created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL, deleted_at TEXT);
            CREATE TABLE graph_outbox(entity_uid TEXT PRIMARY KEY, revision TEXT NOT NULL);
            CREATE TRIGGER items_insert AFTER INSERT ON items BEGIN
                INSERT OR REPLACE INTO graph_outbox VALUES(new.entity_uid, lower(hex(randomblob(16))));
            END;
            CREATE TRIGGER items_update AFTER UPDATE ON items BEGIN
                INSERT OR REPLACE INTO graph_outbox VALUES(new.entity_uid, lower(hex(randomblob(16))));
            END;
            CREATE TRIGGER items_identity BEFORE UPDATE OF entity_uid, local_id, created_at ON items
            WHEN new.entity_uid IS NOT old.entity_uid OR new.local_id IS NOT old.local_id
                 OR new.created_at IS NOT old.created_at BEGIN
                SELECT RAISE(ABORT, 'Entity identity is immutable');
            END;
            CREATE TRIGGER items_no_delete BEFORE DELETE ON items BEGIN
                SELECT RAISE(ABORT, 'Use soft deletion');
            END;

CREATE TABLE module_metadata(
    singleton INTEGER PRIMARY KEY CHECK(singleton=1), workspace_root TEXT NOT NULL,
    profile_id TEXT NOT NULL, owner_uid INTEGER NOT NULL);
"""
with sqlite3.connect(":memory:") as schema_database:
    schema_database.executescript(SCHEMA_SQL)
    EXPECTED_SCHEMA = dict(schema_database.execute(
        "SELECT name, sql FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%'"))


def validate_database(db, canonical, profile):
    actual = dict(db.execute("SELECT name, sql FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%'"))
    if (actual != EXPECTED_SCHEMA or db.execute("PRAGMA user_version").fetchone()[0] != 1
            or db.execute("PRAGMA journal_mode").fetchone()[0] != "delete"):
        raise ProfileError("Example module schema is invalid", "invalid_example_schema")
    if (db.execute("PRAGMA integrity_check").fetchone()[0] != "ok"
            or db.execute("PRAGMA foreign_key_check").fetchone() is not None):
        raise ProfileError("Example module database integrity failed", "example_database_error")
    rows = db.execute("SELECT * FROM module_metadata").fetchall()
    if len(rows) != 1 or tuple(rows[0]) != (1, str(canonical), profile["profile_id"], os.getuid()):
        raise ProfileError("Example module belongs to another workspace or owner", "example_profile_mismatch")


@contextmanager
def _database(root: Path, *, create=False, readonly=False):
    """Pin the registered workspace and module directory; reject unsafe files."""
    with _workspace_directory(root, write=not readonly) as (canonical, workspace_fd):
        profile = _read_registration(workspace_fd, canonical)
        if create:
            from cerebro.mutation import before_change
            before_change()
            try:
                os.mkdir(KEY, 0o700, dir_fd=workspace_fd)
            except FileExistsError:
                pass
        directory_fd = os.open(KEY, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=workspace_fd)
        try:
            _check_directory(os.fstat(directory_fd), private=True)
            filename = f"{KEY}.sqlite3"
            flags = os.O_RDONLY if readonly else os.O_RDWR
            created = False
            if create:
                try:
                    initial_fd = os.open(filename, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                                         0o600, dir_fd=directory_fd)
                except FileExistsError:
                    pass
                else:
                    os.close(initial_fd)
                    created = True
            fd = os.open(filename, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600, dir_fd=directory_fd)
            try:
                _check_file(os.fstat(fd))
                for suffix in ("-journal", "-wal", "-shm"):
                    try:
                        _check_file(os.stat(filename + suffix, dir_fd=directory_fd, follow_symlinks=False))
                    except FileNotFoundError:
                        pass
                header = os.read(fd, 100)
                if header.startswith(b"SQLite format 3\x00") and header[18:20] != b"\x01\x01":
                    raise ProfileError("Example module requires DELETE journal format", "invalid_example_schema")
                from cerebro.mutation_sqlite import connect
                connection = connect(
                    f"file:/proc/self/fd/{directory_fd}/{filename}?mode={'ro' if readonly else 'rw'}", uri=True)
                try:
                    connection.row_factory = sqlite3.Row
                    connection.execute("PRAGMA trusted_schema=OFF")
                    connection.execute("PRAGMA foreign_keys=ON")
                    after = os.stat(filename, dir_fd=directory_fd, follow_symlinks=False)
                    if (os.fstat(fd).st_dev, os.fstat(fd).st_ino) != (after.st_dev, after.st_ino):
                        raise ProfileError("Example database changed while opening", "unsafe_database")
                    if created:
                        with connection:
                            connection.executescript(SCHEMA_SQL)
                            connection.execute("INSERT INTO module_metadata VALUES (1, ?, ?, ?)",
                                               (str(canonical), profile["profile_id"], os.getuid()))
                            connection.execute("PRAGMA user_version=1")
                    validate_database(connection, canonical, profile)
                    if readonly:
                        connection.execute("PRAGMA query_only=ON")
                    yield connection
                finally:
                    connection.close()
            finally:
                os.close(fd)
        finally:
            os.close(directory_fd)


@contextmanager
def database(root: Path, *, create=False, readonly=False):
    """Translate module storage failures into the public machine-readable error."""
    try:
        with _database(root, create=create, readonly=readonly) as db:
            yield db
    except sqlite3.Error as exc:
        raise ProfileError("Example database is unavailable or invalid", "database_error") from exc


def install(root):
    with database(root, create=True):
        pass
    return {"module": KEY, "root": str(root)}


def seed_skill(root, skills_dir):
    """Use module-local CLI guidance, leaving legacy external skills alone."""
    with _workspace_directory(root) as (_, workspace_fd):
        directory_fd = os.open(KEY, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=workspace_fd)
        try:
            try:
                os.mkdir("skills", 0o700, dir_fd=directory_fd)
            except FileExistsError:
                pass
            skills_fd = os.open("skills", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory_fd)
            try:
                fd = os.open("skill.md", os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600,
                             dir_fd=skills_fd)
            except FileExistsError:
                pass
            else:
                with os.fdopen(fd, "w") as stream:
                    stream.write("Example Inventory compatibility fixture. Delete is soft delete.\n")
            finally:
                os.close(skills_fd)
        finally:
            os.close(directory_fd)


def snapshot(row):
    return Entity("item", row["entity_uid"], row["created_at"], row["updated_at"], row["deleted_at"])


class Session:
    def __init__(self, db):
        self.db = db

    def entities(self):
        return [snapshot(row) for row in self.db.execute("SELECT * FROM items ORDER BY local_id")]

    def pending(self):
        return dict(self.db.execute("SELECT * FROM graph_outbox"))

    def acknowledge(self, revisions):
        self.db.executemany("DELETE FROM graph_outbox WHERE entity_uid=? AND revision=?", revisions.items())

    def backup(self, directory_fd):
        filename = f"example-inventory-before-repair-{uuid4()}.sqlite3"
        fd = os.open(filename, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory_fd)
        try:
            target = sqlite3.connect(f"file:/proc/self/fd/{directory_fd}/{filename}?mode=rw", uri=True)
            try:
                self.db.backup(target)
                if target.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise ProfileError("Example backup failed integrity validation", "graph_backup_failed")
            finally:
                target.close()
            os.fsync(fd)
            os.fsync(directory_fd)
        finally:
            os.close(fd)
        return filename


class Adapter:
    validate_recovery_database = staticmethod(validate_database)
    recovery_session = staticmethod(Session)

    module_key = KEY
    schema_version = 1
    entity_types = ("item",)

    @contextmanager
    def session(self, root):
        with database(root) as db, db:
            db.execute("BEGIN IMMEDIATE")
            yield Session(db)

    @contextmanager
    def read_session(self, root):
        with database(root, readonly=True) as db:
            db.execute("BEGIN")
            yield Session(db)

    def _resolve(self, root, entity_type, column, value):
        if entity_type != "item":
            raise ProfileError("Unsupported example entity type", "graph_entity_type_unsupported")
        with database(root, readonly=True) as db:
            row = db.execute(f"SELECT * FROM items WHERE {column}=?", (value,)).fetchone()
            return None if row is None else ResolvedEntity(snapshot(row), row["local_id"])

    def resolve_local(self, root, entity_type, local_id):
        return self._resolve(root, entity_type, "local_id", local_id)

    def resolve_uid(self, root, entity_type, entity_uid):
        return self._resolve(root, entity_type, "entity_uid", entity_uid)


ADAPTER = Adapter()


def registration(catalog):
    """Create trusted catalog material in the test's temporary directory."""
    catalog.mkdir(mode=0o700)
    (catalog / "module.json").write_text(json.dumps({
        "module_path": "module.py", "associated_skill": "SKILL.md",
        "description": "Example Inventory fixture", "details": "Test-only Graph Protocol v1 integration."}))
    (catalog / "SKILL.md").write_text("Example Inventory compatibility fixture.\n")
    return ModuleRegistration(
        ModuleDeclaration(KEY, "1.0.0", "1.0.0", ("item",),
                          ("entity_registration", "entity_resolution", "lifecycle_sync", "reconciliation")),
        Path(__file__).resolve(), catalog, install, seed_skill, ADAPTER)


def create(root, local_id, name="Example item", *, sync=True):
    uid = uuid4().hex
    with database(root) as db, db:
        db.execute("INSERT INTO items VALUES (?, ?, ?, ?, ?, NULL)",
                   (local_id, uid, name, "2026-11-19T10:00:00Z", "2026-11-19T10:00:00Z"))
    if sync:
        synchronize(root, ADAPTER)
    return uid


def update(root, local_id, *, name="Updated item", deleted=False):
    with database(root) as db, db:
        db.execute("UPDATE items SET name=?, updated_at=?, deleted_at=? WHERE local_id=?",
                   (name, uuid4().hex, "2026-11-19T11:00:00Z" if deleted else None, local_id))
    synchronize(root, ADAPTER)


def pending(root):
    with database(root, readonly=True) as db:
        return Session(db).pending()
