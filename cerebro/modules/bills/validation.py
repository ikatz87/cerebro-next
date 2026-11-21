"""Validate Bills inputs without binary floating-point conversions."""

from datetime import date, datetime, timezone
import re
from uuid import UUID

from cerebro.module_sdk import ModuleError

from .currencies import CURRENCY_PRECISION_V1


SCALE = 10_000
MAX_AMOUNT = 2**63 - 1
AMOUNT_KINDS = ("confirmed", "estimated", "unknown")
LIFECYCLE_STATES = ("active", "soft_deleted", "all")


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def identifier(value):
    try:
        if isinstance(value, str) and re.fullmatch(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", value):
            return str(UUID(value))
    except ValueError:
        pass
    raise ModuleError("Provide a full, hyphenated UUID.", "invalid_uuid")


def text_value(value, field, limit, *, allow_empty=False):
    if isinstance(value, str) and "\x00" not in value:
        try:
            value.encode("utf-8")
        except UnicodeError:
            pass
        else:
            normalized = value if allow_empty else value.strip()
            if len(normalized) <= limit and (normalized or allow_empty):
                return normalized
    raise ModuleError(f"Invalid {field}; use text of at most {limit} characters.", f"invalid_{field}")


def iso_date(value):
    if value is None:
        return None
    if isinstance(value, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        try:
            return date.fromisoformat(value).isoformat()
        except ValueError:
            pass
    raise ModuleError("Use a valid calendar date in YYYY-MM-DD format.", "invalid_date")


def amount_kind(value):
    if value not in AMOUNT_KINDS:
        raise ModuleError("Amount kind must be confirmed, estimated, or unknown.", "invalid_amount_kind")
    return value


def currency_code(value):
    if value is None:
        return None
    if isinstance(value, str) and re.fullmatch(r"[A-Za-z]{3}", value):
        code = value.upper()
        if code in CURRENCY_PRECISION_V1:
            return code
    raise ModuleError("Use a supported ISO 4217 currency code with defined minor units.", "invalid_currency")


def parse_amount(value, currency):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,15}(?:\.[0-9]+)?", value):
        raise ModuleError("Use a non-negative decimal amount in plain notation, with up to 15 whole digits.",
                          "invalid_amount")
    whole, _, fraction = value.partition(".")
    if len(fraction) > CURRENCY_PRECISION_V1[currency]:
        raise ModuleError(f"Amount exceeds the precision of {currency}.", "invalid_amount_precision")
    scaled = int(whole) * SCALE + int(fraction.ljust(4, "0"))
    if scaled > MAX_AMOUNT:
        raise ModuleError("Amount exceeds the maximum supported value.", "invalid_amount")
    return scaled


def format_amount(value, currency):
    whole, fraction = divmod(value, SCALE)
    precision = CURRENCY_PRECISION_V1[currency]
    if precision == 0:
        return str(whole)
    return f"{whole}.{fraction // (10 ** (4 - precision)):0{precision}d}"


def check_amount(amount, currency, kind):
    if kind == "unknown" and amount is not None:
        raise ModuleError("An unknown amount must be empty; clear the amount explicitly.", "invalid_amount_state")
    if kind != "unknown" and amount is None:
        raise ModuleError("Confirmed and estimated bills require an amount.", "invalid_amount_state")
    if amount is not None and currency is None:
        raise ModuleError("A currency must be provided for an amount.", "currency_required")
    if amount is not None and amount % (10 ** (4 - CURRENCY_PRECISION_V1[currency])):
        raise ModuleError(f"Amount exceeds the precision of {currency}.", "invalid_amount_precision")
