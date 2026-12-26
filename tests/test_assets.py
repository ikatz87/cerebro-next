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
from cli_terminal import terminal_run


PROJECT = Path(__file__).resolve().parents[1]
DATABASE = Path(".cerebro/assets/assets.sqlite3")


def _assert_error_code(payload, expected):
    diagnostic = payload["error"] if isinstance(payload.get("error"), dict) else payload
    expected_codes = {expected} if isinstance(expected, str) else expected
    if diagnostic["code"] == "mutation_partial_commit":
        assert diagnostic["original_code"] in expected_codes, payload
        assert diagnostic["domain_changes_may_be_committed"] is True, payload
        assert diagnostic["recovery_published"] is True, payload
        assert diagnostic["generation_id"], payload
    else:
        assert diagnostic["code"] in expected_codes, payload


def source_environment():
    env = {**os.environ, "PYTHONPATH": str(PROJECT), "NO_COLOR": "1"}
    env.pop("HERMES_SKILLS_DIR", None)
    return env


@pytest.fixture
def cli(tmp_path):
    def run(*args, cwd=tmp_path, input="", error=None, status="success", plain=False, answer=None):
        if answer is None:
            result = subprocess.run(
                [sys.executable, "-m", "cerebro", *(str(arg) for arg in args)],
                cwd=cwd, env=source_environment(), input=input, text=True, capture_output=True, timeout=30,
            )
        else:
            result, _ = terminal_run(cwd, *map(str, args), "--json", env=source_environment(), answer=answer)
        assert result.returncode == (1 if error else 0), result.stdout + result.stderr
        if plain:
            assert result.stderr == ""
            return result.stdout
        if error:
            assert result.stdout == ""
            payload = json.loads(result.stderr.splitlines()[-1])
            expected = {error} if isinstance(error, str) else error
            diagnostic = payload["error"] if isinstance(payload["error"], dict) else payload
            assert payload["status"] == "error", payload
            _assert_error_code(payload, expected)
            assert diagnostic["message"]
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
    assert entry["integration"]["module_version"] == "1.3.0"
    assert entry["integration"]["graph_protocol"] == "1.0.0"
    assert entry["integration"]["entity_types"] == ["asset", "group"]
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
        assert db.execute("PRAGMA user_version").fetchone() == (4,)
        assert db.execute("PRAGMA quick_check").fetchone() == ("ok",)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    assert cli("assets", "-d", first, "types", "list")["data"] == {"items": []}
    assert cli("modules", "-d", first, "assets", "list")["data"]["items"] == []
    before = database.read_bytes()
    assert cli("modules", "install", "assets", "-d", first)["installation"] == "already_installed"
    assert database.read_bytes() == before
    inventory = cli("modules", "list", "-d", first, "--json")["modules"]
    installed = next(module for module in inventory if module["name"] == "assets")
    assert installed["status"] == "installed"
    assert installed["integration"]["module_version"] == "1.3.0"
    assert cli("graph", "-d", first, "nodes", "list", "--module", "assets")["data"] == []


def test_concurrent_first_install_preserves_a_single_database(cli, tmp_path):
    from cerebro.core.profiles import require_registration
    from cerebro.recovery_snapshots import generations

    def install(_):
        result = subprocess.run(
            [sys.executable, "-m", "cerebro", "modules", "install", "assets", "-d", str(tmp_path), "-y"],
            cwd=tmp_path, env=source_environment(), text=True, capture_output=True, timeout=30,
        )
        if result.returncode:
            assert result.returncode == 1 and not result.stdout
            payload = json.loads(result.stderr.splitlines()[-1])
            assert payload["code"] == "recovery_busy", payload
            assert payload["domain_changes_may_be_committed"] is False
            return None
        return json.loads(result.stdout)

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(executor.map(install, range(2)))
    results = [result for result in outcomes if result is not None]
    assert results
    assert sum(result["installation"] == "installed" for result in results) == 1
    assert all(result["installation"] in {"installed", "already_installed"} for result in results)
    assert len({result["profile_id"] for result in results}) == 1
    assert len({result["database_id"] for result in results}) == 1
    assert cli("assets", "list")["data"]["items"] == []
    identity = require_registration(tmp_path)["profile_id"]
    assert len(generations(identity)["valid"]) == 1


def test_install_retries_after_process_stops_during_schema_creation(cli, tmp_path):
    from cerebro.core.profiles import register_profile
    from recovery_support import restore_latest

    profile = register_profile(tmp_path)
    script = """
import os
import sqlite3

from cerebro import mutation_sqlite

class InterruptAssetsInitialization(mutation_sqlite.Connection):
    def execute(self, sql, *args):
        result = super().execute(sql, *args)
        if sql.startswith('CREATE TABLE assets_metadata'):
            os._exit(42)
        return result

mutation_sqlite.Connection = InterruptAssetsInitialization
from cerebro.core.main_router import main

main()
"""
    stopped = subprocess.run(
        [sys.executable, "-c", script, "modules", "install", "assets", "--yes"],
        cwd=tmp_path, env=source_environment(), text=True, capture_output=True, timeout=30,
    )
    assert stopped.returncode == 42, stopped.stdout + stopped.stderr
    restore_latest(profile["profile_id"])
    cli("modules", "install", "assets", "--yes")
    assert cli("assets", "list")["data"]["items"] == []
    assert cli("assets", "types", "list")["data"] == {"items": []}


