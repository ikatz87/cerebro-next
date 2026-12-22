"""Read-only validation of staged, path-bound recovery workspace contents."""

from contextlib import ExitStack, closing
from dataclasses import replace
from importlib import import_module
import json
import os
from pathlib import Path
import sqlite3

from cerebro.core import modules, profiles
from cerebro.core.graph.protocol import validate_entities
from cerebro.workspace_recovery import (
    RecoveryError, _absolute, _check_database, _check_skills_path, _open_dir,
    _registration, _reject_unbound_record_storage,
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


def _validate_staged_record_members(stage: Path, canonical: Path, inventory, *, published=False) -> None:
    """Validate a private, quiescent copy against independently trusted D2a pins.

    The caller owns the staging directory and the provenance of the inventory.
    This checks the member set and bytes only; it cannot admit a generation.
    """
    from cerebro.application.definitions.record_inventory import _open_record_inventory
    from cerebro.application.operations import OperationRegistry
    from cerebro.module_sdk import ModuleError

    stage = _absolute(stage)
    if (stage == canonical) != published or inventory.workspace != canonical:
        raise RecoveryError("Declarative inventory belongs to another workspace binding.")
    registration = _registration(stage, canonical)
    if inventory.profile_id != registration["profile_id"]:
        raise RecoveryError("Declarative inventory belongs to another profile.")
    try:
        with _open_record_inventory(replace(inventory, workspace=stage), OperationRegistry(), trusted_registered=True):
            pass
    except ModuleError as exc:
        raise RecoveryError("Staged declarative record members failed validation.") from exc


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


def _compare_graph(connections, databases, lifecycle, issue, *, declarative=()):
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
        if name in declarative:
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
            if name != "companies" or actual_version != 1:
                continue
            # Companies v2 adds directory tables. Its original entity and outbox projections are identical.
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


def _check_branch_node(graph, node_uid, module, entity_type, entity_uid, relationship_uid, issue):
    identity = (node_uid, module, entity_type, entity_uid)
    rows = graph.execute("SELECT node_id,owner_module,entity_type,entity_uid FROM graph_nodes "
                         "WHERE node_id=? OR (owner_module=? AND entity_type=? AND entity_uid=?)", identity).fetchall()
    if not rows:
        issue("MISSING_BRANCH_NODE", module, relationship_uid=relationship_uid, node_uid=node_uid)
    elif len(rows) != 1 or tuple(rows[0]) != identity:
        raise GraphIdentityConflict(f"Reserved directory node conflicts with the retained {module} identity.")


def _check_directory_links(connections, databases, issue):
    """Verify branch intents against captured identities, independent of availability."""
    if databases.get("companies", {}).get("schema_version") != 2:
        return
    db = connections["companies"]
    graph = connections.get("graph")
    places = connections.get("places")
    found = {}
    if graph is not None and databases["graph"]["schema_version"] >= 3:
        found = {edge["relationship_uid"]: edge for edge in graph.execute(
            "SELECT r.relationship_uid, r.source_node_uid, r.target_node_uid, s.owner_module AS source_module, "
            "s.entity_type AS source_type, s.entity_uid AS company_id, t.owner_module AS target_module, "
            "t.entity_type AS target_type, t.entity_uid AS place_id FROM graph_relationships r "
            "JOIN graph_relationship_types ty ON ty.name=r.relation_type "
            "JOIN graph_nodes s ON s.node_id=r.source_node_uid JOIN graph_nodes t ON t.node_id=r.target_node_uid "
            "WHERE r.relation_type='HAS_BRANCH_AT' AND ty.builtin=1")}
    pairs = {(edge["source_node_uid"], edge["target_node_uid"]): uid for uid, edge in found.items()}
    pending = 0
    for row in db.execute("SELECT * FROM organization_branches ORDER BY relationship_uid"):
        uid = row["relationship_uid"]
        if graph is not None:
            _check_branch_node(graph, row["source_node_uid"], "companies", "company", row["company_id"], uid, issue)
            _check_branch_node(graph, row["target_node_uid"], "places", "place", row["place_id"], uid, issue)
        edge = found.pop(uid, None)
        logical_uid = pairs.get((row["source_node_uid"], row["target_node_uid"]))
        if logical_uid is not None and logical_uid != uid:
            raise GraphIdentityConflict("Directory branch and Graph reserve different UIDs for one endpoint pair.")
        if graph is not None and databases["graph"]["schema_version"] >= 3 and edge is None:
            if graph.execute("SELECT 1 FROM graph_relationships WHERE relationship_uid=?", (uid,)).fetchone():
                raise GraphIdentityConflict("A reserved directory UID belongs to another Graph relationship.")
        if places is None or not places.execute("SELECT 1 FROM places WHERE id=?", (row["place_id"],)).fetchone():
            issue("MISSING_BRANCH_PLACE", "places", relationship_uid=uid)
        if edge is not None and (
                (edge["source_module"], edge["source_type"], edge["target_module"], edge["target_type"])
                != ("companies", "company", "places", "place")
                or any(row[key] != edge[key] for key in ("company_id", "place_id", "source_node_uid", "target_node_uid"))):
            raise GraphIdentityConflict("A directory branch intent conflicts with its Graph identity.")
        if row["state"] == "pending":
            pending += 1
        elif edge is None:
            issue("MISSING_BRANCH_RELATIONSHIP", "companies", relationship_uid=uid)
    if found:
        issue("MISSING_BRANCH_DETAILS", "companies", count=len(found))
    if pending:
        issue("PENDING_DIRECTORY_LINK", "companies", count=pending)


def validate_snapshot(path: Path, canonical: Path, *, deactivating_payment=None) -> dict:
    """Validate extracted copies without migrations, delivery or source access.

    Supported historical schemas are retained as incomplete/requiring explicit
    upgrade when their current Graph adapter cannot verify their entity state.
    Missing lifecycle components are preserved and reported; corrupt databases,
    incompatible schemas and identity bindings fail closed.
    """
    registration = _registration(path, canonical)
    with _open_dir(path / ".cerebro") as private_fd:
        _reject_unbound_record_storage(private_fd)
    return _validate_builtin_snapshot(path, canonical, registration, deactivating_payment=deactivating_payment)


def _validate_record_snapshot(path, canonical, inventory, registration, *, published=False, deactivating_payment=None):
    """Validate a complete private REC-3 capture using the bound D2b1 inventory."""
    if _registration(path, canonical) != registration:
        raise RecoveryError("Staged registration differs from the locked workspace.")
    if not inventory.databases:
        with _open_dir(path / ".cerebro") as private_fd:
            _reject_unbound_record_storage(private_fd)
    _validate_staged_record_members(path, canonical, inventory, published=published)
    declarative = {}
    if inventory.graph_digest is not None:
        from cerebro.application.definitions.record_graph import validate_graph_cut
        declarative = validate_graph_cut(path, inventory)
    state = _validate_builtin_snapshot(path, canonical, registration, declarative=declarative,
                                       deactivating_payment=deactivating_payment)
    if state["state"] == "recoverable_incomplete":
        raise RecoveryError("Declarative protection requires complete built-in Recovery state.")
    if inventory.graph_digest is not None:
        state["record_graph"] = {"digest": inventory.graph_digest, "modules": declarative}
        if any(item["pending_events"] for item in declarative.values()):
            state["state"] = "recoverable_pending"
    return state


def _validate_builtin_snapshot(path, canonical, registration, *, deactivating_payment=None, declarative=()):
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
        _compare_graph(connections, databases, lifecycle, issue, declarative=declarative)
        _check_directory_links(connections, databases, issue)
    pending_codes = {"PENDING_GRAPH_OUTBOX", "GRAPH_SYNCHRONIZATION_PENDING", "PENDING_DIRECTORY_LINK"}
    state = ("recoverable_incomplete" if any(item["code"] not in pending_codes for item in issues)
             else "recoverable_pending" if issues else "synchronized")
    return {"workspace_id": registration["profile_id"], "state": state, "databases": databases,
            "modules": lifecycle, "issues": issues}
