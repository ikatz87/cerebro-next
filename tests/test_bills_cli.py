"""Public Bills CLI, shared installer, and module compatibility."""

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

import pytest


PROJECT = Path(__file__).resolve().parents[1]


@pytest.fixture
def cli():
    def run(*args, cwd=PROJECT, input="", error=None, status="success"):
        env = os.environ.copy()
        env.pop("HERMES_SKILLS_DIR", None)
        env["PYTHONPATH"] = str(PROJECT)
        result = subprocess.run(
            [sys.executable, "-m", "cerebro", *(str(arg) for arg in args)],
            cwd=cwd, env=env, input=input, text=True, capture_output=True, timeout=30,
        )
        assert result.returncode == (1 if error else 0), result.stdout + result.stderr
        if error:
            payload = json.loads(result.stderr.splitlines()[-1])
            assert payload["status"] == "error" and payload["code"] == error, payload
        else:
            payload = json.loads(result.stdout)
            assert payload["status"] == status, payload
        return payload

    return run


def test_shared_authorization_and_workspace_selection(cli, tmp_path):
    first, other = tmp_path / "first", tmp_path / "other"
    first.mkdir(mode=0o700)
    other.mkdir(mode=0o700)
    cli("bills", "-d", first, "status", error="workspace_not_registered")
    cli("modules", "install", "bills", "-d", first, error="confirmation_required")
    cli("modules", "install", "bills", "-d", first, input=f"D\n{other}\n", error="confirmation_required")
    cli("modules", "install", "bills", "-d", first, input="n\n", status="cancelled")
    assert list(first.iterdir()) == list(other.iterdir()) == []
    result = cli("modules", "install", "bills", "-d", first, input="Y\n")
    assert result["installation"] == "installed" and result["schema_upgrade"] == {"from": 0, "to": 5, "applied": True}
    assert cli("modules", "install", "bills", "-d", first)["installation"] == "already_installed"
    assert cli("modules", "install", "bills", "-d", other, "-y")["installation"] == "installed"
    assert cli("modules", "-d", first, "bills", "status")["data"]["integrity"] == "ok"
    bill = cli("bills", "-d", first, "create", "Electricity")["data"]
    assert cli("bills", "-d", other, "list")["data"] == {"items": []}
    cli("bills", "-d", other, "get", bill["id"], error="bill_not_found")
    cli("bills", "-d", tmp_path / "missing", "list", cwd=first, error="unsafe_path")
    alias = tmp_path / "alias"
    alias.symlink_to(first, target_is_directory=True)
    cli("bills", "-d", alias, "list", error="unsafe_path")
    cli("bills", "-d", first, "list", "--misplaced-flag", error="invalid_arguments")
    cli("bills", "-d", first, "categories", "bogus", error="invalid_arguments")
    path = Path(result["associated_skill"])
    assert cli("bills", "-d", first, "skill")["data"]["markdown"] == path.read_text(encoding="utf-8")
    path.write_text("Workspace instructions\n", encoding="utf-8")
    cli("modules", "uninstall", "bills", "-d", first, input="DELETE\n")
    cli("bills", "-d", first, "list", error="module_not_installed")
    cli("modules", "install", "bills", "-d", first)
    assert cli("bills", "-d", first, "get", bill["id"])["data"] == bill
    assert cli("bills", "-d", first, "skill")["data"]["markdown"] == "Workspace instructions\n"
    assert not (first / ".cerebro/graph.sqlite3").exists()


