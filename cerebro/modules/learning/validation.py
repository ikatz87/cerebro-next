"""Shared Learning input validation and pagination contracts."""

from datetime import datetime, timezone
import re
import unicodedata

from cerebro.module_sdk import ModuleError


SQLITE_MAX_INTEGER = 2**63 - 1
ISO_TIMESTAMP = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]{1,6})?)?"
    r"(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)


def normalize_timestamp(value):
    """Normalize an ISO timestamp with an explicit offset for lexical UTC ordering."""
    if not isinstance(value, str) or not ISO_TIMESTAMP.fullmatch(value):
        raise ValueError("Expected an ISO timestamp with an explicit offset")
    return datetime.fromisoformat(value).astimezone(timezone.utc).isoformat(timespec="microseconds")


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
    return name, normalized_text_key(name)


def normalized_text_key(value):
    """Build a Unicode caseless key with canonical forms and collapsed whitespace."""
    normalized = unicodedata.normalize("NFC", " ".join(value.split()))
    return unicodedata.normalize("NFC", normalized.casefold())


def validate_page(limit, offset):
    if (type(limit) is not int or not 1 <= limit <= 200
            or type(offset) is not int or not 0 <= offset <= SQLITE_MAX_INTEGER):
        raise ModuleError("Expected a limit from 1 to 200 and a nonnegative SQLite integer offset.", "invalid_pagination")


def page(rows, limit, offset):
    return {"items": rows[:limit], "limit": limit, "offset": offset,
            "next_offset": offset + limit if len(rows) > limit else None}
