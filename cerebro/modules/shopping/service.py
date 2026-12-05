"""Commit Shopping lifecycle changes before synchronizing Graph."""

from contextlib import contextmanager
from uuid import uuid4

from cerebro.core.profiles import GraphPartialCommitError
from cerebro.mutation import protect
from cerebro.module_sdk import Graph, ModuleError, workspace

from . import validation as valid
from .records import TABLES, by_id, item_fields, item_record, list_identity, list_record, resolve_list
from .storage import database, graph_available

_LIST_VALIDATORS = {
    "name": valid.name,
    "category": valid.category,
    "description": lambda value: valid.optional_text(value, "Description", 16_384, multiline=True),
}
_ITEM_VALIDATORS = {
    "name": valid.name,
    "quantity": valid.quantity,
    "unit": lambda value: valid.optional_text(value, "Unit", 64),
    "category": valid.category,
    "note": lambda value: valid.optional_text(value, "Note", 16_384, multiline=True),
    "brand": lambda value: valid.optional_text(value, "Brand", 200),
    "url": valid.url,
}


@contextmanager
def _write(root, kind):
    with workspace(root) as canonical:
        result = {}
        with database(canonical, write=True) as db:
            yield db, result
        if result.get("changed", True):
            try:
                if not graph_available(canonical):
                    raise ModuleError("Graph storage is absent.", "graph_not_initialized")
                Graph(canonical).sync("shopping")
            except Exception as exc:
                raise GraphPartialCommitError(
                    "The Shopping change committed. Recover Graph storage if missing, then run cerebro graph sync. "
                    "Verify the record before retrying the write.",
                    "graph_sync_pending", details={"committed": True, kind: result, "id": result["id"]},
                ) from exc


def _insert(db, table, values):
    columns = ", ".join(values)
    parameters = ", ".join(f":{field}" for field in values)
    db.execute(f"INSERT INTO {table} ({columns}) VALUES ({parameters})", values)


def _save(db, kind, current, changes, result):
    effective = {field: value for field, value in changes.items() if current[field] != value}
    if effective:
        effective.setdefault("updated_at", valid.timestamp(current["updated_at"]))
        assignments = ", ".join(f"{field}=:{field}" for field in effective)
        db.execute(f"UPDATE {TABLES[kind]} SET {assignments} WHERE id=:id", {**effective, "id": current["id"]})
    fields = {**current, **effective}
    result.update(list_record(fields) if kind == "list" else item_record(fields), changed=bool(effective))


def _new_fields():
    now = valid.timestamp()
    return {"id": str(uuid4()), "created_at": now, "updated_at": now, "deleted_at": None}


def _check_list_name(db, name_key, own_id):
    row = db.execute(
        "SELECT id, name FROM lists WHERE name_key=? AND id<>? AND deleted_at IS NULL", (name_key, own_id),
    ).fetchone()
    if row is not None:
        raise ModuleError("An active Shopping list already uses this name.", "duplicate_list",
                          details={"existing_list": list_identity(row)})


def _check_item_identity(db, fields, shopping_list):
    row = db.execute(
        """SELECT id, name, quantity, unit FROM items
           WHERE list_id=? AND name_key=? AND brand_key=? AND unit_key=? AND id<>?
           AND deleted_at IS NULL AND purchased_at IS NULL""",
        (fields["list_id"], fields["name_key"], fields["brand_key"], fields["unit_key"], fields["id"]),
    ).fetchone()
    if row is not None:
        raise ModuleError(
            "An equivalent pending item already exists. Use shopping edit to replace its quantity.", "duplicate_item",
            details={"existing_item": {**item_fields(row, ("id", "name", "quantity", "unit")),
                                       "list": list_identity(shopping_list)}},
        )


@protect
def create_list(root, *, name, list_type="shopping", category=None, description=None):
    fields = {"name": name, "category": category, "description": description}
    values = {key: _LIST_VALIDATORS[key](value) for key, value in fields.items()}
    values.update(_new_fields(), type=valid.list_type(list_type), name_key=valid.fold(values["name"]))
    with _write(root, "list") as (db, result):
        _check_list_name(db, values["name_key"], values["id"])
        _insert(db, "lists", values)
        result.update(list_record(values))
    return result