def test_reads_do_not_recover_an_interrupted_sqlite_write(cli, assets, tmp_path):
    kind = assets("types", "create", "Server", "--description", "Committed description")
    path = tmp_path / DATABASE
    committed = path.read_bytes()
    journal = path.with_name(path.name + "-journal")
    script = """
import os
import sqlite3
import sys

db = sqlite3.connect(sys.argv[1])
db.execute('PRAGMA cache_size=1')
db.execute('BEGIN IMMEDIATE')
db.execute('UPDATE asset_types SET description=?', ('x' * 1_000_000,))
os._exit(42)
"""
    stopped = subprocess.run(
        [sys.executable, "-c", script, str(path)], cwd=tmp_path, text=True, capture_output=True, timeout=30,
    )
    assert stopped.returncode == 42, stopped.stdout + stopped.stderr
    interrupted = path.read_bytes()
    assert interrupted != committed
    journal_before = journal.read_bytes()

    assets("types", "list", error={"assets_database_error", "assets_recovery_required"})
    assert path.read_bytes() == interrupted
    assert journal.read_bytes() == journal_before
    from recovery_support import restore_latest
    from cerebro.core.profiles import require_registration

    cli("modules", "install", "assets", error="assets_database_error")
    restore_latest(require_registration(tmp_path)["profile_id"])
    assert not journal.exists()
    assert assets("types", "get", kind["id"]) == kind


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
    assets("delete", asset["id"], input="yes\n", error="confirmation_required")
    assert assets("get", asset["id"]) == updated

    deleted = assets("delete", asset["id"], "--yes")
    assert deleted["id"] == asset["id"] and deleted["created_at"] == asset["created_at"]
    assert deleted["deleted_at"] == deleted["updated_at"] > updated["updated_at"]
    assert assets("delete", asset["id"], "--yes") == deleted
    assets("get", asset["id"], error="asset_deleted")
    assets("update", asset["id"], "--name", "changed", error="asset_deleted")
    assert assets("get", asset["id"], "--include-deleted") == deleted
    assert assets("list", "--view", "full")["items"] == [twin]
    assert assets("find", "--type", router["id"])["items"] == []
    assert assets("find", "--type", router["id"], "--status", "soft_deleted", "--view", "full")["items"] == [deleted]
    assert {row["id"] for row in assets("list", "--status", "all")["items"]} == {asset["id"], twin["id"]}

    restored = assets("restore", asset["id"])
    assert restored == {**updated, "updated_at": restored["updated_at"]}
    assert restored["updated_at"] > deleted["updated_at"]
    assert assets("restore", asset["id"]) == restored
    assert assets("get", asset["id"]) == restored


def test_unicode_normalization_is_consistent_for_type_creation_and_lookup(assets):
    kind = assets("types", "create", "Cafe\u0301")
    assets("types", "create", "CAFÉ", error="type_name_conflict")
    assert assets("create", "Pi", "--type", "Cafe\u0301")["type_id"] == kind["id"]


def test_search_combines_literal_case_insensitive_filters(assets):
    rack = assets("types", "create", "Server")
    assets("types", "create", "Home Appliance")
    first = assets("create", "Pi 100%_ready", "--type", "Server", "--manufacturer", "Čip d.o.o.",
                   "--model", "B5", "--location", "Home Office")
    second = assets("create", "Pi 100XXready", "--type", "Home Appliance", "--manufacturer", "Čip d.o.o.",
                    "--model", "A3", "--location", "Office")
    assets("create", "Router", "--type", "Server", "--location", "Shed")
    assert assets("find", "--name", "%_", "--view", "full")["items"] == [first]
    for command in ("list", "find"):
        assert assets(command, "--name", "pI", "--type", rack["id"], "--manufacturer", "čIP", "--model", "b5",
                      "--location", "OFFICE", "--view", "full")["items"] == [first]
        assert assets(command, "--type", "home appliance", "--model", "a3", "--view", "full")["items"] == [second]
    assert assets("find", "--name", "' OR TRUE --")["items"] == []
    assert assets("list", "--location", "SHE")["items"][0]["name"] == "Router"

    decomposed = assets("create", "Legacy location", "--type", "Server", "--location", "Cafe\u0301")
    assert assets("list", "--location", "Cafe")["items"] == [
        {"id": decomposed["id"], "name": decomposed["name"]},
    ]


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


@pytest.mark.parametrize(("damage", "error"), [
    ("symlink", "unsafe_database"),
    ("hardlink", "unsafe_database"),
    ("insecure_mode", "unsafe_database"),
    ("sidecar", "unsafe_database"),
    ("schema", "invalid_assets_schema"),
    ("truncated", "invalid_assets_schema"),
    ("future_version", "assets_schema_unsupported"),
])
def test_unsafe_or_incompatible_database_is_never_replaced(cli, assets, tmp_path, damage, error):
    assets("types", "create", "Server")
    path = tmp_path / DATABASE
    target = tmp_path / "exposed.sqlite3"
    if damage in {"symlink", "hardlink"}:
        path.rename(target)
        if damage == "symlink":
            path.symlink_to(target)
        else:
            os.link(target, path)
    elif damage == "truncated":
        path.write_bytes(b"")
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
    manifest = tmp_path / ".cerebro/modules/assets/module.json"
    manifest_before = manifest.read_bytes()
    assets("list", error=error)
    cli("modules", "install", "assets", "-d", tmp_path, error=error)
    assert path.read_bytes() == before
    assert manifest.read_bytes() == manifest_before
    assert not (manifest.parent.parent / "assets.disabled").exists()
    if target_before is not None:
        assert target.read_bytes() == target_before


