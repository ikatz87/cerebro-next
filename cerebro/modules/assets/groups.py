"""Workspace-local groups for physical assets."""

import unicodedata
from uuid import UUID, uuid4

from cerebro.mutation import protect
from cerebro.module_sdk import ModuleError

from . import storage
from .queries import checked_page, fetch_page, page_result
from .records import _later, _name, _timestamp, _uuid, write_entity

_GROUP_FIELDS = "g.id, g.name, g.description, g.created_at, g.updated_at, g.deleted_at"
_ACTIVE_COUNT = (
    "(SELECT count(*) FROM assets a WHERE a.group_id=g.id AND a.deleted_at IS NULL) AS active_asset_count"
)


def fold(value):
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", value or "").casefold())


def resolve(db, reference, *, exact=False, include_deleted=False):
    term = _name(reference, "Group reference")
    try:
        identifier = str(UUID(term))
    except ValueError:
        identifier = None
    if identifier is not None:
        row = db.execute("SELECT * FROM asset_groups WHERE id=?", (identifier,)).fetchone()
        if row is not None:
            if row["deleted_at"] is None or include_deleted:
                return row
            raise deleted_error(row)

    key = fold(term)
    if not include_deleted:
        active = db.execute(
            "SELECT * FROM asset_groups WHERE name_key=? AND deleted_at IS NULL", (key,),
        ).fetchone()
        if active is not None:
            return active
    matches = db.execute("SELECT * FROM asset_groups WHERE name_key=? ORDER BY id", (key,)).fetchall()
    if not include_deleted and len(matches) == 1:
        raise deleted_error(matches[0])
    if not matches and not exact and not include_deleted:
        matches = db.execute(
            "SELECT * FROM asset_groups WHERE deleted_at IS NULL AND instr(name_key, ?) > 0 ORDER BY name_key,id",
            (key,),
        ).fetchall()
    if len(matches) == 1:
        return matches[0]
    if matches:
        raise ModuleError(
            "Group reference matches multiple groups. Use a group UUID.",
            "asset_group_ambiguous",
            details={"candidates": [{"id": row["id"], "name": row["name"]} for row in matches]},
        )
    raise ModuleError("Asset group was not found. Use 'cerebro assets groups list'.", "asset_group_not_found")


def deleted_error(group):
    return ModuleError(
        "Asset group is in Trash. Restore the group before assigning or restoring an asset.",
        "asset_group_deleted",
        details={"id": group["id"], "name": group["name"]},
    )


def _group(db, identifier):
    row = db.execute(
        f"SELECT {_GROUP_FIELDS}, {_ACTIVE_COUNT} FROM asset_groups g WHERE g.id=?", (identifier,),
    ).fetchone()
    if row is None:
        raise ModuleError("Asset group was not found.", "asset_group_not_found")
    return dict(row)


def _description(value):
    if value is not None and (not isinstance(value, str) or any(0xD800 <= ord(char) <= 0xDFFF for char in value)):
        raise ModuleError("Description must be valid text.", "invalid_arguments")
    return value.strip() or None if value is not None else None


def _require_unique_name(db, key, identifier):
    if db.execute(
        "SELECT 1 FROM asset_groups WHERE name_key=? AND deleted_at IS NULL AND id<>?", (key, identifier),
    ).fetchone():
        raise ModuleError("An active asset group with this name already exists.", "asset_group_name_conflict")


def touch(db, *identifiers):
    for identifier in dict.fromkeys(identifiers):
        if identifier is not None:
            current = db.execute("SELECT updated_at FROM asset_groups WHERE id=?", (identifier,)).fetchone()
            db.execute("UPDATE asset_groups SET updated_at=? WHERE id=?", (_later(current["updated_at"]), identifier))


@protect
def create_group(root, name, description=None):
    name = _name(name, "Group name", normalize=False)
    description = _description(description)
    identifier, stamp = str(uuid4()), _timestamp()
    key = fold(name)
    with write_entity(root, identifier, group=True) as db:
        _require_unique_name(db, key, identifier)
        db.execute(
            "INSERT INTO asset_groups(id,name,name_key,description,created_at,updated_at) VALUES (?,?,?,?,?,?)",
            (identifier, name, key, description, stamp, stamp),
        )
        return _group(db, identifier)


@protect
def get_group(root, reference):
    with storage.database(root) as db:
        db.execute("BEGIN")
        return _group(db, resolve(db, reference)["id"])


@protect
def get_group_by_id(root, group_id):
    """Read a canonical Graph reference without resolving names."""
    with storage.database(root) as db:
        group = _group(db, _uuid(group_id))
        if group["deleted_at"] is not None:
            raise deleted_error(group)
        return group


