"""Private, versioned Companies storage within a registered workspace."""

from contextlib import contextmanager
import os
from pathlib import Path
import sqlite3

from cerebro.mutation_sqlite import connect as protected_connect
from uuid import uuid4

from cerebro.mutation import before_change, protect
from cerebro.core.modules import _child, _package_file, _publish_file, _read_file, ensure_module_enabled
from cerebro.core.profiles import _check_file, _database_present, _read_registration, _workspace_directory
from cerebro.module_sdk import ModuleError

FILENAME = "companies.sqlite3"
SCHEMA_VERSION = 2
_OUTBOX_REVISION = (
    "INSERT INTO graph_outbox VALUES (NEW.id, lower(hex(randomblob(16)))) "
    "ON CONFLICT(entity_uid) DO UPDATE SET revision=excluded.revision;"
)
SCHEMA_V1 = {
    "companies_metadata": "CREATE TABLE companies_metadata ("
                          "singleton INTEGER PRIMARY KEY CHECK (singleton = 1), "
                          "profile_id TEXT NOT NULL, workspace_root TEXT NOT NULL, owner_uid INTEGER NOT NULL)",
    "companies": "CREATE TABLE companies (id TEXT PRIMARY KEY NOT NULL, "
                 "name TEXT NOT NULL CHECK (name <> ''), organization_type TEXT, website TEXT, "
                 "address TEXT, working_hours TEXT, description TEXT, notes TEXT, "
                 "created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT)",
    "company_values": "CREATE TABLE company_values (company_id TEXT NOT NULL REFERENCES companies(id), "
                      "kind TEXT NOT NULL CHECK (kind IN ('roles', 'phones', 'emails')), "
                      "value TEXT NOT NULL CHECK (value <> ''), value_key TEXT NOT NULL CHECK (value_key <> ''), "
                      "PRIMARY KEY (company_id, kind, value_key)) WITHOUT ROWID",
    "companies_identity_immutable": "CREATE TRIGGER companies_identity_immutable "
                                    "BEFORE UPDATE OF id, created_at ON companies "
                                    "WHEN NEW.id IS NOT OLD.id OR NEW.created_at IS NOT OLD.created_at "
                                    "BEGIN SELECT RAISE(ABORT, 'Company identity is immutable'); END",
    "companies_prevent_purge": "CREATE TRIGGER companies_prevent_purge BEFORE DELETE ON companies "
                               "BEGIN SELECT RAISE(ABORT, 'Use recoverable Company deletion'); END",
    "graph_outbox": "CREATE TABLE graph_outbox (entity_uid TEXT PRIMARY KEY NOT NULL REFERENCES companies(id), "
                    "revision TEXT NOT NULL)",
    "companies_graph_insert": f"CREATE TRIGGER companies_graph_insert AFTER INSERT ON companies BEGIN {_OUTBOX_REVISION} END",
    "companies_graph_update": f"CREATE TRIGGER companies_graph_update AFTER UPDATE ON companies BEGIN {_OUTBOX_REVISION} END",
}


DIRECTORY_SCHEMA = {
    "organization_branches": "CREATE TABLE organization_branches (relationship_uid TEXT PRIMARY KEY NOT NULL, "
                             "company_id TEXT NOT NULL REFERENCES companies(id), place_id TEXT NOT NULL, "
                             "source_node_uid TEXT NOT NULL, target_node_uid TEXT NOT NULL, "
                             "state TEXT NOT NULL CHECK (state IN ('pending','linked')), label TEXT, working_hours TEXT, "
                             "UNIQUE(company_id, place_id))",
    "branch_channels": "CREATE TABLE branch_channels (relationship_uid TEXT NOT NULL REFERENCES "
                       "organization_branches(relationship_uid), purpose TEXT NOT NULL, "
                       "kind TEXT NOT NULL CHECK(kind IN ('phone','email')), value TEXT NOT NULL, "
                       "PRIMARY KEY (relationship_uid, purpose, kind, value)) WITHOUT ROWID",
    "organization_channels": "CREATE TABLE organization_channels (company_id TEXT NOT NULL REFERENCES companies(id), "
                             "purpose TEXT NOT NULL, kind TEXT NOT NULL CHECK(kind IN ('phone','email')), "
                             "value TEXT NOT NULL, PRIMARY KEY (company_id, purpose, kind, value)) WITHOUT ROWID",
}
SCHEMA = SCHEMA_V1 | DIRECTORY_SCHEMA


def _initialize(db, binding):
    for statement in SCHEMA.values():
        db.execute(statement)
    db.execute(
        "INSERT INTO companies_metadata (singleton, profile_id, workspace_root, owner_uid) VALUES (1, ?, ?, ?)",
        binding,
    )
    db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")


def _validate(db, binding):
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version > SCHEMA_VERSION:
        raise ModuleError("Companies database requires a newer Companies module.", "companies_schema_unsupported")
    objects = dict(db.execute("SELECT name, sql FROM sqlite_schema WHERE name NOT GLOB 'sqlite_*'"))
    if version not in (1, 2) or objects != (SCHEMA_V1 if version == 1 else SCHEMA):
        raise ModuleError("Companies database schema is incompatible.", "invalid_companies_schema")
    stored_binding = db.execute(
        "SELECT profile_id, workspace_root, owner_uid FROM companies_metadata",
    ).fetchall()
    if list(map(tuple, stored_binding)) != [binding]:
        raise ModuleError("Companies database belongs to another workspace or owner.", "companies_profile_mismatch")
    return version


