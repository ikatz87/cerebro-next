"""Asset operations backed by the workspace-local Assets database."""

import unicodedata
from uuid import UUID, uuid4

from cerebro.mutation import protect
from cerebro.module_sdk import ModuleError
from cerebro.modules.text_search import exact_text, tolerant_text

from . import groups, properties, storage
from .queries import checked_page, fetch_page, page_result
from .records import _later, _name, _timestamp, _uuid, write_entity


def _type(db, value):
    try:
        identifier = str(UUID(value))
    except (ValueError, TypeError, AttributeError):
        identifier = None
    row = (db.execute("SELECT * FROM asset_types WHERE id=?", (identifier,)).fetchone() if identifier else None)
    if row is None and isinstance(value, str):
        folded = unicodedata.normalize("NFC", value.strip()).casefold()
        row = next((item for item in db.execute("SELECT * FROM asset_types")
                    if item["name"].casefold() == folded), None)
    if row is None:
        raise ModuleError("Asset Type was not found. Create it with 'cerebro assets types create'.", "asset_type_not_found")
    return row


_ASSET_SOURCE = (
    "assets a JOIN asset_types t ON t.id=a.type_id "
    "LEFT JOIN asset_groups g ON g.id=a.group_id"
)
_ASSET_FULL = "a.*, t.name AS type_name, g.name AS group_name"


def _asset(db, value, include_deleted=False):
    identifier = _uuid(value)
    row = db.execute(f"SELECT {_ASSET_FULL} FROM {_ASSET_SOURCE} WHERE a.id=?", (identifier,)).fetchone()
    if row is None:
        raise ModuleError("Asset was not found.", "asset_not_found")
    if row["deleted_at"] is not None and not include_deleted:
        raise ModuleError("Asset is in Trash. Use --include-deleted or restore it.", "asset_deleted")
    return {**dict(row), "properties": properties.read_values(db, identifier)}


@protect
def create_type(root, name, description=None):
    name = _name(name, "Type name")
    if description is not None and (not isinstance(description, str)
                                    or any(0xD800 <= ord(char) <= 0xDFFF for char in description)):
        raise ModuleError("Description must be valid text.", "invalid_arguments")
    record = {"id": str(uuid4()), "name": name, "description": description.strip() or None if description is not None else None,
              "created_at": _timestamp()}
    with storage.database(root, write=True) as db:
        if any(row["name"].casefold() == name.casefold() for row in db.execute("SELECT name FROM asset_types")):
            raise ModuleError("An Asset Type with this name already exists.", "type_name_conflict")
        try:
            db.execute("INSERT INTO asset_types VALUES (:id,:name,:description,:created_at)", record)
        except Exception as exc:
            if "UNIQUE" in str(exc):
                raise ModuleError("An Asset Type with this name already exists.", "type_name_conflict") from exc
            raise
    return record


def list_types(root):
    with storage.database(root) as db:
        return [dict(row) for row in db.execute("SELECT * FROM asset_types ORDER BY name COLLATE NOCASE,id")]


def get_type(root, type_id):
    identifier = _uuid(type_id)
    with storage.database(root) as db:
        row = db.execute("SELECT * FROM asset_types WHERE id=?", (identifier,)).fetchone()
        if row is None:
            raise ModuleError("Asset Type was not found.", "asset_type_not_found")
        return dict(row)


@protect
def add_field(root, asset_type, name, data_type, description=None):
    name = properties.field_name(name)
    if data_type not in properties.DATA_TYPES:
        raise ModuleError("Field type must be text, integer, boolean, or date.", "invalid_field_type")
    if description is not None and not properties.valid_text(description):
        raise ModuleError("Field description must be valid text up to 4096 characters.", "invalid_arguments")
    with storage.database(root, write=True) as db:
        type_id = _type(db, asset_type)["id"]
        if name in properties.definitions(db, type_id):
            raise ModuleError(f"Custom field '{name}' already exists for this Asset Type.", "asset_field_conflict")
        record = {"id": str(uuid4()), "type_id": type_id, "name": name, "data_type": data_type,
                  "description": description, "created_at": _timestamp()}
        db.execute("INSERT INTO asset_fields VALUES (:id,:type_id,:name,:data_type,:description,:created_at)", record)
        return record


def list_fields(root, asset_type):
    with storage.database(root) as db:
        return list(properties.definitions(db, _type(db, asset_type)["id"]).values())


def get_field(root, asset_type, name):
    name = properties.field_name(name)
    with storage.database(root) as db:
        return properties.require_field(properties.definitions(db, _type(db, asset_type)["id"]), name)


