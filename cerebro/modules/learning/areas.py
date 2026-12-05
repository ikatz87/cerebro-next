"""Workspace-local Knowledge Areas and transactional hierarchy validation."""

from uuid import UUID, uuid4

from cerebro.mutation import protect
from cerebro.module_sdk import ModuleError

from .migrations import utc_now
from .service import installed_workspace
from .storage import transaction
from .validation import normalize_name, page, validate_page, validate_text


MAX_DEPTH = 512
SUBTREE_BUDGET = 50_000
KEEP_PARENT = object()


def _uuid(value, *, parent=False):
    label, code = ("parent", "invalid_parent_id") if parent else ("area", "invalid_area_id")
    try:
        identifier = UUID(value)
    except (ValueError, AttributeError, TypeError) as exc:
        raise ModuleError(f"Expected a canonical {label} UUID.", code) from exc
    if identifier.version != 4 or str(identifier) != value:
        raise ModuleError(f"Expected a canonical {label} UUID.", code)
    return value


def read_area_record(connection, area_id, *, parent=False):
    row = connection.execute("SELECT * FROM knowledge_areas WHERE id=?", (_uuid(area_id, parent=parent),)).fetchone()
    if row is None:
        label, code = ("Parent area", "parent_not_found") if parent else ("Knowledge Area", "area_not_found")
        raise ModuleError(f"{label} was not found.", code)
    return dict(row)


def _invalid_hierarchy():
    return ModuleError("The Knowledge Area hierarchy is inconsistent.", "invalid_area_hierarchy")


def _depth(connection, area_id, *, forbidden_id=None):
    """Validate one ancestor chain and return its zero-based depth."""
    rows = connection.execute(
        "WITH RECURSIVE ancestors(id, parent_id, deleted_at, depth) AS ("
        " SELECT id, parent_id, deleted_at, 0 FROM knowledge_areas WHERE id=?"
        " UNION ALL"
        " SELECT p.id, p.parent_id, p.deleted_at, a.depth + 1"
        " FROM knowledge_areas p JOIN ancestors a ON p.id=a.parent_id"
        " LIMIT ?"
        ") SELECT id, parent_id, deleted_at FROM ancestors ORDER BY depth",
        (area_id, MAX_DEPTH + 2),
    ).fetchall()
    seen = set()
    active_child = False
    for row in rows:
        if row["id"] == forbidden_id:
            raise ModuleError("An area cannot be placed beneath itself or its descendant.", "area_cycle")
        if row["id"] in seen or (active_child and row["deleted_at"] is not None):
            raise _invalid_hierarchy()
        seen.add(row["id"])
        active_child = row["deleted_at"] is None
    if len(rows) > MAX_DEPTH + 1:
        raise ModuleError("The hierarchy depth exceeds the validation limit.", "area_hierarchy_limit")
    if not rows or rows[-1]["parent_id"] is not None:
        raise _invalid_hierarchy()
    return len(rows) - 1


def _new_depth(connection, parent_id, *, area_id=None):
    if parent_id is None:
        return 0
    parent = read_area_record(connection, parent_id, parent=True)
    if parent["id"] == area_id:
        raise ModuleError("An area cannot be placed beneath itself.", "area_cycle")
    if parent["deleted_at"] is not None:
        raise ModuleError("The parent area is in Trash.", "parent_deleted")
    depth = _depth(connection, parent_id, forbidden_id=area_id) + 1
    if depth > MAX_DEPTH:
        raise ModuleError("The hierarchy depth exceeds the validation limit.", "area_hierarchy_limit")
    return depth