def test_public_bill_and_category_workflow(cli, tmp_path):
    cli("modules", "install", "bills", "-d", tmp_path, "--yes")

    def bills(*args, **kwargs):
        return cli("bills", "-d", tmp_path, *args, **kwargs).get("data")

    utility = bills("categories", "create", "Utilities")
    category = utility["id"]
    assert bills("categories", "update", category, "--name", "Household utilities")["name"] == "Household utilities"
    bills("categories", "create", " household UTILITIES ", error="category_name_conflict")
    late = bills("create", "Electricity", "--amount", "8500.00", "--currency", "RSD", "--amount-kind", "confirmed",
                 "--due-date", "2026-11-25", "--period-start", "2026-11-01", "--period-end", "2026-11-30",
                 "--category", category, "--notes", "late bill")
    early = bills("create", "Water", "--due-date", "2026-11-01")
    undated = bills("create", "Internet", "--currency", "EUR")
    assert bills("get", late["id"]) == late and late["amount"] == "8500.00"
    assert undated["amount"] is None and undated["currency"] == "EUR"
    updated = bills("update", late["id"], "--amount", "9340.00")
    assert updated["amount"] == "9340.00" and updated["notes"] == late["notes"]
    bills("update", late["id"], "--notes", "new", "--clear", "notes", error="invalid_arguments")
    bills("update", late["id"], "--amount", "1.001", error="invalid_amount_precision")
    bills("update", late["id"], "--amount", "-3", error="invalid_amount")
    bills("update", late["id"], "--currency", "ZZZ", error="invalid_currency")
    bills("update", late["id"], "--due-date", "2026-02-29", error="invalid_date")
    bills("update", late["id"], "--period-end", "2026-10-31", error="invalid_billing_period")
    assert bills("get", late["id"]) == updated
    assert [row["id"] for row in bills("list")["items"]] == [early["id"], late["id"], undated["id"]]
    assert bills("list", "--category", category, "--due-from", "2026-11-01", "--due-to", "2026-11-25",
                 "--amount-kind", "confirmed") == {"items": [updated]}
    assert bills("list", "--due-date", "2026-11-01") == {"items": [early]}
    bills("list", "--due-date", "2026-11-01", "--due-to", "2026-11-25", error="invalid_filter")
    bills("list", "--due-from", "2026-11-30", "--due-to", "2026-11-25", error="invalid_filter")
    bills("list", "--category", str(uuid4()), error="category_not_found")
    bills("categories", "delete", category, "--yes")
    assert bills("categories", "list") == {"items": []}
    assert bills("categories", "list", "--status", "soft_deleted")["items"][0]["id"] == category
    assert bills("get", late["id"])["category_id"] == category
    bills("update", early["id"], "--category", category, error="category_deleted")
    bills("categories", "restore", category)
    assert bills("update", early["id"], "--category", category)["category_id"] == category
    cleared = bills("update", late["id"], "--clear", "category", "--clear", "notes", "--clear", "period-end",
                    "--amount-kind", "unknown", "--clear", "amount")
    assert all(cleared[field] is None for field in ("category_id", "notes", "period_end", "amount"))
    assert cleared["period_start"] == late["period_start"] and cleared["currency"] == "RSD"
    bills("delete", late["id"], error="confirmation_required")
    bills("delete", late["id"], input="yes\n", error="confirmation_required")
    deleted = bills("delete", late["id"], "--yes")
    assert deleted["deleted_at"] is not None
    assert bills("delete", late["id"], "--yes") == deleted
    bills("get", late["id"], error="bill_deleted")
    bills("update", late["id"], "--name", "changed", error="bill_deleted")
    assert bills("get", late["id"], "--include-deleted") == deleted
    assert bills("list", "--status", "soft_deleted") == {"items": [deleted]}
    assert len(bills("list", "--status", "all")["items"]) == 3
    restored = bills("restore", late["id"])
    assert restored["id"] == late["id"] and restored["created_at"] == late["created_at"]
    assert restored["deleted_at"] is None and bills("restore", late["id"]) == restored
    assert bills("list", "--status", "soft_deleted") == {"items": []}


def test_contacts_learning_graph_compatibility(cli, tmp_path):
    for name in ("contacts", "learning"):
        cli("modules", "install", name, "-d", tmp_path, "--yes")
    contact = cli("contacts", "-d", tmp_path, "create", "--name", "Mira")["contact"]
    concept = cli("learning", "-d", tmp_path, "concepts", "create", "Energy")["data"]
    graph = tmp_path / ".cerebro/graph.sqlite3"
    before = graph.read_bytes()
    cli("modules", "install", "bills", "-d", tmp_path)
    cli("bills", "-d", tmp_path, "create", "Heat")
    assert graph.read_bytes() == before
    assert cli("contacts", "-d", tmp_path, "list")["contacts"][0]["id"] == contact["id"]
    assert cli("learning", "-d", tmp_path, "concepts", "show", concept["id"])["data"]["id"] == concept["id"]
    assert cli("graph", "-d", tmp_path, "check")["data"]["integrity"] == "ok"
    summary = cli("graph", "-d", tmp_path, "sync")["data"]
    assert {row["module_name"] for row in summary["graph"]["modules"]} == {"contacts", "learning"}
    assert cli("graph", "-d", tmp_path, "reconcile")["data"]["integrity"] == "ok"
    inventory = cli("modules", "list", "-d", tmp_path, "--json")["modules"]
    assert [row["name"] for row in inventory if row["status"] == "installed"] == ["bills", "contacts", "learning"]
    bills = next(row for row in inventory if row["name"] == "bills")
    assert bills["integration"]["compatibility"] == "not_applicable"


