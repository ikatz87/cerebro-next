"""Validation and persistence for Assets custom properties."""

from datetime import date
import re

from cerebro.module_sdk import ModuleError

DATA_TYPES = ("text", "integer", "boolean", "date")
_FIELD_NAME = re.compile(r"[a-z][a-z0-9_]{0,63}")
_BUILTIN_FIELDS = {
    "id", "name", "type", "type_id", "type_name", "asset_type", "manufacturer",
    "model", "serial_number", "location", "description", "created_at", "updated_at",
    "deleted_at", "properties", "status",
}


def field_name(name):
    if not isinstance(name, str) or not _FIELD_NAME.fullmatch(name) or name in _BUILTIN_FIELDS:
        raise ModuleError(
            "Use an unreserved field name with 1–64 lowercase ASCII letters, digits, or underscores, "
            "starting with a letter.", "invalid_field_name",
        )
    return name


def valid_text(value):
    return (isinstance(value, str) and len(value) <= 4096 and "\x00" not in value
            and not any(0xD800 <= ord(char) <= 0xDFFF for char in value))


def encode(field, value):
    """Validate a CLI value and return its canonical SQLite representation."""
    kind = field["data_type"]
    if kind == "text" and valid_text(value):
        return value
    if kind == "integer" and re.fullmatch(r"[+-]?[0-9]{1,19}", value):
        number = int(value)
        if -(2**63) <= number < 2**63:
            return str(number)
    if kind == "boolean" and value in ("true", "false"):
        return value
    if kind == "date" and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        try:
            return date.fromisoformat(value).isoformat()
        except ValueError:
            pass
    expected = {
        "text": "Unicode text up to 4096 characters without NUL",
        "integer": "a signed 64-bit decimal integer (up to 19 digits)",
        "boolean": "true or false",
        "date": "a valid calendar date in YYYY-MM-DD format",
    }
    raise ModuleError(f"Property '{field['name']}' must be {expected[kind]}.", "invalid_property_value")


def assignments(options):
    result = {}
    for option in options:
        name, separator, value = option.partition("=")
        if not separator:
            raise ModuleError("Use --property NAME=VALUE.", "invalid_arguments")
        field_name(name)
        if name in result:
            raise ModuleError(f"Property '{name}' was supplied more than once.", "invalid_arguments")
        result[name] = value
    return result


def require_field(fields, name):
    if name not in fields:
        raise ModuleError(f"Custom field '{name}' was not found for the selected Asset Type(s).", "asset_field_not_found")
    return fields[name]


def definitions(db, type_id):
    return {row["name"]: dict(row) for row in db.execute(
        "SELECT * FROM asset_fields WHERE type_id=? ORDER BY name", (type_id,),
    )}


def decode(kind, value):
    if kind == "integer":
        return int(value)
    if kind == "boolean":
        return value == "true"
    return value


def read_values(db, asset_id):
    rows = db.execute(
        "SELECT f.name,f.data_type,v.value FROM asset_field_values v "
        "JOIN asset_fields f ON f.id=v.field_id WHERE v.asset_id=? ORDER BY f.name", (asset_id,),
    )
    return {name: decode(kind, value) for name, kind, value in rows}


def prepare_changes(db, type_id, options, clear):
    values = assignments(options)
    names_to_clear = list(dict.fromkeys(field_name(name) for name in clear))
    for name in names_to_clear:
        if name in values:
            raise ModuleError(f"Cannot set and clear '{name}' in the same update.", "invalid_arguments")
    fields = definitions(db, type_id) if values or names_to_clear else {}
    settings = []
    for name, value in values.items():
        field = require_field(fields, name)
        settings.append((field["id"], encode(field, value)))
    return settings, {name: require_field(fields, name)["id"] for name in names_to_clear}


def save_values(db, asset_id, type_id, settings, clear):
    db.executemany(
        "INSERT INTO asset_field_values(asset_id,field_id,type_id,value) VALUES (?,?,?,?) "
        "ON CONFLICT(asset_id,field_id) DO UPDATE SET value=excluded.value",
        [(asset_id, field_id, type_id, value) for field_id, value in settings],
    )
    db.executemany(
        "DELETE FROM asset_field_values WHERE asset_id=? AND field_id=?",
        [(asset_id, field_id) for field_id in clear],
    )


def search_filters(db, type_id, options):
    """Resolve each filter against matching definitions and canonicalize per type."""
    filters = []
    for name, value in assignments(options).items():
        if type_id is None:
            fields = list(db.execute("SELECT * FROM asset_fields WHERE name=?", (name,)))
        else:
            fields = list(db.execute(
                "SELECT * FROM asset_fields WHERE type_id=? AND name=?", (type_id, name),
            ))
        if not fields:
            require_field({}, name)
        matching = []
        invalid = None
        for field in fields:
            try:
                matching.append((field["id"], encode(field, value)))
            except ModuleError as exc:
                invalid = exc
        if not matching:
            raise invalid
        filters.append(matching)
    return filters
