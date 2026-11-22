"""Bills B4A provider identity, payment evidence, and v3 compatibility."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sqlite3
from uuid import UUID

import pytest

from cerebro.core.modules import install_module, install_new_workspace_module
from cerebro.module_sdk import ModuleError
from cerebro.modules.bills import migrations, payments, providers, recurring, service, storage


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    install_new_workspace_module(tmp_path, "bills")
    return tmp_path


def test_provider_normalization_and_lifecycle(root):
    initial = providers.create_provider(root, "  Žiča  ", description="Local utility", notes="Meter 123")
    assert UUID(initial["id"]).version == 4
    provider_id = initial["id"]
    assert initial["name"] == "Žiča"
    with pytest.raises(ModuleError, match="reserved") as error:
        providers.create_provider(root, "Z\u030cIC\u030cA")
    assert error.value.code == "provider_name_conflict"
    other = providers.create_provider(root, "Alfa")
    with pytest.raises(ModuleError) as error:
        providers.update_provider(root, other["id"], name="žiča")
    assert error.value.code == "provider_name_conflict"
    assert [item["id"] for item in providers.list_providers(root)["items"]] == [other["id"], provider_id]
    updated = providers.update_provider(root, provider_id, name="Žiča Energy")
    assert (updated["description"], updated["notes"], updated["created_at"]) == (
        initial["description"], initial["notes"], initial["created_at"],
    )
    assert providers.update_provider(root, provider_id, name=updated["name"]) == updated
    deleted = providers.change_provider_lifecycle(root, provider_id, deleted=True)
    assert deleted["deleted_at"]
    assert providers.get_provider(root, provider_id) == deleted
    assert providers.list_providers(root, status="soft_deleted")["items"] == [deleted]
    with pytest.raises(ModuleError) as error:
        providers.create_provider(root, " žiča ENERGY ")
    assert error.value.code == "provider_name_conflict"
    with pytest.raises(ModuleError) as error:
        providers.update_provider(root, provider_id, notes=None)
    assert error.value.code == "provider_deleted"
    restored = providers.change_provider_lifecycle(root, provider_id, deleted=False)
    assert restored == {**updated, "updated_at": restored["updated_at"]}
    with storage.transaction(root, write=True) as (db, *_):
        with pytest.raises(sqlite3.IntegrityError, match="soft deletion"):
            db.execute("DELETE FROM providers WHERE id=?", (provider_id,))
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            db.execute("UPDATE providers SET created_at='changed' WHERE id=?", (provider_id,))


def test_provider_associations_and_generation(root):
    old = providers.create_provider(root, "Previous provider")["id"]
    new = providers.create_provider(root, "Current provider")["id"]
    bill = service.create_bill(root, "Manual", currency="RSD", notes="Keep me")
    template = recurring.create_template(root, "Recurring", frequency="monthly", start_date="2027-01-31")
    assert bill["provider_id"] is template["provider_id"] is None
    assert service.update_bill(root, bill["id"], provider_id=old)["provider_id"] == old
    recurring.update_template(root, template["id"], provider_id=old)
    first = recurring.schedule(root, through="2027-01-31", generate=True)["items"][0]["bill_id"]
    recurring.update_template(root, template["id"], provider_id=new)
    plan = recurring.schedule(root, through="2027-02-28", generate=True)
    assert plan["items"][0]["bill"]["provider_id"] == old
    second = plan["items"][1]["bill_id"]
    providers.change_provider_lifecycle(root, new, deleted=True)
    assert recurring.schedule(root, through="2027-03-31", generate=True)["items"][-1]["reason"] == "provider_deleted"
    assert recurring.list_templates(root, provider_id=new)["items"][0]["provider_id"] == new
    assert service.get_bill(root, second)["provider_id"] == new
    assert service.list_bills(root, provider_id=old)["items"][0]["id"] == first
    assert service.update_bill(root, second, notes="Retained")["provider_id"] == new
    assert recurring.update_template(root, template["id"], notes="Retained")["provider_id"] == new
    for operation in (
        lambda: service.update_bill(root, bill["id"], provider_id=new),
        lambda: recurring.create_template(root, "New", frequency="monthly", start_date="2027-01-01", provider_id=new),
    ):
        with pytest.raises(ModuleError) as error:
            operation()
        assert error.value.code == "provider_deleted"
    providers.change_provider_lifecycle(root, new, deleted=False)
    assert recurring.schedule(root, through="2027-03-31", generate=True)["created"] == 1
    recurring.update_template(root, template["id"], provider_id=None)
    last = recurring.schedule(root, through="2027-04-30", generate=True)["items"][-1]["bill_id"]
    assert service.get_bill(root, last)["provider_id"] is None
    assert service.update_bill(root, bill["id"], provider_id=None)["notes"] == "Keep me"
    assert service.get_bill(root, bill["id"])["provider_id"] is None
    assert service.get_bill(root, first)["provider_id"] == old


def test_payment_metadata_is_immutable_and_lifecycle_preserves_totals(root):
    bill_id = service.create_bill(root, "Electricity", currency="RSD", amount="100", amount_kind="confirmed")["id"]
    base = {"amount": "20.25", "payment_date": "2027-01-10"}
    original = payments.add_payment(root, bill_id, **base, method="bank_transfer", channel="mobile_banking",
                                    reference=" TX-123 ", note="Paid using my phone")
    assert (original["method"], original["channel"], original["reference"], original["note"]) == (
        "bank_transfer", "mobile_banking", "TX-123", "Paid using my phone",
    )
    for change in ({"channel": "web_banking"}, {"note": "New note"}, {"reference": "other ref"}, {}):
        with pytest.raises(ModuleError) as error:
            payments.add_payment(root, bill_id, **base, **change)
        assert error.value.code == "duplicate_payment"
        assert error.value.details == {"payment_id": original["id"], "deleted_at": None}
    summary = payments.payment_summary(root, bill_id)
    assert (summary["total_paid"], summary["remaining_amount"], summary["payment_status"]) == (
        "20.25", "79.75", "partially_paid",
    )
    with pytest.raises(ModuleError) as error:
        payments.add_payment(root, bill_id, amount="79.76", payment_date="2027-01-11", method="card")
    assert error.value.code == "payment_exceeds_balance"
    deleted = payments.change_payment_lifecycle(root, original["id"], deleted=True)
    with pytest.raises(ModuleError) as error:
        payments.add_payment(root, bill_id, **base, note="retry without metadata")
    assert error.value.details == {"payment_id": original["id"], "deleted_at": deleted["deleted_at"]}
    assert payments.list_payments(root, bill_id, status="all") == {"items": [deleted]}
    assert payments.payment_summary(root, bill_id)["total_paid"] == "0.00"
    restored = payments.change_payment_lifecycle(root, original["id"], deleted=False)
    assert restored == {**original, "updated_at": restored["updated_at"]}
    for column in ("method", "channel", "reference", "note"):
        with storage.transaction(root, write=True) as (db, *_):
            with pytest.raises(sqlite3.IntegrityError, match="immutable"):
                db.execute(f"UPDATE payments SET {column}=NULL WHERE id=?", (original["id"],))
    assert payments.payment_summary(root, bill_id) == summary


def test_optional_metadata_and_retry_against_legacy_note(root):
    bill_id = service.create_bill(root, "Provisional", currency="EUR")["id"]
    base = {"amount": "10", "payment_date": "2027-01-01"}
    first = payments.add_payment(root, bill_id, **base, note="Receipt A")
    second = payments.add_payment(root, bill_id, **base, note="Receipt B")
    with pytest.raises(ModuleError) as error:
        payments.add_payment(root, bill_id, **base, note="Receipt B", method="cash")
    assert error.value.details["payment_id"] == second["id"]
    with pytest.raises(ModuleError) as error:
        payments.add_payment(root, bill_id, **base, note="Changed", reference="123")
    ordered = sorted((first, second), key=lambda row: (row["created_at"], row["id"]))
    assert error.value.details["payment_id"] == ordered[0]["id"]
    assert payments.list_payments(root, bill_id)["items"] == ordered
    assert all(first[field] is None for field in ("method", "channel", "reference"))
    method_only = payments.add_payment(root, bill_id, amount="11", payment_date=base["payment_date"], method="cash")
    channel_only = payments.add_payment(root, bill_id, amount="12", payment_date=base["payment_date"], channel="atm")
    assert (method_only["method"], method_only["channel"]) == ("cash", None)
    assert (channel_only["method"], channel_only["channel"]) == (None, "atm")


def test_concurrent_metadata_retries_record_one_payment(root):
    bill_id = service.create_bill(root, "Bill", currency="RSD")["id"]

    def add(index):
        try:
            payment = payments.add_payment(root, bill_id, amount="5", payment_date="2027-01-01",
                                           note=f"Attempt {index}", channel="mobile_banking")
            return payment["id"], True
        except ModuleError as error:
            assert error.code == "duplicate_payment"
            return error.details["payment_id"], False

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(add, range(8)))
    assert sum(created for _, created in results) == 1
    assert len({payment_id for payment_id, _ in results}) == 1
    assert payments.payment_summary(root, bill_id)["total_paid"] == "5.00"


@pytest.mark.parametrize("field,value", [
    ("method", "atm"), ("channel", "cash"), ("reference", ""), ("reference", "x" * 501),
])
def test_invalid_metadata_is_rejected_without_recording_payment(root, field, value):
    bill_id = service.create_bill(root, "Bill", currency="RSD")["id"]
    with pytest.raises(ModuleError) as error:
        payments.add_payment(root, bill_id, amount="1", payment_date="2027-01-01", **{field: value})
    assert error.value.code == f"invalid_{field}"
    assert payments.list_payments(root, bill_id, status="all") == {"items": []}


def test_populated_v3_upgrade_rolls_back_and_preserves_history(root, monkeypatch, remove_bills_v4_schema):
    category = service.create_category(root, "Utilities")
    template = recurring.create_template(root, "Rent", frequency="monthly", start_date="2027-01-31",
                                         currency="CLF", category_id=category["id"])
    recurring.change_pause(root, template["id"], "2027-02-01")
    recurring.change_pause(root, template["id"], "2027-03-01", resume=True)
    bill_id = recurring.schedule(root, through="2027-01-31", generate=True)["items"][0]["bill_id"]
    active = payments.add_payment(root, bill_id, amount="922337203685477.5807", payment_date="2027-01-31")
    deleted = payments.add_payment(root, bill_id, amount="0.0001", payment_date="2027-02-01", note="Reversed")
    deleted = payments.change_payment_lifecycle(root, deleted["id"], deleted=True)
    service.change_bill_lifecycle(root, bill_id, deleted=True)
    recurring.change_template_lifecycle(root, template["id"], deleted=True)
    service.change_category_lifecycle(root, category["id"], deleted=True)
    database = Path(service.status(root)["database"])
    tables = ("bills_metadata", "categories", "bills", "bill_templates", "bill_template_occurrences",
              "bill_template_pauses", "payments", "schema_migrations")
    with sqlite3.connect(database) as db:
        remove_bills_v4_schema(db)
        assert db.execute("SELECT checksum FROM schema_migrations WHERE version=3").fetchone() == (
            "dd73139c586fcba917e4b47bb9c9093411a419a7dc886d3c92ff9f640ae6b2ab",
        )
        db.row_factory = sqlite3.Row
        legacy = {table: [dict(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY rowid")] for table in tables}
    before = database.read_bytes()
    with pytest.raises(ModuleError) as error:
        payments.list_payments(root, bill_id)
    assert error.value.code == "bills_upgrade_required"
    steps = migrations.MIGRATIONS
    with monkeypatch.context() as patch:
        patch.setattr(migrations, "MIGRATIONS", (*steps[:-1], (*steps[-1], "INVALID SQL")))
        with pytest.raises(ModuleError) as error:
            install_module(root, "bills")
        assert error.value.code == "bills_database_error"
    assert database.read_bytes() == before
    assert install_module(root, "bills")["schema_upgrade"] == {"from": 3, "to": 5, "applied": True}
    with storage.transaction(root) as (db, _, version, _):
        assert version == 5
        for table, previous in legacy.items():
            where = " WHERE version<=3" if table == "schema_migrations" else ""
            current = db.execute(f"SELECT * FROM {table}{where} ORDER BY rowid")
            assert [{field: row[field] for field in previous[0]} for row in current] == previous
        migrations.check_integrity(db)
    assert service.get_bill(root, bill_id, include_deleted=True)["provider_id"] is None
    assert recurring.get_template(root, template["id"], include_deleted=True)["provider_id"] is None
    assert payments.list_payments(root, bill_id, status="all")["items"] == [active, deleted]
    assert providers.list_providers(root) == {"items": []}
    after = database.read_bytes()
    assert install_module(root, "bills")["schema_upgrade"] == {"from": 5, "to": 5, "applied": False}
    assert database.read_bytes() == after