def test_concurrent_first_installs_share_registration_and_database(cli, tmp_path):
    def install(_):
        return cli("modules", "install", "bills", "-d", tmp_path, "--yes")

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.map(install, range(2))
    assert {first["installation"], second["installation"]} == {"installed", "already_installed"}
    assert first["profile_id"] == second["profile_id"]
    assert first["database_id"] == second["database_id"]
    assert cli("bills", "-d", tmp_path, "status")["data"]["integrity"] == "ok"


def test_public_recurring_workflow(cli, tmp_path):
    work, other = tmp_path / "work", tmp_path / "other"
    work.mkdir(mode=0o700)
    other.mkdir(mode=0o700)
    for root in (work, other):
        cli("modules", "install", "bills", "-d", root, "--yes")

    def recurring(*args, **kwargs):
        return cli("bills", "-d", work, "recurring", *args, **kwargs).get("data")

    template = recurring("create", "Internet", "--frequency", "monthly", "--start-date", "2027-01-31",
                         "--amount", "3500", "--currency", "RSD", "--amount-kind", "estimated", "--notes", "note")
    key = template["id"]
    assert recurring("get", key) == template
    assert recurring("list")["items"][0]["amount"] == "3500.00"
    assert "recurring generate" in cli("bills", "-d", work, "skill")["data"]["markdown"]
    assert cli("bills", "-d", other, "recurring", "list")["data"]["items"] == []
    cli("bills", "-d", other, "recurring", "get", key, error="template_not_found")
    assert recurring("update", key, "--clear", "notes")["notes"] is None
    recurring("pause", key, "--effective-date", "2027-02-28")
    recurring("resume", key, "--effective-date", "2027-03-31")
    horizon = ("--from", "2027-01-31", "--through", "2027-03-31", "--template", key)
    preview = recurring("upcoming", *horizon)
    assert (preview["missing"], preview["skipped"]) == (2, 1)
    result = recurring("generate", *horizon)
    assert (result["created"], result["existing"], result["skipped"]) == (2, 0, 1)
    bill_id = result["items"][0]["bill_id"]
    bill = cli("bills", "-d", work, "get", bill_id)["data"]
    assert bill["template_id"] == key and bill["occurrence_date"] == "2027-01-31"
    recurring("update", key, "--frequency", "yearly", error="template_schedule_locked")
    recurring("delete", key, error="confirmation_required")
    assert recurring("delete", key, "-y")["deleted_at"] is not None
    assert recurring("generate", *horizon)["items"] == []
    assert cli("bills", "-d", work, "get", bill_id)["data"] == bill
    assert recurring("restore", key)["id"] == key
    again = recurring("generate", *horizon)
    assert (again["created"], again["existing"], again["skipped"]) == (0, 2, 1)


