"""Typed workspace relationships, independent of module domain schemas."""

from uuid import uuid4

from cerebro.mutation import protect
from cerebro.core.profiles import ProfileError
from .migrations import utc_now
from .relationship_queries import _SELECT, _connection, _node, _serialize, _type, _type_name


def _serialize_type(row):
    result = dict(row)
    result["symmetric"] = bool(result["symmetric"])
    result["directed"] = not result["symmetric"]
    result["builtin"] = bool(result["builtin"])
    return result


@protect
def list_types(root):
    with _connection(root) as (db, _):
        return [_serialize_type(row) for row in db.execute("SELECT * FROM graph_relationship_types ORDER BY name")]


@protect
def get_type(root, name):
    with _connection(root) as (db, _):
        return _serialize_type(_type(db, name))


@protect
def create_type(root, name, *, symmetric=False, description=None):
    _type_name(name)
    if type(symmetric) is not bool:
        raise ProfileError("Relationship symmetry must be boolean.", "invalid_relationship_type")
    if description is not None:
        if not isinstance(description, str) or not 1 <= len(description.strip()) <= 1000 or "\0" in description:
            raise ProfileError("Provide a relationship type description of 1 to 1000 characters.",
                               "invalid_relationship_type")
        description = description.strip()
    with _connection(root, write=True) as (db, _):
        existing = db.execute("SELECT * FROM graph_relationship_types WHERE name=?", (name,)).fetchone()
        if existing is not None:
            if bool(existing["symmetric"]) != symmetric:
                raise ProfileError("Relationship type already exists with different symmetry; definitions are immutable.",
                                   "relationship_type_conflict")
            if description is not None and existing["description"] != description:
                raise ProfileError("Relationship type already exists with a different description; definitions are immutable.",
                                   "relationship_type_conflict")
            return _serialize_type(existing)
        db.execute("INSERT INTO graph_relationship_types (name, symmetric, builtin, created_at, description) "
                   "VALUES (?, ?, 0, ?, ?)", (name, int(symmetric), utc_now(), description))
        return _serialize_type(_type(db, name))


def _get(db, relationship_uid, available, *, include_inactive=False, node_status=None):
    row = db.execute(_SELECT + " WHERE r.relationship_uid=?", (relationship_uid,)).fetchone()
    if row is None:
        raise ProfileError("Graph relationship was not found.", "relationship_not_found")
    result = _serialize(row, available, node_status)
    if not include_inactive and not result["usable"]:
        raise ProfileError("Relationship is inactive; use --include-inactive to inspect retained history.",
                           "inactive_relationship")
    return result


@protect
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


@protect
def get_relationship(root, relationship_uid, *, include_inactive=False, available_modules=None, node_status=None):
    with _connection(root, available_modules=available_modules) as (db, available):
        return _get(db, relationship_uid, available, include_inactive=include_inactive, node_status=node_status)


@protect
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


@protect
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


@protect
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
