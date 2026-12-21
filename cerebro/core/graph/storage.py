"""Private SQLite access using Cerebro's existing workspace boundary."""

from contextlib import contextmanager
import os
from pathlib import Path
import re
import sqlite3

from cerebro.mutation_sqlite import connect as protected_connect
from uuid import UUID, uuid4

from cerebro.mutation import before_change, protect
from cerebro.core.profiles import (
    ProfileError, _check_file, _read_registration, _workspace_directory, resolve_workspace,
)
from .migrations import (
    IDENTITY_SQL, RETAIN_SQL, LEDGER_SQL, METADATA_SQL, REGISTRY_SQL, NODES_SQL, NODE_INDEX_SQL,
    RELATIONSHIP_SCHEMA, SCHEMA_VERSION, TYPE_SCHEMA_WITH_DESCRIPTION, check_integrity, migrate,
    utc_now, validate_history,
)


FILENAME = "graph.sqlite3"
# Retain each shipped definition so older schemas can be validated before upgrade.
SCHEMAS = {1: {"graph_meta": METADATA_SQL, "schema_migrations": LEDGER_SQL,
               "graph_modules": REGISTRY_SQL, "graph_nodes": NODES_SQL, "graph_nodes_status": NODE_INDEX_SQL}}
SCHEMAS[2] = {**SCHEMAS[1], "graph_node_identity": IDENTITY_SQL, "graph_node_retained": RETAIN_SQL}
SCHEMAS[3] = {**SCHEMAS[2], **RELATIONSHIP_SCHEMA}
SCHEMAS[4] = {**SCHEMAS[3], "graph_relationship_types": TYPE_SCHEMA_WITH_DESCRIPTION}


def _sidecars(directory_fd):
    for suffix in ("-journal", "-wal", "-shm"):
        try:
            info = os.stat(FILENAME + suffix, dir_fd=directory_fd, follow_symlinks=False)
        except FileNotFoundError:
            continue
        _check_file(info)


@contextmanager
def database(root: Path, *, install=False, create=True):
    """Pin and lock one registered workspace; status never creates missing data."""
    root = resolve_workspace(root)
    try:
        with _workspace_directory(root, write=install) as (canonical, workspace_fd):
            registration = _read_registration(workspace_fd, canonical)
            directory_fd = workspace_fd
            created = False
            if install and create:
                try:
                    before_change()
                    fd = os.open(FILENAME, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW,
                                 0o600, dir_fd=directory_fd)
                except FileExistsError:
                    pass
                else:
                    os.close(fd)
                    created = True
            try:
                info = os.stat(FILENAME, dir_fd=directory_fd, follow_symlinks=False)
            except FileNotFoundError as exc:
                raise ProfileError("Graph database is missing; install a module to initialize Graph.", "graph_not_initialized") from exc
            _check_file(info)
            _sidecars(directory_fd)
            # Read-only SQLite may create WAL sidecars before any PRAGMA.
            # Reject unsupported WAL format from its bounded header first.
            header_fd = os.open(FILENAME, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd)
            try:
                pinned = os.fstat(header_fd)
                _check_file(pinned)
                if (info.st_dev, info.st_ino) != (pinned.st_dev, pinned.st_ino):
                    raise ProfileError("Graph database changed while opening.", "unsafe_database")
                header = os.read(header_fd, 100)
                if header.startswith(b"SQLite format 3\x00") and header[18:20] != b"\x01\x01":
                    raise ProfileError("Graph requires DELETE journal format; no repair was attempted.",
                                       "invalid_graph_schema")
            finally:
                os.close(header_fd)
            mode = "rw" if install else "ro"
            connection = protected_connect(
                f"file:/proc/self/fd/{directory_fd}/{FILENAME}?mode={mode}",
                uri=True, timeout=5, sidecar_code="graph_database_error",
            )
            try:
                connection.row_factory = sqlite3.Row
                from cerebro.core.access import declarative_graph_key, graph_module_allowed
                connection.create_function("authorized_module", 1, lambda module: graph_module_allowed(canonical, module))
                connection.create_function("visible_declarative_module", 1, lambda module: (
                    not declarative_graph_key(module) or graph_module_allowed(canonical, module)
                ))
                connection.execute("PRAGMA trusted_schema=OFF")
                connection.execute("PRAGMA foreign_keys=ON")
                if not install:
                    connection.execute("PRAGMA query_only=ON")
                after = os.stat(FILENAME, dir_fd=directory_fd, follow_symlinks=False)
                if (info.st_dev, info.st_ino) != (after.st_dev, after.st_ino):
                    raise ProfileError("Graph database changed while opening.", "unsafe_database")
                yield connection, canonical, registration, created, directory_fd
            finally:
                connection.close()
    except sqlite3.Error as exc:
        raise ProfileError("Graph database is unavailable, corrupt, locked, or incompatible; no reset was attempted.",
                           "graph_database_error") from exc


def _metadata(connection, canonical, registration):
    row = connection.execute("SELECT * FROM graph_meta").fetchall()
    if len(row) != 1:
        raise ProfileError("Graph database identity is missing or invalid.", "graph_profile_mismatch")
    data = dict(row[0])
    if (data["singleton"] != 1 or data["profile_id"] != registration["profile_id"]
            or data["workspace_root"] != str(canonical) or data["owner_uid"] != os.getuid()):
        raise ProfileError("Graph database belongs to another workspace or owner.", "graph_profile_mismatch")
    try:
        identifier = UUID(data["database_id"])
        if identifier.version != 4 or str(identifier) != data["database_id"] or not data["created_at"]:
            raise ValueError("Invalid identity")
    except (ValueError, TypeError, AttributeError) as exc:
        raise ProfileError("Graph database identifier is invalid.", "graph_profile_mismatch") from exc
    return data