@pytest.mark.parametrize(("command", "terms"), [
    ((), ("--directory", "types", "groups", "find")),
    (("groups",), ("create", "find", "trash", "stats")),
    (("groups", "create"), ("--name", "--description")),
    (("groups", "list"), ("--last", "--view", "--offset")),
    (("groups", "trash", "list"), ("--last", "--view")),
    (("types",), ("create", "list", "get")),
    (("types", "create"), ("--description", "required")),
    (("types", "list"), ("Usage:",)),
    (("types", "fields"), ("add", "list", "get")),
    (("types", "fields", "add"), ("--type", "integer", "--description")),
    (("types", "fields", "list"), ("UUID",)),
    (("types", "fields", "get"), ("UUID", "ram_gb")),
    (("types", "get"), ("UUID", "required")),
    (("create",), ("--type", "--serial-number", "required")),
    (("list",), ("--type", "--status", "--group", "--ungrouped")),
    (("get",), ("--include-deleted", "UUID")),
    (("find",), ("--name", "--manufacturer", "--model", "--location")),
    (("update",), ("--clear", "--location", "--property", "--clear-property")),
    (("delete",), ("--yes", "UUID")),
    (("restore",), ("UUID", "required")),
    (("skill",), ("instructions",)),
])
def test_cli_help_is_available_without_workspace(cli, tmp_path, command, terms):
    help_text = cli("assets", *command, "--help", plain=True)
    for term in terms:
        assert term in help_text
    assert list(tmp_path.iterdir()) == []


def test_assets_graph_preserves_other_module_nodes_and_records(cli, tmp_path):
    for module in ("contacts", "learning", "bills"):
        cli("modules", "install", module, "-d", tmp_path, "--yes")
    contact = cli("contacts", "create", "--name", "Mira")["contact"]
    concept = cli("learning", "concepts", "create", "Energy")["data"]
    bill = cli("bills", "create", "Electricity")["data"]
    existing_nodes = cli("graph", "nodes", "list")["data"]

    cli("modules", "install", "assets", "-d", tmp_path)
    cli("assets", "types", "create", "Server")
    asset = cli("assets", "create", "Pi", "--type", "Server")["data"]
    cli("assets", "delete", asset["id"], "-y")
    cli("assets", "restore", asset["id"])
    nodes = cli("graph", "nodes", "list")["data"]
    assert [node for node in nodes if node["module_key"] != "assets"] == existing_nodes
    assert [node["entity_uid"] for node in nodes if node["module_key"] == "assets"] == [asset["id"]]
    assert cli("contacts", "get", contact["id"])["contact"]["id"] == contact["id"]
    assert cli("learning", "concepts", "show", concept["id"])["data"]["id"] == concept["id"]
    assert cli("bills", "get", bill["id"])["data"] == bill
    assert cli("graph", "check")["data"]["integrity"] == "ok"


def test_json_uses_existing_success_and_error_envelopes(cli, assets):
    result = cli("assets", "list")
    assert result["status"] == "success" and result["operation"] == "list"
    assert result["data"] == {
        "items": [], "matching_count": 0, "returned_count": 0, "limit": 20,
        "offset": 0, "next_offset": None, "filters": {"status": "active"},
    }
    for error, args in (("invalid_arguments", ("unknown",)), ("invalid_uuid", ("get", "not-uuid"))):
        result = cli("assets", *args, error=error)
        assert result["status"] == "error" and result["code"] == error


@pytest.fixture
def a1_database(tmp_path, assets):
    """Use the released v1 DDL with disposable profile binding and historical records."""
    path = tmp_path / DATABASE
    created = "2026-11-01T00:00:00.000000Z"
    updated = "2026-11-02T00:00:00.000000Z"
    kind = str(uuid4())
    active, deleted = str(uuid4()), str(uuid4())
    with closing(sqlite3.connect(path)) as db, db:
        metadata = db.execute("SELECT * FROM assets_metadata").fetchone()
        db.executescript(
            "DROP TABLE graph_outbox; DROP TABLE asset_field_values; DROP TABLE asset_fields; DROP TABLE assets;"
            "DROP TABLE group_graph_outbox; DROP TABLE asset_groups; DROP TABLE asset_types; DROP TABLE assets_metadata;"
            + (PROJECT / "tests/fixtures/assets_a1.sql").read_text()
        )
        db.execute("INSERT INTO assets_metadata VALUES(1,?,?,?,?)", metadata[1:])
        db.execute("INSERT INTO asset_types VALUES(?,?,?,?)", (kind, "Server", "Historical type", created))
        db.executemany(
            "INSERT INTO assets VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            [(active, "Pi", kind, "Raspberry Pi", "5", "001", "Rack", "Existing", created, updated, None),
             (deleted, "Old Pi", kind, None, None, None, None, None, created, updated, updated)],
        )
    return path, kind, active, deleted


