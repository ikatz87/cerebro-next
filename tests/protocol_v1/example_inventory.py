"""Explicitly enabled example module; never part of production discovery.

The module owns SQLite storage and delivery revisions. It uses the public Graph
SDK and the shared workspace, lifecycle and mutation boundaries.
"""

from contextlib import contextmanager
from datetime import UTC, datetime
import json
import os
from pathlib import Path
from urllib.parse import quote
import sqlite3
from uuid import uuid4

from cerebro.module_sdk import Entity, ModuleDeclaration, ModuleRegistration, ResolvedEntity, synchronize
from cerebro.core.modules import ensure_module_enabled
from cerebro.core.profiles import (
    ProfileError, _check_directory, _check_file, _read_registration, _workspace_directory,
)


from cerebro.mutation import before_path_change, protect


KEY = "example_inventory"
SCHEMA_VERSION = 2
MIGRATE_V1 = "ALTER TABLE items ADD COLUMN quantity INTEGER NOT NULL DEFAULT 0 CHECK(quantity >= 0)"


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


def schema_objects(db):
    return dict(db.execute("SELECT name, sql FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%'"))


with sqlite3.connect(":memory:") as schema_database:
    schema_database.executescript(SCHEMA_SQL)
    EXPECTED_V1 = schema_objects(schema_database)
    schema_database.execute(MIGRATE_V1)
    EXPECTED_V2 = schema_objects(schema_database)


def validate_database(db, canonical, profile, *, allow_previous=False):
    version = db.execute("PRAGMA user_version").fetchone()[0]
    supported = version == SCHEMA_VERSION or (allow_previous and version == 1)
    expected = {1: EXPECTED_V1, 2: EXPECTED_V2}
    if (not supported or schema_objects(db) != expected.get(version)
            or db.execute("PRAGMA journal_mode").fetchone()[0] != "delete"):
        raise ProfileError("Example module schema is invalid", "invalid_example_schema")
    if (db.execute("PRAGMA integrity_check").fetchone()[0] != "ok"
            or db.execute("PRAGMA foreign_key_check").fetchone() is not None):
        raise ProfileError("Example module database integrity failed", "example_database_error")
    rows = db.execute("SELECT * FROM module_metadata").fetchall()
    if len(rows) != 1 or tuple(rows[0]) != (1, str(canonical), profile["profile_id"], os.getuid()):
        raise ProfileError("Example module belongs to another workspace or owner", "example_profile_mismatch")


@contextmanager
def _database(root: Path, *, create=False, readonly=False, allow_previous=False):
    """Pin the registered workspace and module directory; reject unsafe files."""
    with _workspace_directory(root, write=not readonly) as (canonical, workspace_fd):
        profile = _read_registration(workspace_fd, canonical)
        if create:
            before_path_change(workspace_fd)
            try:
                os.mkdir(KEY, 0o700, dir_fd=workspace_fd)
            except FileExistsError:
                pass
        try:
            directory_fd = os.open(KEY, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=workspace_fd)
        except FileNotFoundError as exc:
            raise ProfileError("Example storage is missing", "module_not_installed") from exc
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
            try:
                fd = os.open(filename, flags | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd)
            except FileNotFoundError as exc:
                raise ProfileError("Example storage is missing", "module_not_installed") from exc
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
                            connection.executescript("BEGIN IMMEDIATE;\n" + SCHEMA_SQL)
                            if SCHEMA_VERSION >= 2:
                                connection.execute(MIGRATE_V1)
                            connection.execute("INSERT INTO module_metadata VALUES (1, ?, ?, ?)",
                                               (str(canonical), profile["profile_id"], os.getuid()))
                            connection.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
                    elif create and SCHEMA_VERSION == 2 and connection.execute("PRAGMA user_version").fetchone()[0] == 1:
                        validate_database(connection, canonical, profile, allow_previous=True)
                        with connection:
                            connection.execute("BEGIN IMMEDIATE")
                            connection.execute(MIGRATE_V1)
                            connection.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
                            validate_database(connection, canonical, profile)
                    validate_database(connection, canonical, profile, allow_previous=allow_previous)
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
def database(root: Path, *, create=False, readonly=False, allow_previous=False, require_active=False):
    """Translate module storage failures into the public machine-readable error."""
    try:
        with _database(root, create=create, readonly=readonly, allow_previous=allow_previous) as db:
            if require_active:
                ensure_module_enabled(root, KEY, require_receipt=True)
            yield db
    except sqlite3.Error as exc:
        raise ProfileError("Example database is unavailable or invalid", "database_error") from exc


