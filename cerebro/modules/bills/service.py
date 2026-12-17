"""Bills and category operations over an explicitly installed workspace."""

from contextlib import contextmanager
from uuid import uuid4

from cerebro.modules.text_search import bind_text_rank, register_text_rank
from cerebro.mutation import protect
from cerebro.core.modules import list_modules
from cerebro.core.profiles import resolve_workspace
from cerebro.module_sdk.workspace import _inspect_workspace
from cerebro.module_sdk import ModuleError, workspace

from . import storage, validation as validate


BILL_FIELDS = (
    "name", "amount", "currency", "amount_kind", "due_date", "period_start", "period_end", "category_id", "notes",
    "provider_id",
)
_BILL_SELECT = (
    "SELECT bills.*, template_id, occurrence_date FROM bills "
    "LEFT JOIN bill_template_occurrences ON bill_id=bills.id"
)


@contextmanager
def _installed(root, *, write=False):
    root = resolve_workspace(root)
    with (workspace(root) if write else _inspect_workspace(root)) as canonical:
        entry = next(item for item in list_modules(canonical) if item["name"] == "bills")
        if entry["status"] != "installed":
            raise ModuleError(entry.get("error", "Bills is unavailable; run cerebro modules install bills."),
                              entry.get("code", "module_not_installed"))
        yield canonical


@contextmanager
def _records(root, *, write=False):
    with _installed(root, write=write) as canonical, storage.transaction(canonical, write=write) as (db, _, _, _):
        yield db


def status(root):
    try:
        with _installed(root) as canonical, storage.transaction(canonical, audit=True) as (db, metadata, version, _):
            return storage.read_status(db, metadata, version)
    except (ModuleError, OSError) as exc:
        exc.details = {"integrity": "incomplete", "verification_complete": False, "issues": [],
                       **(getattr(exc, "details", None) or {})}
        raise


def skill(root):
    with _installed(root) as canonical:
        return storage.read_skill(canonical)


def _row(db, table, record_id):
    select = _BILL_SELECT if table == "bills" else f"SELECT * FROM {table}"
    row = db.execute(select + " WHERE id=?", (record_id,)).fetchone()
    if row is None:
        name = {
            "bills": "Bill", "categories": "Category", "bill_templates": "Template", "payments": "Payment",
            "providers": "Provider",
        }[table]
        raise ModuleError(f"{name} does not exist in this workspace.", f"{name.lower()}_not_found")
    return dict(row)


def _require_active(row, kind):
    if row["deleted_at"] is not None:
        raise ModuleError(f"Restore the {kind} before using it in this operation.", f"{kind}_deleted")


def _bill(row):
    if row["template_id"] is None:
        del row["template_id"], row["occurrence_date"]
    if row["amount"] is not None:
        row["amount"] = validate.format_amount(row["amount"], row["currency"])
    return row


def _bill_values(db, previous, changes):
    if changes.keys() - set(BILL_FIELDS):
        raise ModuleError("Unsupported bill fields.", "invalid_arguments")
    values = {field: previous[field] for field in BILL_FIELDS}
    values.update(changes)
    values["name"] = validate.text_value(values["name"], "name", 200)
    values["currency"] = validate.currency_code(values["currency"])
    values["amount_kind"] = validate.amount_kind(values["amount_kind"])
    if values["amount"] is not None and values["currency"] != previous["currency"] and "amount" not in changes:
        raise ModuleError("Provide an amount when changing the currency of an existing amount.", "amount_required")
    if "amount" in changes and values["amount"] is not None:
        if values["currency"] is None:
            raise ModuleError("A currency must be provided for an amount.", "currency_required")
        values["amount"] = validate.parse_amount(values["amount"], values["currency"])
    validate.check_amount(values["amount"], values["currency"], values["amount_kind"])
    for field in ("due_date", "period_start", "period_end"):
        values[field] = validate.iso_date(values[field])
    start, end = values["period_start"], values["period_end"]
    if start is not None and end is not None and start > end:
        raise ModuleError("Billing period start must be on or before its end.", "invalid_billing_period")
    if values["notes"] is not None:
        values["notes"] = validate.text_value(values["notes"], "notes", 10000, allow_empty=True)
    for field, table, kind in (("category_id", "categories", "category"), ("provider_id", "providers", "provider")):
        if field in changes and values[field] is not None:
            record_id = validate.identifier(values[field])
            _require_active(_row(db, table, record_id), kind)
            values[field] = record_id
    return values


