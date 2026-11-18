"""Typed workspace relationships, independent of module domain schemas."""

from contextlib import contextmanager
import re
from uuid import uuid4

from cerebro.core.modules import available_module_keys
from cerebro.core.profiles import ProfileError
from .migrations import utc_now
from .registry import validate
from .storage import database


_TYPE_PATTERN = re.compile(r"[A-Z][A-Z0-9_]{0,63}")
_SELECT = (
    "SELECT r.*, ty.symmetric, "
    "s.owner_module AS source_module, s.entity_type AS source_type, s.entity_uid AS source_entity_uid, "
    "s.status AS source_status, sm.status AS source_module_status, "
    "t.owner_module AS target_module, t.entity_type AS target_type, t.entity_uid AS target_entity_uid, "
    "t.status AS target_status, tm.status AS target_module_status "
    "FROM graph_relationships r "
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
            available = available_module_keys(canonical) if available_modules is None else set(available_modules)
            yield db, available


def _type(db, name):
    row = db.execute("SELECT * FROM graph_relationship_types WHERE name=?", (_type_name(name),)).fetchone()
    if row is None:
        raise ProfileError("Relationship type is not registered; use cerebro graph types create.",
                           "relationship_type_not_found")
    return row


def _serialize_type(row):
    result = dict(row)
    result["symmetric"] = bool(result["symmetric"])
    result["directed"] = not result["symmetric"]
    result["builtin"] = bool(result["builtin"])
    return result


def list_types(root):
    with _connection(root) as (db, _):
        return [_serialize_type(row) for row in db.execute("SELECT * FROM graph_relationship_types ORDER BY name")]


def create_type(root, name, *, symmetric=False):
    _type_name(name)
    if type(symmetric) is not bool:
        raise ProfileError("Relationship symmetry must be boolean.", "invalid_relationship_type")
    with _connection(root, write=True) as (db, _):
        existing = db.execute("SELECT * FROM graph_relationship_types WHERE name=?", (name,)).fetchone()
        if existing is not None:
            if bool(existing["symmetric"]) != symmetric:
                raise ProfileError("Relationship type already exists with different symmetry; definitions are immutable.",
                                   "relationship_type_conflict")
            return _serialize_type(existing)
        db.execute("INSERT INTO graph_relationship_types VALUES (?, ?, 0, ?)",
                   (name, int(symmetric), utc_now()))
        return _serialize_type(_type(db, name))


def _node(db, node_uid, available, *, require_active=False):
    row = db.execute(
        "SELECT n.node_id, n.owner_module, n.status, m.status AS module_status "
        "FROM graph_nodes n JOIN graph_modules m ON m.module_name=n.owner_module WHERE n.node_id=?",
        (node_uid,),
    ).fetchone()
    if row is None:
        raise ProfileError("Graph node was not found in this workspace.", "graph_node_not_found")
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


def _get(db, relationship_uid, available, *, include_inactive=False, node_status=None):
    row = db.execute(_SELECT + " WHERE r.relationship_uid=?", (relationship_uid,)).fetchone()
    if row is None:
        raise ProfileError("Graph relationship was not found.", "relationship_not_found")
    result = _serialize(row, available, node_status)
    if not include_inactive and not result["usable"]:
        raise ProfileError("Relationship is inactive; use --include-inactive to inspect retained history.",
                           "inactive_relationship")
    return result


def create_relationship(root, source_node_uid, target_node_uid, relation_type, *, available_modules=None):
    """Create once; a retained soft-deleted logical relationship requires restore."""
    with _connection(root, write=True, available_modules=available_modules) as (db, available):
        definition = _type(db, relation_type)
        _node(db, source_node_uid, available, require_active=True)
        _node(db, target_node_uid, available, require_active=True)
        if definition["symmetric"] and source_node_uid > target_node_uid:
            source_node_uid, target_node_uid = target_node_uid, source_node_uid
        existing = db.execute(
            "SELECT relationship_uid, status FROM graph_relationships "
            "WHERE source_node_uid=? AND relation_type=? AND target_node_uid=?",
            (source_node_uid, relation_type, target_node_uid),
        ).fetchone()
        if existing is not None:
            if existing["status"] != "active":
                raise ProfileError("Relationship is soft-deleted; use cerebro graph relations restore with its UID.",
                                   "relationship_deleted")
            return _get(db, existing["relationship_uid"], available)
        uid, now = uuid4().hex, utc_now()
        db.execute(
            "INSERT INTO graph_relationships VALUES (?, ?, ?, ?, 'active', ?, ?, NULL)",
            (uid, source_node_uid, target_node_uid, relation_type, now, now),
        )
        return _get(db, uid, available)


def get_relationship(root, relationship_uid, *, include_inactive=False, available_modules=None, node_status=None):
    with _connection(root, available_modules=available_modules) as (db, available):
        return _get(db, relationship_uid, available, include_inactive=include_inactive, node_status=node_status)


def list_relationships(root, *, node_uid=None, relation_type=None, include_inactive=False,
                       limit=50, offset=0, available_modules=None, node_status=None):
    if (type(limit) is not int or not 1 <= limit <= 500
            or type(offset) is not int or not 0 <= offset <= 9223372036854775807):
        raise ProfileError("Relationship limit must be 1..500 and offset must be a nonnegative SQLite integer.", "invalid_pagination")
    with _connection(root, available_modules=available_modules) as (db, available):
        conditions, parameters = [], []
        if node_uid is not None:
            _node(db, node_uid, available)
            conditions.append("(r.source_node_uid=? OR r.target_node_uid=?)")
            parameters.extend((node_uid, node_uid))
        if relation_type is not None:
            _type(db, relation_type)
            conditions.append("r.relation_type=?")
            parameters.append(relation_type)
        if not include_inactive:
            conditions.extend(("r.status='active'", "s.status='active'", "t.status='active'",
                               "sm.status='installed'", "tm.status='installed'"))
            if available:
                placeholders = ",".join("?" for _ in available)
                conditions.extend((f"s.owner_module IN ({placeholders})", f"t.owner_module IN ({placeholders})"))
                parameters.extend(sorted(available))
                parameters.extend(sorted(available))
            else:
                conditions.append("0")
        query = _SELECT + (" WHERE " + " AND ".join(conditions) if conditions else "")
        query += " ORDER BY r.created_at, r.relationship_uid"
        if node_status is None or include_inactive:
            query += " LIMIT ? OFFSET ?"
            parameters.extend((limit, offset))
            return [_serialize(row, available, node_status) for row in db.execute(query, parameters)]
        # Authoritative lifecycle filtering precedes pagination. Pending source
        # tombstones must not consume visible page slots or remain usable.
        results, skipped = [], 0
        for row in db.execute(query, parameters):
            result = _serialize(row, available, node_status)
            if not result["usable"]:
                continue
            if skipped < offset:
                skipped += 1
                continue
            results.append(result)
            if len(results) == limit:
                break
        return results


def delete_relationship(root, relationship_uid, *, expected=None, available_modules=None):
    """Soft delete regardless of endpoint availability; compare a supplied preview."""
    with _connection(root, write=True, available_modules=available_modules) as (db, available):
        current = _get(db, relationship_uid, available, include_inactive=True)
        if expected is not None and expected != current:
            raise ProfileError("Relationship changed after preview; inspect it and confirm again.",
                               "relationship_changed")
        if current["status"] == "active":
            now = utc_now()
            db.execute("UPDATE graph_relationships SET status='soft_deleted', updated_at=?, deleted_at=? "
                       "WHERE relationship_uid=?", (now, now, relationship_uid))
        return _get(db, relationship_uid, available, include_inactive=True)


def restore_relationship(root, relationship_uid, *, available_modules=None):
    """Restore the original UID when both retained endpoints are active."""
    with _connection(root, write=True, available_modules=available_modules) as (db, available):
        current = _get(db, relationship_uid, available, include_inactive=True)
        _node(db, current["source_node_uid"], available, require_active=True)
        _node(db, current["target_node_uid"], available, require_active=True)
        if current["status"] != "active":
            db.execute("UPDATE graph_relationships SET status='active', updated_at=?, deleted_at=NULL "
                       "WHERE relationship_uid=?", (utc_now(), relationship_uid))
        return _get(db, relationship_uid, available)