def _historical_rows(path):
    with closing(sqlite3.connect(path)) as db:
        return (
            db.execute("SELECT database_id,profile_id,workspace_root,owner_uid FROM assets_metadata").fetchall(),
            db.execute("SELECT * FROM asset_types ORDER BY id").fetchall(),
            db.execute("SELECT id,name,type_id,manufacturer,model,serial_number,location,description,"
                       "created_at,updated_at,deleted_at FROM assets ORDER BY id").fetchall(),
        )


def test_upgrade_preserves_a1_history_and_is_repeatable(cli, assets, a1_database):
    path, kind, active, deleted = a1_database
    history = _historical_rows(path)
    before = path.read_bytes()
    assets("list", error="assets_upgrade_required")
    assert path.read_bytes() == before
    upgraded = cli("modules", "install", "assets")  # Existing registration authorizes the upgrade.
    assert upgraded["database_id"] == history[0][0][0]
    assert upgraded["schema_version"] == 4
    assert _historical_rows(path) == history
    assert assets("types", "get", kind)["description"] == "Historical type"
    assert assets("get", active)["properties"] == {}
    old_deleted = next(row for row in history[2] if row[0] == deleted)
    assert assets("get", deleted, "--include-deleted")["deleted_at"] == old_deleted[-1]
    current = path.read_bytes()
    cli("modules", "install", "assets")
    assert path.read_bytes() == current
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (4,)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []


def test_upgrade_rolls_back_after_ddl_failure(assets, a1_database, tmp_path, monkeypatch):
    from cerebro.module_sdk import ModuleError
    from cerebro.modules.assets import storage

    path, _, _, _ = a1_database
    before = path.read_bytes()
    manifest = tmp_path / ".cerebro/modules/assets/module.json"
    receipt = manifest.read_bytes()
    monkeypatch.setitem(storage.SCHEMA_V2_ADDITIONS, "fail", "CREATE TABLE assets (already_exists TEXT)")
    from cerebro.core.modules import install_module

    with pytest.raises(ModuleError, match="existing data was not reset"):
        install_module(tmp_path, "assets")
    assert path.read_bytes() == before
    assert manifest.read_bytes() == receipt
    assert not (manifest.parent.parent / "assets.disabled").exists()
    assets("list", error="assets_upgrade_required")


def test_custom_definitions_validation_and_scope(assets):
    server = assets("types", "create", "Server")["id"]
    router = assets("types", "create", "Router")["id"]
    assert assets("types", "fields", "list", server) == {"items": []}
    field = assets("types", "fields", "add", server, "hostname", "--type", "text", "--description", "DNS name")
    assert UUID(field["id"]).version == 4
    assert field["type_id"] == server and field["description"] == "DNS name"
    assert assets("types", "fields", "get", "server", "hostname") == field
    assert assets("types", "fields", "list", server) == {"items": [field]}
    assets("types", "fields", "add", server, "hostname", "--type", "integer", error="asset_field_conflict")
    assert assets("types", "fields", "add", router, "hostname", "--type", "text")["id"] != field["id"]
    for name in ("UPPER", "serial_number", "type", "x-y", "1ram", "x');", "a" * 65):
        assets("types", "fields", "add", server, name, "--type", "text", error="invalid_field_name")
    assets("types", "fields", "add", server, "rating", "--type", "float", error="invalid_field_type")
    assets("types", "fields", "list", "Unknown", error="asset_type_not_found")
    assets("types", "fields", "get", server, "missing", error="asset_field_not_found")


@pytest.fixture
def server_fields(assets):
    server = assets("types", "create", "Server")["id"]
    for name, kind in (("hostname", "text"), ("ram_gb", "integer"), ("active", "boolean"), ("installed", "date")):
        assets("types", "fields", "add", server, name, "--type", kind)
    return server


def test_typed_properties_atomic_create_update_and_clear(assets, server_fields):
    assets("create", "Bad", "--type", server_fields, "--property", "installed=2026-02-29",
           error="invalid_property_value")
    assert assets("list")["items"] == []
    row = assets("create", "Pi", "--type", server_fields, "--property", "hostname=Ž=été",
                 "--property", "ram_gb=+00", "--property", "active=false", "--property", "installed=2024-02-29")
    aid = row["id"]
    assert row["properties"] == {"hostname": "Ž=été", "ram_gb": 0, "active": False, "installed": "2024-02-29"}
    assert type(row["properties"]["active"]) is bool and type(row["properties"]["ram_gb"]) is int
    assert assets("get", aid) == row
    for invalid in ("ram_gb=3.0", "ram_gb=1_000", "ram_gb=9223372036854775808", "active=1",
                    "installed=20240229", "installed=2024-2-29", "installed=2023-02-29"):
        assets("update", aid, "--name", "Changed", "--clear-property", "hostname",
               "--property", invalid, error="invalid_property_value")
        assert assets("get", aid) == row
    assets("update", aid, "--property", "installed=2026-11-24", "--property", "ram_gb=3.0",
           error="invalid_property_value")
    assert assets("get", aid) == row
    assets("update", aid, "--property", "hostname=" + "a" * 4097, error="invalid_property_value")
    assets("update", aid, "--property", "hostname", error="invalid_arguments")
    assets("update", aid, "--property", "ram_gb=1", "--property", "ram_gb=2", error="invalid_arguments")
    assets("update", aid, "--property", "missing=x", error="asset_field_not_found")
    assets("update", aid, "--clear-property", "missing", error="asset_field_not_found")
    assets("update", aid, "--clear-property", "ram_gb", "--property", "ram_gb=8", error="invalid_arguments")
    update = assets("update", aid, "--location", "Lab", "--property", "hostname=", "--property", "ram_gb=0",
                    "--clear-property", "installed")
    assert update["location"] == "Lab"
    assert update["properties"] == {"hostname": "", "ram_gb": 0, "active": False}
    assert type(update["properties"]["ram_gb"]) is int and type(update["properties"]["active"]) is bool
    assert assets("find", "--property", "hostname=", "--property", "ram_gb=0",
                  "--property", "active=false", "--view", "full")["items"] == [update]
    assert assets("update", aid, "--clear-property", "installed") == update
    assert assets("types", "fields", "get", server_fields, "installed")["data_type"] == "date"