def _insert_bill(db, values, now):
    record_id = str(uuid4())
    db.execute(
        "INSERT INTO bills (id, name, amount, currency, amount_kind, due_date, period_start, "
        "period_end, category_id, notes, provider_id, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (record_id, *(values[field] for field in BILL_FIELDS), now, now),
    )
    return record_id


@protect
def create_bill(root, name, **fields):
    previous = dict.fromkeys(BILL_FIELDS)
    previous["amount_kind"] = "unknown"
    with _records(root, write=True) as db:
        values = _bill_values(db, previous, {"name": name, **fields})
        record_id = _insert_bill(db, values, validate.utc_now())
        return _bill(_row(db, "bills", record_id))


def get_bill(root, record_id, *, include_deleted=False):
    with _records(root) as db:
        row = _row(db, "bills", validate.identifier(record_id))
        if not include_deleted:
            _require_active(row, "bill")
        return _bill(row)


def _active_payment_total(db, bill_id):
    # Provisional bills have no cap. Sum with Python integers to handle totals
    # beyond SQLite's signed integer range without rounding or overflow.
    rows = db.execute("SELECT amount FROM payments WHERE bill_id=? AND deleted_at IS NULL", (bill_id,))
    return sum(row[0] for row in rows)


def _check_payment_capacity(bill, total):
    if bill["amount_kind"] == "confirmed" and total > bill["amount"]:
        raise ModuleError("Active payments would exceed the confirmed bill amount.", "payment_exceeds_balance")


def _payment_balance(db, bill):
    currency, amount, kind = bill["currency"], bill["amount"], bill["amount_kind"]
    total = _active_payment_total(db, bill["id"])
    remaining, status = None, None
    if kind == "confirmed":
        _check_payment_capacity(bill, total)
        remaining = validate.format_amount(amount - total, currency)
        status = "unpaid" if total == 0 else "paid" if total == amount else "partially_paid"
    return {
        "total_paid": validate.format_amount(total, currency) if currency is not None else None,
        "remaining_amount": remaining, "payment_status": status,
    }


@protect
def update_bill(root, record_id, **changes):
    if not changes:
        raise ModuleError("Provide at least one field to update.", "invalid_arguments")
    record_id = validate.identifier(record_id)
    with _records(root, write=True) as db:
        previous = _row(db, "bills", record_id)
        _require_active(previous, "bill")
        values = _bill_values(db, previous, changes)
        if any(previous[field] != value for field, value in values.items()):
            if any(previous[field] != values[field] for field in ("amount", "amount_kind", "currency")):
                total = _active_payment_total(db, record_id)
                if total and values["currency"] != previous["currency"]:
                    raise ModuleError("The currency cannot change while the bill has active payments.",
                                      "payment_currency_conflict")
                _check_payment_capacity(values, total)
            db.execute(
                "UPDATE bills SET name=?, amount=?, currency=?, amount_kind=?, due_date=?, period_start=?, "
                "period_end=?, category_id=?, notes=?, provider_id=?, updated_at=? WHERE id=?",
                (*values.values(), validate.utc_now(), record_id),
            )
        return _bill(_row(db, "bills", record_id))


def _lifecycle_filter(status):
    match status:
        case "active":
            return ["deleted_at IS NULL"]
        case "soft_deleted":
            return ["deleted_at IS NOT NULL"]
        case "all":
            return []
        case _:
            raise ModuleError("Status must be active, soft_deleted, or all.", "invalid_filter")



