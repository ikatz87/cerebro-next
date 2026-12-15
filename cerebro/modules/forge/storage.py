"""Private SQLite stores shared by Forge and Workflows."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import sqlite3
from uuid import uuid4

from cerebro.core.modules import _child, _package_file, _publish_file, _read_file, ensure_module_enabled
from cerebro.core.profiles import _check_file, _database_present, _read_registration, _workspace_directory
from cerebro.module_sdk import ModuleError
from cerebro.mutation import before_change
from cerebro.mutation_sqlite import connect

SCHEMA = {
    "identity": "CREATE TABLE identity (id TEXT NOT NULL, root TEXT NOT NULL, uid INTEGER NOT NULL)",
    "definitions": "CREATE TABLE definitions (id TEXT NOT NULL, kind TEXT NOT NULL, version INTEGER NOT NULL, "
                   "name TEXT NOT NULL, body TEXT NOT NULL, PRIMARY KEY(id, version))",
    "approvals": "CREATE TABLE approvals (id TEXT NOT NULL, version INTEGER NOT NULL, fingerprint TEXT NOT NULL, "
                 "PRIMARY KEY(id, version), FOREIGN KEY(id, version) REFERENCES definitions(id, version))",
    "runs": "CREATE TABLE runs (id TEXT PRIMARY KEY, request_key TEXT UNIQUE, fingerprint TEXT NOT NULL, "
            "body TEXT NOT NULL)",
    "artifacts": "CREATE TABLE artifacts (id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs(id), "
                 "kind TEXT NOT NULL, content BLOB NOT NULL)",
}


def validate(db, identity):
    objects = dict(db.execute("SELECT name, sql FROM sqlite_schema WHERE name NOT GLOB 'sqlite_*'"))
    if (db.execute("PRAGMA user_version").fetchone()[0] != 1 or objects != SCHEMA
            or [tuple(row) for row in db.execute("SELECT * FROM identity")] != [identity]):
        raise ModuleError("The execution store has an invalid schema or workspace identity.", "invalid_execution_store")


@contextmanager
def transaction(root, module, *, write=False, install=False, preflight=False):
    filename = f"{module}.sqlite3"
    try:
        with _workspace_directory(root, write=write or install) as (canonical, workspace):
            profile = _read_registration(workspace, canonical)
            if not (install or preflight):
                from cerebro.core.access import require_module, require_write
                require_module(module)
                if write:
                    require_write()
                ensure_module_enabled(canonical, module, require_receipt=True)
            with _child(workspace, module, create=install, missing=preflight) as directory:
                if directory is None:
                    yield None, profile["profile_id"]
                    return
                present = _database_present(directory, filename=filename)
                if not present and preflight:
                    yield None, profile["profile_id"]
                    return
                if not present and not install:
                    raise ModuleError("Run cerebro init to prepare the execution store.", "module_not_installed")
                for suffix in ("-journal", "-wal", "-shm"):
                    if _database_present(directory, filename=filename + suffix) and (not present or suffix != "-journal"):
                        raise ModuleError("Unexpected SQLite sidecar.", "invalid_execution_store")
                staged = filename if present else f".init-{uuid4().hex}.sqlite3"
                if not present:
                    before_change()
                fd = os.open(staged, os.O_NOFOLLOW | os.O_NONBLOCK |
                             (os.O_RDONLY if present else os.O_CREAT | os.O_EXCL | os.O_RDWR),
                             0o600, dir_fd=directory)
                try:
                    pinned = os.fstat(fd)
                    _check_file(pinned)
                    header = os.read(fd, 100)
                    if present and (not header.startswith(b"SQLite format 3\x00") or header[18:20] != b"\x01\x01"):
                        raise ModuleError("Invalid SQLite file header.", "invalid_execution_store")
                    mode = "rw" if write or install else "ro"
                    db = connect(f"file:/proc/self/fd/{directory}/{staged}?mode={mode}", uri=True,
                                 timeout=5, sidecar_code="invalid_execution_store")
                    try:
                        current = os.stat(staged, dir_fd=directory, follow_symlinks=False)
                        if (pinned.st_dev, pinned.st_ino) != (current.st_dev, current.st_ino):
                            raise ModuleError("Execution store changed during open.", "invalid_execution_store")
                        db.execute("PRAGMA trusted_schema=OFF")
                        db.execute("PRAGMA foreign_keys=ON")
                        with db:
                            db.execute("BEGIN IMMEDIATE" if mode == "rw" else "BEGIN")
                            identity = (profile["profile_id"], str(canonical), os.getuid())
                            if not present:
                                for statement in SCHEMA.values():
                                    db.execute(statement)
                                db.execute("INSERT INTO identity VALUES (?, ?, ?)", identity)
                                db.execute("PRAGMA user_version=1")
                            validate(db, identity)
                            if (preflight or install) and db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                                raise ModuleError("Execution store failed integrity checks.", "invalid_execution_store")
                            db.row_factory = sqlite3.Row
                            yield db, profile["profile_id"]
                    finally:
                        db.close()
                    if not present:
                        os.fsync(fd)
                        os.link(staged, filename, src_dir_fd=directory, dst_dir_fd=directory, follow_symlinks=False)
                        os.fsync(directory)
                finally:
                    os.close(fd)
                    if not present:
                        for temporary in (staged, staged + "-journal"):
                            try:
                                os.unlink(temporary, dir_fd=directory)
                            except FileNotFoundError:
                                pass
    except sqlite3.Error as exc:
        raise ModuleError("The execution store is unavailable.", "execution_store_error") from exc


def json_text(value):
    return json.dumps(value, ensure_ascii=True, allow_nan=False, sort_keys=True, separators=(",", ":"))


def preflight(root, module):
    with transaction(root, module, preflight=True):
        return True


def install(root, module):
    with transaction(root, module, install=True):
        return {"module": module, "schema_version": 1}


def seed_skill(root, _skills, *, module):
    catalog = Path(__file__).parents[1] / "catalog" / module / "SKILL.md"
    with _workspace_directory(root, write=True) as (_, workspace):
        with _child(workspace, module) as directory, _child(directory, "skills", create=True) as skills:
            if _read_file(skills, "skill.md", missing=True) is None:
                _publish_file(skills, "skill.md", _package_file(catalog))


class RecoveryHooks:
    """Storage-only registration hooks for modules without Graph entities."""

    entity_types = ()
    schema_version = 1

    def __init__(self, module):
        self.module_key = module

    @contextmanager
    def read_session(self, root):
        with transaction(root, self.module_key):
            yield self

    session = read_session

    def recovery_session(self, db):
        return self

    def validate_recovery_database(self, db, canonical, registration):
        validate(db, (registration["profile_id"], str(canonical), os.getuid()))

    def entities(self):
        return ()

    def pending(self):
        return {}

def read_skill(root, module):
    with transaction(root, module), _workspace_directory(root) as (_, workspace):
        with _child(workspace, module) as directory, _child(directory, "skills") as skills:
            record = _read_file(skills, "skill.md")
            return record[0].decode("utf-8")
