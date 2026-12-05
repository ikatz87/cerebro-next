"""Private, versioned Links storage within the registered workspace."""

from contextlib import contextmanager
import os
from pathlib import Path
import sqlite3

from cerebro.mutation_sqlite import connect as protected_connect
from uuid import uuid4

from cerebro.mutation import before_change
from cerebro.core.modules import _child, _package_file, _publish_file, _read_file, _replace_file, ensure_module_enabled
from cerebro.core.profiles import _check_file, _database_present, _read_registration, _workspace_directory
from cerebro.module_sdk import ModuleError

FILENAME = "links.sqlite3"
SCHEMA_VERSION = 3
_BOOKMARK_SCHEMA = {
    "links_metadata": "CREATE TABLE links_metadata (singleton INTEGER PRIMARY KEY CHECK (singleton = 1), "
                      "profile_id TEXT NOT NULL, workspace_root TEXT NOT NULL, owner_uid INTEGER NOT NULL)",
    "links": "CREATE TABLE links (id TEXT PRIMARY KEY NOT NULL, url TEXT NOT NULL CHECK (url <> ''), "
             "title TEXT NOT NULL CHECK (title <> ''), description TEXT, category TEXT, "
             "created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT)",
    "links_url_idx": "CREATE INDEX links_url_idx ON links(url)",
    "links_active_url_idx": "CREATE UNIQUE INDEX links_active_url_idx ON links(url) WHERE deleted_at IS NULL",
    "link_tags": "CREATE TABLE link_tags (link_id TEXT NOT NULL REFERENCES links(id), "
                 "tag TEXT NOT NULL CHECK (tag <> ''), PRIMARY KEY (link_id, tag))",
}
_OBSERVATION_SCHEMA = {
    "link_observations": "CREATE TABLE link_observations (id TEXT PRIMARY KEY NOT NULL, "
                         "link_id TEXT NOT NULL REFERENCES links(id), content TEXT NOT NULL CHECK (content <> ''), "
                         "observed_at TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT)",
    "link_observations_link_idx": "CREATE INDEX link_observations_link_idx ON link_observations(link_id)",
}
_OUTBOX_REVISION = (
    "INSERT INTO graph_outbox VALUES (NEW.id, lower(hex(randomblob(16)))) "
    "ON CONFLICT(entity_uid) DO UPDATE SET revision=excluded.revision;"
)
_GRAPH_SCHEMA = {
    "graph_outbox": "CREATE TABLE graph_outbox (entity_uid TEXT PRIMARY KEY NOT NULL REFERENCES links(id), "
                    "revision TEXT NOT NULL)",
    "links_graph_insert": f"CREATE TRIGGER links_graph_insert AFTER INSERT ON links BEGIN {_OUTBOX_REVISION} END",
    "links_graph_update": f"CREATE TRIGGER links_graph_update AFTER UPDATE ON links BEGIN {_OUTBOX_REVISION} END",
}
_SCHEMA_V2 = {**_BOOKMARK_SCHEMA, **_OBSERVATION_SCHEMA}
SCHEMA = {**_SCHEMA_V2, **_GRAPH_SCHEMA}
_SCHEMAS = {1: _BOOKMARK_SCHEMA, 2: _SCHEMA_V2, 3: SCHEMA}
_RELEASED_SKILL_HASHES = {
    "b1bd6cd1500d70344164bdbccb41c362eaceab67beaf0e89474e29542d693142",
    "6fb0875949cb78ea03add29072316a680825954adea660a8c243d288956dc2b7",
}


def _validate(db, binding):
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version > SCHEMA_VERSION:
        raise ModuleError("Links database requires a newer Links module.", "links_schema_unsupported")
    objects = dict(db.execute("SELECT name, sql FROM sqlite_schema WHERE name NOT GLOB 'sqlite_*'"))
    if objects != _SCHEMAS.get(version):
        raise ModuleError("Links database schema is incompatible.", "invalid_links_schema")
    if db.execute("SELECT profile_id, workspace_root, owner_uid FROM links_metadata").fetchall() != [binding]:
        raise ModuleError("Links database belongs to another workspace or owner.", "links_profile_mismatch")
    return version


def _migrate(db, version):
    if version == 1:
        for statement in _OBSERVATION_SCHEMA.values():
            db.execute(statement)
    for statement in _GRAPH_SCHEMA.values():
        db.execute(statement)
    db.execute("INSERT INTO graph_outbox SELECT id, lower(hex(randomblob(16))) FROM links")
    db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")