def _validate_deeper_move(connection, area, available_depth):
    # Count retained descendants too so moving a branch keeps them restorable.
    # Limit each indexed child query before adding its results to the worklist.
    pending = [(area["id"], area["deleted_at"], 0)]
    remaining = SUBTREE_BUDGET - 1
    while pending:
        area_id, deleted_at, depth = pending.pop()
        at_depth_limit = depth == available_depth
        children = connection.execute(
            "SELECT id, deleted_at FROM knowledge_areas WHERE parent_id=? LIMIT ?",
            (area_id, 1 if at_depth_limit else remaining + 1),
        ).fetchall()
        if len(children) > remaining or (children and at_depth_limit):
            raise ModuleError("The subtree exceeds the move validation limit.", "area_hierarchy_limit")
        for child in children:
            if deleted_at is not None and child["deleted_at"] is None:
                raise _invalid_hierarchy()
            pending.append((child["id"], child["deleted_at"], depth + 1))
        remaining -= len(children)


def _active_child(connection, area_id):
    return connection.execute(
        "SELECT 1 FROM knowledge_areas INDEXED BY knowledge_areas_active_siblings"
        " WHERE parent_id=? AND deleted_at IS NULL LIMIT 1", (area_id,),
    ).fetchone() is not None


def _check_name(connection, parent_id, key, *, area_id=None):
    row = connection.execute(
        "SELECT id FROM knowledge_areas INDEXED BY knowledge_areas_active_siblings"
        " WHERE parent_id IS ? AND name_key=? AND deleted_at IS NULL",
        (parent_id, key),
    ).fetchone()
    if row is not None and row["id"] != area_id:
        raise ModuleError("An active sibling already uses this name.", "name_conflict",
                          details={"conflicting_id": row["id"]})


def _save(connection, current, **changes):
    updated = current | changes
    if updated == current:
        return current
    updated["updated_at"] = utc_now()
    updated["record_version"] += 1
    connection.execute(
        "UPDATE knowledge_areas SET parent_id=:parent_id, name=:name, name_key=:name_key, description=:description,"
        " deleted_at=:deleted_at, updated_at=:updated_at, record_version=:record_version WHERE id=:id", updated,
    )
    return updated


@protect
def create_area(root, name, *, parent_id=None, description=""):
    name, key = normalize_name(name, entity="area")
    description = validate_text(description, "description", 4000, entity="area", multiline=True)
    with installed_workspace(root, write=True) as canonical, transaction(canonical, write=True) as (connection, _):
        _new_depth(connection, parent_id)
        _check_name(connection, parent_id, key)
        now = utc_now()
        area_id = str(uuid4())
        connection.execute(
            "INSERT INTO knowledge_areas (id, parent_id, name, name_key, description, created_at, updated_at,"
            " deleted_at, record_version) VALUES (?, ?, ?, ?, ?, ?, ?, NULL, 1)",
            (area_id, parent_id, name, key, description, now, now),
        )
        return read_area_record(connection, area_id)


def list_areas(root, *, parent_id=None, include_deleted=False, limit=50, offset=0):
    validate_page(limit, offset)
    if include_deleted:
        query = "SELECT * FROM knowledge_areas WHERE parent_id IS ? ORDER BY name_key, id"
    else:
        # Active sibling keys, including root keys, already provide a unique order.
        query = ("SELECT * FROM knowledge_areas INDEXED BY knowledge_areas_active_siblings"
                 " WHERE parent_id IS ? AND deleted_at IS NULL ORDER BY name_key")
    with installed_workspace(root) as canonical, transaction(canonical) as (connection, _):
        if parent_id is not None:
            parent = read_area_record(connection, parent_id, parent=True)
            if _depth(connection, parent_id) == MAX_DEPTH and connection.execute(
                "SELECT 1 FROM knowledge_areas WHERE parent_id=? LIMIT 1", (parent_id,),
            ).fetchone() is not None:
                raise ModuleError("The hierarchy depth exceeds the validation limit.", "area_hierarchy_limit")
            if parent["deleted_at"] is not None:
                if _active_child(connection, parent_id):
                    raise _invalid_hierarchy()
                if not include_deleted:
                    raise ModuleError("The parent area is in Trash.", "parent_deleted")
        rows = connection.execute(query + " LIMIT ? OFFSET ?", (parent_id, limit + 1, offset)).fetchall()
    return page([dict(row) for row in rows], limit, offset)


