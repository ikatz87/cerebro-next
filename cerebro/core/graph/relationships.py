"""Typed workspace relationships, independent of module domain schemas."""

from uuid import uuid4

from cerebro.mutation import protect
from cerebro.core.profiles import ProfileError
from .relationship_queries import endpoint_policy, validate_endpoint_pair
from .migrations import utc_now
from .relationship_queries import _SELECT, _connection, _node, _serialize, _type, _type_name


def _serialize_type(row):
    result = dict(row)
    result["symmetric"] = bool(result["symmetric"])
    result["directed"] = not result["symmetric"]
    result["builtin"] = bool(result["builtin"])
    policy = endpoint_policy(result)
    if policy:
        result["source_constraint"], result["target_constraint"] = [
            {"module_key": module, "entity_type": kind} for module, kind in policy[:2]]
    return result


def prepare_owned_types(root, definitions, *, apply=False, module_version=None):
    """Check every name before inserting anything, including exact custom collisions."""
    with _connection(root, write=apply) as (db, _):
        missing = []
        for name, (_, _, description) in definitions.items():
            row = db.execute("SELECT * FROM graph_relationship_types WHERE name=?", (name,)).fetchone()
            if row is None:
                missing.append((name, utc_now(), description))
            elif not row["builtin"] or row["symmetric"] or row["description"] != description:
                raise ProfileError(f"Existing Graph type {name} conflicts with the directory definition. "
                                   "Keep the existing type and ask the owner to select a different name.",
                                   "relationship_type_conflict")
        if apply:
            db.executemany("INSERT INTO graph_relationship_types(name,symmetric,builtin,created_at,description) "
                           "VALUES(?,0,1,?,?)", missing)
            if module_version:
                name, version = module_version
                if db.execute("SELECT 1 FROM graph_modules WHERE module_name=?", (name,)).fetchone() is None:
                    raise ProfileError("Missing owner Graph registration.", "workspace_initialization_incomplete")
                db.execute("UPDATE graph_modules SET module_schema_version=?,updated_at=? "
                           "WHERE module_name=? AND module_schema_version!=?", (version, utc_now(), name, version))
        return [row[0] for row in missing]


def _permitted_type(row):
    from cerebro.core.access import module_allowed
    policy = endpoint_policy(row)
    return not policy or all(module_allowed(module) for module, _ in policy[:2])


def list_types(root):
    with _connection(root) as (db, _):
        return [_serialize_type(row) for row in db.execute("SELECT * FROM graph_relationship_types ORDER BY name") if _permitted_type(row)]


def get_type(root, name):
    with _connection(root) as (db, _):
        row = _type(db, name)
        if not _permitted_type(row):
            raise ProfileError("Both endpoint module grants are required.", "module_not_authorized")
        return _serialize_type(row)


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


def _get(db, relationship_uid, available, *, include_inactive=False, node_status=None, root=None):
    row = db.execute(_SELECT + " WHERE r.relationship_uid=?", (relationship_uid,)).fetchone()
    if row is None:
        from cerebro.core.access import require_module
        require_module(None)
        raise ProfileError("Graph relationship was not found.", "relationship_not_found")
    result = _serialize(row, available, node_status, root=root)
    if not include_inactive and not result["usable"]:
        raise ProfileError("Relationship is inactive; use --include-inactive to inspect retained history.",
                           "inactive_relationship")
    return result


@protect
def create_relationship(root, source_node_uid, target_node_uid, relation_type, *, available_modules=None,
                        reserved_uid=None):
    """Create once; a retained soft-deleted logical relationship requires restore."""
    with _connection(root, write=True, available_modules=available_modules) as (db, available):
        return _create_relationship_in_transaction(
            db, available, source_node_uid, target_node_uid, relation_type, reserved_uid=reserved_uid,
        )


def _create_relationship_in_transaction(db, available, source_node_uid, target_node_uid, relation_type, *,
                                        reserved_uid=None):
    """Apply the shared edge contract within an already protected Graph transaction."""
    definition = _type(db, relation_type)
    left = _node(db, source_node_uid, available, require_active=True)
    right = _node(db, target_node_uid, available, require_active=True)
    policy = endpoint_policy(definition)
    if policy:
        validate_endpoint_pair(policy, (left["owner_module"], left["entity_type"]), (right["owner_module"], right["entity_type"]))
        from cerebro.modules.graph_adapters import relationship_owner_reader
        if relationship_owner_reader(relation_type) and reserved_uid is None:
            raise ProfileError("Use the owning module to link these confirmed endpoints.",
                               "directory_link_required")
    if definition["symmetric"] and source_node_uid > target_node_uid:
        source_node_uid, target_node_uid = target_node_uid, source_node_uid
    existing = db.execute(
        "SELECT relationship_uid, status FROM graph_relationships "
        "WHERE source_node_uid=? AND relation_type=? AND target_node_uid=?",
        (source_node_uid, relation_type, target_node_uid),
    ).fetchone()
    if existing is not None:
        if reserved_uid is not None and existing["relationship_uid"] != reserved_uid:
            raise ProfileError("Stored branch identity conflicts with the Graph edge.", "directory_link_conflict")
        if existing["status"] != "active":
            raise ProfileError("Relationship is soft-deleted; use cerebro graph relations restore with its UID.",
                               "relationship_deleted")
        return _get(db, existing["relationship_uid"], available)
    if reserved_uid is not None and db.execute("SELECT 1 FROM graph_relationships WHERE relationship_uid=?",
                                              (reserved_uid,)).fetchone():
        raise ProfileError("The reserved UID already belongs to another relationship.", "directory_link_conflict")
    uid, now = reserved_uid or uuid4().hex, utc_now()
    db.execute(
        "INSERT INTO graph_relationships VALUES (?, ?, ?, ?, 'active', ?, ?, NULL)",
        (uid, source_node_uid, target_node_uid, relation_type, now, now),
    )
    return _get(db, uid, available)