def preflight_install(root):
    try:
        with database(root, readonly=True, allow_previous=True) as db:
            return db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    except ProfileError as exc:
        if exc.code != "module_not_installed":
            raise
        return True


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
                before_path_change(directory_fd)
                os.mkdir("skills", 0o700, dir_fd=directory_fd)
            except FileExistsError:
                pass
            skills_fd = os.open("skills", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory_fd)
            try:
                before_path_change(skills_fd)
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
        before_path_change(directory_fd)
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
    @staticmethod
    def validate_recovery_database(db, canonical, profile):
        validate_database(db, canonical, profile, allow_previous=True)

    recovery_session = staticmethod(Session)

    module_key = KEY
    schema_version = SCHEMA_VERSION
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
        "description": "Example Inventory fixture", "details": "Test-only Graph Protocol v1 integration.",
        "cli": {"retrieval": {"item": {"command": "get", "argument": "local_id",
                                       "type": "text", "deleted_flag": "--include-deleted"}}}}))
    (catalog / "SKILL.md").write_text("Example Inventory compatibility fixture.\n")
    return ModuleRegistration(
        ModuleDeclaration(KEY, "1.0.0", "1.0.0", ("item",),
                          ("entity_registration", "entity_resolution", "lifecycle_sync", "reconciliation")),
        Path(__file__).resolve(), catalog, install, seed_skill, ADAPTER,
        preflight_install=preflight_install, readers={"item": get}, searchers={"item": search})


def entity_reference(local_id):
    return f"{KEY}:item:{quote(local_id, safe='')}"


def get(root, local_id, *, include_deleted=False):
    with database(root, readonly=True, require_active=True) as db:
        row = db.execute("SELECT * FROM items WHERE local_id=?", (local_id,)).fetchone()
    if row is None or (row["deleted_at"] is not None and not include_deleted):
        raise ProfileError("Example item is unavailable", "entity_not_found")
    return {**dict(row), "id": row["local_id"], "entity_ref": entity_reference(local_id)}


def search(root, query, limit):
    with database(root, readonly=True, require_active=True) as db:
        rows = db.execute(
            "SELECT local_id, name FROM items WHERE deleted_at IS NULL "
            "AND instr(lower(name), lower(?)) > 0 ORDER BY local_id LIMIT ?", (query, limit))
        return [{"id": row["local_id"], "title": row["name"], "preview": ""} for row in rows]


@protect
def create(root, local_id, name="Example item", *, sync=True):
    uid = uuid4().hex
    now = datetime.now(UTC).isoformat()
    with database(root, require_active=True) as db, db:
        db.execute("INSERT INTO items (local_id, entity_uid, name, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                   (local_id, uid, name, now, now))
    if sync:
        synchronize(root, ADAPTER)
    return uid


@protect
def update(root, local_id, *, name="Updated item", deleted=False):
    now = datetime.now(UTC).isoformat()
    with database(root, require_active=True) as db, db:
        result = db.execute("UPDATE items SET name=?, updated_at=?, deleted_at=? WHERE local_id=?",
                            (name, now, now if deleted else None, local_id))
        if not result.rowcount:
            raise ProfileError("Example item is unavailable", "entity_not_found")
    synchronize(root, ADAPTER)


def pending(root):
    with database(root, readonly=True) as db:
        return Session(db).pending()