def test_exact_custom_search_and_lifecycle(assets, server_fields):
    router = assets("types", "create", "Router")["id"]
    assets("types", "fields", "add", router, "ram_gb", "--type", "text")
    other = assets("create", "Router", "--type", router, "--property", "ram_gb=08")
    typed = assets("create", "Pi", "--type", server_fields, "--property", "hostname=Micasa",
                   "--property", "ram_gb=8", "--property", "active=true", "--property", "installed=2026-11-23")
    aid = typed["id"]
    for value in ("hostname=Micasa", "ram_gb=8", "active=true", "installed=2026-11-23"):
        assert assets("find", "--property", value, "--view", "full")["items"] == [typed]
    assert assets("find", "--property", "ram_gb=08", "--type", router, "--view", "full")["items"] == [other]
    assert assets("find", "--property", "ram_gb=08", "--type", server_fields, "--view", "full")["items"] == [typed]
    assert {item["id"] for item in assets("find", "--property", "ram_gb=08")["items"]} == {aid, other["id"]}
    assert assets("find", "--type", server_fields, "--property", "ram_gb=+08",
                  "--property", "active=true", "--name", "pI", "--view", "full")["items"] == [typed]
    for value in ("hostname=micasa", "hostname=Mica", "active=false", "hostname=' OR 1=1"):
        assert assets("find", "--property", value)["items"] == []
    assets("find", "--property", "active=perhaps", error="invalid_property_value")
    assets("find", "--property", "bogus=1", error="asset_field_not_found")
    assets("find", "--type", router, "--property", "active=true", error="asset_field_not_found")
    assets("update", aid, "--type", router, error="asset_type_has_properties")
    deleted = assets("delete", aid, "--yes")
    assert deleted["properties"] == typed["properties"]
    assert assets("find", "--property", "active=true")["items"] == []
    assert assets("find", "--property", "active=true", "--status", "soft_deleted", "--view", "full")["items"] == [deleted]
    assert assets("get", aid, "--include-deleted") == deleted
    restored = assets("restore", aid)
    assert restored["id"] == aid and restored["properties"] == typed["properties"]
    assets("update", aid, "--clear-property", "ram_gb", "--clear-property", "hostname",
           "--clear-property", "active", "--clear-property", "installed")
    moved = assets("update", aid, "--type", router, "--property", "ram_gb=08")
    assert (moved["id"], moved["type_id"], moved["properties"]) == (aid, router, {"ram_gb": "08"})


def test_custom_properties_are_workspace_local_and_have_type_constraints(cli, assets, server_fields, tmp_path):
    field = assets("types", "fields", "get", server_fields, "hostname")
    item = assets("create", "Pi", "--type", server_fields, "--property", "hostname=private")
    router = assets("types", "create", "Router")["id"]
    target = assets("create", "Router", "--type", router)["id"]
    with closing(sqlite3.connect(tmp_path / DATABASE)) as db:
        db.execute("PRAGMA foreign_keys=ON")
        with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
            db.execute("INSERT INTO asset_field_values VALUES(?,?,?,?)", (target, field["id"], router, "invalid"))
        with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
            db.execute("UPDATE assets SET type_id=? WHERE id=?", (router, item["id"]))
    second = tmp_path / "another"
    second.mkdir(mode=0o700)
    cli("modules", "install", "assets", "-d", second, "--yes")
    cli("assets", "-d", second, "types", "create", "Server")
    cli("assets", "-d", second, "get", item["id"], error="asset_not_found")
    cli("assets", "-d", second, "find", "--property", "hostname=private", error="asset_field_not_found")


@pytest.fixture
def a2_database(a1_database):
    path, kind, active, deleted = a1_database
    field_id = str(uuid4())
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript((PROJECT / "tests/fixtures/assets_a2.sql").read_text())
        db.execute("INSERT INTO asset_fields VALUES(?,?,?,?,?,?)",
                   (field_id, kind, "ram_gb", "integer", "Memory", "2026-11-02T00:00:00Z"))
        db.executemany("INSERT INTO asset_field_values VALUES(?,?,?,?)",
                       [(active, field_id, kind, "8"), (deleted, field_id, kind, "0")])
    return path, kind, active, deleted