def show_area(root, area_id):
    with installed_workspace(root) as canonical, transaction(canonical) as (connection, _):
        area = read_area_record(connection, area_id)
        _depth(connection, area_id)
        if area["deleted_at"] is not None and _active_child(connection, area_id):
            raise _invalid_hierarchy()
        return area


@protect
def update_area(root, area_id, *, name=None, description=None):
    replacement = normalize_name(name, entity="area") if name is not None else None
    if description is not None:
        description = validate_text(description, "description", 4000, entity="area", multiline=True)
    if replacement is None and description is None:
        raise ModuleError("Provide a name or description to update.", "invalid_arguments")
    with installed_workspace(root, write=True) as canonical, transaction(canonical, write=True) as (connection, _):
        current = read_area_record(connection, area_id)
        _depth(connection, area_id)
        if current["deleted_at"] is not None:
            raise ModuleError("Restore this area before updating it.", "area_deleted")
        name, key = replacement or (current["name"], current["name_key"])
        _check_name(connection, current["parent_id"], key, area_id=area_id)
        return _save(connection, current, name=name, name_key=key,
                     description=current["description"] if description is None else description)


@protect
def move_area(root, area_id, *, parent_id):
    with installed_workspace(root, write=True) as canonical, transaction(canonical, write=True) as (connection, _):
        current = read_area_record(connection, area_id)
        old_depth = _depth(connection, area_id)
        if current["deleted_at"] is not None:
            raise ModuleError("Restore this area before moving it.", "area_deleted")
        new_depth = _new_depth(connection, parent_id, area_id=area_id)
        _check_name(connection, parent_id, current["name_key"], area_id=area_id)
        if new_depth > old_depth:
            _validate_deeper_move(connection, current, MAX_DEPTH - new_depth)
        return _save(connection, current, parent_id=parent_id)


@protect
def delete_area(root, area_id, *, expected_version):
    with installed_workspace(root, write=True) as canonical, transaction(canonical, write=True) as (connection, _):
        current = read_area_record(connection, area_id)
        _depth(connection, area_id)
        if current["record_version"] != expected_version:
            raise ModuleError("Area changed; inspect the current version and retry.", "area_changed")
        if _active_child(connection, area_id):
            if current["deleted_at"] is not None:
                raise _invalid_hierarchy()
            raise ModuleError("The area has active direct children.", "area_has_active_children")
        if current["deleted_at"] is not None:
            return current
        if connection.execute(
            "SELECT 1 FROM concept_areas AS membership JOIN concepts AS concept ON concept.id=membership.concept_id "
            "WHERE membership.area_id=? AND membership.deleted_at IS NULL AND concept.deleted_at IS NULL LIMIT 1",
            (area_id,),
        ).fetchone() is not None:
            raise ModuleError("The area has active direct concept memberships.", "area_has_active_concepts")
        return _save(connection, current, deleted_at=utc_now())


@protect
def restore_area(root, area_id, *, parent_id=KEEP_PARENT, name=None):
    replacement = normalize_name(name, entity="area") if name is not None else None
    with installed_workspace(root, write=True) as canonical, transaction(canonical, write=True) as (connection, _):
        current = read_area_record(connection, area_id)
        old_depth = _depth(connection, area_id)
        if current["deleted_at"] is None:
            raise ModuleError("The area is already active.", "already_active")
        if _active_child(connection, area_id):
            raise _invalid_hierarchy()
        if parent_id is KEEP_PARENT:
            parent_id = current["parent_id"]
        new_depth = _new_depth(connection, parent_id, area_id=area_id)
        name, key = replacement or (current["name"], current["name_key"])
        _check_name(connection, parent_id, key, area_id=area_id)
        if new_depth > old_depth:
            _validate_deeper_move(connection, current, MAX_DEPTH - new_depth)
        return _save(connection, current, parent_id=parent_id, name=name, name_key=key, deleted_at=None)
