"""Internal shared relationship SQL and lifecycle policy; no module schema access."""

from contextlib import contextmanager
import re

from cerebro.core.modules import available_module_keys
from cerebro.core.profiles import ProfileError
from .registry import validate
from .storage import database


_TYPE_PATTERN = re.compile(r"[A-Z][A-Z0-9_]{0,63}")
_SELECT = (
    "SELECT r.*, ty.symmetric, "
    "s.owner_module AS source_module, s.entity_type AS source_type, s.entity_uid AS source_entity_uid, "
    "s.status AS source_status, sm.status AS source_module_status, "
    "t.owner_module AS target_module, t.entity_type AS target_type, t.entity_uid AS target_entity_uid, "
    "t.status AS target_status, tm.status AS target_module_status "
    "FROM (SELECT rr.* FROM graph_relationships rr "
    "JOIN graph_nodes aa ON aa.node_id=rr.source_node_uid "
    "JOIN graph_nodes bb ON bb.node_id=rr.target_node_uid "
    "WHERE authorized_module(aa.owner_module) AND authorized_module(bb.owner_module)) r "
    "JOIN graph_nodes s ON s.node_id=r.source_node_uid "
    "JOIN graph_nodes t ON t.node_id=r.target_node_uid "
    "JOIN graph_modules sm ON sm.module_name=s.owner_module "
    "JOIN graph_modules tm ON tm.module_name=t.owner_module "
    "JOIN graph_relationship_types ty ON ty.name=r.relation_type"
)


def _type_name(name):
    if not isinstance(name, str) or _TYPE_PATTERN.fullmatch(name) is None:
        raise ProfileError("Relationship types must match [A-Z][A-Z0-9_]{0,63}.", "invalid_relationship_type")
    return name


@contextmanager
def _connection(root, *, write=False, available_modules=None):
    with database(root, install=write, create=False) as (db, canonical, registration, *_):
        with db:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            validate(db, canonical, registration)
            from cerebro.core.access import module_allowed
            db.create_function("authorized_module", 1, module_allowed)
            available = available_module_keys(canonical) if available_modules is None else set(available_modules)
            yield db, available


def _type(db, name):
    row = db.execute("SELECT * FROM graph_relationship_types WHERE name=?", (_type_name(name),)).fetchone()
    if row is None:
        raise ProfileError(f"Relationship type {name} is not registered. Use 'cerebro graph types list' to "
                           f"discover types or 'cerebro graph types create {name}' to register it.",
                           "relationship_type_not_found")
    return row



def _node(db, node_uid, available, *, require_active=False):
    row = db.execute(
        "SELECT n.node_id, n.owner_module, n.status, m.status AS module_status "
        "FROM graph_nodes n JOIN graph_modules m ON m.module_name=n.owner_module WHERE n.node_id=?",
        (node_uid,),
    ).fetchone()
    if row is None:
        from cerebro.core.access import require_module
        require_module(None)
        raise ProfileError("Graph node was not found in this workspace.", "graph_node_not_found")
    from cerebro.core.access import require_module
    require_module(row["owner_module"])
    if require_active:
        if row["owner_module"] not in available or row["module_status"] != "installed":
            raise ProfileError("Relationship endpoint module is unavailable.", "module_unavailable")
        if row["status"] != "active":
            raise ProfileError("Relationship endpoints must be active; restore the entity or run cerebro graph sync.",
                               "inactive_graph_node")
    return row


def _serialize(row, available, node_status=None):
    result = {field: row[field] for field in (
        "relationship_uid", "source_node_uid", "target_node_uid", "relation_type", "status",
        "created_at", "updated_at", "deleted_at",
    )}
    result["symmetric"] = bool(row["symmetric"])
    for prefix in ("source", "target"):
        status = row[f"{prefix}_status"]
        if row[f"{prefix}_module"] not in available or row[f"{prefix}_module_status"] != "installed":
            status = "unavailable"
        result[prefix] = {
            "node_uid": row[f"{prefix}_node_uid"], "module_key": row[f"{prefix}_module"],
            "entity_type": row[f"{prefix}_type"], "entity_uid": row[f"{prefix}_entity_uid"], "status": status,
        }
        if node_status is not None and status != "unavailable":
            authoritative = node_status(result[prefix])
            if authoritative not in ("active", "soft_deleted", "unavailable"):
                raise ProfileError("Invalid endpoint lifecycle returned by module verifier.", "invalid_graph_entity")
            # Never reactivate a stale Graph registration without synchronization.
            if authoritative != "active":
                result[prefix]["status"] = authoritative
    result["usable"] = (result["status"] == "active"
                        and result["source"]["status"] == result["target"]["status"] == "active")
    return result