def _validate_schema(connection):
    expected = SCHEMAS.get(connection.execute("PRAGMA user_version").fetchone()[0])
    actual = {row["name"]: row["sql"] for row in connection.execute(
        "SELECT name, sql FROM sqlite_schema WHERE name NOT GLOB 'sqlite_*'"
    )}
    if actual != expected or connection.execute("PRAGMA journal_mode").fetchone()[0] != "delete":
        raise ProfileError("Graph database schema is invalid; no repair was attempted.", "invalid_graph_schema")


def _backup(connection, directory_fd, version):
    """Create a verified, private SQLite snapshot before a future risky upgrade."""
    filename = f"graph-before-v{version}-{uuid4()}.sqlite3"
    before_change()
    fd = os.open(filename, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600, dir_fd=directory_fd)
    try:
        target = sqlite3.connect(f"file:/proc/self/fd/{directory_fd}/{filename}?mode=rw", uri=True)
        try:
            target.execute("PRAGMA foreign_keys=ON")
            target.execute("PRAGMA trusted_schema=OFF")
            connection.backup(target)
            check_integrity(target)
        finally:
            target.close()
        os.fsync(fd)
        os.fsync(directory_fd)
    finally:
        os.close(fd)
    return filename


@protect
def ensure_graph(root: Path, module_name: str, module_schema_version: int):
    if (not isinstance(module_name, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", module_name)
            or type(module_schema_version) is not int or module_schema_version < 1):
        raise ProfileError("Invalid Graph module registration.", "invalid_graph_module")
    with database(root, install=True) as (connection, canonical, registration, created, directory_fd):
        if not created:
            validate_history(connection)
            _validate_schema(connection)
            _metadata(connection, canonical, registration)

        def initialize(db):
            db.execute("INSERT INTO graph_meta VALUES (1, ?, ?, ?, ?, ?)",
                       (str(uuid4()), registration["profile_id"], str(canonical), os.getuid(), utc_now()))

        def validate(db):
            _validate_schema(db)
            _metadata(db, canonical, registration)

        migrate(connection, initialize=initialize, validate=validate,
                backup=lambda version: _backup(connection, directory_fd, version))
        with connection:
            connection.execute(
                "INSERT INTO graph_modules VALUES (?, ?, 'installed', ?, ?) "
                "ON CONFLICT(module_name) DO UPDATE SET module_schema_version=excluded.module_schema_version, "
                "status='installed', updated_at=excluded.updated_at "
                "WHERE module_schema_version != excluded.module_schema_version OR status != 'installed'",
                (module_name, module_schema_version, utc_now(), utc_now()))
        return {"status": "installed" if created else "already_installed", "module": "graph",
                "root": str(canonical), "profile_id": registration["profile_id"],
                "database": str(canonical / ".cerebro" / FILENAME)}


def read_status(root: Path) -> dict:
    with database(root) as (connection, canonical, registration, _, _):
        connection.execute("BEGIN")
        version = validate_history(connection)
        if version != SCHEMA_VERSION:
            raise ProfileError("Graph database needs an upgrade; install a module to initialize Graph.", "graph_upgrade_required")
        _validate_schema(connection)
        metadata = _metadata(connection, canonical, registration)
        check_integrity(connection)
        modules = [dict(row) for row in connection.execute(
            "SELECT * FROM graph_modules WHERE visible_declarative_module(module_name) ORDER BY module_name",
        )]
        return {"workspace_id": registration["profile_id"], "modules": modules,
                "nodes": connection.execute(
                    "SELECT count(*) FROM graph_nodes WHERE visible_declarative_module(owner_module)",
                ).fetchone()[0],
                "relationships": connection.execute(
                    "SELECT count(*) FROM graph_relationships r "
                    "JOIN graph_nodes s ON s.node_id=r.source_node_uid AND visible_declarative_module(s.owner_module) "
                    "JOIN graph_nodes t ON t.node_id=r.target_node_uid AND visible_declarative_module(t.owner_module)",
                ).fetchone()[0],
                "relationship_types": connection.execute("SELECT count(*) FROM graph_relationship_types").fetchone()[0],
                "module": "graph", "available": True, "initialized": True,
                "database_id": metadata["database_id"], "profile_id": registration["profile_id"],
                "database": str(canonical / ".cerebro" / FILENAME),
                "schema_version": version, "supported_schema_version": SCHEMA_VERSION,
                "migrations_valid": True, "integrity": "ok"}


@protect
def mark_unavailable(root: Path, module_name: str):
    """Preserve Graph data when a module is disabled; support pre-Graph workspaces."""
    try:
        with database(root, install=True, create=False) as (connection, canonical, registration, _, _):
            validate_history(connection)
            _validate_schema(connection)
            _metadata(connection, canonical, registration)
            with connection:
                connection.execute("UPDATE graph_nodes SET status='unavailable', updated_at=? "
                                   "WHERE owner_module=? AND status!='unavailable'", (utc_now(), module_name))
                connection.execute("UPDATE graph_modules SET status='unavailable', updated_at=? "
                                   "WHERE module_name=? AND status!='unavailable'", (utc_now(), module_name))
    except ProfileError as exc:
        if exc.code != "graph_not_initialized":
            raise


@protect
def upgrade_graph(root: Path):
    """Explicit recovery upgrades existing Graph without activating any module."""
    with database(root, install=True, create=False) as (db, canonical, registration, _, directory_fd):
        validate_history(db)
        _validate_schema(db)
        _metadata(db, canonical, registration)
        migrate(db, validate=lambda connection: (_validate_schema(connection),
                                                 _metadata(connection, canonical, registration)),
                backup=lambda version: _backup(db, directory_fd, version))
