"""Shared Learning text normalization and pagination contracts."""

import unicodedata

from cerebro.module_sdk import ModuleError


SQLITE_MAX_INTEGER = 2**63 - 1


def validate_text(value, field, maximum, *, entity, multiline=False):
    if (not isinstance(value, str) or len(value) > maximum
            or any(unicodedata.category(char) in {"Cc", "Cs"} and (not multiline or char not in "\n\t")
                   for char in value)):
        raise ModuleError(f"Invalid {field}; expected at most {maximum} characters.", f"invalid_{entity}")
    return value.strip()


def normalize_name(value, *, entity):
    name = validate_text(value, "name", 200, entity=entity)
    if not name:
        raise ModuleError(f"{entity.replace('_', ' ').capitalize()} name cannot be empty.", f"invalid_{entity}")
    normalized = unicodedata.normalize("NFC", " ".join(name.split()))
    key = unicodedata.normalize("NFC", normalized.casefold())
    return name, key


def validate_page(limit, offset):
    if (type(limit) is not int or not 1 <= limit <= 200
            or type(offset) is not int or not 0 <= offset <= SQLITE_MAX_INTEGER):
        raise ModuleError("Expected a limit from 1 to 200 and a nonnegative SQLite integer offset.", "invalid_pagination")


def page(rows, limit, offset):
    return {"items": rows[:limit], "limit": limit, "offset": offset,
            "next_offset": offset + limit if len(rows) > limit else None}
