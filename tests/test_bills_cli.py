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
    assert result["installation"] == "installed" and result["schema_upgrade"] == {"from": 0, "to": 1, "applied": True}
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
    bills("delete", late["id"], input="n\n", status="cancelled")
    deleted = bills("delete", late["id"], input="yes\n")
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
    assert inventory[0]["integration"]["compatibility"] == "not_applicable"


def test_concurrent_first_installs_share_registration_and_database(cli, tmp_path):
    def install(_):
        return cli("modules", "install", "bills", "-d", tmp_path, "--yes")

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.map(install, range(2))
    assert {first["installation"], second["installation"]} == {"installed", "already_installed"}
    assert first["profile_id"] == second["profile_id"]
    assert first["database_id"] == second["database_id"]
    assert cli("bills", "-d", tmp_path, "status")["data"]["integrity"] == "ok"
