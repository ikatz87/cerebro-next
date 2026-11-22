"""Immutable identity of a keyed payment creation request."""

import json
import re

from cerebro.module_sdk import ModuleError

from . import validation as validate
from .currencies import CURRENCY_PRECISION_V1
from .migrations import (
    IDEMPOTENCY_KEY_LIMIT, IDEMPOTENCY_KEY_PATTERN, PAYMENT_CHANNELS_V4, PAYMENT_METHODS_V4, PAYMENT_REFERENCE_LIMIT,
)


REQUEST_FIELDS = ("amount", "currency", "bill_id", "payment_date", "note", "method", "channel", "reference")


def valid_key(key):
    return isinstance(key, str) and bool(re.fullmatch(f"{IDEMPOTENCY_KEY_PATTERN}{{1,{IDEMPOTENCY_KEY_LIMIT}}}", key))


def encode_request(fields):
    return json.dumps(fields, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def decode_request(source):
    """Accept only canonical, valid creation parameters, independent of current bill state."""
    try:
        fields = json.loads(source)
        if not isinstance(fields, dict) or set(fields) != set(REQUEST_FIELDS):
            return None
        amount, currency = fields["amount"], fields["currency"]
        precision = CURRENCY_PRECISION_V1[currency]
        if (type(amount) is not int or not 0 < amount <= validate.MAX_AMOUNT or amount % 10**(4 - precision)
                or validate.identifier(fields["bill_id"]) != fields["bill_id"]
                or validate.iso_date(fields["payment_date"]) is None
                or fields["method"] not in (None, *PAYMENT_METHODS_V4)
                or fields["channel"] not in (None, *PAYMENT_CHANNELS_V4)):
            return None
        note, reference = fields["note"], fields["reference"]
        if note is not None and not validate.text_value(note, "note", 10000, allow_empty=True):
            return None
        if reference is not None and validate.text_value(reference, "reference", PAYMENT_REFERENCE_LIMIT) != reference:
            return None
        return fields if encode_request(fields) == source else None
    except (ValueError, TypeError, KeyError, RecursionError, ModuleError):
        return None


def stored_request(payment):
    original = decode_request(payment["idempotency_request"])
    # V5's immutable details and metadata triggers protect every request field.
    # Lifecycle timestamps and parent bill state never determine request identity.
    if original is None or any(original[field] != payment[field] for field in REQUEST_FIELDS):
        return None
    return original