def test_public_payment_commands(cli, tmp_path):
    cli("modules", "install", "bills", "-d", tmp_path, "--yes")

    def bills(*args, **kwargs):
        return cli("bills", "-d", tmp_path, *args, **kwargs)

    def payments(*args, **kwargs):
        return bills("payments", *args, **kwargs)

    bill = bills("create", "Electricity", "--amount", "5000", "--currency", "RSD", "--amount-kind", "confirmed")["data"]
    bill_id = bill["id"]
    payments("add", bill_id, "--amount", "2500", error="invalid_arguments")
    recorded = payments("add", bill_id, "--amount", "2500.00", "--date", "2027-01-10", "--note", "First receipt")
    assert recorded["operation"] == "add_payment"
    payment = recorded["data"]
    payment_id = payment["id"]
    assert payment["note"] == "First receipt" and payment["bill_id"] == bill_id
    assert payments("list", bill_id)["data"]["items"] == [payment]
    assert payments("summary", bill_id)["data"] == {
        "bill_id": bill_id, "currency": "RSD", "amount_kind": "confirmed", "bill_amount": "5000.00",
        "total_paid": "2500.00", "remaining_amount": "2500.00", "payment_status": "partially_paid",
    }
    assert payments("add", bill_id, "--amount", "2500", "--date", "2027-01-10", "--note", "First receipt",
                    error="duplicate_payment")["payment_id"] == payment_id
    payments("delete", payment_id, error="confirmation_required")
    payments("delete", payment_id, input="yes\n", error="confirmation_required")
    assert payments("list", bill_id)["data"]["items"] == [payment]
    deleted = payments("delete", payment_id, "-y")["data"]
    assert deleted["deleted_at"]
    assert payments("list", bill_id)["data"]["items"] == []
    assert payments("list", bill_id, "--status", "all")["data"]["items"] == [deleted]
    assert payments("restore", payment_id)["data"]["id"] == payment_id
    assert payments("list", bill_id, "--status", "soft_deleted")["data"]["items"] == []
    assert bills("get", bill_id)["data"] == bill
    assert "payments summary" in bills("skill")["data"]["markdown"]


def test_b4a_provider_and_payment_commands(cli, tmp_path):
    first, other = tmp_path / "first", tmp_path / "other"
    first.mkdir(mode=0o700)
    other.mkdir(mode=0o700)
    for root in (first, other):
        installed = cli("modules", "install", "bills", "-d", root, "--yes")
        assert installed["schema_version"] == 5

    def bills(*args, root=first, **kwargs):
        return cli("bills", "-d", root, *args, **kwargs).get("data")

    provider = bills("providers", "create", "EPS", "--description", "Utility", "--notes", "Meter 123")
    provider_id = provider["id"]
    assert bills("providers", "get", provider_id.upper()) == provider
    assert bills("providers", "list") == {"items": [provider]}
    assert bills("providers", "list", root=other) == {"items": []}
    assert bills("providers", "create", "EPS", root=other)["id"] != provider_id
    bills("providers", "get", "broken", error="invalid_uuid")
    bills("providers", "create", "  eps ", error="provider_name_conflict")
    bills("create", "Unknown provider", "--provider", provider_id, root=other, error="provider_not_found")
    bills("list", "--provider", provider_id, root=other, error="provider_not_found")
    edited = bills("providers", "update", provider_id, "--name", "EPS Srbija", "--clear", "description")
    assert (edited["description"], edited["notes"]) == (None, "Meter 123")
    bill = bills("create", "Electricity", "--provider", provider_id, "--currency", "RSD", "--amount", "12",
                 "--amount-kind", "confirmed")
    assert bills("list", "--provider", provider_id) == {"items": [bill]}
    bills("update", bill["id"], "--provider", provider_id, "--clear", "provider", error="invalid_arguments")
    template = bills("recurring", "create", "Monthly", "--frequency", "monthly", "--start-date", "2027-01-31",
                     "--provider", provider_id)
    assert bills("recurring", "list", "--provider", provider_id)["items"][0]["id"] == template["id"]
    assert bills("recurring", "update", template["id"], "--clear", "provider")["provider_id"] is None
    bills("recurring", "update", template["id"], "--provider", provider_id)
    payment = bills("payments", "add", bill["id"], "--amount", "5", "--date", "2027-01-31",
                    "--method", "bank_transfer", "--channel", "mobile_banking", "--reference", "TX-5",
                    "--note", "Receipt")
    assert bills("payments", "list", bill["id"]) == {"items": [payment]}
    assert (payment["method"], payment["channel"], payment["reference"], payment["note"]) == (
        "bank_transfer", "mobile_banking", "TX-5", "Receipt",
    )
    bills("payments", "add", bill["id"], "--amount", "5.00", "--date", "2027-01-31",
          "--channel", "web_banking", "--note", "Retry", error="duplicate_payment")
    bills("payments", "add", bill["id"], "--amount", "5", "--date", "2027-02-01",
          "--method", "mobile_banking", error="invalid_method")
    bills("providers", "delete", provider_id, error="confirmation_required")
    deleted = bills("providers", "delete", provider_id, "--yes")
    assert bills("providers", "get", provider_id) == deleted
    assert bills("providers", "list", "--status", "soft_deleted") == {"items": [deleted]}
    assert bills("list", "--provider", provider_id) == {"items": [bill]}
    assert bills("payments", "list", bill["id"]) == {"items": [payment]}
    assert bills("update", bill["id"], "--clear", "provider")["provider_id"] is None
    assert bills("providers", "restore", provider_id)["id"] == provider_id
    for command in (("providers", "--help"), ("providers", "update", "--help"), ("payments", "add", "--help")):
        result = subprocess.run([sys.executable, "-m", "cerebro", "bills", "-d", str(first), *command],
                                cwd=PROJECT, capture_output=True, text=True, timeout=30)
        assert result.returncode == 0 and "Usage:" in result.stdout


