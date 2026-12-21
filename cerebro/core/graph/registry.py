"""Idempotent workspace node registry and synchronous outbox reconciliation."""

from pathlib import Path
from uuid import uuid4

from cerebro.mutation import protect
from cerebro.core.profiles import ProfileError, _workspace_directory
from .migrations import SCHEMA_VERSION, check_integrity, utc_now, validate_history
from .protocol import ModuleAdapter, entity_delivery_keys, validate_entities
from .storage import database, ensure_graph, _metadata, _validate_schema


COLUMNS = ("node_id AS node_uid, owner_module AS module_key, entity_type, entity_uid, "
           "status, created_at, updated_at, deleted_at")


def validate(db, canonical, registration):
    if validate_history(db) != SCHEMA_VERSION:
        raise ProfileError("Graph needs an upgrade; run cerebro graph sync.", "graph_upgrade_required")
    _validate_schema(db)
    _metadata(db, canonical, registration)
    check_integrity(db)


def _serialize(row, available_modules):
    from cerebro.core.access import require_module
    require_module(row["module_key"])
    result = dict(row)
    if available_modules is not None and result["module_key"] not in available_modules:
        result["status"] = "unavailable"
    return result


def list_entities(root: Path, *, module_key=None, entity_type=None, status="active", available_modules=None):
    if status not in (None, "active", "soft_deleted", "unavailable"):
        raise ProfileError("Unknown Graph node status.", "invalid_graph_status")
    with database(root) as (db, canonical, registration, *_):
        db.execute("BEGIN")
        validate(db, canonical, registration)
        if available_modules is None:
            from cerebro.core.modules import available_module_keys
            available_modules = available_module_keys(canonical)
        rows = db.execute(f"SELECT {COLUMNS} FROM graph_nodes WHERE visible_declarative_module(owner_module) "
                          "ORDER BY owner_module, entity_type, entity_uid")
        from cerebro.core.access import module_allowed
        result = [_serialize(row, available_modules) for row in rows if module_allowed(row["module_key"])]
        return [row for row in result if (module_key is None or row["module_key"] == module_key)
                and (entity_type is None or row["entity_type"] == entity_type)
                and (status is None or row["status"] == status)]


def _find_node(root, where, parameters, available_modules):
    # Predicates are internal constants; all external values are SQL parameters.
    with database(root) as (db, canonical, registration, *_):
        db.execute("BEGIN")
        validate(db, canonical, registration)
        if available_modules is None:
            from cerebro.core.modules import available_module_keys
            available_modules = available_module_keys(canonical)
        row = db.execute(f"SELECT {COLUMNS} FROM graph_nodes WHERE ({where}) AND visible_declarative_module(owner_module)",
                         parameters).fetchone()
        return None if row is None else _serialize(row, available_modules)


def resolve_entity(root: Path, module_key: str, entity_type: str, entity_uid: str, *, available_modules=None):
    return _find_node(root, "owner_module=? AND entity_type=? AND entity_uid=?",
                      (module_key, entity_type, entity_uid), available_modules)


def get_node(root: Path, node_uid: str, *, available_modules=None):
    row = _find_node(root, "node_id=?", (node_uid,), available_modules)
    if row is None:
        from cerebro.core.access import require_module
        require_module(None)
        raise ProfileError("Graph node was not found.", "graph_node_not_found")
    return row


def apply_entities(db, adapter, entities):
    """Upsert verified snapshots without deleting or hiding absent identities."""
    for entity in entities:
        existing = db.execute(
            "SELECT created_at, status, updated_at, deleted_at FROM graph_nodes "
            "WHERE owner_module=? AND entity_type=? AND entity_uid=?",
            (adapter.module_key, entity.entity_type, entity.entity_uid),
        ).fetchone()
        state = "active" if entity.deleted_at is None else "soft_deleted"
        if existing is not None:
            if existing["created_at"] != entity.created_at:
                raise ProfileError("Entity UID was reused with a different creation identity.",
                                   "graph_entity_identity_conflict")
            if (existing["status"], existing["updated_at"], existing["deleted_at"]) == (
                state, entity.updated_at, entity.deleted_at,
            ):
                continue
        db.execute(
            "INSERT INTO graph_nodes(node_id, owner_module, entity_type, entity_uid, status, "
            "created_at, updated_at, deleted_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(owner_module, entity_type, entity_uid) DO UPDATE SET "
            "status=excluded.status, updated_at=excluded.updated_at, deleted_at=excluded.deleted_at "
            "WHERE status IS NOT excluded.status OR updated_at IS NOT excluded.updated_at "
            "OR deleted_at IS NOT excluded.deleted_at",
            (uuid4().hex, adapter.module_key, entity.entity_type, entity.entity_uid, state,
             entity.created_at, entity.updated_at, entity.deleted_at),
        )


@protect
def synchronize(root: Path, adapter: ModuleAdapter) -> dict:
    """Commit Graph first, then acknowledge; retries reuse the stable identity.

    No cross-database atomicity is assumed. Workspace locking serializes CLI
    writers; adapter sessions also protect the module snapshot and ack locally.
    """
    with _workspace_directory(root) as (canonical, _):
        with adapter.session(canonical) as session:
            try:
                entities = list(validate_entities(adapter, session.entities()))
                keys = entity_delivery_keys(adapter, entities)
                pending = dict(session.pending())
                if any(not isinstance(key, str) or not key or not isinstance(revision, str) or not revision
                       for key, revision in pending.items()):
                    raise ValueError("Adapter returned an invalid pending revision.")
            except ValueError as exc:
                raise ProfileError(str(exc), "invalid_graph_entity") from exc
            revisions = {key: revision for key, revision in pending.items() if key in keys}
            ensure_graph(canonical, adapter.module_key, adapter.schema_version)
            with database(canonical, install=True, create=False) as (db, canonical, registration, *_):
                validate(db, canonical, registration)
                with db:
                    db.execute("BEGIN IMMEDIATE")
                    identities = set()
                    for entity in entities:
                        identities.add((entity.entity_type, entity.entity_uid))
                    apply_entities(db, adapter, entities)
                    # Only a complete, validated snapshot authorizes missing-row detection.
                    for row in db.execute("SELECT node_id, entity_type, entity_uid, status FROM graph_nodes "
                                          "WHERE owner_module=?", (adapter.module_key,)).fetchall():
                        if (row["entity_type"] in adapter.entity_types
                                and (row["entity_type"], row["entity_uid"]) not in identities
                                and row["status"] != "unavailable"):
                            db.execute("UPDATE graph_nodes SET status='unavailable', updated_at=? WHERE node_id=?",
                                       (utc_now(), row["node_id"]))
            session.acknowledge(revisions)
            return {"module_key": adapter.module_key, "entities": len(entities), "acknowledged": len(revisions)}