def test_a2_upgrade_preserves_properties_and_backfills_graph(cli, assets, a2_database, tmp_path):
    path, kind, active, deleted = a2_database
    history = _historical_rows(path)
    before = path.read_bytes()
    graph = tmp_path / ".cerebro/graph.sqlite3"
    graph_before = graph.read_bytes()
    assets("list", error="assets_upgrade_required")
    assert path.read_bytes() == before and graph.read_bytes() == graph_before
    cli("modules", "install", "assets")
    assert _historical_rows(path) == history
    assert assets("types", "fields", "get", kind, "ram_gb")["description"] == "Memory"
    assert assets("get", active)["properties"] == {"ram_gb": 8}
    assert assets("get", deleted, "--include-deleted")["properties"] == {"ram_gb": 0}
    query = ("graph", "nodes", "list", "--module", "assets", "--status", "all")
    nodes = cli(*query)["data"]
    assert {node["entity_uid"]: node["status"] for node in nodes} == {active: "active", deleted: "soft_deleted"}
    cli("modules", "install", "assets")
    cli("graph", "sync")
    assert cli(*query)["data"] == nodes
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (4,)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert _pending(path) == {}


def test_a2_upgrade_rolls_back_on_outbox_ddl_failure(a2_database, tmp_path, monkeypatch):
    from cerebro.core.modules import install_module
    from cerebro.module_sdk import ModuleError
    from cerebro.modules.assets import storage

    path, *_ = a2_database
    manifest = tmp_path / ".cerebro/modules/assets/module.json"
    before, receipt = path.read_bytes(), manifest.read_bytes()
    monkeypatch.setitem(storage.SCHEMA_V3_ADDITIONS, "fail", "CREATE TABLE assets (already_exists TEXT)")
    with pytest.raises(ModuleError, match="existing data was not reset"):
        install_module(tmp_path, "assets")
    assert path.read_bytes() == before and manifest.read_bytes() == receipt
    assert not (manifest.parent.parent / "assets.disabled").exists()


def _pending(path):
    with closing(sqlite3.connect(path)) as db:
        return dict(db.execute("SELECT entity_uid, revision FROM graph_outbox"))


def test_graph_identity_relationships_and_lifecycle(cli, assets, server_fields, tmp_path):
    cli("modules", "install", "learning")
    concept = cli("learning", "concepts", "create", "Docker")["data"]
    left = assets("create", "Pi", "--type", server_fields, "--property", "hostname=private")
    right = assets("create", "Router", "--type", server_fields)
    left_ref, right_ref = (f"assets:asset:{item['id']}" for item in (left, right))
    learning_ref = f"learning:concept:{concept['id']}"
    resolver = ("graph", "nodes", "resolve")
    node = cli(*resolver, left_ref)["data"]
    assert node == {
        "node_uid": node["node_uid"], "module_key": "assets", "entity_type": "asset",
        "entity_uid": left["id"], "local_id": left["id"], "status": "active",
        "created_at": left["created_at"], "updated_at": left["updated_at"], "deleted_at": None,
        "reference": left_ref,
        "retrieval": {"command": ["assets", "get"],
                      "arguments": [{"name": "asset_id", "type": "uuid", "value": left["id"]}]},
    }
    cli(*resolver, "assets:asset:malformed", error="invalid_entity_reference")
    cli(*resolver, f"assets:property:{left['id']}", error="graph_entity_type_unsupported")
    relate = ("graph", "relate", "create", "--from", left_ref, "--to")
    cli(*relate, right_ref, "--type", "CONNECTED_TO", error="relationship_type_not_found")
    edge = cli(*relate, right_ref, "--type", "DEPENDS_ON")["data"]
    assert cli(*relate, right_ref, "--type", "DEPENDS_ON")["data"] == edge
    other = cli(*relate, learning_ref, "--type", "RELATED_TO")["data"]
    relations = ("graph", "relations", "list", "--node")
    expected = {edge["relationship_uid"], other["relationship_uid"]}
    assert {link["relationship_uid"] for link in cli(*relations, left_ref)["data"]} == expected

    aid = left["id"]
    updated = assets("update", aid, "--name", "Pi 5", "--property", "hostname=new-private")
    assert updated["name"] == "Pi 5" and updated["properties"]["hostname"] == "new-private"
    resolved = cli(*resolver, left_ref)["data"]
    assert resolved == {**node, "updated_at": updated["updated_at"]}
    assert _pending(tmp_path / DATABASE) == {}
    assert cli("graph", "relations", "get", edge["relationship_uid"])["data"]["usable"] is True
    deleted = assets("delete", aid, "--yes")
    assert cli(*resolver, left_ref)["data"] == {
        **resolved, "updated_at": deleted["updated_at"], "deleted_at": deleted["deleted_at"], "status": "soft_deleted",
        "retrieval": {**resolved["retrieval"], "flags": ["--include-deleted"]},
    }
    assert [item["entity_uid"] for item in cli("graph", "nodes", "list", "--module", "assets")["data"]] == [right["id"]]
    cli(*relate, right_ref, "--type", "USES", error="graph_node_inactive")
    assert cli(*relations, left_ref)["data"] == []
    history = cli(*relations, left_ref, "--include-inactive")["data"]
    assert {link["relationship_uid"] for link in history} == expected
    assert all(not link["usable"] and link["status"] == "active" for link in history)
    restored = assets("restore", aid)
    assert restored["properties"] == updated["properties"]
    assert cli(*resolver, left_ref)["data"]["node_uid"] == node["node_uid"]
    assert {link["relationship_uid"] for link in cli(*relations, left_ref)["data"]} == expected

    cli("modules", "uninstall", "assets", input="DELETE\n")
    cli(*resolver, left_ref, error="graph_module_unavailable")
    retained = cli("graph", "nodes", "get", node["node_uid"])["data"]
    assert retained["status"] == "unavailable"
    assert cli(*relations, node["node_uid"])["data"] == []
    assert {link["relationship_uid"] for link in cli(*relations, node["node_uid"], "--include-inactive")["data"]} == expected
    cli("modules", "install", "assets")
    assert cli(*resolver, left_ref)["data"]["node_uid"] == node["node_uid"]
    assert {link["relationship_uid"] for link in cli(*relations, left_ref)["data"]} == expected
    second = tmp_path / "another"
    second.mkdir(mode=0o700)
    cli("modules", "install", "assets", "--yes", cwd=second)
    cli(*resolver, left_ref, cwd=second, error="graph_entity_not_found")
    cli("graph", "nodes", "get", node["node_uid"], cwd=second, error="graph_node_not_found")


