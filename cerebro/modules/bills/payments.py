"""Record and reconcile payment evidence within the Bills transaction."""

from uuid import uuid4

from cerebro.mutation import before_change, protect
from cerebro.module_sdk import ModuleError

from . import service, validation as validate
from .migrations import PAYMENT_CHANNELS_V4, PAYMENT_METHODS_V4, PAYMENT_REFERENCE_LIMIT
from .payment_identity import encode_request, stored_request, valid_key


def _payment(row):
    row = dict(row)
    row.pop("idempotency_request", None)
    if row.get("idempotency_key") is None:
        row.pop("idempotency_key", None)
    row["amount"] = validate.format_amount(row["amount"], row["currency"])
    return row


def _replay(payment, request, amount):
    original = stored_request(payment)
    if original is None:
        raise ModuleError("The stored payment request identity is invalid.", "bills_integrity_error")
    details = {"payment_id": payment["id"], "idempotency_key": payment["idempotency_key"]}
    try:
        currency = original["currency"]
        same_request = {**request, "currency": currency, "amount": validate.parse_amount(amount, currency)} == original
    except ModuleError:
        same_request = False
    if not same_request:
        raise ModuleError("The idempotency key already identifies a different request.", "idempotency_conflict",
                          details=details)
    if payment["deleted_at"] is not None:
        raise ModuleError("The payment from this request is inactive.", "payment_inactive",
                          details={**details, "deleted_at": payment["deleted_at"]})
    return {**_payment(payment), "replayed": True}


@protect
def add_payment(root, bill_id, *, amount, payment_date, note=None, method=None, channel=None, reference=None,
                idempotency_key=None):
    bill_id = validate.identifier(bill_id)
    payment_date = validate.iso_date(payment_date)
    if payment_date is None:
        raise ModuleError("A payment date is required.", "invalid_date")
    if note is not None:
        note = validate.text_value(note, "note", 10000, allow_empty=True) or None
    for field, value, choices in (("method", method, PAYMENT_METHODS_V4), ("channel", channel, PAYMENT_CHANNELS_V4)):
        if value is not None and value not in choices:
            raise ModuleError(f"Payment {field} must be one of: {', '.join(choices)}.", f"invalid_{field}")
    if reference is not None:
        reference = validate.text_value(reference, "reference", PAYMENT_REFERENCE_LIMIT)
    if idempotency_key is not None and not valid_key(idempotency_key):
        raise ModuleError("Use 1–128 ASCII letters, digits, periods, underscores, colons or hyphens.",
                          "invalid_idempotency_key")
    has_metadata = any(value is not None for value in (method, channel, reference))
    with service._records(root, write=True) as db:
        request = dict(bill_id=bill_id, payment_date=payment_date, note=note, method=method, channel=channel,
                       reference=reference)
        if idempotency_key is not None:
            previous = db.execute("SELECT * FROM payments WHERE idempotency_key=?", (idempotency_key,)).fetchone()
            if previous is not None:
                return _replay(previous, request, amount)
        bill = service._row(db, "bills", bill_id)
        service._require_active(bill, "bill")
        currency = bill["currency"]
        if currency is None:
            raise ModuleError("Set the bill's currency before recording a payment.", "currency_required")
        amount = validate.parse_amount(amount, currency)
        if amount == 0:
            raise ModuleError("Payment amount must be positive.", "invalid_amount")
        original = None
        if idempotency_key is None:
            # Legacy duplicate protection also considers payments created with a key.
            duplicate = db.execute(
                "SELECT id, deleted_at FROM payments WHERE bill_id=? AND currency=? AND amount=? AND payment_date=? "
                "AND (coalesce(note, '')=? OR ? OR method IS NOT NULL OR channel IS NOT NULL OR reference IS NOT NULL) "
                "ORDER BY (coalesce(note, '')=?) DESC, created_at, id LIMIT 1",
                (bill_id, currency, amount, payment_date, note or "", has_metadata, note or ""),
            ).fetchone()
            if duplicate is not None:
                raise ModuleError("A payment with these details already exists.", "duplicate_payment",
                                  details={"payment_id": duplicate["id"], "deleted_at": duplicate["deleted_at"]})
        else:
            original = encode_request({**request, "amount": amount, "currency": currency})
        if bill["amount_kind"] == "confirmed":
            service._check_payment_capacity(bill, service._active_payment_total(db, bill_id) + amount)
        payment_id, now = str(uuid4()), validate.utc_now()
        db.execute(
            "INSERT INTO payments (id, bill_id, amount, currency, payment_date, note, created_at, updated_at, "
            "method, channel, reference, idempotency_key, idempotency_request) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (payment_id, bill_id, amount, currency, payment_date, note, now, now, method, channel, reference,
             idempotency_key, original),
        )
        result = _payment(service._row(db, "payments", payment_id))
        if idempotency_key is not None:
            result["replayed"] = False
        return result


def list_payments(root, bill_id, *, status="active"):
    bill_id = validate.identifier(bill_id)
    clause = " AND ".join(["bill_id=?", *service._lifecycle_filter(status)])
    with service._records(root) as db:
        service._row(db, "bills", bill_id)
        rows = db.execute(f"SELECT * FROM payments WHERE {clause} ORDER BY payment_date, created_at, id", (bill_id,))
        return {"items": [_payment(row) for row in rows]}


def payment_summary(root, bill_id):
    bill_id = validate.identifier(bill_id)
    with service._records(root) as db:
        bill = service._row(db, "bills", bill_id)
        currency, amount, kind = bill["currency"], bill["amount"], bill["amount_kind"]
        total = service._active_payment_total(db, bill_id)
        remaining, status = None, None
        if kind == "confirmed":
            service._check_payment_capacity(bill, total)
            remaining = validate.format_amount(amount - total, currency)
            status = "unpaid" if total == 0 else "paid" if total == amount else "partially_paid"
        return {
            "bill_id": bill_id, "currency": currency, "amount_kind": kind,
            "bill_amount": validate.format_amount(amount, currency) if amount is not None else None,
            "total_paid": validate.format_amount(total, currency) if currency is not None else None,
            "remaining_amount": remaining, "payment_status": status,
        }


def get_payment(root, payment_id):
    with service._records(root) as db:
        return _payment(service._row(db, "payments", validate.identifier(payment_id)))


@protect
def change_payment_lifecycle(root, payment_id, *, deleted, expected_updated_at=None):
    payment_id = validate.identifier(payment_id)
    with service._records(root, write=True) as db:
        payment = service._row(db, "payments", payment_id)
        if (payment["deleted_at"] is not None) == deleted:
            return _payment(payment)
        bill = service._row(db, "bills", payment["bill_id"])
        service._require_active(bill, "bill")
        if not deleted:
            if payment["currency"] != bill["currency"]:
                raise ModuleError("The payment currency differs from the bill's currency.", "payment_currency_conflict")
            if bill["amount_kind"] == "confirmed":
                total = service._active_payment_total(db, bill["id"])
                service._check_payment_capacity(bill, total + payment["amount"])
        elif (bill["amount_kind"] == "confirmed"
              and expected_updated_at in (None, payment["updated_at"])
              and service._active_payment_total(db, bill["id"]) > bill["amount"]):
            # Validate projected totals against live data. Baseline capture and
            # publication still validate the actual database without exceptions.
            before_change(deactivating_payment=payment_id)
        return _payment(service._set_lifecycle(db, "payments", payment_id, deleted, expected_updated_at))
