"""Read-only validation of staged, path-bound recovery workspace contents."""

from contextlib import ExitStack, closing
from importlib import import_module
import json
import os
from pathlib import Path
import sqlite3

from cerebro.core import modules, profiles
from cerebro.core.graph.protocol import validate_entities
from cerebro.workspace_recovery import (
    RecoveryError, _check_database, _check_skills_path, _open_dir, _registration,
)


_SESSIONS = {
    "assets": ("assets.graph_adapter", "AssetsSession"),
    "calendar": ("calendar.graph_adapter", "CalendarSession"),
    "companies": ("companies.graph_adapter", "CompaniesSession"),
    "contacts": ("graph_adapters", "ContactsSession"),
    "learning": ("learning.graph_adapter", "ConceptSession"),
    "links": ("links.graph_adapter", "LinksSession"),
    "notes": ("notes.graph_adapter", "NotesSession"),
    "projects": ("projects.sdk", "ProjectsSession"),
    "shopping": ("shopping.graph_adapter", "ShoppingSession"),
    "tasks": ("tasks.graph_adapter", "TasksSession"),
    "timeline": ("timeline.graph_adapter", "TimelineSession"),
}


class GraphIdentityConflict(RecoveryError):
    """Graph and its authoritative database disagree on creation identity."""


def require_module_support(name, registration):
    if name not in {"bills", *_SESSIONS} and not all(
            callable(getattr(registration.adapter, hook, None))
            for hook in ("recovery_session", "validate_recovery_database")):
        raise profiles.ProfileError(f"Recovery does not support this module's database: {name}",
                                    "recovery_initialization_failed")


def database_paths(path: Path) -> dict[str, Path]:
    """Return supported database locations, including missing/inactive stores."""
    private = path / ".cerebro"
    paths = {name: private / name / f"{name}.sqlite3" for name in modules._registrations()}
    paths["graph"] = private / "graph.sqlite3"
    legacy = private / "contacts.sqlite3"
    if legacy.exists():
        if paths["contacts"].exists():
            raise RecoveryError("Conflicting legacy and current Contacts databases.")
        paths["contacts"] = legacy
    return paths


def _receipts(path, canonical, registration, paths, issue):
    result = {}
    with _open_dir(path / ".cerebro") as fd:
        profiles._check_directory(os.fstat(fd), private=True)
        with modules._child(fd, "modules", missing=True) as modules_fd:
            for name in sorted(modules._registrations()):
                present = paths[name].exists()
                entry = {"state": "retained" if present else "absent", "database_present": present,
                         "disabled": False}
                result[name] = entry
                if modules_fd is None:
                    if present:
                        issue("MISSING_MODULE_RECEIPT", name)
                    continue
                removed = modules._marker(modules_fd, name, canonical, registration)
                inactive = modules._marker(modules_fd, name, canonical, registration, suffix="inactive")
                entry["disabled"] = inactive or removed
                with modules._child(modules_fd, name, missing=True) as module_fd:
                    record = None if module_fd is None else modules._read_file(module_fd, "module.json", missing=True)
                    if record is None:
                        if present or module_fd is not None or removed or inactive:
                            entry["state"] = "incomplete"
                            issue("MISSING_MODULE_RECEIPT", name)
                        continue
                    try:
                        raw = json.loads(record[0])
                    except (ValueError, UnicodeError, RecursionError) as exc:
                        raise RecoveryError(f"Invalid module receipt: {name}") from exc
                    if not isinstance(raw, dict) or not isinstance(raw.get("skills_dir"), str):
                        raise RecoveryError(f"Invalid module receipt: {name}")
                    skills = Path(raw["skills_dir"])
                    if (not skills.is_relative_to(canonical) or skills == canonical or ".." in skills.parts
                            or any(char in str(skills) for char in "\0\r\n")):
                        raise RecoveryError(f"Unsupported module skills path: {name}")
                    _check_skills_path(path, skills.relative_to(canonical))
                    descriptor = modules._descriptor(name)
                    receipt, _ = modules._receipt(module_fd, descriptor, canonical, registration, skills)
                    code = modules._check_content(module_fd, descriptor["module_path"], receipt["module_hash"])
                    entry["state"] = "disabled" if inactive else "installed"
                    if removed or receipt["state"] != "installed" or code is None or not present:
                        entry["state"] = "incomplete"
                        issue("INCOMPLETE_MODULE_LIFECYCLE", name)
    return result


