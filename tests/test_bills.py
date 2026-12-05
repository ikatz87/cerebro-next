"""Bills domain, persistence and recovery regressions."""

from pathlib import Path
import shutil
import signal
import sqlite3
import subprocess
import sys
from uuid import uuid4

import pytest

from cerebro.core.modules import install_new_workspace_module, install_module, list_modules
from cerebro.module_sdk import ModuleError
from cerebro.modules.bills import migrations, service, storage, validation


@pytest.fixture
def installed(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    root = tmp_path / "bills-workspace"
    root.mkdir(mode=0o700)
    install_new_workspace_module(root, "bills")
    return root


@pytest.mark.parametrize(("value", "currency", "units", "text"), [
    ("8500.00", "RSD", 85_000_000, "8500.00"),
    ("0", "USD", 0, "0.00"),
    ("5", "JPY", 50_000, "5"),
    ("1.125", "BHD", 11_250, "1.125"),
    ("0.0001", "CLF", 1, "0.0001"),
    ("922337203685477.5807", "CLF", 2**63 - 1, "922337203685477.5807"),
])
def test_exact_currency_scaling(value, currency, units, text):
    assert validation.parse_amount(value, currency) == units
    assert validation.format_amount(units, currency) == text


@pytest.mark.parametrize(("fields", "code"), [
    ({"amount": "-1", "currency": "RSD", "amount_kind": "confirmed"}, "invalid_amount"),
    ({"amount": "1e3", "currency": "RSD", "amount_kind": "confirmed"}, "invalid_amount"),
    ({"amount": "NaN", "currency": "RSD", "amount_kind": "confirmed"}, "invalid_amount"),
    ({"amount": 1.0, "currency": "RSD", "amount_kind": "confirmed"}, "invalid_amount"),
    ({"amount": "922337203685477.5808", "currency": "CLF", "amount_kind": "confirmed"}, "invalid_amount"),
    ({"amount": "0.00001", "currency": "CLF", "amount_kind": "confirmed"}, "invalid_amount_precision"),
    ({"amount": "1.001", "currency": "RSD", "amount_kind": "confirmed"}, "invalid_amount_precision"),
    ({"amount": "1.0", "currency": "JPY", "amount_kind": "estimated"}, "invalid_amount_precision"),
    ({"amount": "1", "currency": "ZZZ", "amount_kind": "confirmed"}, "invalid_currency"),
    ({"currency": "XXX"}, "invalid_currency"),
    ({"amount_kind": "estimated"}, "invalid_amount_state"),
    ({"amount": "1", "currency": "RSD"}, "invalid_amount_state"),
    ({"amount": "1", "amount_kind": "confirmed"}, "currency_required"),
    ({"amount_kind": "paid"}, "invalid_amount_kind"),
    ({"due_date": "2026-02-29"}, "invalid_date"),
    ({"due_date": "20261125"}, "invalid_date"),
    ({"due_date": "0000-01-01"}, "invalid_date"),
    ({"period_start": "2026-11-02", "period_end": "2026-11-01"}, "invalid_billing_period"),
    ({"category_id": "bogus"}, "invalid_uuid"),
    ({"category_id": str(uuid4())}, "category_not_found"),
])
def test_api_rejects_invalid_input_without_writing(installed, fields, code):
    with pytest.raises(ModuleError) as error:
        service.create_bill(installed, "Invalid", **fields)
    assert error.value.code == code
    assert service.list_bills(installed) == {"items": []}


@pytest.mark.parametrize(("column", "value"), [
    ("amount", -1), ("amount", 1.0), ("amount", "10000"), ("amount", None), ("amount", 10001),
    ("amount_kind", "unknown"), ("amount_kind", "paid"), ("currency", None), ("currency", "XXX"),
    ("currency", "zzz"), ("due_date", "2026-02-30"), ("due_date", "0000-01-01"),
    ("period_start", "2026-12-01"), ("category_id", str(uuid4())), ("id", str(uuid4())), ("created_at", "changed"),
])
def test_sql_constraints_reject_invalid_updates(installed, column, value):
    bill = service.create_bill(installed, "Bill", amount="1", currency="RSD", amount_kind="confirmed",
                               period_start="2026-11-01", period_end="2026-11-30")
    with storage.transaction(installed, write=True) as (db, *_):
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(f"UPDATE bills SET {column}=? WHERE id=?", (value, bill["id"]))
    assert service.get_bill(installed, bill["id"]) == bill


def test_update_omission_optional_clear_and_atomic_merge(installed):
    bill = service.create_bill(installed, "Electricity", notes="first", amount="1.01", currency="rsd",
                               amount_kind="estimated", due_date="2026-11-25")
    key = bill["id"]
    with pytest.raises(ModuleError) as error:
        service.update_bill(installed, key, currency="JPY", notes="would change")
    assert error.value.code == "amount_required"
    assert service.get_bill(installed, key) == bill
    with pytest.raises(ModuleError):
        service.update_bill(installed, key, amount_kind="unknown")
    assert service.get_bill(installed, key) == bill
    changed = service.update_bill(installed, key, due_date=None, amount="0")
    assert changed["amount"] == "0.00" and changed["due_date"] is None
    assert changed["notes"] == "first" and changed["currency"] == "RSD"
    assert service.update_bill(installed, key, amount="0.00") == changed
    unknown = service.update_bill(installed, key, amount=None, amount_kind="unknown", notes=None)
    assert unknown["amount"] is None and unknown["notes"] is None and unknown["currency"] == "RSD"
    assert service.update_bill(installed, key, currency=None)["currency"] is None
    assert unknown["created_at"] == bill["created_at"]


def test_category_uniqueness_lifecycle_and_assignment(installed):
    name = "Utilities"
    category = service.create_category(installed, "  Utilities\t")
    key = category["id"]
    assert category["name"] == name
    bill = service.create_bill(installed, "Bill", category_id=key)
    other = service.create_bill(installed, "Unassigned")
    deleted = service.change_category_lifecycle(installed, key, deleted=True)
    assert deleted["deleted_at"] is not None
    assert service.list_categories(installed) == {"items": []}
    assert service.list_categories(installed, status="soft_deleted") == {"items": [deleted]}
    assert service.get_bill(installed, bill["id"]) == bill
    assert service.update_bill(installed, bill["id"], notes="Retained")["category_id"] == key
    assert service.list_bills(installed, category_id=key)["items"][0]["id"] == bill["id"]
    for action, code in (
        (lambda: service.create_category(installed, "uTILITIES"), "category_name_conflict"),
        (lambda: service.update_category(installed, key, "New name"), "category_deleted"),
        (lambda: service.update_bill(installed, other["id"], category_id=key), "category_deleted"),
    ):
        with pytest.raises(ModuleError) as error:
            action()
        assert error.value.code == code
    with storage.transaction(installed, write=True) as (db, *_):
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("INSERT INTO categories VALUES (?, 'UTILITIES', 'now', 'now', NULL)", (str(uuid4()),))
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE bills SET category_id=? WHERE id=?", (key, other["id"]))
        for table, identifier in (("categories", key), ("bills", bill["id"])):
            with pytest.raises(sqlite3.IntegrityError):
                db.execute(f"DELETE FROM {table} WHERE id=?", (identifier,))
    restored = service.change_category_lifecycle(installed, key, deleted=False)
    assert restored["created_at"] == category["created_at"]
    assert service.update_category(installed, key, "New name")["name"] == "New name"
    assert service.update_bill(installed, bill["id"], category_id=None)["category_id"] is None


def test_bound_values_and_rollback_after_a_successful_write(installed):
    name = "Water'); DROP TABLE categories; --"
    bill = service.create_bill(installed, name, notes="' OR 1=1 --")
    assert service.get_bill(installed, bill["id"])["name"] == name
    with pytest.raises(ModuleError) as error:
        service.get_bill(installed, "' OR 1=1 --")
    assert error.value.code == "invalid_uuid"
    with pytest.raises(ModuleError) as error, storage.transaction(installed, write=True) as (db, *_):
        db.execute("UPDATE bills SET notes=? WHERE id=?", ("rollback", bill["id"]))
        db.execute("UPDATE bills SET name='' WHERE id=?", (bill["id"],))
    assert error.value.code == "bills_database_error"
    assert service.get_bill(installed, bill["id"]) == bill
    assert service.status(installed)["integrity"] == "ok"


def test_schema_ledger_and_reinstall_preserve_bills(installed):
    bill = service.create_bill(installed, "Retained")
    info = service.status(installed)
    database = Path(info["database"])
    assert database.stat().st_mode & 0o777 == 0o600
    before = database.read_bytes()
    result = install_module(installed, "bills")
    assert result["schema_upgrade"] == {"from": 5, "to": 5, "applied": False}
    assert result["database_id"] == info["database_id"]
    assert database.read_bytes() == before
    assert service.get_bill(installed, bill["id"]) == bill
    with storage.transaction(installed) as (db, metadata, version, _):
        assert version == db.execute("PRAGMA user_version").fetchone()[0] == 5
        rows = db.execute("SELECT version, checksum FROM schema_migrations ORDER BY version")
        assert [tuple(row) for row in rows] == [
            (number, migrations.checksum(step)) for number, step in enumerate(migrations.MIGRATIONS, 1)
        ]
        assert metadata["database_id"] == info["database_id"]


@pytest.mark.parametrize(("query", "code"), [
    ("PRAGMA user_version=6", "bills_schema_unsupported"),
    ("UPDATE schema_migrations SET checksum='invalid'", "invalid_bills_schema"),
    ("DROP INDEX bills_by_due_date", "invalid_bills_schema"),
])
def test_refuses_schema_changes_without_reset(installed, query, code):
    database = Path(service.status(installed)["database"])
    with sqlite3.connect(database) as db:
        db.execute(query)
    modified = database.read_bytes()
    for action in (lambda: service.status(installed), lambda: install_module(installed, "bills")):
        with pytest.raises(ModuleError) as error:
            action()
        assert error.value.code == code
    assert database.read_bytes() == modified


def test_copied_database_is_foreign_and_never_adopted(installed, tmp_path):
    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    install_new_workspace_module(other, "bills")
    source = Path(service.status(installed)["database"])
    target = Path(service.status(other)["database"])
    shutil.copyfile(source, target)
    for action in (lambda: service.status(other), lambda: install_module(other, "bills")):
        with pytest.raises(ModuleError) as error:
            action()
        assert error.value.code == "bills_profile_mismatch"
    assert source.read_bytes() == target.read_bytes()


@pytest.mark.parametrize("bad_path", ["symlink", "hardlink", "public-file", "sidecar-link", "wal"])
def test_rejects_unsafe_database_or_sidecar(installed, bad_path):
    database = Path(service.status(installed)["database"])
    if bad_path == "sidecar-link":
        database.with_name(database.name + "-journal").symlink_to(database)
    elif bad_path == "wal":
        with sqlite3.connect(database) as db:
            assert db.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
        db.close()
    elif bad_path == "public-file":
        database.chmod(0o644)
    else:
        detached = database.with_name("detached.sqlite3")
        database.rename(detached)
        if bad_path == "symlink":
            database.symlink_to(detached)
        else:
            database.hardlink_to(detached)
    with pytest.raises(ModuleError) as error:
        service.status(installed)
    assert error.value.code == ("invalid_bills_schema" if bad_path == "wal" else "unsafe_database")


def test_migration_failure_rolls_back_ddl_and_first_install(monkeypatch, tmp_path):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    original = migrations.MIGRATIONS
    monkeypatch.setattr(migrations, "MIGRATIONS", (original[0], original[1] + ("INVALID SQL",)))
    root = tmp_path / "fresh"
    root.mkdir(mode=0o700)
    with pytest.raises(ModuleError) as error:
        install_new_workspace_module(root, "bills")
    assert error.value.code == "bills_database_error"
    assert list(root.iterdir()) == []
    monkeypatch.setattr(migrations, "MIGRATIONS", original)
    assert install_new_workspace_module(root, "bills")["schema_version"] == 5


def test_retry_after_sigkill_during_initialization(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    root = tmp_path / "interrupted"
    root.mkdir(mode=0o700)
    program = """
import os
from pathlib import Path
import signal
import sys
from cerebro.core.modules import install_new_workspace_module
from cerebro.modules.bills import storage

initialize = storage.initialize
def interrupted(db, **metadata):
    initialize(db, **metadata)
    os.kill(os.getpid(), signal.SIGKILL)

storage.initialize = interrupted
install_new_workspace_module(Path(sys.argv[1]), "bills")
"""
    result = subprocess.run([sys.executable, "-c", program, str(root)], timeout=30)
    assert result.returncode == -signal.SIGKILL
    assert not (root / ".cerebro/bills/bills.sqlite3").exists()
    before = next(item for item in list_modules(root) if item["name"] == "bills")
    assert before["status"] == "incomplete" and before["disabled"]
    from cerebro.mutation import reestablish_protection
    reestablish_protection(root)
    install_module(root, "bills")
    assert service.status(root)["integrity"] == "ok"
    assert service.list_bills(root) == {"items": []}


def test_integrity_status_detects_invalid_persisted_rows(installed):
    bill = service.create_bill(installed, "Retained")
    database = Path(service.status(installed)["database"])
    with sqlite3.connect(database) as db:
        db.execute("PRAGMA ignore_check_constraints=ON")
        db.execute("UPDATE bills SET due_date='wrong' WHERE id=?", (bill["id"],))
    with pytest.raises(ModuleError) as error:
        service.status(installed)
    assert error.value.code == "bills_integrity_error"
    manifest = installed / ".cerebro/modules/bills/module.json"
    before = manifest.read_bytes()
    with pytest.raises(ModuleError) as error:
        install_module(installed, "bills")
    assert error.value.code == "bills_integrity_error"
    assert manifest.read_bytes() == before


def test_filters_are_read_only(installed):
    bill = service.create_bill(installed, "Bill", due_date="2026-11-25")
    database = Path(service.status(installed)["database"])
    before = database.read_bytes()
    assert service.list_bills(installed, due_from="2026-11-25", amount_kind="unknown") == {"items": [bill]}
    with pytest.raises(ModuleError) as error:
        service.list_bills(installed, due_from="2026-11-27", due_to="2026-11-25")
    assert error.value.code == "invalid_filter"
    assert database.read_bytes() == before


@pytest.mark.parametrize("target", ["bills.disabled", "module.json", "module.py", "skill.md"])
def test_retry_after_interrupted_install_file_publication(tmp_path, monkeypatch, target):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    program = """
import os
from pathlib import Path
import signal
import sys
from cerebro.core.modules import install_new_workspace_module

replace = os.replace
def interrupted(source, destination, **options):
    if destination == sys.argv[2]:
        os.kill(os.getpid(), signal.SIGKILL)
    return replace(source, destination, **options)

os.replace = interrupted
install_new_workspace_module(Path(sys.argv[1]), "bills")
"""
    result = subprocess.run([sys.executable, "-c", program, str(tmp_path), target], timeout=30)
    assert result.returncode == -signal.SIGKILL
    profile = tmp_path / ".cerebro"
    parent = {"bills.disabled": "modules", "module.json": "modules/bills",
              "module.py": "modules/bills", "skill.md": "bills/skills"}[target]
    assert not (profile / parent / target).exists()
    from cerebro.mutation import reestablish_protection
    reestablish_protection(tmp_path)
    install_module(tmp_path, "bills")
    assert service.status(tmp_path)["integrity"] == "ok"
    assert service.skill(tmp_path).startswith("---\nname: cerebro-bills")


def test_reinstall_recovers_hot_rollback_journal_without_losing_committed_rows(installed):
    bill = service.create_bill(installed, "Committed")
    status = service.status(installed)
    program = """
import os
from pathlib import Path
import signal
import sys
from uuid import uuid4
from cerebro.modules.bills.storage import transaction

with transaction(Path(sys.argv[1]), write=True) as (db, *_):
    db.execute("PRAGMA cache_size=5")
    for index in range(100):
        db.execute(
            "INSERT INTO bills (id, name, amount_kind, notes, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
            (str(uuid4()), "Uncommitted", "unknown", "x" * 9000, "test", "test"),
        )
    os.kill(os.getpid(), signal.SIGKILL)
"""
    result = subprocess.run([sys.executable, "-c", program, str(installed)], timeout=30)
    assert result.returncode == -signal.SIGKILL
    assert Path(status["database"] + "-journal").is_file()
    with pytest.raises(ModuleError) as error:
        service.status(installed)
    assert error.value.code == "bills_database_error"
    from recovery_support import restore_latest
    restore_latest(status["profile_id"])
    assert install_module(installed, "bills")["database_id"] == status["database_id"]
    assert service.list_bills(installed) == {"items": [bill]}
    assert service.status(installed) == status