def migrate_schema(db, binding):
    """Caller holds the transaction and the workspace mutation scope."""
    if _validate(db, binding) == SCHEMA_VERSION:
        return
    if not db.in_transaction:
        raise ModuleError("Companies upgrade requires a transaction.", "migration_required")
    for statement in DIRECTORY_SCHEMA.values():
        db.execute(statement)
    db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
    _validate(db, binding)


@contextmanager
def _database_file(directory_fd, install):
    present = _database_present(directory_fd, filename=FILENAME)
    for suffix in ("-journal", "-wal", "-shm"):
        if _database_present(directory_fd, filename=FILENAME + suffix) and (not present or suffix != "-journal"):
            raise ModuleError("Unexpected Companies SQLite sidecar. Inspect the database before retrying.",
                              "invalid_companies_schema")
    if present:
        yield FILENAME, False
        return
    if not install:
        raise ModuleError("Run cerebro init to prepare the Organizations database.", "module_not_installed")

    staged = f".companies-init-{uuid4().hex}.sqlite3"
    before_change()
    fd = os.open(staged, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600, dir_fd=directory_fd)
    try:
        yield staged, True
        os.fsync(fd)
        if _database_present(directory_fd, filename=FILENAME):
            raise ModuleError("Companies database appeared during initialization. Retry installation.", "unsafe_database")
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
            raise ModuleError("Companies requires a valid SQLite database in rollback journal format.",
                              "invalid_companies_schema")
        mode = "rw" if write else "ro"
        db = protected_connect(
            f"file:/proc/self/fd/{directory_fd}/{filename}?mode={mode}",
            uri=True, timeout=5, sidecar_code="companies_database_error",
        )
        try:
            opened = os.stat(filename, dir_fd=directory_fd, follow_symlinks=False)
            _check_file(opened)
            if (opened.st_dev, opened.st_ino) != (pinned.st_dev, pinned.st_ino):
                raise ModuleError("Companies database changed while opening. Retry the operation.", "unsafe_database")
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
def transaction(root, *, write=False, install=False, preflight=False, graph_delivery=False, migrate=False):
    """Hold the workspace lock and commit each operation as a single transaction."""
    try:
        with _workspace_directory(root, write=write or install) as (canonical, workspace_fd):
            registration = _read_registration(workspace_fd, canonical)
            # The installer delivers the committed snapshot before activation.
            if not (install or preflight or graph_delivery):
                ensure_module_enabled(canonical, "companies")
            with _child(workspace_fd, "companies", create=install) as directory_fd:
                with _database_file(directory_fd, install) as (filename, created):
                    writable = write or install
                    with _connect(directory_fd, filename, write=writable, created=created) as db, db:
                        db.execute("BEGIN IMMEDIATE" if writable else "BEGIN")
                        binding = (registration["profile_id"], str(canonical), os.getuid())
                        if created:
                            _initialize(db, binding)
                        if migrate:
                            migrate_schema(db, binding)
                        version = _validate(db, binding)
                        if version != SCHEMA_VERSION and writable:
                            raise ModuleError("Confirm cerebro init to upgrade Organizations.", "migration_required")
                        if (install or preflight) and (
                            db.execute("PRAGMA quick_check").fetchall() != [("ok",)]
                            or db.execute("PRAGMA foreign_key_check").fetchone() is not None
                        ):
                            raise ModuleError("Companies database failed an integrity check.", "companies_database_error")
                        db.row_factory = sqlite3.Row
                        yield db
    except sqlite3.Error as exc:
        raise ModuleError("Companies database is unavailable, corrupt, locked, or incompatible.",
                          "companies_database_error") from exc


@protect
def upgrade_schema(root):
    """Upgrade validated historical storage under the Recovery mutation scope."""
    with transaction(root, write=True, preflight=True, migrate=True):
        pass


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


def install_companies(root):
    with transaction(root, install=True):
        return {"module": "companies", "schema_version": SCHEMA_VERSION}


def seed_skill(root, _legacy_skills):
    catalog = Path(__file__).resolve().parents[1] / "catalog/companies/SKILL.md"
    with _workspace_directory(root, write=True) as (_, workspace_fd):
        with _child(workspace_fd, "companies") as module_fd, _child(module_fd, "skills", create=True) as skill_fd:
            if _read_file(skill_fd, "skill.md", missing=True) is None:
                _publish_file(skill_fd, "skill.md", _package_file(catalog))


def read_skill(root):
    with transaction(root), _workspace_directory(root) as (_, workspace_fd):
        with _child(workspace_fd, "companies") as module_fd, _child(module_fd, "skills", missing=True) as skill_fd:
            record = _read_file(skill_fd, "skill.md", missing=True) if skill_fd is not None else None
            if record is None:
                raise ModuleError("Organizations workspace skill is missing. Inspect the module receipt and restore the skill.", "skill_not_found")
            try:
                return record[0].decode("utf-8")
            except UnicodeError as exc:
                raise ModuleError("Companies skill must be UTF-8 Markdown.", "invalid_skill") from exc