def test_public_statistics_cli(cli, tmp_path):
    first, second = tmp_path / "first", tmp_path / "second"
    first.mkdir(mode=0o700)
    second.mkdir(mode=0o700)
    for workspace in (first, second):
        cli("modules", "install", "bills", "-d", workspace, "--yes")

    def call(*args, workspace=first, **kwargs):
        return cli("bills", "-d", workspace, *args, **kwargs)

    provider = call("providers", "create", "EPS")["data"]["id"]
    bill = call("create", "Electricity", "--provider", provider, "--amount-kind", "confirmed",
                "--amount", "100.00", "--currency", "RSD", "--due-date", "2026-06-30")["data"]["id"]
    call("payments", "add", bill, "--amount", "30", "--date", "2026-05-31")
    result = call("statistics", "--month", "2026-05", "--provider", "eps", "--group-by", "day", "--average")
    assert result["operation"] == "statistics" and result["data"]["payment_count"] == 1
    assert result["data"]["currency_totals"][0]["total_paid"] == "30.00"
    assert call("statistics", "--from", "2026-05-31", "--to", "2026-05-31")["data"]["payment_count"] == 1
    alias = cli("modules", "-d", first, "bills", "statistics", "--basis", "due-date", "--year", "2026")
    assert alias["data"]["currency_totals"][0]["total_due"] == "100.00"
    assert call("statistics", "--year", "2026", workspace=second)["data"]["payment_count"] == 0
    call("statistics", "--year", "2026", "--provider", provider, workspace=second, error="provider_not_found")
    call("statistics", "--year", "2026", "--basis", "due-date", "--average", error="invalid_metric")
    call("statistics", "--year", "2026", "--basis", "created-at", error="invalid_arguments")
    call("statistics", "--year", "2026", "--group-by", "year", error="invalid_arguments")
    call("statistics", "--year", "2026", "--month", "2026-05", error="invalid_filter")
    result = subprocess.run([sys.executable, "-m", "cerebro", "bills", "-d", str(first), "statistics", "--help"],
                            cwd=PROJECT, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0 and all(flag in result.stdout for flag in ("--year", "--group-by", "--average"))


def test_statistics_reconcile_with_public_payment_history(cli, tmp_path):
    cli("modules", "install", "bills", "-d", tmp_path, "--yes")

    def bills(*args):
        return cli("bills", "-d", tmp_path, *args)["data"]

    def totals(result, amount="total_paid", count="payment_count"):
        return [(row["currency"], row[amount], row[count]) for row in result["currency_totals"]]

    def snapshot():
        return {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}

    year = ("statistics", "--year", "2026")
    empty = bills(*year)
    assert (empty["payment_count"], empty["currency_totals"], empty["groups"]) == (0, [], [])

    eps = bills("providers", "create", "EPS")["id"]
    utilities = bills("categories", "create", "Utilities")["id"]
    fixture = (
        ("Rent", "1000", "EUR", "2026-01-01", (), (("500", "2026-01-01"), ("500", "2026-01-05"))),
        ("Electricity", "110", "EUR", "2026-01-15", ("--provider", eps, "--category", utilities),
         (("55", "2026-01-15"), ("55", "2026-02-15"))),
        ("Internet", "15", "USD", "2026-01-20", ("--category", utilities), (("15", "2026-01-20"),)),
        ("Deleted bill", "50", "EUR", "2026-01-05", (), (("50", "2026-01-06"),)),
    )
    for name, amount, currency, due, filters, payments in fixture:
        bill = bills("create", name, "--amount-kind", "confirmed", "--amount", amount, "--currency", currency,
                     "--due-date", due, *filters)["id"]
        for paid, day in payments:
            bills("payments", "add", bill, "--amount", paid, "--date", day)
            if name == "Electricity" and day == "2026-01-15":
                assert bills("payments", "summary", bill)["payment_status"] == "partially_paid"
                assert totals(bills(*year)) == [("EUR", "1055.00", 3)]
        assert bills("payments", "summary", bill)["payment_status"] == "paid"
        if name == "Deleted bill":
            assert bills("delete", bill, "--yes")["deleted_at"] is not None
            (active_payment,) = bills("payments", "list", bill)["items"]
            assert (active_payment["amount"], active_payment["deleted_at"]) == ("50.00", None)

    before = snapshot()
    annual = bills(*year)
    expected = [("EUR", "1160.00", 5), ("USD", "15.00", 1)]
    assert annual["basis"] == "payment-date"
    assert annual["payment_count"] == 6
    assert totals(annual) == expected
    assert bills(*year, "--basis", "payment-date") == annual
    assert totals(bills(*year, "--currency", "eur")) == expected[:1]
    assert totals(bills(*year, "--currency", "usd")) == expected[1:]

    grouped = bills("statistics", "--from", "2026-01-01", "--to", "2026-02-15", "--group-by", "month")
    assert totals(grouped) == expected
    assert grouped["groups"] == [
        {"period": "2026-01", "currency": "EUR", "payment_count": 4, "total_paid": "1105.00"},
        {"period": "2026-01", "currency": "USD", "payment_count": 1, "total_paid": "15.00"},
        {"period": "2026-02", "currency": "EUR", "payment_count": 1, "total_paid": "55.00"},
    ]
    provider = bills(*year, "--provider", eps)
    assert provider["filters"]["provider_id"] == eps
    assert totals(provider) == [("EUR", "110.00", 2)]
    assert bills(*year, "--provider", "  ePs  ") == provider
    category = bills(*year, "--category", utilities)
    assert category["filters"]["category_id"] == utilities
    assert totals(category) == [("EUR", "110.00", 2), ("USD", "15.00", 1)]

    due = bills(*year, "--basis", "due-date")
    assert due["bill_count"] == 3
    assert totals(due, "total_due", "bill_count") == [("EUR", "1110.00", 2), ("USD", "15.00", 1)]
    assert snapshot() == before


def test_public_comparison_cli(cli, tmp_path):
    compare = ("statistics", "compare")
    options = ("--year", "2025", "--with-year", "2026", "--currency", "RSD")
    cli("bills", "-d", tmp_path, *compare, *options, error="workspace_not_registered")
    assert list(tmp_path.iterdir()) == []
    cli("modules", "install", "bills", "-d", tmp_path, "--yes")
    result = cli("bills", "-d", tmp_path, *compare, *options)
    assert result["operation"] == "statistics_compare"
    assert result["data"]["currencies"][0]["changes"]["total_paid"] == {
        "absolute_change": "0.00", "percent_change": None, "reason": "baseline_zero",
    }
    assert cli("modules", "-d", tmp_path, "bills", *compare, *options) == result
    custom = cli("bills", "-d", tmp_path, *compare, "--from", "2025-05-01", "--to", "2025-05-31",
                 "--with-from", "2026-05-01", "--with-to", "2026-05-31", "--basis", "due-date")
    assert custom["data"]["baseline"]["from"] == "2025-05-01"
    assert custom["data"]["comparison"]["to"] == "2026-05-31"
    assert custom["data"]["basis"] == "due-date"
    cli("bills", "-d", tmp_path, *compare, "--year", "2025", error="invalid_filter")
    cli("bills", "-d", tmp_path, "statistics", "--basis", "payment-date", "compare", *options,
        error="invalid_arguments")
    cli("bills", "-d", tmp_path, *compare, *options, "--group-by", "day", error="invalid_arguments")
    for arguments, expected in ((("statistics",), "compare"), (compare, "--with-year")):
        result = subprocess.run([sys.executable, "-m", "cerebro", "bills", *arguments, "--help"],
                                cwd=PROJECT, capture_output=True, text=True, check=True, timeout=30)
        assert expected in result.stdout
