"""Normalize match keys and validate exact quantities and purchasing fields."""

from datetime import UTC, datetime
import re
from uuid import UUID

from cerebro.module_sdk import ModuleError
from cerebro.modules.bills.validation import check_amount, currency_code, parse_amount
from cerebro.modules.notes.validation import fold as fold, text, timestamp as timestamp
from cerebro.modules.web_url import validate_web_url

QUANTITY_SCALE = 1_000_000


def name(value):
    return text(value, "Name", 200)


def category(value):
    return optional_text(value, "Category", 100)


def optional_text(value, label, limit, *, multiline=False):
    return None if value is None else text(value, label, limit, multiline=multiline)


def list_type(value):
    if value not in ("shopping", "wishlist"):
        raise ModuleError("List type must be shopping or wishlist.", "invalid_arguments")
    return value


def uuid_value(value):
    if isinstance(value, str) and re.fullmatch(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", value):
        parsed = UUID(value)
        if parsed.version == 4:
            return str(parsed)
    return None


def identifier(value):
    parsed = uuid_value(value)
    if parsed is None:
        raise ModuleError("Provide a full hyphenated Shopping UUIDv4.", "invalid_uuid")
    return parsed


def quantity(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,12}(?:\.[0-9]{1,6})?", value):
        raise ModuleError("Use a positive decimal quantity with up to 12 whole and 6 fractional digits.",
                          "invalid_quantity")
    whole, _, fraction = value.partition(".")
    scaled = int(whole) * QUANTITY_SCALE + int(fraction.ljust(6, "0"))
    if scaled == 0:
        raise ModuleError("Quantity must be positive.", "invalid_quantity")
    return scaled


def format_quantity(value):
    whole, fraction = divmod(value, QUANTITY_SCALE)
    return f"{whole}.{fraction:06d}".rstrip("0") if fraction else whole


def url(value):
    return None if value is None else validate_web_url(text(value, "URL", 2048))


def money_fields(current, changes):
    """Validate the resulting currency and preserve the meaning of stored amounts."""
    currency = current.get("currency")
    explicit_currency = "currency" in changes
    if explicit_currency:
        currency = currency_code(changes.pop("currency"))
    amounts = {}
    for key in ("target_price", "purchase_price"):
        amount = current.get(key)
        if key in changes:
            value = changes.pop(key)
            if value is not None and currency is None:
                raise ModuleError("Provide --currency for a price.", "currency_required")
            amount = None if value is None else parse_amount(value, currency)
        elif amount is not None and currency != current["currency"]:
            raise ModuleError("Supply a replacement price or retain the stored currency.", "currency_conflict")
        if amount is not None:
            check_amount(amount, currency, "confirmed")
        amounts[key] = amount
    if all(amount is None for amount in amounts.values()):
        if explicit_currency and currency is not None:
            raise ModuleError("A currency requires a target or purchase price.", "price_required")
        currency = None
    return {**amounts, "currency": currency}


def purchase_time(value, now):
    if value is None:
        return now
    pattern = r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-9]{2})"
    try:
        if not re.fullmatch(pattern, value):
            raise ValueError
        if not value.endswith("Z") and int(value[-2:]) >= 60:
            raise ValueError
        normalized = datetime.fromisoformat(value).astimezone(UTC).isoformat(timespec="microseconds")
        normalized = normalized.replace("+00:00", "Z")
    except (TypeError, ValueError, OverflowError) as exc:
        raise ModuleError("Use an ISO 8601 purchase timestamp with seconds and a timezone offset.",
                          "invalid_purchase_time") from exc
    if normalized > now:
        raise ModuleError("Purchase time cannot be in the future.", "invalid_purchase_time")
    return normalized
