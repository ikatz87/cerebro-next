"""Resolve list selectors and expose authoritative records without storage keys."""

from cerebro.module_sdk import ModuleError
from cerebro.modules.bills.validation import format_amount

from . import validation as valid

LIST_FIELDS = ("id", "name", "type", "category", "description", "created_at", "updated_at", "deleted_at")
ITEM_FIELDS = (
    "id", "list_id", "name", "quantity", "unit", "category", "note", "brand", "target_price",
    "purchase_price", "currency", "url", "purchased_at", "created_at", "updated_at", "deleted_at",
)
TABLES = {"list": "lists", "item": "items"}


def resolve_list(db, selector):
    if not isinstance(selector, str):
        raise ModuleError("Provide a Shopping list UUID or name.", "invalid_arguments")
    if selector.startswith("id:"):
        return by_id(db, "list", valid.identifier(selector[3:]))
    explicit_name = selector.startswith("name:")
    name = valid.name(selector[5:] if explicit_name else selector)
    named = db.execute("SELECT * FROM lists WHERE name_key=? AND deleted_at IS NULL", (valid.fold(name),)).fetchone()
    identifier = None if explicit_name else valid.uuid_value(name)
    if identifier is not None:
        identified = db.execute("SELECT * FROM lists WHERE id=? AND deleted_at IS NULL", (identifier,)).fetchone()
        if identified is not None and named is not None and named["id"] != identifier:
            raise ModuleError("The selector matches a UUID and a different name. Use id:UUID or name:NAME.",
                              "ambiguous_list", details={"matches": [list_identity(identified), list_identity(named)]})
        if identified is not None:
            return dict(identified)
    if named is None:
        raise ModuleError("No active Shopping list matches the selector.", "shopping_list_not_found")
    return dict(named)


def by_id(db, kind, identifier, *, include_deleted=False):
    table = TABLES[kind]
    row = db.execute(f"SELECT * FROM {table} WHERE id=?", (identifier,)).fetchone()
    if row is None or (row["deleted_at"] is not None and not include_deleted):
        raise ModuleError(f"Shopping {kind} was not found.", f"shopping_{kind}_not_found")
    return dict(row)


def list_record(row):
    return {key: row[key] for key in LIST_FIELDS}


def list_identity(row):
    return {"id": row["id"], "name": row["name"]}


def item_fields(row, fields, *, omit_null=False):
    result = {}
    for key in fields:
        value = row[key]
        if value is None and omit_null:
            continue
        if value is not None and key == "quantity":
            value = valid.format_quantity(value)
        if value is not None and key in ("target_price", "purchase_price"):
            value = format_amount(value, row["currency"])
        result[key] = value
    return result


def item_record(row):
    return {**item_fields(row, ITEM_FIELDS), "status": "purchased" if row["purchased_at"] else "pending"}