@protect
def create_asset(root, name, asset_type, *, group=None, property_options=(), **fields):
    if any(value is not None and (not isinstance(value, str) or any(0xD800 <= ord(char) <= 0xDFFF for char in value))
           for value in fields.values()):
        raise ModuleError("Optional asset fields must be valid text.", "invalid_arguments")
    record = {
        key: value.strip() or None if (value := fields.get(key)) is not None else None
        for key in ("manufacturer", "model", "serial_number", "location", "description")
    }
    record.update(id=str(uuid4()), name=_name(name, "Asset name"), created_at=_timestamp())
    record["updated_at"] = record["created_at"]
    record["deleted_at"] = None
    with write_entity(root, record["id"]) as db:
        kind = _type(db, asset_type)
        record["type_id"] = kind["id"]
        record["group_id"] = groups.resolve(db, group)["id"] if group is not None else None
        settings, _ = properties.prepare_changes(db, kind["id"], property_options, ())
        db.execute(
            "INSERT INTO assets (id,name,type_id,group_id,manufacturer,model,serial_number,location,description,"
            "created_at,updated_at,deleted_at) VALUES (:id,:name,:type_id,:group_id,:manufacturer,:model,"
            ":serial_number,:location,:description,:created_at,:updated_at,:deleted_at)",
            record,
        )
        groups.touch(db, record["group_id"])
        properties.save_values(db, record["id"], kind["id"], settings, ())
        return _asset(db, record["id"])


def get_asset(root, asset_id, include_deleted=False):
    with storage.database(root) as db:
        db.execute("BEGIN")
        return _asset(db, asset_id, include_deleted)


def list_assets(root, *, query=None, name=None, asset_type=None, manufacturer=None, model=None, location=None,
                status="active", property_options=(), group=None, ungrouped=False,
                limit=None, offset=None, last=None, view="short"):
    limit, offset = checked_page(limit, offset, last, view)
    if status not in {"active", "soft_deleted", "all"}:
        raise ModuleError("Status must be active, soft_deleted, or all.", "invalid_arguments")
    if group is not None and ungrouped:
        raise ModuleError("--group cannot be combined with --ungrouped.", "invalid_arguments")
    fields = {"name": name, "manufacturer": manufacturer, "model": model, "location": location}
    clauses, params, filters = [], [], {"status": status}
    if status == "active":
        clauses.append("a.deleted_at IS NULL")
    elif status == "soft_deleted":
        clauses.append("a.deleted_at IS NOT NULL")
    for field, value in fields.items():
        if value is not None:
            if not isinstance(value, str) or any(0xD800 <= ord(char) <= 0xDFFF for char in value):
                raise ModuleError("Search filters must be valid text.", "invalid_arguments")
            filters[field] = value
            clauses.append(f"instr(assets_fold(a.{field}), ?) > 0")
            params.append(value.casefold())
    order = "a.updated_at DESC, a.id"
    if query is not None:
        if not isinstance(query, str) or not query.strip() or any(0xD800 <= ord(char) <= 0xDFFF for char in query):
            raise ModuleError("Search query must be non-empty valid text.", "invalid_arguments")
        term = exact_text(query)
        tolerant_term = tolerant_text(query)

        def search_rank(asset_name, serial):
            if serial == query or term in exact_text(asset_name):
                return 0
            if tolerant_term in tolerant_text(asset_name):
                return 1
            return None

        # Preserve the existing response key for the CLI query alias.
        filters.setdefault("name", query)
        clauses.append("assets_search_rank(a.name, a.serial_number) IS NOT NULL")
        order = "assets_search_rank(a.name, a.serial_number), " + order
    columns = {
        "short": "a.id, a.name",
        "standard": (
            "a.id, a.name, a.type_id, t.name AS type_name, a.group_id, g.name AS group_name, "
            "a.manufacturer, a.model, a.location, a.updated_at, a.deleted_at"
        ),
        "full": _ASSET_FULL,
    }[view]
    with storage.database(root) as db:
        db.execute("BEGIN")
        db.create_function("assets_fold", 1, lambda value: (value or "").casefold(), deterministic=True)
        if query is not None:
            db.create_function("assets_search_rank", 2, search_rank, deterministic=True)
        type_id = _type(db, asset_type)["id"] if asset_type is not None else None
        if type_id is not None:
            clauses.append("a.type_id=?")
            params.append(type_id)
            filters["type_id"] = type_id
        if group is not None:
            group_id = groups.resolve(db, group)["id"]
            clauses.append("a.group_id=?")
            params.append(group_id)
            filters["group_id"] = group_id
        if ungrouped:
            clauses.append("a.group_id IS NULL")
            filters["ungrouped"] = True
        for matches in properties.search_filters(db, type_id, property_options):
            pairs = ",".join("(?,?)" for _ in matches)
            clauses.append("EXISTS (SELECT 1 FROM asset_field_values v WHERE v.asset_id=a.id "
                           "AND (v.field_id,v.value) IN (VALUES " + pairs + "))")
            params.extend(item for match in matches for item in match)
        if property_options:
            filters["properties"] = list(property_options)
        source = _ASSET_SOURCE if view != "short" else "assets a"
        rows, count = fetch_page(db, columns, source, clauses, params, order, limit, offset)
        records = [dict(row) for row in rows]
        if view == "full":
            for record in records:
                record["properties"] = properties.read_values(db, record["id"])
    return page_result(records, count, limit, offset, filters)