def _connect(path):
    with path.open("rb") as stream:
        profiles._check_file(os.fstat(stream.fileno()))
        header = stream.read(100)
    if not header.startswith(b"SQLite format 3\0") or header[18:20] != b"\1\1":
        raise RecoveryError(f"Expected a clean staged SQLite DELETE-journal database: {path.name}")
    db = sqlite3.connect(f"{path.as_uri()}?mode=ro&immutable=1", uri=True)
    try:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
    except BaseException:
        db.close()
        raise
    return db


def _validate_database(db, path, name, canonical, registration, *, deactivating_payment=None):
    if name in ("contacts", "learning", "bills", "graph"):
        _check_database(path, name, canonical, registration, deactivating_payment=deactivating_payment)
    elif name == "assets":
        db.row_factory = sqlite3.Row
        import_module("cerebro.modules.assets.storage")._validate(db, canonical, registration, allow_upgrade=True)
    elif name in _SESSIONS:
        import_module(f"cerebro.modules.{name}.storage")._validate(
            db, (registration["profile_id"], str(canonical), os.getuid()))
    else:
        module = modules._registration(name)
        require_module_support(name, module)
        module.adapter.validate_recovery_database(db, canonical, registration)
    if ([row[0] for row in db.execute("PRAGMA integrity_check")] != ["ok"]
            or db.execute("PRAGMA foreign_key_check").fetchone() is not None):
        raise RecoveryError(f"SQLite integrity check failed: {name}")
    version = (db.execute("SELECT schema_version FROM profile").fetchone()[0] if name == "contacts"
               else db.execute("PRAGMA user_version").fetchone()[0])
    db.row_factory = sqlite3.Row
    tables = [row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")]
    pending = {table: db.execute(f'SELECT count(*) FROM "{table}"').fetchone()[0]
               for table in tables if table == "graph_outbox" or table.endswith("_graph_outbox")}
    return {"schema_version": version, "pending_outbox": pending}


def _compare_graph(connections, databases, lifecycle, issue):
    from cerebro.core.graph.migrations import SCHEMA_VERSION as GRAPH_SCHEMA_VERSION

    registrations = modules._registrations()
    graph = connections.get("graph")
    if graph is None:
        for name in connections:
            if name != "graph" and registrations[name].declaration.entity_types:
                issue("MISSING_GRAPH_DATABASE", name)
        return
    if databases["graph"]["schema_version"] != GRAPH_SCHEMA_VERSION:
        issue("HISTORICAL_SCHEMA_REQUIRES_EXPLICIT_UPGRADE", "graph")
    indexed = {}
    for node in graph.execute("SELECT * FROM graph_nodes"):
        indexed.setdefault(node["owner_module"], {})[(node["entity_type"], node["entity_uid"])] = dict(node)
    registry = {row["module_name"]: dict(row) for row in graph.execute("SELECT * FROM graph_modules")}
    for name in sorted(set(connections) | set(registry) | set(indexed)):
        if name == "graph":
            continue
        if name not in registrations:
            issue("UNKNOWN_GRAPH_OWNER", name)
            continue
        if name not in connections:
            issue("MISSING_AUTHORITATIVE_DATABASE", name)
            continue
        adapter = registrations[name].adapter
        if not adapter.entity_types:
            if indexed.get(name):
                issue("UNEXPECTED_GRAPH_ENTITIES", name)
            continue
        actual_version = databases[name]["schema_version"]
        if actual_version != adapter.schema_version:
            issue("HISTORICAL_SCHEMA_REQUIRES_EXPLICIT_UPGRADE", name)
            continue
        stored_registration = registry.get(name)
        disabled = lifecycle[name]["disabled"]
        if stored_registration is None:
            issue("MISSING_GRAPH_MODULE_REGISTRATION", name)
        elif (stored_registration["module_schema_version"] != actual_version
              or stored_registration["status"] not in (("installed", "unavailable") if disabled else ("installed",))):
            issue("GRAPH_MODULE_REGISTRATION_MISMATCH", name)
        if name in _SESSIONS:
            module, session_class = _SESSIONS[name]
            session = getattr(import_module("cerebro.modules." + module), session_class)(connections[name])
        else:
            session = adapter.recovery_session(connections[name])
        try:
            entities = {(entity.entity_type, entity.entity_uid): entity
                        for entity in validate_entities(adapter, session.entities())}
        except (ValueError, TypeError, AttributeError) as exc:
            raise RecoveryError(f"Invalid authoritative entity identity: {name}") from exc
        pending = session.pending()
        if any(not isinstance(key, str) or not key or not isinstance(revision, str) or not revision
               for key, revision in pending.items()):
            raise RecoveryError(f"Invalid Graph synchronization outbox: {name}")
        nodes = indexed.get(name, {})
        mismatch = 0
        for key, entity in entities.items():
            node = nodes.get(key)
            if node is None:
                mismatch += 1
                continue
            if node["created_at"] != entity.created_at:
                raise GraphIdentityConflict(f"Graph and authoritative entity creation identities conflict: {name}")
            expected_status = "active" if entity.deleted_at is None else "soft_deleted"
            if disabled and node["status"] == "unavailable":
                # mark_unavailable intentionally changes the Graph timestamp,
                # preserving entity identity and authoritative deletion metadata.
                # A disabled module's retained unavailable nodes are healthy;
                # durable outbox rows still classify undelivered domain changes.
                mismatch += node["deleted_at"] != entity.deleted_at
                continue
            if (node["updated_at"], node["deleted_at"], node["status"]) != (
                    entity.updated_at, entity.deleted_at, expected_status):
                mismatch += 1
        if mismatch:
            issue("GRAPH_SYNCHRONIZATION_PENDING", name, count=mismatch)
        if missing := len(nodes.keys() - entities.keys()):
            issue("MISSING_AUTHORITATIVE_ENTITY", name, count=missing)


def validate_snapshot(path: Path, canonical: Path, *, deactivating_payment=None) -> dict:
    """Validate extracted copies without migrations, delivery or source access.

    Supported historical schemas are retained as incomplete/requiring explicit
    upgrade when their current Graph adapter cannot verify their entity state.
    Missing lifecycle components are preserved and reported; corrupt databases,
    incompatible schemas and identity bindings fail closed.
    """
    registration = _registration(path, canonical)
    paths = database_paths(path)
    issues = []

    def issue(code, module, **details):
        issues.append({"code": code, "module": module, **details})

    lifecycle = _receipts(path, canonical, registration, paths, issue)
    databases = {}
    with ExitStack() as stack:
        connections = {}
        for name, database in sorted(paths.items()):
            if any(database.with_name(database.name + suffix).exists() for suffix in ("-wal", "-shm", "-journal")):
                raise RecoveryError(f"Staged database has a SQLite sidecar: {name}")
            if not database.exists():
                continue
            for parent in database.parents:
                if parent == path:
                    break
                with _open_dir(parent) as fd:
                    profiles._check_directory(os.fstat(fd), private=True)
            db = stack.enter_context(closing(_connect(database)))
            connections[name] = db
            databases[name] = {"path": database.relative_to(path).as_posix(),
                               **_validate_database(db, database, name, canonical, registration,
                                                    deactivating_payment=deactivating_payment)}
            if any(databases[name]["pending_outbox"].values()):
                issue("PENDING_GRAPH_OUTBOX", name, count=sum(databases[name]["pending_outbox"].values()))
        _compare_graph(connections, databases, lifecycle, issue)
    pending_codes = {"PENDING_GRAPH_OUTBOX", "GRAPH_SYNCHRONIZATION_PENDING"}
    state = ("recoverable_incomplete" if any(item["code"] not in pending_codes for item in issues)
             else "recoverable_pending" if issues else "synchronized")
    return {"workspace_id": registration["profile_id"], "state": state, "databases": databases,
            "modules": lifecycle, "issues": issues}