@contextmanager
def _database_file(directory_fd, install):
    present = _database_present(directory_fd, filename=FILENAME)
    for suffix in ("-journal", "-wal", "-shm"):
        if _database_present(directory_fd, filename=FILENAME + suffix) and (not present or suffix != "-journal"):
            raise ModuleError("Unexpected Links SQLite sidecar. Inspect the database before retrying.",
                              "invalid_links_schema")
    if present:
        yield FILENAME, False
        return
    if not install:
        raise ModuleError("Run cerebro modules install links to initialize the database.", "module_not_installed")

    staged = f".links-init-{uuid4().hex}.sqlite3"
    before_change()
    fd = os.open(staged, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600, dir_fd=directory_fd)
    try:
        yield staged, True
        os.fsync(fd)
        if _database_present(directory_fd, filename=FILENAME):
            raise ModuleError("Links database appeared during initialization. Retry installation.", "unsafe_database")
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
            raise ModuleError("Links requires a valid SQLite database in rollback journal format.",
                              "invalid_links_schema")
        mode = "rw" if write else "ro"
        db = protected_connect(
            f"file:/proc/self/fd/{directory_fd}/{filename}?mode={mode}",
            uri=True, timeout=5, sidecar_code="links_database_error",
        )
        try:
            opened = os.stat(filename, dir_fd=directory_fd, follow_symlinks=False)
            _check_file(opened)
            if (opened.st_dev, opened.st_ino) != (pinned.st_dev, pinned.st_ino):
                raise ModuleError("Links database changed while opening. Retry the operation.", "unsafe_database")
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
            # Installation delivers a committed snapshot before clearing the disabled marker.
            if not (install or preflight or graph_delivery):
                ensure_module_enabled(canonical, "links")
            with _child(workspace_fd, "links", create=install) as directory_fd:
                with _database_file(directory_fd, install) as (filename, created):
                    writable = write or install
                    with _connect(directory_fd, filename, write=writable, created=created) as db, db:
                        db.execute("BEGIN IMMEDIATE" if writable else "BEGIN")
                        binding = (registration["profile_id"], str(canonical), os.getuid())
                        if created:
                            for statement in SCHEMA.values():
                                db.execute(statement)
                            db.execute("INSERT INTO links_metadata VALUES (1, ?, ?, ?)", binding)
                            db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
                        version = _validate(db, binding)
                        if version < SCHEMA_VERSION and install:
                            _migrate(db, version)
                            _validate(db, binding)
                        elif version < SCHEMA_VERSION and not preflight:
                            raise ModuleError("Run cerebro modules install links to upgrade the Links database.",
                                              "links_schema_upgrade_required")
                        if (install or preflight) and (
                            db.execute("PRAGMA quick_check").fetchall() != [("ok",)]
                            or db.execute("PRAGMA foreign_key_check").fetchone() is not None
                        ):
                            raise ModuleError("Links database failed an integrity check.", "links_database_error")
                        db.row_factory = sqlite3.Row
                        yield db
    except sqlite3.Error as exc:
        raise ModuleError("Links database is unavailable, corrupt, locked, or incompatible.",
                          "links_database_error") from exc


def preflight_install(root):
    """Check existing data before changing installation metadata."""
    try:
        with transaction(root, preflight=True) as db:
            # Migrate before changing the installation receipt.
            return db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    except ModuleError as exc:
        if exc.code == "module_not_installed":
            return True
        if getattr(exc.__cause__, "sqlite_errorcode", None) == sqlite3.SQLITE_READONLY_ROLLBACK:
            return False
        raise


def install_links(root):
    with transaction(root, install=True):
        return {"module": "links", "schema_version": SCHEMA_VERSION}


def seed_skill(root, _legacy_skills):
    catalog = Path(__file__).resolve().parents[1] / "catalog/links/SKILL.md"
    with _workspace_directory(root, write=True) as (_, workspace_fd):
        with _child(workspace_fd, "links") as module_fd, _child(module_fd, "skills", create=True) as skill_fd:
            record = _read_file(skill_fd, "skill.md", missing=True)
            if record is None:
                _publish_file(skill_fd, "skill.md", _package_file(catalog))
            elif record[1][2] in _RELEASED_SKILL_HASHES:
                _replace_file(skill_fd, "skill.md", _package_file(catalog))


def read_skill(root):
    with transaction(root), _workspace_directory(root) as (_, workspace_fd):
        with _child(workspace_fd, "links") as module_fd, _child(module_fd, "skills", missing=True) as skill_fd:
            record = _read_file(skill_fd, "skill.md", missing=True) if skill_fd is not None else None
            if record is None:
                raise ModuleError("Links skill is missing. Run cerebro modules install links.", "skill_not_found")
            try:
                return record[0].decode("utf-8")
            except UnicodeError as exc:
                raise ModuleError("Links skill must be UTF-8 Markdown.", "invalid_skill") from exc