@protect
def update_asset(root, asset_id, *, group=None, clear_group=False, property_options=(), clear_properties=(),
                 **changes):
    allowed = {"name", "asset_type", "manufacturer", "model", "serial_number", "location", "description"}
    if group is not None and clear_group:
        raise ModuleError("--group cannot be combined with --clear-group.", "invalid_arguments")
    if (not (changes or group is not None or clear_group or property_options or clear_properties)
            or not changes.keys() <= allowed):
        raise ModuleError("Provide one or more supported fields to update.", "invalid_arguments")
    with write_entity(root, asset_id) as db:
        current = _asset(db, asset_id)
        update = {}
        for key, value in changes.items():
            if key == "asset_type":
                update["type_id"] = _type(db, value)["id"]
            elif key == "name":
                update[key] = _name(value, "Asset name")
            else:
                if value is not None and (not isinstance(value, str) or any(0xD800 <= ord(char) <= 0xDFFF for char in value)):
                    raise ModuleError("Optional asset fields must be valid text.", "invalid_arguments")
                update[key] = value.strip() or None if value is not None else None
        if group is not None or clear_group:
            group_id = groups.resolve(db, group)["id"] if group is not None else None
            if group_id != current["group_id"]:
                update["group_id"] = group_id
        type_id = update.get("type_id", current["type_id"])
        if type_id != current["type_id"] and current["properties"]:
            raise ModuleError(
                "Clear all saved custom properties in a separate update before changing the Asset Type.",
                "asset_type_has_properties",
            )
        settings, clear = properties.prepare_changes(db, type_id, property_options, clear_properties)
        ids_to_clear = [field_id for name, field_id in clear.items() if name in current["properties"]]
        if not (update or settings or ids_to_clear):
            return current
        update["updated_at"] = _later(current["updated_at"])
        db.execute("UPDATE assets SET " + ",".join(f"{key}=:{key}" for key in update) + " WHERE id=:id",
                   {**update, "id": current["id"]})
        properties.save_values(db, current["id"], type_id, settings, ids_to_clear)
        if "group_id" in update:
            groups.touch(db, current["group_id"], update["group_id"])
        return _asset(db, current["id"])


@protect
def delete_asset(root, asset_id, expected_updated_at=None):
    with write_entity(root, asset_id) as db:
        current = _asset(db, asset_id, include_deleted=True)
        if current["deleted_at"] is not None:
            return current
        if expected_updated_at is not None and current["updated_at"] != expected_updated_at:
            raise ModuleError("Asset changed during confirmation; review it and retry.", "asset_changed")
        stamp = _later(current["updated_at"])
        db.execute("UPDATE assets SET deleted_at=?,updated_at=? WHERE id=?", (stamp, stamp, current["id"]))
        groups.touch(db, current["group_id"])
        return _asset(db, current["id"], include_deleted=True)


@protect
def restore_asset(root, asset_id):
    with write_entity(root, asset_id) as db:
        current = _asset(db, asset_id, include_deleted=True)
        if current["deleted_at"] is None:
            return current
        if current["group_id"] is not None:
            groups.resolve(db, current["group_id"], exact=True)
        db.execute("UPDATE assets SET deleted_at=NULL,updated_at=? WHERE id=?", (_later(current["updated_at"]), current["id"]))
        groups.touch(db, current["group_id"])
        return _asset(db, current["id"])


def skill(root):
    with storage.database(root):
        pass
    from .storage import read_skill
    return read_skill(root)