@protect
def list_groups(root, *, query=None, trash=False, limit=None, offset=None, last=None, view="short"):
    limit, offset = checked_page(limit, offset, last, view)
    conditions = ["g.deleted_at IS NOT NULL" if trash else "g.deleted_at IS NULL"]
    filters, parameters = {"status": "soft_deleted" if trash else "active"}, []
    if query is not None:
        term = _name(query, "Query")
        filters["query"] = term
        conditions.append("(instr(g.name_key, ?) > 0 OR instr(assets_fold(g.description), ?) > 0)")
        parameters.extend((fold(term), fold(term)))
    columns = {
        "short": "g.id, g.name",
        "standard": f"g.id, g.name, g.updated_at, g.deleted_at, {_ACTIVE_COUNT}",
        "full": f"{_GROUP_FIELDS}, {_ACTIVE_COUNT}",
    }[view]
    with storage.database(root) as db:
        db.execute("BEGIN")
        db.create_function("assets_fold", 1, fold, deterministic=True)
        rows, total = fetch_page(db, columns, "asset_groups g", conditions, parameters,
                                 "g.updated_at DESC, g.id", limit, offset)
    return page_result([dict(row) for row in rows], total, limit, offset, filters)


@protect
def update_group(root, reference, *, name=None, description=None):
    if name is None and description is None:
        raise ModuleError("Provide a group name or description to update.", "invalid_arguments")
    with write_entity(root, lambda: row["id"], group=True) as db:
        row = resolve(db, reference, exact=True)
        name = row["name"] if name is None else _name(name, "Group name", normalize=False)
        description = row["description"] if description is None else _description(description)
        if (name, description) != (row["name"], row["description"]):
            key = fold(name)
            _require_unique_name(db, key, row["id"])
            db.execute("UPDATE asset_groups SET name=?,name_key=?,description=?,updated_at=? WHERE id=?",
                       (name, key, description, _later(row["updated_at"]), row["id"]))
        return _group(db, row["id"])


@protect
def deletion_preview(root, reference):
    with storage.database(root) as db:
        db.execute("BEGIN")
        row = resolve(db, reference, exact=True, include_deleted=True)
        return _deletable(db, row["id"])


def _deletable(db, identifier):
    group = _group(db, identifier)
    if group["active_asset_count"]:
        raise ModuleError(
            "Move or clear all active assets from this group before deleting it.",
            "asset_group_not_empty",
            details={key: group[key] for key in ("id", "name", "active_asset_count")},
        )
    return group


@protect
def delete_group(root, reference, *, expected_updated_at=None):
    with write_entity(root, lambda: row["id"], group=True) as db:
        row = resolve(db, reference, exact=True, include_deleted=True)
        group = _deletable(db, row["id"])
        if expected_updated_at is not None and expected_updated_at != row["updated_at"]:
            raise ModuleError("Asset group changed during confirmation; review it and retry.", "asset_group_changed")
        if row["deleted_at"] is None:
            stamp = _later(row["updated_at"])
            db.execute("UPDATE asset_groups SET deleted_at=?,updated_at=? WHERE id=?", (stamp, stamp, row["id"]))
            return _group(db, row["id"])
        return group


@protect
def restore_group(root, reference):
    with write_entity(root, lambda: row["id"], group=True) as db:
        row = resolve(db, reference, exact=True, include_deleted=True)
        if row["deleted_at"] is not None:
            _require_unique_name(db, row["name_key"], row["id"])
            db.execute("UPDATE asset_groups SET deleted_at=NULL,updated_at=? WHERE id=?",
                       (_later(row["updated_at"]), row["id"]))
        return _group(db, row["id"])


@protect
def statistics(root, *, group=None, limit=None, offset=None):
    limit, offset = checked_page(limit, offset, None)
    with storage.database(root) as db:
        db.execute("BEGIN")
        if group is not None:
            identifier = resolve(db, group)["id"]
            source = (
                "(SELECT t.id AS type_id, t.name AS type_name, count(*) AS active_asset_count "
                "FROM assets a JOIN asset_types t ON t.id=a.type_id "
                "WHERE a.deleted_at IS NULL AND a.group_id=? GROUP BY t.id)"
            )
            rows, total = fetch_page(db, "*", source, [], (identifier,),
                                     "active_asset_count DESC, type_name, type_id", limit, offset)
            return {"group": _group(db, identifier),
                    **page_result([dict(row) for row in rows], total, limit, offset, {"group_id": identifier})}
        counts = db.execute(
            "SELECT count(*) AS total_active_assets, count(g.id) AS grouped_asset_count, "
            "count(*) - count(g.id) AS ungrouped_asset_count FROM assets a "
            "LEFT JOIN asset_groups g ON g.id=a.group_id AND g.deleted_at IS NULL WHERE a.deleted_at IS NULL",
        ).fetchone()
        rows, total = fetch_page(db, f"g.id, g.name, {_ACTIVE_COUNT}", "asset_groups g",
                                 ["g.deleted_at IS NULL"], (), "g.updated_at DESC, g.id", limit, offset)
        return {"total_active_groups": total, **dict(counts),
                **page_result([dict(row) for row in rows], total, limit, offset, {})}
