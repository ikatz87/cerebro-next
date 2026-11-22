"""Bills B3 payment evidence, reconciliation, and retained schema upgrades."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sqlite3
from uuid import UUID, uuid4

import pytest

from cerebro.core.modules import install_module, install_new_workspace_module
from cerebro.module_sdk import ModuleError
from cerebro.modules.bills import migrations, payments, recurring, service, storage


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    install_new_workspace_module(tmp_path, "bills")
    return tmp_path


def bill(root, amount="100", currency="EUR", kind="confirmed"):
    return service.create_bill(root, "Electricity", amount=amount, currency=currency, amount_kind=kind)["id"]


def add(root, bill_id, amount, date="2027-01-10", note=None):
    return payments.add_payment(root, bill_id, amount=amount, payment_date=date, note=note)


def assert_summary(root, bill_id, *, paid, remaining, status):
    summary = payments.payment_summary(root, bill_id)
    assert (summary["total_paid"], summary["remaining_amount"], summary["payment_status"]) == (paid, remaining, status)
    return summary


def test_partial_and_full_payments_preserve_bill(root):
    bill_id = bill(root)
    original = service.get_bill(root, bill_id)
    assert payments.list_payments(root, bill_id) == {"items": []}
    assert_summary(root, bill_id, paid="0.00", remaining="100.00", status="unpaid")
    first = add(root, bill_id, "25.10", note="First receipt")
    assert (UUID(first["id"]).version, first["bill_id"], first["amount"], first["currency"]) == (
        4, bill_id, "25.10", "EUR",
    )
    assert first["payment_date"] == "2027-01-10" and first["note"] == "First receipt"
    assert first["created_at"].endswith("Z") and first["deleted_at"] is None
    assert_summary(root, bill_id, paid="25.10", remaining="74.90", status="partially_paid")
    second = add(root, bill_id, "74.90", "2027-01-11")
    assert_summary(root, bill_id, paid="100.00", remaining="0.00", status="paid")
    assert payments.list_payments(root, bill_id)["items"] == [first, second]
    assert service.list_bills(root)["items"] == [original]
    with pytest.raises(ModuleError, match="exceed") as error:
        add(root, bill_id, "0.01")
    assert error.value.code == "payment_exceeds_balance"


def test_confirmed_zero_has_no_payment_evidence(root):
    bill_id = bill(root, "0")
    assert_summary(root, bill_id, paid="0.00", remaining="0.00", status="unpaid")
    with pytest.raises(ModuleError) as error:
        add(root, bill_id, "0.01")
    assert error.value.code == "payment_exceeds_balance"


@pytest.mark.parametrize(("amount", "date", "note", "code"), [
    ("0", "2027-01-10", None, "invalid_amount"),
    ("-1", "2027-01-10", None, "invalid_amount"),
    ("1e2", "2027-01-10", None, "invalid_amount"),
    ("NaN", "2027-01-10", None, "invalid_amount"),
    (2.5, "2027-01-10", None, "invalid_amount"),
    ("1.001", "2027-01-10", None, "invalid_amount_precision"),
    ("999999999999999", "2027-01-10", None, "invalid_amount"),
    ("1", None, None, "invalid_date"),
    ("1", "2027-02-29", None, "invalid_date"),
    ("1", "2027-01-10", "bad\x00note", "invalid_note"),
])
def test_invalid_payment_inputs_leave_no_records(root, amount, date, note, code):
    bill_id = bill(root)
    before = Path(service.status(root)["database"]).read_bytes()
    with pytest.raises(ModuleError) as error:
        add(root, bill_id, amount, date, note)
    assert error.value.code == code
    assert Path(service.status(root)["database"]).read_bytes() == before


def test_payment_order_uses_date_creation_and_uuid(root, monkeypatch):
    bill_id = bill(root)
    latest = add(root, bill_id, "10", "2027-01-30")
    first = add(root, bill_id, "10")
    monkeypatch.setattr(payments.validate, "utc_now", lambda: "9999-12-31T00:00:00.000000Z")
    tied = [add(root, bill_id, amount) for amount in ("11", "12")]
    assert payments.list_payments(root, bill_id)["items"] == [first, *sorted(tied, key=lambda p: p["id"]), latest]


def test_soft_delete_restore_and_retry_preserve_identity(root):
    bill_id = bill(root)
    original = add(root, bill_id, "30")
    def delete():
        return payments.change_payment_lifecycle(root, original["id"], deleted=True)

    def restore():
        return payments.change_payment_lifecycle(root, original["id"], deleted=False)

    with pytest.raises(ModuleError) as error:
        add(root, bill_id, "30.00", note="")
    assert (error.value.code, error.value.details) == (
        "duplicate_payment", {"payment_id": original["id"], "deleted_at": None},
    )
    deleted = delete()
    assert deleted["deleted_at"] and delete() == deleted
    assert payments.list_payments(root, bill_id)["items"] == []
    assert payments.list_payments(root, bill_id, status="soft_deleted")["items"] == [deleted]
    assert_summary(root, bill_id, paid="0.00", remaining="100.00", status="unpaid")
    with pytest.raises(ModuleError) as error:
        add(root, bill_id, "30")
    assert error.value.details == {"payment_id": original["id"], "deleted_at": deleted["deleted_at"]}
    restored = restore()
    assert restored == {**original, "updated_at": restored["updated_at"]}
    assert restore() == restored
    assert payments.list_payments(root, bill_id, status="all")["items"] == [restored]
    assert_summary(root, bill_id, paid="30.00", remaining="70.00", status="partially_paid")


def test_restore_and_bill_edits_reconcile_active_payments(root):
    bill_id = bill(root)
    retired = add(root, bill_id, "70")
    payments.change_payment_lifecycle(root, retired["id"], deleted=True)
    active = add(root, bill_id, "60", "2027-01-12")
    before = service.get_bill(root, bill_id)
    for operation, code in (
        (lambda: payments.change_payment_lifecycle(root, retired["id"], deleted=False), "payment_exceeds_balance"),
        (lambda: service.update_bill(root, bill_id, amount="59.99"), "payment_exceeds_balance"),
        (lambda: service.update_bill(root, bill_id, amount="100", currency="USD"), "payment_currency_conflict"),
    ):
        with pytest.raises(ModuleError) as error:
            operation()
        assert error.value.code == code
    assert service.get_bill(root, bill_id) == before
    assert payments.get_payment(root, retired["id"])["deleted_at"]
    payments.change_payment_lifecycle(root, active["id"], deleted=True)
    service.update_bill(root, bill_id, amount="100", currency="USD")
    with pytest.raises(ModuleError) as error:
        payments.change_payment_lifecycle(root, retired["id"], deleted=False)
    assert error.value.code == "payment_currency_conflict"
    assert payments.get_payment(root, retired["id"])["currency"] == "EUR"


def test_deleted_parent_preserves_history(root):
    bill_id = bill(root)
    active = add(root, bill_id, "10")
    retired = add(root, bill_id, "11")
    payments.change_payment_lifecycle(root, retired["id"], deleted=True)
    service.change_bill_lifecycle(root, bill_id, deleted=True)
    assert payments.list_payments(root, bill_id)["items"] == [active]
    assert_summary(root, bill_id, paid="10.00", remaining="90.00", status="partially_paid")
    for operation in (
        lambda: add(root, bill_id, "5"),
        lambda: payments.change_payment_lifecycle(root, active["id"], deleted=True),
        lambda: payments.change_payment_lifecycle(root, retired["id"], deleted=False),
    ):
        with pytest.raises(ModuleError) as error:
            operation()
        assert error.value.code == "bill_deleted"
    service.change_bill_lifecycle(root, bill_id, deleted=False)
    assert payments.list_payments(root, bill_id)["items"] == [active]


@pytest.mark.parametrize(("kind", "amount", "display"), [("unknown", None, None), ("estimated", "1", "1.00")])
def test_provisional_bills_record_evidence_without_balance(root, kind, amount, display):
    bill_id = bill(root, amount, kind=kind)
    add(root, bill_id, "2")
    summary = assert_summary(root, bill_id, paid="2.00", remaining=None, status=None)
    assert (summary["amount_kind"], summary["bill_amount"]) == (kind, display)
    with pytest.raises(ModuleError) as error:
        service.update_bill(root, bill_id, amount_kind="confirmed", amount="1")
    assert error.value.code == "payment_exceeds_balance"
    service.update_bill(root, bill_id, amount_kind="confirmed", amount="2")
    assert_summary(root, bill_id, paid="2.00", remaining="0.00", status="paid")


def test_unknown_currency_and_total_beyond_sqlite_integer_range(root):
    bill_id = bill(root, None, None, "unknown")
    assert_summary(root, bill_id, paid=None, remaining=None, status=None)
    with pytest.raises(ModuleError) as error:
        add(root, bill_id, "1")
    assert error.value.code == "currency_required"
    service.update_bill(root, bill_id, currency="CLF")
    add(root, bill_id, "922337203685477.5807")
    add(root, bill_id, "0.0001")
    assert_summary(root, bill_id, paid="922337203685477.5808", remaining=None, status=None)
    assert service.status(root)["integrity"] == "ok"


@pytest.mark.parametrize(("note", "code"), [(None, "duplicate_payment"), ("Other receipt", "payment_exceeds_balance")])
def test_concurrent_adds_serialize_duplicate_and_cap_checks(root, note, code):
    bill_id = bill(root)
    def record(payment_note):
        try:
            return add(root, bill_id, "60", note=payment_note)["id"]
        except ModuleError as exc:
            return exc.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(record, (None, note)))
    records = payments.list_payments(root, bill_id)["items"]
    assert len(records) == 1
    assert set(outcomes) == {records[0]["id"], code}


def test_recurring_payment_does_not_change_occurrence_or_repeated_generation(root):
    template = recurring.create_template(root, "Rent", frequency="monthly", start_date="2027-01-31",
                                         amount="15", currency="JPY", amount_kind="estimated")
    generated = recurring.schedule(root, through="2027-01-31", generate=True)
    bill_id = generated["items"][0]["bill_id"]
    before = service.get_bill(root, bill_id)
    payment = add(root, bill_id, "15")
    assert recurring.get_template(root, template["id"]) == template
    assert service.get_bill(root, bill_id) == before
    service.update_bill(root, bill_id, amount_kind="confirmed")
    for _ in range(2):
        repeated = recurring.schedule(root, through="2027-01-31", generate=True)
        assert (repeated["created"], repeated["existing"], repeated["items"][0]["bill"]["id"]) == (0, 1, bill_id)
    assert payments.list_payments(root, bill_id)["items"] == [payment]
    assert_summary(root, bill_id, paid="15", remaining="0", status="paid")


def test_payment_workspace_isolation(root):
    other = root / "other"
    other.mkdir(mode=0o700)
    install_new_workspace_module(other, "bills")
    bill_id = bill(root)
    payment = add(root, bill_id, "1")
    for operation, code in (
        (lambda: add(other, bill_id, "1"), "bill_not_found"),
        (lambda: payments.list_payments(other, bill_id), "bill_not_found"),
        (lambda: payments.payment_summary(other, bill_id), "bill_not_found"),
        (lambda: payments.change_payment_lifecycle(other, payment["id"], deleted=True), "payment_not_found"),
        (lambda: payments.change_payment_lifecycle(other, payment["id"], deleted=False), "payment_not_found"),
    ):
        with pytest.raises(ModuleError) as error:
            operation()
        assert error.value.code == code
    assert payments.list_payments(root, bill_id)["items"] == [payment]


def test_sqlite_payment_identity_reference_and_no_hard_delete(root):
    bill_id = bill(root)
    payment = add(root, bill_id, "1")
    with storage.transaction(root, write=True) as (db, _, _, _):
        for statement, params in (
            ("UPDATE payments SET amount=1 WHERE id=?", (payment["id"],)),
            ("DELETE FROM payments WHERE id=?", (payment["id"],)),
            ("INSERT INTO payments (id, bill_id, amount, currency, payment_date, note, created_at, updated_at, deleted_at) "
             "SELECT ?, ?, amount, currency, payment_date, note, created_at, updated_at, deleted_at FROM payments "
             "WHERE id=?", (str(uuid4()), str(uuid4()), payment["id"])),
        ):
            with pytest.raises(sqlite3.IntegrityError):
                db.execute(statement, params)
    assert payments.list_payments(root, bill_id)["items"] == [payment]


def test_populated_v2_upgrade_is_atomic_and_preserves_records(root, monkeypatch, remove_bills_v4_schema):
    template = recurring.create_template(root, "Rent", frequency="monthly", start_date="2027-01-31")
    recurring.change_pause(root, template["id"], "2027-03-01")
    recurring.change_pause(root, template["id"], "2027-04-01", resume=True)
    recurring.schedule(root, through="2027-04-30", generate=True)
    category = service.create_category(root, "Utilities")
    manual = bill(root)
    service.update_bill(root, manual, category_id=category["id"])
    service.change_bill_lifecycle(root, manual, deleted=True)
    database = Path(service.status(root)["database"])
    legacy_tables = ("bills_metadata", "categories", "bills", "bill_templates",
                     "bill_template_occurrences", "bill_template_pauses")
    with sqlite3.connect(database) as db:
        remove_bills_v4_schema(db)
        columns = {table: [row[1] for row in db.execute(f"PRAGMA table_xinfo({table})")] for table in legacy_tables}
        expected = {table: db.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall() for table in legacy_tables}
        schema_types = dict(db.execute("SELECT name, type FROM sqlite_schema"))
        for name in reversed(migrations.ADDITIONS_V3):
            db.execute(f"DROP {schema_types[name]} {name}")
        db.execute("DELETE FROM schema_migrations WHERE version=3")
        db.execute("PRAGMA user_version=2")
        assert migrations.validate_schema(db) == 2
    before = database.read_bytes()
    with pytest.raises(ModuleError) as error:
        payments.list_payments(root, manual)
    assert error.value.code == "bills_upgrade_required"
    steps = migrations.MIGRATIONS
    with monkeypatch.context() as patch:
        patch.setattr(migrations, "MIGRATIONS", (*steps[:2], (*steps[2], "INVALID SQL")))
        with pytest.raises(ModuleError) as error:
            install_module(root, "bills")
        assert error.value.code == "bills_database_error"
    assert database.read_bytes() == before

    assert install_module(root, "bills")["schema_upgrade"] == {"from": 2, "to": 5, "applied": True}
    with sqlite3.connect(database) as db:
        assert {table: db.execute(f"SELECT {', '.join(columns[table])} FROM {table} ORDER BY rowid").fetchall()
                for table in legacy_tables} == expected
        assert db.execute("SELECT * FROM payments").fetchall() == []
        assert migrations.validate_schema(db) == 5
    updated = database.read_bytes()
    assert install_module(root, "bills")["schema_upgrade"] == {"from": 5, "to": 5, "applied": False}
    assert database.read_bytes() == updated