@protect
def update_list(root, selector, **changes):
    if not changes or not changes.keys() <= _LIST_VALIDATORS.keys():
        raise ModuleError("Provide a supported list field to update.", "invalid_arguments")
    values = {key: _LIST_VALIDATORS[key](value) for key, value in changes.items()}
    with _write(root, "list") as (db, result):
        current = resolve_list(db, selector)
        if "name" in values:
            values["name_key"] = valid.fold(values["name"])
            _check_list_name(db, values["name_key"], current["id"])
        _save(db, "list", current, values, result)
    return result


def _item_changes(current, changes):
    values = valid.money_fields(current, changes)
    values.update({key: _ITEM_VALIDATORS[key](value) for key, value in changes.items()})
    for field in ("name", "brand", "unit"):
        if field in values:
            values[f"{field}_key"] = valid.fold(values[field]) or ""
    return values


@protect
def add_item(root, selector, *, name, quantity="1", unit=None, category=None, note=None, brand=None,
             target_price=None, currency=None, url=None):
    changes = {"name": name, "quantity": quantity, "unit": unit, "category": category, "note": note, "brand": brand,
               "target_price": target_price, "currency": currency, "url": url}
    values = {**_new_fields(), **_item_changes({}, changes), "purchased_at": None}
    with _write(root, "item") as (db, result):
        shopping_list = resolve_list(db, selector)
        values["list_id"] = shopping_list["id"]
        _check_item_identity(db, values, shopping_list)
        _insert(db, "items", values)
        result.update(item_record(values))
    return result


def _require_pending(item, *, buying=False):
    if item["purchased_at"] is not None:
        raise ModuleError(
            "This item is already purchased." if buying else "This operation requires a pending item.",
            "already_purchased" if buying else "item_not_pending", details={"item": item_record(item)},
        )


@protect
def edit_item(root, item_id, **changes):
    if not changes or not changes.keys() <= (_ITEM_VALIDATORS.keys() | {"target_price", "currency"}):
        raise ModuleError("Provide a supported pending item field to edit.", "invalid_arguments")
    identifier = valid.identifier(item_id)
    with _write(root, "item") as (db, result):
        current = by_id(db, "item", identifier)
        shopping_list = by_id(db, "list", current["list_id"])
        _require_pending(current)
        values = _item_changes(current, changes)
        _check_item_identity(db, {**current, **values}, shopping_list)
        _save(db, "item", current, values, result)
    return result


@protect
def buy_item(root, selector, item_id, *, price=None, currency=None, purchased_at=None):
    identifier = valid.identifier(item_id)
    with _write(root, "item") as (db, result):
        shopping_list = resolve_list(db, selector)
        current = by_id(db, "item", identifier)
        if current["list_id"] != shopping_list["id"]:
            raise ModuleError("The item does not belong to the selected list.", "item_list_mismatch")
        _require_pending(current, buying=True)
        if price is None and currency is not None:
            raise ModuleError("Use --currency with --price.", "price_required")
        changes = {"purchase_price": price}
        if currency is not None:
            changes["currency"] = currency
        amounts = valid.money_fields(current, changes)
        actual_time = valid.purchase_time(purchased_at, valid.timestamp())
        _save(db, "item", current, {**amounts, "purchased_at": actual_time}, result)
    return result


def trash_preview(root, record_id, *, kind, include_deleted):
    with database(root) as db:
        current = by_id(db, kind, valid.identifier(record_id), include_deleted=include_deleted)
        if kind == "item":
            by_id(db, "list", current["list_id"])
            _require_pending(current)
        return current


@protect
def change_trash(root, record_id, *, kind, delete, expected_updated_at=None):
    identifier = valid.identifier(record_id)
    with _write(root, kind) as (db, result):
        current = by_id(db, kind, identifier, include_deleted=True)
        if kind == "item":
            shopping_list = by_id(db, "list", current["list_id"])
            _require_pending(current)
        changes = {}
        if delete != (current["deleted_at"] is not None):
            if expected_updated_at is not None and current["updated_at"] != expected_updated_at:
                raise ModuleError("The record changed during confirmation. Review it and retry.", "shopping_record_changed")
            stamp = valid.timestamp(current["updated_at"])
            changes = {"updated_at": stamp, "deleted_at": stamp if delete else None}
            if kind == "list":
                changes["lifecycle_at"] = stamp
                if not delete:
                    _check_list_name(db, current["name_key"], identifier)
            elif not delete:
                _check_item_identity(db, current, shopping_list)
        _save(db, kind, current, changes, result)
    return result
