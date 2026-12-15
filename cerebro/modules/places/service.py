"""Manage Place identities and deliver their authoritative lifecycle to Graph."""

from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
import math
import unicodedata
from uuid import UUID, uuid4

from cerebro.core.access import require_module, require_write
from cerebro.mutation import protect
from cerebro.module_sdk import Graph, ModuleError

from .storage import transaction

TEXT_FIELDS = ("name", "address", "city", "description", "notes")
COORDINATES = ("latitude", "longitude")


def _fold(text):
    return unicodedata.normalize("NFC", text.casefold()) if text is not None else None


def _text(value):
    if not isinstance(value, str) or not value.strip() or any(
            char == "\x00" or unicodedata.category(char) == "Cs" for char in value):
        raise ModuleError("Supply nonempty valid text.", "invalid_arguments")
    return value.strip()


def _fields(fields):
    if fields.keys() - {*TEXT_FIELDS, *COORDINATES}:
        raise ModuleError("Unknown Place field.", "invalid_arguments")
    normalized = dict(fields)
    for field in fields.keys() & set(TEXT_FIELDS):
        if field == "name" or fields[field] is not None:
            normalized[field] = _text(fields[field])
    if fields.keys() & set(COORDINATES):
        if not set(COORDINATES) <= fields.keys() or (fields["latitude"] is None) != (fields["longitude"] is None):
            raise ModuleError("Supply or clear latitude and longitude together.", "invalid_coordinates")
        for key, bound in zip(COORDINATES, (90, 180)):
            n = fields[key]
            if n is not None and (type(n) not in (int, float) or not -bound <= n <= bound or not math.isfinite(n)):
                raise ModuleError("Latitude must be within ±90 and longitude within ±180.", "invalid_coordinates")
    return normalized


def _stamp(previous=None):
    now = datetime.now(UTC)
    if previous:
        now = max(now, datetime.fromisoformat(previous) + timedelta(microseconds=1))
    return now.isoformat(timespec="microseconds").replace("+00:00", "Z")


def _record(row):
    return {**dict(row), "entity_ref": f"places:place:{row['id']}"}


def _get(db, identifier, *, include_deleted=False):
    try:
        if str(UUID(identifier)) != identifier:
            raise ValueError
    except (ValueError, TypeError, AttributeError) as exc:
        raise ModuleError("Supply a canonical Place UUID.", "invalid_uuid") from exc
    row = db.execute("SELECT * FROM places WHERE id=?", (identifier,)).fetchone()
    if row is None:
        raise ModuleError("Place was not found in this workspace.", "place_not_found")
    if row["deleted_at"] and not include_deleted:
        raise ModuleError("Place is in Trash.", "place_deleted")
    return _record(row)


def deliver(root, identifier):
    try:
        Graph(root).sync("places")
    except Exception as exc:
        raise ModuleError("Place write committed. Inspect the ID and run cerebro graph sync.",
                          "graph_sync_pending", details={"id": identifier, "committed": True}) from exc


@protect
def create_place(root, *, name, **fields):
    require_module("places")
    require_write()
    data = dict.fromkeys((*TEXT_FIELDS, *COORDINATES)) | _fields({"name": name, **fields})
    identifier = str(uuid4())
    with transaction(root, write=True) as db:
        db.execute("INSERT INTO places VALUES (:id,:name,:address,:city,:latitude,:longitude,:description,"
                   ":notes,:stamp,:stamp,NULL)", data | {"id": identifier, "stamp": _stamp()})
        record = _get(db, identifier)
    deliver(root, identifier)
    return record


def get_place(root, identifier, *, include_deleted=False):
    require_module("places")
    with transaction(root) as db:
        return _get(db, identifier, include_deleted=include_deleted)


@contextmanager
def _write_and_deliver(root, identifier):
    with transaction(root, write=True) as db:
        yield db
        pending = db.execute("SELECT 1 FROM graph_outbox WHERE entity_uid=?", (identifier,)).fetchone()
    if pending:
        deliver(root, identifier)


@protect
def update_place(root, identifier, **fields):
    require_module("places")
    require_write()
    fields = _fields(fields)
    with _write_and_deliver(root, identifier) as db:
        record = _get(db, identifier)
        if all(record[k] == v for k, v in fields.items()):
            return record
        fields["updated_at"] = _stamp(record["updated_at"])
        columns = ", ".join(f"{key}=?" for key in fields)
        db.execute(f"UPDATE places SET {columns} WHERE id=?", (*fields.values(), identifier))
        return _get(db, identifier)


@protect
def set_deleted(root, identifier, *, deleted, expected_updated_at=None):
    require_module("places")
    require_write()
    with _write_and_deliver(root, identifier) as db:
        record = _get(db, identifier, include_deleted=True)
        if bool(record["deleted_at"]) == deleted:
            return record
        if expected_updated_at is not None and expected_updated_at != record["updated_at"]:
            raise ModuleError("Place changed. Review it again.", "place_changed")
        stamp = _stamp(record["updated_at"])
        db.execute("UPDATE places SET updated_at=?,deleted_at=? WHERE id=?", (stamp, stamp if deleted else None, identifier))
        return _get(db, identifier, include_deleted=True)


def list_places(root, *, query=None, name=None, address=None, city=None, include_deleted=False, limit=50, offset=0):
    require_module("places")
    if type(limit) is not int or not 1 <= limit <= 500 or type(offset) is not int or not 0 <= offset < 2**63:
        raise ModuleError("Limit must be 1..500; offset must be a nonnegative SQLite integer.", "invalid_pagination")
    clauses = [] if include_deleted else ["deleted_at IS NULL"]
    values = []
    for key, value in (("name", name), ("address", address), ("city", city)):
        if value is not None:
            clauses.append(f"instr(fold({key}), ?) > 0")
            values.append(_fold(_text(value)))
    if query is not None:
        clauses.append("(" + " OR ".join(f"instr(fold({key}), ?) > 0" for key in ("name", "city", "address")) + ")")
        values.extend([_fold(_text(query))] * 3)
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    with transaction(root) as db:
        db.create_function("fold", 1, _fold, deterministic=True)
        total = db.execute("SELECT count(*) FROM places" + where, values).fetchone()[0]
        rows = db.execute("SELECT * FROM places" + where + " ORDER BY name, id LIMIT ? OFFSET ?", (*values, limit, offset))
        items = [_record(row) for row in rows]
    return {"items": items, "total": total, "offset": offset, "limit": limit, "truncated": offset + len(items) < total}
