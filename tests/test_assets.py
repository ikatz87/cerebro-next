"""Exercise Assets through the public CLI in disposable workspaces."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import sqlite3
import stat
import subprocess
import sys
from uuid import UUID, uuid4

import pytest


PROJECT = Path(__file__).resolve().parents[1]
DATABASE = Path(".cerebro/assets/assets.sqlite3")


@pytest.fixture
def cli(tmp_path):
    def run(*args, cwd=tmp_path, input="", error=None, status="success", plain=False):
        env = {**os.environ, "PYTHONPATH": str(PROJECT), "NO_COLOR": "1"}
        env.pop("HERMES_SKILLS_DIR", None)
        result = subprocess.run(
            [sys.executable, "-m", "cerebro", *(str(arg) for arg in args)],
            cwd=cwd, env=env, input=input, text=True, capture_output=True, timeout=30,
        )
        assert result.returncode == (1 if error else 0), result.stdout + result.stderr
        if plain:
            assert result.stderr == ""
            return result.stdout
        if error:
            assert result.stdout == ""
            payload = json.loads(result.stderr.splitlines()[-1])
            expected = {error} if isinstance(error, str) else error
            assert payload["status"] == "error" and payload["code"] in expected, payload
            assert payload["message"]
        else:
            payload = json.loads(result.stdout)
            assert payload["status"] == status, payload
        return payload

    return run


@pytest.fixture
def assets(cli, tmp_path):
    cli("modules", "install", "assets", "-d", tmp_path, "--yes")

    def run(*args, **kwargs):
        return cli("assets", "-d", tmp_path, *args, **kwargs).get("data")

    return run


def test_install_discovery_authorization_and_repeat_initialization(cli, tmp_path):
    first, second = tmp_path / "first", tmp_path / "second"
    first.mkdir(mode=0o700)
    second.mkdir(mode=0o700)
    available = cli("modules", "list", "-d", first, "--json")["modules"]
    entry = next(module for module in available if module["name"] == "assets")
    assert entry["status"] == "available"
    assert entry["integration"]["graph_protocol"] is None
    assert entry["integration"]["entity_types"] == []
    assert "assets" in cli("modules", "info", "assets", "-d", first, plain=True)
    cli("assets", "-d", first, "list", error="workspace_not_registered")
    cli("modules", "install", "assets", "-d", first, error="confirmation_required")
    cli("modules", "install", "assets", "-d", first, input=f"D\n{second}\n", error="confirmation_required")
    cli("modules", "install", "assets", "-d", first, input="n\n", status="cancelled")
    assert list(first.iterdir()) == list(second.iterdir()) == []

    first_install = cli("modules", "install", "assets", "-d", first, input="Y\n")
    assert first_install["installation"] == "installed"
    database = first / DATABASE
    assert stat.S_IMODE(database.stat().st_mode) == 0o600
    assert stat.S_IMODE(database.parent.stat().st_mode) == 0o700
    with closing(sqlite3.connect(database)) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (1,)
        assert db.execute("PRAGMA quick_check").fetchone() == ("ok",)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    assert cli("assets", "-d", first, "types", "list")["data"] == {"items": []}
    assert cli("modules", "-d", first, "assets", "list")["data"] == {"items": []}
    before = database.read_bytes()
    assert cli("modules", "install", "assets", "-d", first)["installation"] == "already_installed"
    assert database.read_bytes() == before
    inventory = cli("modules", "list", "-d", first, "--json")["modules"]
    assert next(module for module in inventory if module["name"] == "assets")["status"] == "installed"
    assert not (first / ".cerebro/graph.sqlite3").exists()


def test_concurrent_first_install_preserves_a_single_database(cli, tmp_path):
    def install(_):
        return cli("modules", "install", "assets", "-d", tmp_path, "-y")

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(install, range(2)))
    assert {result["installation"] for result in results} == {"installed", "already_installed"}
    assert results[0]["profile_id"] == results[1]["profile_id"]
    assert results[0]["database_id"] == results[1]["database_id"]
    assert cli("assets", "list")["data"] == {"items": []}


def test_type_and_asset_lifecycle_survives_process_restarts(assets):
    server = assets("types", "create", "  Straẞe  ", "--description", "Rack equipment")
    router = assets("types", "create", "Router")
    assert str(UUID(server["id"])) == server["id"]
    assert server["name"] == "Straẞe" and server["description"] == "Rack equipment"
    assert datetime.fromisoformat(server["created_at"]).utcoffset().total_seconds() == 0
    assets("types", "create", " straSSE ", error="type_name_conflict")
    assert assets("types", "get", server["id"]) == server
    assert {row["id"] for row in assets("types", "list")["items"]} == {server["id"], router["id"]}

    fields = ("--manufacturer", "Raspberry Pi", "--model", "5", "--serial-number", "ABC-123",
              "--location", "Office", "--description", "Lab node")
    asset = assets("create", "Pi node", "--type", "strasse", *fields)
    twin = assets("create", "Pi node", "--type", server["id"], *fields)
    assert str(UUID(asset["id"])) == asset["id"] != twin["id"]
    assert asset["type_id"] == server["id"] and asset["type_name"] == server["name"]
    assert asset["manufacturer"] == "Raspberry Pi" and asset["model"] == "5" and asset["serial_number"] == "ABC-123"
    assert asset["location"] == "Office" and asset["description"] == "Lab node"
    assert asset["deleted_at"] is None and asset["updated_at"] == asset["created_at"]
    assert assets("get", asset["id"]) == asset
    assert {row["id"] for row in assets("list")["items"]} == {asset["id"], twin["id"]}

    updated = assets("update", asset["id"], "--type", "Router", "--location", "Shelf", "--clear", "serial-number",
                     "--clear", "description")
    assert updated == {**asset, "type_id": router["id"], "type_name": "Router", "location": "Shelf",
                       "serial_number": None, "description": None, "updated_at": updated["updated_at"]}
    assert updated["updated_at"] > asset["updated_at"]
    assets("delete", asset["id"], error="confirmation_required")
    assets("delete", asset["id"], input="n\n", status="cancelled")
    assert assets("get", asset["id"]) == updated

    deleted = assets("delete", asset["id"], "--yes")
    assert deleted["id"] == asset["id"] and deleted["created_at"] == asset["created_at"]
    assert deleted["deleted_at"] == deleted["updated_at"] > updated["updated_at"]
    assert assets("delete", asset["id"], "--yes") == deleted
    assets("get", asset["id"], error="asset_deleted")
    assets("update", asset["id"], "--name", "changed", error="asset_deleted")
    assert assets("get", asset["id"], "--include-deleted") == deleted
    assert assets("list") == {"items": [twin]}
    assert assets("find", "--type", router["id"]) == {"items": []}
    assert assets("find", "--type", router["id"], "--status", "soft_deleted") == {"items": [deleted]}
    assert {row["id"] for row in assets("list", "--status", "all")["items"]} == {asset["id"], twin["id"]}

    restored = assets("restore", asset["id"])
    assert restored == {**updated, "updated_at": restored["updated_at"]}
    assert restored["updated_at"] > deleted["updated_at"]
    assert assets("restore", asset["id"]) == restored
    assert assets("get", asset["id"]) == restored


def test_search_combines_literal_case_insensitive_filters(assets):
    rack = assets("types", "create", "Server")
    assets("types", "create", "Home Appliance")
    first = assets("create", "Pi 100%_ready", "--type", "Server", "--manufacturer", "Čip d.o.o.",
                   "--model", "B5", "--location", "Home Office")
    second = assets("create", "Pi 100XXready", "--type", "Home Appliance", "--manufacturer", "Čip d.o.o.",
                    "--model", "A3", "--location", "Office")
    assets("create", "Router", "--type", "Server", "--location", "Shed")
    assert assets("find", "--name", "%_")["items"] == [first]
    for command in ("list", "find"):
        assert assets(command, "--name", "pI", "--type", rack["id"], "--manufacturer", "čIP", "--model", "b5",
                      "--location", "OFFICE") == {"items": [first]}
        assert assets(command, "--type", "home appliance", "--model", "a3") == {"items": [second]}
    assert assets("find", "--name", "' OR TRUE --") == {"items": []}
    assert assets("list", "--location", "SHE")["items"][0]["name"] == "Router"


def test_invalid_mutations_leave_persistent_data_unchanged(assets, tmp_path):
    kind = assets("types", "create", "Server")
    item = assets("create", "Pi", "--type", kind["id"])
    database = tmp_path / DATABASE
    before = database.read_bytes()
    missing = str(uuid4())
    assets("types", "create", " ", error="invalid_name")
    assets("types", "get", missing, error="asset_type_not_found")
    assets("get", "not-a-uuid", error="invalid_uuid")
    assets("get", missing, error="asset_not_found")
    assets("create", "Pi", error="invalid_arguments")
    assets("create", " ", "--type", kind["id"], error="invalid_name")
    assets("create", "Other", "--type", "Unknown", error="asset_type_not_found")
    assets("update", item["id"], "--type", missing, "--location", "Shelf", error="asset_type_not_found")
    assets("update", item["id"], "--location", "Shelf", "--clear", "location", error="invalid_arguments")
    assets("update", item["id"], "--clear", "name", error="invalid_arguments")
    assets("list", "--status", "invalid", error="invalid_arguments")
    assets("find", "--type", missing, error="asset_type_not_found")
    assert assets("get", item["id"]) == item
    assert database.read_bytes() == before


def test_uninstall_and_reinstall_preserve_workspace_data_and_skill(cli, tmp_path):
    result = cli("modules", "install", "assets", "-d", tmp_path, "--yes")
    skill = Path(result["associated_skill"])
    assert cli("assets", "skill")["data"]["markdown"] == skill.read_text(encoding="utf-8")
    assert "assets types create" in skill.read_text(encoding="utf-8")
    skill.write_text("Workspace instructions\n", encoding="utf-8")
    kind = cli("assets", "types", "create", "Board")["data"]
    active = cli("assets", "create", "ESP 1", "--type", kind["id"])["data"]
    second = cli("assets", "create", "ESP 2", "--type", kind["id"])["data"]
    deleted = cli("assets", "delete", second["id"], "--yes")["data"]
    database = tmp_path / DATABASE
    before = database.read_bytes()
    plan = cli("modules", "uninstall", "assets", "-d", tmp_path, "--dry-run", status="preview")
    assert plan["targets"]["associated_skill"] == str(skill)
    assert cli("modules", "uninstall", "assets", "-d", tmp_path, input="DELETE\n")["data_preserved"] is True
    cli("assets", "list", error="module_not_installed")
    assert database.read_bytes() == before and skill.read_text(encoding="utf-8") == "Workspace instructions\n"
    cli("modules", "install", "assets", "-d", tmp_path)
    assert database.read_bytes() == before
    assert cli("assets", "types", "get", kind["id"])["data"] == kind
    assert cli("assets", "get", active["id"])["data"] == active
    assert cli("assets", "get", deleted["id"], "--include-deleted")["data"] == deleted
    assert cli("assets", "skill")["data"]["markdown"] == "Workspace instructions\n"


def test_workspace_isolation_and_foreign_database_rejection(cli, tmp_path):
    first, second = tmp_path / "first", tmp_path / "second"
    for root in (first, second):
        root.mkdir(mode=0o700)
        cli("modules", "install", "assets", "-d", root, "-y")
    first_type = cli("assets", "types", "create", "Server", cwd=first)["data"]
    assert cli("assets", "types", "list", cwd=second)["data"] == {"items": []}
    second_type = cli("assets", "types", "create", "Server", cwd=second)["data"]
    assert first_type["id"] != second_type["id"]
    item = cli("assets", "create", "Pi", "--type", first_type["id"], cwd=first)["data"]
    cli("assets", "-d", second, "get", item["id"], cwd=first, error="asset_not_found")
    cli("assets", "-d", second, "create", "Pi", "--type", first_type["id"], error="asset_type_not_found")
    nested = first / "nested"
    nested.mkdir(mode=0o700)
    cli("assets", "list", cwd=nested, error="workspace_not_registered")
    cli("assets", "-d", tmp_path / "missing", "list", cwd=first, error="unsafe_path")
    assert cli("assets", "-d", first, "get", item["id"], cwd=nested)["data"] == item

    shutil.copyfile(first / DATABASE, second / DATABASE)
    before = (second / DATABASE).read_bytes()
    cli("assets", "-d", second, "list", error="assets_profile_mismatch")
    cli("modules", "install", "assets", "-d", second, error="assets_profile_mismatch")
    assert (second / DATABASE).read_bytes() == before
    assert cli("assets", "-d", first, "get", item["id"])["data"] == item


@pytest.mark.parametrize("damage", ["symlink", "hardlink", "insecure_mode", "sidecar", "schema", "future_version"])
def test_unsafe_or_incompatible_database_is_never_replaced(cli, assets, tmp_path, damage):
    assets("types", "create", "Server")
    path = tmp_path / DATABASE
    target = tmp_path / "exposed.sqlite3"
    if damage in {"symlink", "hardlink"}:
        path.rename(target)
        if damage == "symlink":
            path.symlink_to(target)
        else:
            os.link(target, path)
    elif damage == "insecure_mode":
        path.chmod(0o644)
    elif damage == "sidecar":
        target.write_text("external contents", encoding="utf-8")
        path.with_name(path.name + "-journal").symlink_to(target)
    else:
        with closing(sqlite3.connect(path)) as db, db:
            if damage == "schema":
                db.execute("CREATE TABLE unexpected (id INTEGER)")
            else:
                db.execute("PRAGMA user_version=99")
    before = path.read_bytes()
    target_before = target.read_bytes() if target.exists() else None
    errors = {"unsafe_database", "unsafe_mode", "invalid_assets_schema", "assets_database_error",
              "assets_schema_unsupported", "unsupported_assets_schema"}
    assets("list", error=errors)
    cli("modules", "install", "assets", "-d", tmp_path, error=errors)
    assert path.read_bytes() == before
    if target_before is not None:
        assert target.read_bytes() == target_before


@pytest.mark.parametrize(("command", "terms"), [
    ((), ("--directory", "types", "find")),
    (("types",), ("create", "list", "get")),
    (("types", "create"), ("--description", "required")),
    (("types", "list"), ("Usage:",)),
    (("types", "get"), ("UUID", "required")),
    (("create",), ("--type", "--serial-number", "required")),
    (("list",), ("--type", "--status")),
    (("get",), ("--include-deleted", "UUID")),
    (("find",), ("--name", "--manufacturer", "--model", "--location")),
    (("update",), ("--clear", "--location")),
    (("delete",), ("--yes", "UUID")),
    (("restore",), ("UUID", "required")),
    (("skill",), ("instructions",)),
])
def test_cli_help_is_available_without_workspace(cli, tmp_path, command, terms):
    help_text = cli("assets", *command, "--help", plain=True)
    for term in terms:
        assert term in help_text
    assert list(tmp_path.iterdir()) == []


def test_assets_and_existing_modules_coexist_without_graph_changes(cli, tmp_path):
    for module in ("contacts", "learning", "bills"):
        cli("modules", "install", module, "-d", tmp_path, "--yes")
    contact = cli("contacts", "create", "--name", "Mira")["contact"]
    concept = cli("learning", "concepts", "create", "Energy")["data"]
    bill = cli("bills", "create", "Electricity")["data"]
    graph = tmp_path / ".cerebro/graph.sqlite3"
    graph_before = graph.read_bytes()

    cli("modules", "install", "assets", "-d", tmp_path)
    cli("assets", "types", "create", "Server")
    asset = cli("assets", "create", "Pi", "--type", "Server")["data"]
    cli("assets", "delete", asset["id"], "-y")
    cli("assets", "restore", asset["id"])
    assert graph.read_bytes() == graph_before
    assert cli("contacts", "get", contact["id"])["contact"]["id"] == contact["id"]
    assert cli("learning", "concepts", "show", concept["id"])["data"]["id"] == concept["id"]
    assert cli("bills", "get", bill["id"])["data"] == bill
    assert cli("graph", "check")["data"]["integrity"] == "ok"


def test_json_uses_existing_success_and_error_envelopes(cli, assets):
    result = cli("assets", "list")
    assert result == {"status": "success", "operation": "list", "data": {"items": []}}
    for error, args in (("invalid_arguments", ("unknown",)), ("invalid_uuid", ("get", "not-uuid"))):
        result = cli("assets", *args, error=error)
        assert result["status"] == "error" and result["code"] == error
