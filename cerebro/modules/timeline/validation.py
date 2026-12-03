"""Timeline input validation; historical dates retain their original precision."""

from datetime import UTC, date, datetime, timedelta
import re
from uuid import UUID

from cerebro.module_sdk import ModuleError

KINDS = ("timeline", "branch", "event")
STATUSES = ("active", "paused", "completed", "cancelled")
TRAVERSAL_LIMIT = 10000


def invalid(message, code="invalid_arguments", *, field=None):
    raise ModuleError(message, code, details={"field": field} if field else None)


def text(value, maximum=200, *, nullable=False):
    if value is None and nullable:
        return None
    if (not isinstance(value, str) or not value.strip() or len(value) > maximum
            or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff]", value)):
        invalid(f"Supply nonempty valid text of at most {maximum} characters.")
    return value.strip()


def identifier(value, *, field=None):
    try:
        parsed = UUID(value)
        if parsed.version == 4 and str(parsed) == value:
            return value
    except (ValueError, TypeError, AttributeError):
        pass
    invalid(f"{field}: a canonical UUIDv4 is required." if field else "A canonical UUIDv4 is required.", "invalid_uuid", field=field)


def timestamp(previous=None):
    now = datetime.now(UTC)
    if previous is not None:
        now = max(now, datetime.fromisoformat(previous) + timedelta(microseconds=1))
    return now.isoformat(timespec="microseconds").replace("+00:00", "Z")


def historical(value, *, future=False, field=None):
    if value is None:
        return None
    try:
        if isinstance(value, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            parsed = date.fromisoformat(value)
            if not future and parsed > datetime.now(UTC).date():
                raise ValueError
            return parsed.isoformat()
        if isinstance(value, str) and re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-9]{2})", value
        ):
            parsed = datetime.fromisoformat(value).astimezone(UTC)
            if not future and parsed > datetime.now(UTC):
                raise ValueError
            return parsed.isoformat(timespec="microseconds").replace("+00:00", "Z")
    except (ValueError, OverflowError):
        pass
    invalid("Use a historical YYYY-MM-DD date or an ISO timestamp with timezone.", "invalid_timeline_date", field=field)


def page(limit, offset):
    if type(limit) is not int or not 1 <= limit <= 500 or type(offset) is not int or not 0 <= offset <= 1000000:
        invalid("Page size must be 1..500 and offset 0..1000000.", "invalid_pagination")


def boolean(value):
    if type(value) is not bool:
        invalid("Expected a boolean.")
    return value