def find_endpoint_relationship(root, source_node_uid, target_node_uid, relation_type):
    """Look up a logical edge only after authorization of its confirmed endpoints."""
    with _connection(root) as (db, available):
        for uid in (source_node_uid, target_node_uid):
            _node(db, uid, available)
        row = db.execute(_SELECT + " WHERE r.source_node_uid=? AND r.target_node_uid=? AND r.relation_type=?",
                         (source_node_uid, target_node_uid, relation_type)).fetchone()
        return _serialize(row, available) if row is not None else None


def get_owned_relationship(root, uid, relation_type, source_uid, *, available_modules, node_status):
    """An absent edge in an authorized owner/type scope can be reported as missing."""
    from cerebro.core.access import require_module
    with _connection(root, available_modules=available_modules) as (db, available):
        policy = endpoint_policy(_type(db, relation_type))
        if policy is None:
            raise ProfileError("The selected type has no endpoint policy.", "invalid_relationship_type")
        (source_module, source_type), (target_module, target_type) = policy[:2]
        require_module(source_module)
        require_module(target_module)
        row = db.execute(_SELECT + " WHERE r.relationship_uid=? AND r.relation_type=? AND s.entity_uid=? "
                         "AND s.owner_module=? AND s.entity_type=? AND t.owner_module=? AND t.entity_type=?",
                         (uid, relation_type, source_uid, source_module, source_type, target_module, target_type)).fetchone()
        if row is None:
            raise ProfileError("Relationship was not found for the selected source and type.", "relationship_not_found")
        return _serialize(row, available, node_status, root=root)


def get_relationship(root, relationship_uid, *, include_inactive=False, available_modules=None, node_status=None):
    with _connection(root, available_modules=available_modules) as (db, available):
        return _get(db, relationship_uid, available, include_inactive=include_inactive, node_status=node_status, root=root)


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
        if include_inactive:
            query += " LIMIT ? OFFSET ?"
            parameters.extend((limit, offset))
            return [_serialize(row, available, node_status, root=root) for row in db.execute(query, parameters)]
        # Authoritative lifecycle filtering precedes pagination. Pending source
        # tombstones must not consume visible page slots or remain usable.
        results, skipped = [], 0
        for row in db.execute(query, parameters):
            result = _serialize(row, available, node_status, root=root)
            if not result["usable"]:
                continue
            if skipped < offset:
                skipped += 1
                continue
            results.append(result)
            if len(results) == limit:
                break
        return results


def _check_owned_lifecycle(root, edge, available, owner_checked):
    from .resolver import resolve_endpoint
    from cerebro.modules.graph_adapters import entity_resolvers
    from cerebro.modules.graph_adapters import relationship_owner_reader
    if relationship_owner_reader(edge["relation_type"]) and not owner_checked:
        raise ProfileError("Use the owning module to end or restore this relationship.", "directory_link_required")
    adapters = entity_resolvers()
    for field in ("source_node_uid", "target_node_uid"):
        resolve_endpoint(root, edge[field], adapters=adapters, available_modules=available)


@protect
def delete_relationship(root, relationship_uid, *, expected=None, available_modules=None, _owner_checked=False):
    """Soft delete regardless of endpoint availability; compare a supplied preview."""
    with _connection(root, write=True, available_modules=available_modules) as (db, available):
        current = _get(db, relationship_uid, available, include_inactive=True)
        if endpoint_policy(_type(db, current["relation_type"])):
            _check_owned_lifecycle(root, current, available, _owner_checked)
        if expected is not None and expected != current:
            raise ProfileError("Relationship changed after preview; inspect it and confirm again.",
                               "relationship_changed")
        if current["status"] == "active":
            now = utc_now()
            db.execute("UPDATE graph_relationships SET status='soft_deleted', updated_at=?, deleted_at=? "
                       "WHERE relationship_uid=?", (now, now, relationship_uid))
        return _get(db, relationship_uid, available, include_inactive=True)


@protect
def restore_relationship(root, relationship_uid, *, available_modules=None, _owner_checked=False):
    """Restore the original UID when both retained endpoints are active."""
    with _connection(root, write=True, available_modules=available_modules) as (db, available):
        current = _get(db, relationship_uid, available, include_inactive=True)
        if endpoint_policy(_type(db, current["relation_type"])):
            _check_owned_lifecycle(root, current, available, _owner_checked)
        _node(db, current["source_node_uid"], available, require_active=True)
        _node(db, current["target_node_uid"], available, require_active=True)
        if current["status"] != "active":
            db.execute("UPDATE graph_relationships SET status='active', updated_at=?, deleted_at=NULL "
                       "WHERE relationship_uid=?", (utc_now(), relationship_uid))
        return _get(db, relationship_uid, available)