def test_graph_failure_after_commit_reports_asset_id_and_retries(cli, assets, server_fields, tmp_path, monkeypatch):
    from typer.testing import CliRunner
    from cerebro.core.main_router import app
    from cerebro.module_sdk import Graph, ModuleError

    def failed_sync(*args):
        raise ModuleError("Injected Graph failure.", "graph_error")

    with monkeypatch.context() as patch:
        patch.setattr(Graph, "sync", failed_sync)
        result = CliRunner().invoke(app, ["assets", "-d", str(tmp_path), "create", "Pi", "--type", server_fields,
                                          "--property", "ram_gb=8"])
    assert result.exit_code == 1 and not result.stdout
    error = json.loads(result.stderr)
    _assert_error_code(error, "graph_sync_pending")
    assert error["committed"] is True
    assert "cerebro graph sync" in error["message"]
    aid = error["id"]
    assert assets("get", aid)["properties"] == {"ram_gb": 8}
    path = tmp_path / DATABASE
    assert set(_pending(path)) == {aid}
    ref = f"assets:asset:{aid}"
    cli("graph", "nodes", "resolve", ref, error="graph_sync_required")
    before = path.read_bytes()
    reconcile = cli("graph", "reconcile")["data"]
    assert reconcile["inspected"]["pending_events"] == 1
    assert path.read_bytes() == before
    cli("graph", "repair", "--apply")
    assert not _pending(path)
    assert list((tmp_path / ".cerebro").rglob("assets-before-repair-*.sqlite3"))
    node = cli("graph", "nodes", "resolve", ref)["data"]
    cli("graph", "sync")
    assert cli("graph", "nodes", "list", "--module", "assets")["data"] == [
        {key: value for key, value in node.items() if key not in {"local_id", "reference", "retrieval"}}
    ]


def test_graph_retry_after_interruption_before_acknowledgement(cli, assets, server_fields, tmp_path):
    script = """
import os
from cerebro.modules.assets.graph_adapter import AssetsSession
from cerebro.core.main_router import main

AssetsSession.acknowledge = lambda *args: os._exit(42)
main()
"""
    result = subprocess.run(
        [sys.executable, "-c", script, "assets", "create", "Pi", "--type", server_fields],
        cwd=tmp_path, env=source_environment(), text=True, capture_output=True, timeout=30,
    )
    assert result.returncode == 42, result.stdout + result.stderr
    asset, = assets("list")["items"]
    aid = asset["id"]
    path = tmp_path / DATABASE
    assert set(_pending(path)) == {aid}
    ref = f"assets:asset:{aid}"
    node = cli("graph", "nodes", "resolve", ref)["data"]
    cli("graph", "sync", error="recovery_pending")
    from cerebro.mutation import reestablish_protection
    reestablish_protection(tmp_path)
    cli("graph", "sync")
    assert not _pending(path)
    assert cli("graph", "nodes", "resolve", ref)["data"] == node


def test_deleted_asset_is_not_a_usable_endpoint_while_graph_delivery_is_pending(
    cli, assets, server_fields, tmp_path, monkeypatch,
):
    from typer.testing import CliRunner
    from cerebro.core.main_router import app
    from cerebro.module_sdk import Graph, ModuleError

    left, right = [assets("create", name, "--type", server_fields) for name in ("Pi", "Router")]
    aid = left["id"]
    ref = f"assets:asset:{aid}"
    node = cli("graph", "nodes", "resolve", ref)["data"]
    link = cli("graph", "relate", "create", "--from", ref, "--to", f"assets:asset:{right['id']}",
               "--type", "DEPENDS_ON")["data"]

    def failed_sync(*args):
        raise ModuleError("Injected Graph failure.", "graph_error")

    runner = CliRunner()
    command = ["assets", "-d", str(tmp_path), "delete", aid]
    with monkeypatch.context() as patch:
        patch.setattr(Graph, "sync", failed_sync)
        first = runner.invoke(app, [*command, "--yes"])
        retry = runner.invoke(app, command)
    assert first.exit_code == retry.exit_code == 1
    assert json.loads(first.stderr) == json.loads(retry.stderr)
    assert json.loads(retry.stderr)["code"] == "graph_sync_pending"
    deleted = assets("get", aid, "--include-deleted")
    assert deleted["deleted_at"] and set(_pending(tmp_path / DATABASE)) == {aid}
    assert cli("graph", "nodes", "get", node["node_uid"])["data"]["status"] == "active"
    cli("graph", "nodes", "resolve", ref, error="graph_sync_required")
    assert cli("graph", "relations", "list", "--node", node["node_uid"])["data"] == []
    history = cli("graph", "relations", "get", link["relationship_uid"], "--include-inactive")["data"]
    assert history["usable"] is False
    assert assets("delete", aid, "--yes") == deleted
    assert cli("graph", "nodes", "resolve", ref)["data"]["status"] == "soft_deleted"
    assert assets("restore", aid)["deleted_at"] is None
    assert cli("graph", "relations", "get", link["relationship_uid"])["data"] == link


