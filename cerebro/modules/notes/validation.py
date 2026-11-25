"""Validate note fields while preserving literal content."""

from datetime import UTC, date, datetime, timedelta
import re
import unicodedata
from uuid import UUID

from cerebro.module_sdk import ModuleError

TITLE_LIMIT = 200
CONTENT_LIMIT = 262_144
CATEGORY_LIMIT = 100
TAG_LIMIT = 64
MAX_TAGS = 32
QUERY_LIMIT = 256
_INVALID_INLINE = re.compile(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff]")
_INVALID_MULTILINE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff]")
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def text(value, label, limit, *, multiline=False):
    invalid = _INVALID_MULTILINE if multiline else _INVALID_INLINE
    if not isinstance(value, str) or len(value) > limit or invalid.search(value):
        raise ModuleError(f"{label} must be valid text of at most {limit} characters.", "invalid_arguments")
    if not value.strip():
        raise ModuleError(f"{label} must not be empty.", "invalid_arguments")
    return value if multiline else value.strip()


def fold(value):
    if value is None:
        return None
    if value.isascii():
        return value.lower()
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", value).casefold())


def title(value):
    return text(value, "Title", TITLE_LIMIT)


def content(value):
    return text(value, "Content", CONTENT_LIMIT, multiline=True)


def category(value):
    return None if value is None else text(value, "Category", CATEGORY_LIMIT)


def tags(values):
    if values is None:
        return []
    if not isinstance(values, (list, tuple)) or len(values) > MAX_TAGS:
        raise ModuleError(f"Supply up to {MAX_TAGS} tags.", "invalid_arguments")
    result = set()
    for value in values:
        tag = fold(text(value, "Tag", TAG_LIMIT))
        if "," in tag or len(tag) > TAG_LIMIT:
            raise ModuleError(f"Tags cannot contain commas and must fit within {TAG_LIMIT} characters.",
                              "invalid_arguments")
        result.add(tag)
    return sorted(result)


def pinned(value):
    if type(value) is not bool:
        raise ModuleError("Pinned must be a boolean.", "invalid_arguments")
    return value


def timestamp(previous=None):
    now = datetime.now(UTC)
    if previous is not None:
        now = max(now, datetime.fromisoformat(previous) + timedelta(microseconds=1))
    return now.isoformat(timespec="microseconds").replace("+00:00", "Z")


def utc_day(value, label):
    try:
        if isinstance(value, str) and _DATE.fullmatch(value):
            return date.fromisoformat(value).isoformat()
    except ValueError:
        pass
    raise ModuleError(f"{label} must be a valid UTC date in YYYY-MM-DD format.", "invalid_date")


def note_id(value, *, canonical=False):
    try:
        parsed = UUID(value)
        if parsed.version == 4 and (not canonical or str(parsed) == value):
            return str(parsed)
    except (AttributeError, TypeError, ValueError):
        pass
    if canonical:
        raise ValueError("Expected a canonical Note UUIDv4.")
    raise ModuleError("A valid Note UUIDv4 is required.", "invalid_uuid")
