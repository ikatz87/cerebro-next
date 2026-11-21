"""Record and reconcile payment evidence within the Bills transaction."""

from uuid import uuid4

from cerebro.module_sdk import ModuleError

from . import service, validation as validate


def _payment(row):
    row = dict(row)
    row["amount"] = validate.format_amount(row["amount"], row["currency"])
    return row


def add_payment(root, bill_id, *, amount, payment_date, note=None):
    bill_id = validate.identifier(bill_id)
    payment_date = validate.iso_date(payment_date)
    if payment_date is None:
        raise ModuleError("A payment date is required.", "invalid_date")
    if note is not None:
        note = validate.text_value(note, "note", 10000, allow_empty=True) or None
    with service._records(root, write=True) as db:
        bill = service._row(db, "bills", bill_id)
        service._require_active(bill, "bill")
        currency = bill["currency"]
        if currency is None:
            raise ModuleError("Set the bill's currency before recording a payment.", "currency_required")
        amount = validate.parse_amount(amount, currency)
        if amount == 0:
            raise ModuleError("Payment amount must be positive.", "invalid_amount")
        duplicate = db.execute(
            "SELECT id, deleted_at FROM payments WHERE bill_id=? AND currency=? AND amount=? "
            "AND payment_date=? AND coalesce(note, '')=?", (bill_id, currency, amount, payment_date, note or ""),
        ).fetchone()
        if duplicate is not None:
            raise ModuleError("A payment with these details already exists.", "duplicate_payment",
                              details={"payment_id": duplicate["id"], "deleted_at": duplicate["deleted_at"]})
        if bill["amount_kind"] == "confirmed":
            service._check_payment_capacity(bill, service._active_payment_total(db, bill_id) + amount)
        payment_id, now = str(uuid4()), validate.utc_now()
        db.execute(
            "INSERT INTO payments (id, bill_id, amount, currency, payment_date, note, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (payment_id, bill_id, amount, currency, payment_date, note, now, now),
        )
        return _payment(service._row(db, "payments", payment_id))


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
        return _payment(service._set_lifecycle(db, "payments", payment_id, deleted, expected_updated_at))
