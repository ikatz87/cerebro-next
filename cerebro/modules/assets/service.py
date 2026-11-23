"""Asset operations backed by the workspace-local Assets database."""

from datetime import datetime, timezone
import unicodedata
from uuid import UUID, uuid4

from cerebro.module_sdk import ModuleError

from . import storage


def _name(value, label):
    if not isinstance(value, str) or not value.strip() or any(0xD800 <= ord(char) <= 0xDFFF for char in value):
        raise ModuleError(f"{label} must be non-empty valid text.", "invalid_name")
    return unicodedata.normalize("NFC", value.strip())


def _uuid(value):
    try:
        return str(UUID(value))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ModuleError("A valid UUID is required.", "invalid_uuid") from exc


def _timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _later(previous):
    now = _timestamp()
    if now <= previous:
        from datetime import timedelta
        now = (datetime.fromisoformat(previous.replace("Z", "+00:00")) + timedelta(microseconds=1)).isoformat(
            timespec="microseconds").replace("+00:00", "Z")
    return now


def _type(db, value):
    try:
        identifier = str(UUID(value))
    except (ValueError, TypeError, AttributeError):
        identifier = None
    row = (db.execute("SELECT * FROM asset_types WHERE id=?", (identifier,)).fetchone() if identifier else None)
    if row is None and isinstance(value, str):
        folded = value.strip().casefold()
        row = next((item for item in db.execute("SELECT * FROM asset_types")
                    if item["name"].casefold() == folded), None)
    if row is None:
        raise ModuleError("Asset Type was not found. Create it with 'cerebro assets types create'.", "asset_type_not_found")
    return row


def _asset(db, value, include_deleted=False):
    identifier = _uuid(value)
    row = db.execute("SELECT a.*, t.name AS type_name FROM assets a JOIN asset_types t ON t.id=a.type_id WHERE a.id=?", (identifier,)).fetchone()
    if row is None:
        raise ModuleError("Asset was not found.", "asset_not_found")
    if row["deleted_at"] is not None and not include_deleted:
        raise ModuleError("Asset is in Trash. Use --include-deleted or restore it.", "asset_deleted")
    return dict(row)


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


def create_asset(root, name, asset_type, **fields):
    if any(value is not None and (not isinstance(value, str) or any(0xD800 <= ord(char) <= 0xDFFF for char in value))
           for value in fields.values()):
        raise ModuleError("Optional asset fields must be valid text.", "invalid_arguments")
    record = {key: (value.strip() or None if value is not None else None) for key, value in fields.items()}
    record.update(id=str(uuid4()), name=_name(name, "Asset name"), created_at=_timestamp())
    record["updated_at"] = record["created_at"]
    record["deleted_at"] = None
    with storage.database(root, write=True) as db:
        kind = _type(db, asset_type)
        record["type_id"] = kind["id"]
        db.execute("INSERT INTO assets (id,name,type_id,manufacturer,model,serial_number,location,description,created_at,updated_at,deleted_at) VALUES (:id,:name,:type_id,:manufacturer,:model,:serial_number,:location,:description,:created_at,:updated_at,:deleted_at)", record)
        return _asset(db, record["id"])


def get_asset(root, asset_id, include_deleted=False):
    with storage.database(root) as db:
        return _asset(db, asset_id, include_deleted)


def list_assets(root, *, name=None, asset_type=None, manufacturer=None, model=None, location=None, status="active"):
    if status not in {"active", "soft_deleted", "all"}:
        raise ModuleError("Status must be active, soft_deleted, or all.", "invalid_arguments")
    fields = {"name": name, "manufacturer": manufacturer, "model": model, "location": location}
    clauses, params, text_filters = [], [], {}
    if status == "active":
        clauses.append("a.deleted_at IS NULL")
    elif status == "soft_deleted":
        clauses.append("a.deleted_at IS NOT NULL")
    for field, value in fields.items():
        if value is not None:
            if not isinstance(value, str):
                raise ModuleError("Search filters must be text.", "invalid_arguments")
            text_filters[field] = value.casefold()
    with storage.database(root) as db:
        if asset_type is not None:
            kind = _type(db, asset_type)
            clauses.append("a.type_id=?")
            params.append(kind["id"])
        sql = "SELECT a.*,t.name AS type_name FROM assets a JOIN asset_types t ON t.id=a.type_id"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY a.created_at,a.id"
        records = [dict(row) for row in db.execute(sql, params)]
        return [record for record in records if all(
            term in (record[field] or "").casefold() for field, term in text_filters.items())]


def update_asset(root, asset_id, **changes):
    allowed = {"name", "asset_type", "manufacturer", "model", "serial_number", "location", "description"}
    if not changes or not changes.keys() <= allowed:
        raise ModuleError("Provide one or more supported fields to update.", "invalid_arguments")
    with storage.database(root, write=True) as db:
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
        update["updated_at"] = _later(current["updated_at"])
        db.execute("UPDATE assets SET " + ",".join(f"{key}=:{key}" for key in update) + " WHERE id=:id",
                   {**update, "id": current["id"]})
        return _asset(db, current["id"])


def delete_asset(root, asset_id, expected_updated_at=None):
    with storage.database(root, write=True) as db:
        current = _asset(db, asset_id, include_deleted=True)
        if current["deleted_at"] is not None:
            return current
        if expected_updated_at is not None and current["updated_at"] != expected_updated_at:
            raise ModuleError("Asset changed during confirmation; review it and retry.", "asset_changed")
        stamp = _later(current["updated_at"])
        db.execute("UPDATE assets SET deleted_at=?,updated_at=? WHERE id=?", (stamp, stamp, current["id"]))
        return _asset(db, current["id"], include_deleted=True)


def restore_asset(root, asset_id):
    with storage.database(root, write=True) as db:
        current = _asset(db, asset_id, include_deleted=True)
        if current["deleted_at"] is None:
            return current
        db.execute("UPDATE assets SET deleted_at=NULL,updated_at=? WHERE id=?", (_later(current["updated_at"]), current["id"]))
        return _asset(db, current["id"])


def skill(root):
    with storage.database(root):
        pass
    from .storage import read_skill
    return read_skill(root)
