"""Exercise the read-only Bills audit on disposable healthy and damaged data."""

import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from uuid import uuid4

import pytest

from cerebro.core.modules import install_new_workspace_module
from cerebro.module_sdk import ModuleError
from cerebro.modules.bills import payments, recurring, service
from cerebro.modules.bills.migrations import SCHEMA_V5


@pytest.fixture
def records(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    install_new_workspace_module(tmp_path, "bills")
    bill = service.create_bill(tmp_path, "Power", amount="10", currency="EUR", amount_kind="confirmed")["id"]
    options = {"amount": "5", "payment_date": "2026-05-04"}
    first = payments.add_payment(tmp_path, bill, idempotency_key="receipt", **options)["id"]
    second = payments.add_payment(tmp_path, bill, idempotency_key="second", **options)["id"]
    database = Path(service.status(tmp_path)["database"])
    return tmp_path, database, bill, first, second


def assert_audit(records, *, integrity, error=None):
    root, database, *_ = records
    before = (database.read_bytes(), set(database.parent.iterdir()), database.stat().st_mtime_ns)
    if error:
        with pytest.raises(ModuleError) as raised:
            service.status(root)
        assert raised.value.code == error
        data = raised.value.details
    else:
        data = service.status(root)
    assert data["integrity"] == integrity
    assert data["verification_complete"] is (integrity != "incomplete")
    assert before == (database.read_bytes(), set(database.parent.iterdir()), database.stat().st_mtime_ns)
    return {(issue["code"], issue["entity_id"]) for issue in data["issues"]}


def test_identical_payments_and_retained_parent_are_valid(records):
    root, _, bill, *_ = records
    service.change_bill_lifecycle(root, bill, deleted=True)
    assert assert_audit(records, integrity="ok") == set()


def test_exact_overpayment_excludes_inactive_payments(records):
    root, database, bill, first, _ = records
    with sqlite3.connect(database) as db:
        db.execute("UPDATE bills SET amount=90000 WHERE id=?", (bill,))
    assert ("FIN-004", bill) in assert_audit(records, integrity="error", error="bills_integrity_error")
    payments.change_payment_lifecycle(root, first, deleted=True)
    assert assert_audit(records, integrity="ok") == set()


def test_currency_and_monetary_validity(records):
    _, database, bill, first, _ = records
    with sqlite3.connect(database) as db:
        db.execute("PRAGMA ignore_check_constraints=ON")
        db.execute("UPDATE bills SET currency='USD', amount=1 WHERE id=?", (bill,))
    issues = assert_audit(records, integrity="error", error="bills_integrity_error")
    assert {("FIN-003", first), ("FIN-002", bill)} <= issues


def test_referential_validity_and_json_contract(records):
    root, database, bill, first, _ = records
    with sqlite3.connect(database) as db:
        db.execute("PRAGMA foreign_keys=OFF")
        db.execute("UPDATE bills SET category_id=?, provider_id=? WHERE id=?", (str(uuid4()), str(uuid4()), bill))
        db.execute("DROP TRIGGER payments_immutable_details")
        db.execute("UPDATE payments SET bill_id=? WHERE id=?", (str(uuid4()), first))
        db.execute(SCHEMA_V5["payments_immutable_details"])
    expected = {("FIN-001", first), ("FIN-009", bill)}
    assert expected <= assert_audit(records, integrity="error", error="bills_integrity_error")
    result = subprocess.run([sys.executable, "-m", "cerebro.core.main_router", "bills", "-d", str(root), "status"],
                            capture_output=True, text=True, timeout=30)
    payload = json.loads(result.stderr)
    assert result.returncode == 1 and payload["status"] == "error" and payload["code"] == "bills_integrity_error"
    assert expected <= {(item["code"], item["entity_id"]) for item in payload["issues"]}


def test_invalid_request_and_duplicate_key(records):
    _, database, _, first, second = records
    with sqlite3.connect(database) as db:
        db.execute("PRAGMA ignore_check_constraints=ON")
        db.execute("DROP TRIGGER payments_immutable_request")
        db.execute("DROP INDEX payments_unique_idempotency_key")
        db.execute("UPDATE payments SET idempotency_key='receipt', idempotency_request=NULL WHERE id=?", (second,))
    issues = assert_audit(records, integrity="incomplete", error="invalid_bills_schema")
    assert ("FIN-008", second) in issues
    assert any(code == "FIN-007" and identity in (first, second) for code, identity in issues)


def test_invalid_request_with_intact_schema(records):
    _, database, _, first, _ = records
    with sqlite3.connect(database) as db:
        db.execute("DROP TRIGGER payments_immutable_request")
        db.execute("UPDATE payments SET idempotency_request='{}' WHERE id=?", (first,))
        db.execute(SCHEMA_V5["payments_immutable_request"])
    assert ("FIN-008", first) in assert_audit(records, integrity="error", error="bills_integrity_error")


def test_well_formed_request_for_different_amount_is_corrupt(records):
    root, database, bill, first, _ = records
    with sqlite3.connect(database) as db:
        db.execute("DROP TRIGGER payments_immutable_request")
        db.execute("UPDATE payments SET idempotency_request=replace(idempotency_request, '50000', '40000') WHERE id=?",
                   (first,))
        db.execute(SCHEMA_V5["payments_immutable_request"])
    assert ("FIN-008", first) in assert_audit(records, integrity="error", error="bills_integrity_error")
    with pytest.raises(ModuleError) as error:
        payments.add_payment(root, bill, amount="4", payment_date="2026-05-04", idempotency_key="receipt")
    assert error.value.code == "bills_integrity_error"


def test_recurring_bill_reference_integrity(records):
    _, database, bill, *_ = records
    with sqlite3.connect(database) as db:
        db.execute("PRAGMA foreign_keys=OFF")
        db.execute("INSERT INTO bill_template_occurrences VALUES (?, '2026-05-04', ?)", (str(uuid4()), bill))
    assert ("FIN-010", bill) in assert_audit(records, integrity="error", error="bills_integrity_error")


def test_multiple_open_pauses_report_recurrence_issue(records):
    root, database, *_ = records
    template = recurring.create_template(root, "Power", frequency="monthly", start_date="2026-01-01")["id"]
    with sqlite3.connect(database) as db:
        db.execute("DROP INDEX bill_template_open_pause")
        db.executemany("INSERT INTO bill_template_pauses VALUES (?, ?, NULL)",
                       [(template, "2026-05-04"), (template, "2026-05-05")])
    assert ("FIN-010", template) in assert_audit(records, integrity="incomplete", error="invalid_bills_schema")


def test_structural_damage_cannot_report_ok(records):
    _, database, *_ = records
    database.write_bytes(b"damaged database")
    assert assert_audit(records, integrity="incomplete", error="bills_database_error") == set()


def test_missing_database_cannot_report_ok_or_initialize(records):
    root, database, *_ = records
    database.rename(database.with_suffix(".preserved"))
    before = list(database.parent.iterdir())
    with pytest.raises(ModuleError) as error:
        service.status(root)
    assert error.value.code == "module_not_installed"
    assert error.value.details == {"integrity": "incomplete", "verification_complete": False, "issues": []}
    assert list(database.parent.iterdir()) == before