def list_bills(root, *, status="active", category_id=None, provider_id=None, due_date=None, due_from=None, due_to=None,
               amount_kind=None, name=None, limit=-1, include_balances=False):
    filters = _lifecycle_filter(status)
    if due_date is not None and (due_from is not None or due_to is not None):
        raise ModuleError("Choose an exact due date or a date range.", "invalid_filter")
    due_date, due_from, due_to = map(validate.iso_date, (due_date, due_from, due_to))
    if due_from is not None and due_to is not None and due_from > due_to:
        raise ModuleError("Due date range start must be on or before its end.", "invalid_filter")
    params = []
    with _records(root) as db:
        if category_id is not None:
            category_id = validate.identifier(category_id)
            _row(db, "categories", category_id)
        if provider_id is not None:
            provider_id = validate.identifier(provider_id)
            _row(db, "providers", provider_id)
        if amount_kind is not None:
            validate.amount_kind(amount_kind)
        for clause, value in (("category_id = ?", category_id), ("provider_id = ?", provider_id), ("due_date = ?", due_date),
                              ("due_date >= ?", due_from), ("due_date <= ?", due_to), ("amount_kind = ?", amount_kind)):
            if value is not None:
                filters.append(clause)
                params.append(value)
        order = "due_date IS NULL, due_date, id"
        if name is not None:
            register_text_rank(db)
            rank = bind_text_rank(params, validate.text_value(name, "name", 200), "bills.name")
            filters.append(f"{rank} IS NOT NULL")
            order = f"{rank}, {order}"
            params.append(params[-1])  # Repeat the search term for ORDER BY.
        where = " WHERE " + " AND ".join(filters) if filters else ""
        rows = db.execute(_BILL_SELECT + where + f" ORDER BY {order} LIMIT ?", (*params, limit))
        items = []
        for row in rows:
            bill = dict(row)
            if include_balances:
                balance = _payment_balance(db, bill)
                bill.update(total_paid=balance["total_paid"], remaining_amount=balance["remaining_amount"])
            items.append(_bill(bill))
        return {"items": items}


def get_category(root, record_id):
    with _records(root) as db:
        return _row(db, "categories", validate.identifier(record_id))


def _category_name(db, name, record_id):
    name = validate.text_value(name, "name", 120)
    if db.execute("SELECT 1 FROM categories WHERE name=? AND id<>?", (name, record_id)).fetchone():
        raise ModuleError("This category name is reserved by an existing or deleted category.", "category_name_conflict")
    return name


@protect
def create_category(root, name):
    with _records(root, write=True) as db:
        record_id, now = str(uuid4()), validate.utc_now()
        name = _category_name(db, name, record_id)
        db.execute("INSERT INTO categories (id, name, created_at, updated_at) VALUES (?, ?, ?, ?)",
                   (record_id, name, now, now))
        return _row(db, "categories", record_id)


@protect
def update_category(root, record_id, name):
    record_id = validate.identifier(record_id)
    with _records(root, write=True) as db:
        previous = _row(db, "categories", record_id)
        _require_active(previous, "category")
        name = _category_name(db, name, record_id)
        if previous["name"] != name:
            db.execute("UPDATE categories SET name=?, updated_at=? WHERE id=?", (name, validate.utc_now(), record_id))
        return _row(db, "categories", record_id)


def list_categories(root, *, status="active"):
    filters = _lifecycle_filter(status)
    where = " WHERE " + filters[0] if filters else ""
    with _records(root) as db:
        rows = db.execute("SELECT * FROM categories" + where + " ORDER BY name COLLATE NOCASE, id")
        return {"items": [dict(row) for row in rows]}


def _set_lifecycle(db, table, record_id, deleted, expected_updated_at):
    row = _row(db, table, record_id)
    if (row["deleted_at"] is not None) != deleted:
        if expected_updated_at is not None and expected_updated_at != row["updated_at"]:
            raise ModuleError("The record changed after the confirmation prompt. Retry the operation.", "record_changed")
        now = validate.utc_now()
        db.execute(f"UPDATE {table} SET updated_at=?, deleted_at=? WHERE id=?",
                   (now, now if deleted else None, record_id))
        row = _row(db, table, record_id)
    return row


def _change_lifecycle(root, table, record_id, *, deleted, expected_updated_at=None):
    with _records(root, write=True) as db:
        return _set_lifecycle(db, table, validate.identifier(record_id), deleted, expected_updated_at)


@protect
def change_bill_lifecycle(root, record_id, *, deleted, expected_updated_at=None):
    return _bill(_change_lifecycle(root, "bills", record_id, deleted=deleted, expected_updated_at=expected_updated_at))


@protect
def change_category_lifecycle(root, record_id, *, deleted, expected_updated_at=None):
    return _change_lifecycle(root, "categories", record_id, deleted=deleted, expected_updated_at=expected_updated_at)