def test_upgrade_retries_graph_delivery_without_changing_committed_nodes(cli, a2_database, tmp_path, monkeypatch):
    from cerebro.core.modules import install_module
    from cerebro.module_sdk import ModuleError
    from cerebro.modules.assets.graph_adapter import AssetsSession

    path, _, active, deleted = a2_database
    history = _historical_rows(path)

    def fail_acknowledgement(*args):
        raise ModuleError("Injected acknowledgement failure.", "assets_database_error")

    with monkeypatch.context() as patch:
        patch.setattr(AssetsSession, "acknowledge", fail_acknowledgement)
        with pytest.raises(ModuleError, match="Injected acknowledgement failure"):
            install_module(tmp_path, "assets")

    assert _historical_rows(path) == history
    assert set(_pending(path)) == {active, deleted}
    cli("assets", "list", error="module_not_installed")
    nodes_command = ("graph", "nodes", "list", "--module", "assets", "--status", "all")
    unavailable = cli(*nodes_command)["data"]
    assert len(unavailable) == 2 and {node["status"] for node in unavailable} == {"unavailable"}

    cli("modules", "install", "assets")
    assert not _pending(path)
    nodes = cli(*nodes_command)["data"]
    assert {node["node_uid"] for node in nodes} == {node["node_uid"] for node in unavailable}
    assert {node["entity_uid"]: node["status"] for node in nodes} == {active: "active", deleted: "soft_deleted"}


def test_install_retries_if_interrupted_before_sqlite_creates_a_journal(cli, tmp_path):
    script = """
import os
import sqlite3

connect = sqlite3.connect

def interrupt_assets(path, *args, **kwargs):
    if str(path).endswith("assets.sqlite3?mode=rw"):
        os._exit(42)
    return connect(path, *args, **kwargs)

sqlite3.connect = interrupt_assets
from cerebro.core.main_router import main

main()
"""
    stopped = subprocess.run(
        [sys.executable, "-c", script, "modules", "install", "assets", "--yes"],
        cwd=tmp_path, env=source_environment(), text=True, capture_output=True, timeout=30,
    )
    assert stopped.returncode == 42, stopped.stdout + stopped.stderr
    assert not (tmp_path / DATABASE).exists()
    cli("assets", "list", error="module_not_installed")
    from cerebro.mutation import reestablish_protection
    reestablish_protection(tmp_path)
    cli("modules", "install", "assets", "--yes")
    assert cli("assets", "list")["data"]["items"] == []


def test_install_preserves_receipt_when_database_is_missing_but_journal_exists(cli, assets, tmp_path):
    path = tmp_path / DATABASE
    retained = path.with_name("retained.sqlite3")
    path.rename(retained)
    original = retained.read_bytes()
    journal = path.with_name(path.name + "-journal")
    journal.write_bytes(b"Retained journal")
    journal.chmod(0o600)
    manifest = tmp_path / ".cerebro/modules/assets/module.json"
    receipt = manifest.read_bytes()

    cli("modules", "install", "assets", error="invalid_assets_schema")

    assert not path.exists()
    assert retained.read_bytes() == original and journal.read_bytes() == b"Retained journal"
    assert manifest.read_bytes() == receipt
    assert not (manifest.parent.parent / "assets.disabled").exists()


def test_install_reuses_committed_database_after_interruption_before_activation(cli, tmp_path):
    script = """
import os
from cerebro.core.main_router import main
from cerebro.modules.assets import storage

storage.seed_skill = lambda *args: os._exit(42)
main()
"""
    stopped = subprocess.run(
        [sys.executable, "-c", script, "modules", "install", "assets", "--yes"],
        cwd=tmp_path, env=source_environment(), text=True, capture_output=True, timeout=30,
    )
    assert stopped.returncode == 42, stopped.stdout + stopped.stderr
    path = tmp_path / DATABASE
    original = path.read_bytes()
    with closing(sqlite3.connect(path)) as db:
        identity = db.execute("SELECT database_id,profile_id FROM assets_metadata").fetchone()
    cli("assets", "list", error="module_not_installed")
    from cerebro.mutation import reestablish_protection
    reestablish_protection(tmp_path)
    result = cli("modules", "install", "assets", "--yes")
    assert (result["database_id"], result["profile_id"]) == identity
    assert path.read_bytes() == original
    assert cli("assets", "list")["data"]["items"] == []
