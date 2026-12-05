"""Bills B2 recurrence, transactional generation, and retained B1 upgrades."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys

import pytest

from cerebro.core.modules import install_module, install_new_workspace_module
from cerebro.module_sdk import ModuleError
from cerebro.modules.bills import migrations, recurring, service, storage
from cerebro.modules.bills.recurrence import occurrences


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    install_new_workspace_module(tmp_path, "bills")
    return tmp_path


def template(root, **overrides):
    return recurring.create_template(root, "Internet", **(
        {"frequency": "monthly", "start_date": "2027-01-31"} | overrides
    ))


def generate(root, through="2027-05-31", **options):
    return recurring.schedule(root, through=through, generate=True, **options)


@pytest.mark.parametrize(("anchor", "frequency", "lower", "upper", "expected"), [
    ("2027-01-31", "monthly", "2027-01-01", "2027-05-31",
     ["2027-01-31", "2027-02-28", "2027-03-31", "2027-04-30", "2027-05-31"]),
    ("2027-01-31", "quarterly", "2027-01-31", "2027-10-31",
     ["2027-01-31", "2027-04-30", "2027-07-31", "2027-10-31"]),
    ("2024-02-29", "yearly", "2024-02-29", "2028-02-29",
     ["2024-02-29", "2025-02-28", "2026-02-28", "2027-02-28", "2028-02-29"]),
    ("2028-01-31", "monthly", "2028-02-01", "2028-03-30", ["2028-02-29"]),
    ("2027-01-30", "monthly", "2027-01-31", "2027-03-30", ["2027-02-28", "2027-03-30"]),
    ("2027-01-31", "yearly", "2027-01-31", "2027-01-31", ["2027-01-31"]),
    ("0001-01-31", "quarterly", "9999-10-01", "9999-12-31", ["9999-10-31"]),
    ("2027-01-31", "monthly", "2026-01-01", "2027-01-30", []),
])
def test_calendar_anchor(anchor, frequency, lower, upper, expected):
    args = [date.fromisoformat(value) for value in (anchor, lower, upper)]
    assert [due.isoformat() for due in occurrences(args[0], frequency, *args[1:])] == expected


@pytest.mark.parametrize(("fields", "code"), [
    ({"frequency": "weekly"}, "invalid_frequency"),
    ({"start_date": "2027-02-29"}, "invalid_date"),
    ({"start_date": None}, "invalid_date"),
    ({"end_date": "2027-01-30"}, "invalid_recurrence_range"),
    ({"amount_kind": "confirmed"}, "invalid_amount_kind"),
    ({"amount": "1", "currency": "RSD"}, "invalid_amount_state"),
    ({"amount": "1", "amount_kind": "estimated"}, "currency_required"),
    ({"amount": "1.000", "currency": "RSD", "amount_kind": "estimated"}, "invalid_amount_precision"),
])
def test_invalid_template_values(root, fields, code):
    with pytest.raises(ModuleError) as error:
        template(root, **fields)
    assert error.value.code == code
    assert recurring.list_templates(root) == {"items": []}


def test_template_fields_lifecycle_and_schedule_lock(root):
    category = service.create_category(root, "Utilities")
    original = template(root, amount="3500.00", currency="rsd", amount_kind="estimated",
                        category_id=category["id"], notes="January terms")
    key = original["id"]
    assert recurring.get_template(root, key) == original
    assert original["due_day"] == 31
    assert recurring.list_templates(root)["items"] == [{k: v for k, v in original.items() if k != "pauses"}]
    changed = recurring.update_template(root, key, frequency="yearly", start_date="2027-02-28", end_date="2028-02-28")
    assert changed["due_day"] == 28
    bill_id = generate(root, "2027-02-28")["items"][0]["bill_id"]
    january = service.get_bill(root, bill_id)
    service.change_bill_lifecycle(root, bill_id, deleted=True)
    for field, value in (("frequency", "quarterly"), ("start_date", "2027-02-27"), ("end_date", None)):
        with pytest.raises(ModuleError) as error:
            recurring.update_template(root, key, **{field: value})
        assert error.value.code == "template_schedule_locked"
    assert recurring.update_template(root, key, frequency="yearly") == changed
    recurring.update_template(root, key, name="Fiber", amount="4000.00", category_id=None, notes="New terms")
    deleted = recurring.change_template_lifecycle(root, key, deleted=True)
    assert recurring.list_templates(root)["items"] == []
    assert recurring.list_templates(root, status="soft_deleted")["items"][0]["id"] == key
    assert recurring.get_template(root, key, include_deleted=True) == deleted
    with pytest.raises(ModuleError) as error:
        recurring.get_template(root, key)
    assert error.value.code == "template_deleted"
    assert generate(root, "2028-02-28")["items"] == []
    restored = recurring.change_template_lifecycle(root, key, deleted=False)
    assert restored["id"] == key and restored["created_at"] == original["created_at"]
    result = generate(root, "2029-12-31")
    assert (result["created"], result["existing"], result["skipped"]) == (1, 1, 0)
    assert result["items"][0]["bill"]["deleted_at"] is not None
    assert [item["occurrence_date"] for item in result["items"]] == ["2027-02-28", "2028-02-28"]
    service.change_bill_lifecycle(root, bill_id, deleted=False)
    assert service.get_bill(root, bill_id) | {"updated_at": january["updated_at"]} == january
    february = service.get_bill(root, result["items"][1]["bill_id"])
    assert (february["name"], february["amount"], february["category_id"], february["notes"]) == (
        "Fiber", "4000.00", None, "New terms"
    )


def test_preview_backfill_mutable_dates_and_exact_order(root):
    manual = service.create_bill(root, "Unrelated", due_date="2027-01-31")
    one = template(root, currency="RSD")
    two = recurring.create_template(root, "Utilities", frequency="quarterly", start_date="2027-01-31",
                                    amount="0", currency="BHD", amount_kind="estimated")
    database = Path(service.status(root)["database"])
    before = database.read_bytes(), database.stat().st_mtime_ns
    options = {"from_date": "2027-01-31", "through": "2027-04-30"}
    preview = recurring.schedule(root, **options)
    assert preview == recurring.schedule(root, **options)
    assert (preview["missing"], preview["existing"], preview["skipped"]) == (6, 0, 0)
    assert before == (database.read_bytes(), database.stat().st_mtime_ns)
    assert service.list_bills(root) == {"items": [manual]}
    keys = [(item["occurrence_date"], item["template_id"]) for item in preview["items"]]
    assert keys == sorted(keys)
    assert generate(root, "2027-04-30", from_date="2027-04-01")["created"] == 2
    assert generate(root, "2027-04-30")["created"] == 4
    repeated = generate(root, "2027-04-30")
    assert (repeated["created"], repeated["existing"], repeated["skipped"]) == (0, 6, 0)
    assert repeated == generate(root, "2027-04-30")
    unknown = next(item["bill"] for item in repeated["items"] if item["template_id"] == one["id"])
    assert (unknown["amount_kind"], unknown["amount"], unknown["currency"]) == ("unknown", None, "RSD")
    zero = next(item["bill"] for item in repeated["items"] if item["template_id"] == two["id"])
    assert zero["amount"] == "0.000"
    bill = service.update_bill(root, zero["id"], due_date="2027-02-02", amount="1.010", amount_kind="confirmed")
    assert bill["occurrence_date"] == "2027-01-31"
    preview = recurring.schedule(root, **options, template_id=two["id"])
    assert preview["items"][0]["expected_amount_kind"] == "estimated"
    assert preview["items"][0]["bill"]["amount_kind"] == "confirmed"
    assert preview["items"][0]["bill"]["due_date"] == "2027-02-02"
    assert generate(root, "2027-04-30")["created"] == 0


def test_pause_boundaries_and_deleted_category(root):
    category = service.create_category(root, "Utilities")
    key = template(root, start_date="2027-01-15", category_id=category["id"])["id"]
    january = generate(root, "2027-01-15")["items"][0]["bill_id"]
    paused = recurring.change_pause(root, key, "2027-01-15")
    assert recurring.change_pause(root, key, "2027-01-15") == paused
    for boundary, resume in (("2027-01-15", True), ("2027-01-14", True), ("2027-02-01", False)):
        with pytest.raises(ModuleError) as error:
            recurring.change_pause(root, key, boundary, resume=resume)
        assert error.value.code == "invalid_pause_boundary"
    during = generate(root, "2027-03-15")
    assert (during["created"], during["existing"], during["skipped"]) == (0, 1, 2)
    assert during["items"][0]["bill"]["id"] == january
    resumed = recurring.change_pause(root, key, "2027-03-15", resume=True)
    assert recurring.change_pause(root, key, "2027-03-15", resume=True) == resumed
    assert resumed["pauses"] == [{"start_date": "2027-01-15", "resume_date": "2027-03-15"}]
    assert generate(root, "2027-03-15")["created"] == 1
    recurring.change_pause(root, key, "2027-04-15")
    recurring.change_pause(root, key, "2027-05-15", resume=True)
    service.change_category_lifecycle(root, category["id"], deleted=True)
    preview = recurring.schedule(root, from_date="2027-01-01", through="2027-05-15")
    assert [item.get("reason", item["status"]) for item in preview["items"]] == [
        "existing", "paused", "existing", "paused", "category_deleted"
    ]
    assert generate(root, "2027-05-15")["created"] == 0
    service.change_category_lifecycle(root, category["id"], deleted=False)
    assert generate(root, "2027-05-15")["created"] == 1
    assert generate(root, "2027-05-15", from_date="2027-02-15")["skipped"] == 2


def test_total_limit_prevents_partial_writes(root, monkeypatch):
    template(root)
    template(root, frequency="yearly")
    monkeypatch.setattr(recurring, "_OCCURRENCE_LIMIT", 3)
    for is_generate in (True, False):
        with pytest.raises(ModuleError) as error:
            recurring.schedule(root, from_date="2027-01-01", through="2027-03-31", generate=is_generate)
        assert error.value.code == "recurrence_limit_exceeded"
    assert service.list_bills(root) == {"items": []}
    assert generate(root, "2027-02-28")["created"] == 3
    monkeypatch.setattr(recurring, "_TEMPLATE_LIMIT", 1)
    with pytest.raises(ModuleError) as error:
        generate(root, "2027-02-28")
    assert error.value.code == "recurrence_limit_exceeded"
    key = recurring.list_templates(root)["items"][0]["id"]
    assert generate(root, "2027-02-28", template_id=key)["existing"] in (1, 2)


def test_documented_limit_on_open_ended_history(root):
    template(root, start_date="1900-01-01")
    with pytest.raises(ModuleError) as error:
        generate(root, "2027-05-31")
    assert error.value.code == "recurrence_limit_exceeded"
    assert service.list_bills(root) == {"items": []}
    assert generate(root, "2027-05-31", from_date="2027-05-01")["created"] == 1


def test_transaction_rolls_back_bills_and_links(root, monkeypatch):
    template(root)
    original = service._insert_bill

    def fail_second(db, values, now):
        bill_id = original(db, values, now)
        if values["due_date"] == "2027-02-28":
            raise sqlite3.OperationalError("injected after insert")
        return bill_id

    with monkeypatch.context() as patch:
        patch.setattr(service, "_insert_bill", fail_second)
        with pytest.raises(ModuleError) as error:
            generate(root, "2027-03-31")
        assert error.value.code == "bills_database_error"
        assert service.list_bills(root) == {"items": []}
    assert generate(root, "2027-03-31")["created"] == 3


def test_parallel_generation_and_database_unique_occurrence(root):
    key = template(root)["id"]
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: generate(root, "2027-04-30"), range(4)))
    assert sorted(result["created"] for result in results) == [0, 0, 0, 4]
    assert len(service.list_bills(root)["items"]) == 4
    bill = service.list_bills(root)["items"][0]
    service.change_bill_lifecycle(root, bill["id"], deleted=True)
    other = service.create_bill(root, "Manual")
    with storage.transaction(root, write=True) as (db, *_):
        with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
            db.execute("INSERT INTO bill_template_occurrences VALUES (?, ?, ?)",
                       (key, bill["occurrence_date"], other["id"]))
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            db.execute("UPDATE bill_template_occurrences SET occurrence_date=? WHERE bill_id=?",
                       ("2027-01-30", bill["id"]))
    assert generate(root, "2027-04-30")["existing"] == 4


@pytest.fixture
def retained_v1(root, remove_bills_v4_schema):
    info = service.status(root)
    category = service.create_category(root, "Utilities")
    bill = service.create_bill(root, "B1 retained", amount="922337203685477.5807", currency="CLF",
                               amount_kind="confirmed", category_id=category["id"], due_date="2027-02-28")
    bill = service.change_bill_lifecycle(root, bill["id"], deleted=True)
    category = service.change_category_lifecycle(root, category["id"], deleted=True)
    database = Path(info["database"])
    with sqlite3.connect(database) as db:
        remove_bills_v4_schema(db)
        schema_types = dict(db.execute("SELECT name, type FROM sqlite_schema"))
        for name in reversed((*migrations.ADDITIONS_V2, *migrations.ADDITIONS_V3)):
            db.execute(f"DROP {schema_types[name]} {name}")
        db.execute("DELETE FROM schema_migrations WHERE version>1")
        db.execute("PRAGMA user_version=1")
        assert migrations.validate_schema(db) == 1
        assert db.execute("SELECT checksum FROM schema_migrations").fetchone() == (
            "bc2e9ace60aafff0b7a63a10e183e59b209f48cfe148140267df06678b9e18ee",
        )
    return database, info, bill, category


def test_populated_v1_upgrade_and_idempotent_reinstall(root, retained_v1):
    database, info, bill, category = retained_v1
    before = database.read_bytes()
    with pytest.raises(ModuleError) as error:
        recurring.schedule(root, from_date="2027-01-01", through="2027-02-28")
    assert error.value.code == "bills_upgrade_required"
    assert database.read_bytes() == before
    installed = install_module(root, "bills")
    assert installed["schema_upgrade"] == {"from": 1, "to": 5, "applied": True}
    assert service.status(root) == info
    assert service.get_bill(root, bill["id"], include_deleted=True) == bill
    assert service.get_category(root, category["id"]) == category
    before = database.read_bytes()
    assert install_module(root, "bills")["schema_upgrade"] == {"from": 5, "to": 5, "applied": False}
    assert database.read_bytes() == before


@pytest.mark.parametrize("failure", ["sqlite_error", "sigkill"])
def test_v1_upgrade_rolls_back_and_can_retry(root, retained_v1, monkeypatch, failure):
    database, _, bill, _ = retained_v1
    before = database.read_bytes()
    if failure == "sqlite_error":
        steps = migrations.MIGRATIONS
        with monkeypatch.context() as patch:
            patch.setattr(migrations, "MIGRATIONS", (steps[0], steps[1] + ("INVALID SQL",)))
            with pytest.raises(ModuleError) as error:
                install_module(root, "bills")
            assert error.value.code == "bills_database_error"
        assert database.read_bytes() == before
    else:
        from cerebro.recovery_snapshots import snapshot
        snapshot(root)
        program = """
import os
from pathlib import Path
import signal
import sys
from cerebro.core.modules import install_module
from cerebro.modules.bills import storage

upgrade = storage.upgrade
def interrupt(db, previous):
    upgrade(db, previous)
    os.kill(os.getpid(), signal.SIGKILL)

storage.upgrade = interrupt
install_module(Path(sys.argv[1]), "bills")
"""
        result = subprocess.run([sys.executable, "-c", program, str(root)], timeout=30)
        assert result.returncode == -signal.SIGKILL
        from cerebro.core.profiles import require_registration
        from recovery_support import restore_latest
        restore_latest(require_registration(root)["profile_id"])
    assert install_module(root, "bills")["schema_upgrade"] == {"from": 1, "to": 5, "applied": True}
    assert service.get_bill(root, bill["id"], include_deleted=True) == bill
