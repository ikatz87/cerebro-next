"""Exercise group management on the public CLI and frozen Assets schema."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime
import json
import sqlite3
from uuid import UUID

import pytest

from test_assets import (
    DATABASE,
    PROJECT,
    _historical_rows,
    _pending,
    a1_database as a1_database,
    a2_database as a2_database,
    assets as assets,
    cli as cli,
    server_fields as server_fields,
)


def short(record):
    return {"id": record["id"], "name": record["name"]}


def create_group(assets, name, *options):
    return assets("groups", "create", "-n", name, *options)


def group_get(assets, key):
    return assets("groups", "get", key)


def test_group_names_resolution_search_and_updates(cli, assets):
    primary = create_group(assets, "Dnevna soba", "--description", "Čitanje 100%_")
    laboratory = create_group(assets, "Straẞe Cafe\u0301")
    assert UUID(primary["id"]).version == 4
    assert datetime.fromisoformat(primary["created_at"]).utcoffset().total_seconds() == 0
    assert primary["created_at"] == primary["updated_at"] and primary["deleted_at"] is None
    assert laboratory["name"] == "Straẞe Cafe\u0301"
    assert group_get(assets, "STRASSE CAFÉ")["id"] == laboratory["id"]
    assert group_get(assets, "straß")["id"] == laboratory["id"]
    assets("groups", "create", "-n", " strasse cafe\u0301 ", error="asset_group_name_conflict")
    assets("groups", "create", "-n", " ", error="invalid_name")
    assert group_get(assets, "dnevna")["id"] == primary["id"]
    assert group_get(assets, primary["id"].upper())["id"] == primary["id"]

    other = create_group(assets, "Dnevna soba i trpezarija")
    assert group_get(assets, "dnevna SOBA")["id"] == primary["id"]
    response = cli("assets", "groups", "get", "dnevna", error="asset_group_ambiguous")
    assert {candidate["id"]: candidate["name"] for candidate in response["candidates"]} == {
        primary["id"]: primary["name"], other["id"]: other["name"],
    }
    assert assets("groups", "find", "--query", "ČITANJE")["items"] == [short(primary)]
    assert assets("groups", "find", "--query", "%_")["items"] == [short(primary)]
    assert assets("groups", "find", "--query", "100xx")["items"] == []
    assert assets("groups", "find", "--query", "dnevna")["items"] == [short(other), short(primary)]

    assets("groups", "update", primary["id"], error="invalid_arguments")
    assets("groups", "update", primary["id"], "--name", other["name"], error="asset_group_name_conflict")
    unchanged = assets("groups", "update", primary["id"], "--name", primary["name"],
                       "--description", primary["description"])
    assert unchanged == group_get(assets, primary["id"])
    assert unchanged["updated_at"] == primary["updated_at"]
    renamed = assets("groups", "update", "DNEVNA SOBA", "--name", "Biblioteka", "--description", "")
    assert renamed["id"] == primary["id"] and renamed["created_at"] == primary["created_at"]
    assert renamed["updated_at"] > primary["updated_at"] and renamed["description"] is None
    assert group_get(assets, primary["id"]) == renamed
    create_group(assets, primary["id"])
    assert group_get(assets, primary["id"]) == renamed


def test_asset_assignment_filtering_views_and_group_timestamps(assets, server_fields):
    home = create_group(assets, "Dnevna soba")
    lab = create_group(assets, "Homelab")
    television = assets("types", "create", "Television")
    tv = assets("create", "Samsung OLED", "--type", television["id"], "--group", "DNEVNA SOBA")
    pi = assets("create", "Samsung Pi", "--type", server_fields, "--group", "dnevna",
                "--property", "hostname=primary", "--serial-number", "001")
    spare = assets("create", "Spare Pi", "--type", server_fields)
    assert tv["group_id"] == pi["group_id"] == home["id"]
    assert spare["group_id"] is None
    assert group_get(assets, home["id"])["updated_at"] > home["updated_at"]
    assert group_get(assets, home["id"])["active_asset_count"] == 2
    assert group_get(assets, lab["id"])["updated_at"] == lab["updated_at"]

    expected = [short(pi), short(tv)]
    for command in ("list", "find", "search"):
        assert assets(command, "--group", "Dnevna soba")["items"] == expected
        assert assets(command, "--group", home["id"], "--type", "Television")["items"] == [short(tv)]
        assert assets(command, "--group", "dnevna", "--type", "Server", "--name", "Samsung",
                      "--property", "hostname=primary")["items"] == [short(pi)]
        assert assets(command, "--ungrouped")["items"] == [short(spare)]
        assets(command, "--group", "dnevna", "--ungrouped", error="invalid_arguments")

    standard = assets("list", "--group", "dnevna", "--view", "standard")["items"][0]
    assert standard["type_id"] == server_fields
    assert standard["group_id"] == home["id"] and standard["group_name"] == home["name"]
    assert "properties" not in standard
    assert assets("list", "--group", "dnevna", "--view", "full")["items"][0] == pi
    assert assets("get", pi["id"]) == pi

    source = group_get(assets, home["id"])
    after_property = assets("update", pi["id"], "--property", "hostname=new")
    assert group_get(assets, home["id"]) == source
    assets("update", pi["id"], "--group", "homelab", "--clear-group", error="invalid_arguments")
    assets("update", pi["id"], "--group", "homelab", "--property", "ram_gb=not-int", answer="yes", error="invalid_property_value")
    assert assets("get", pi["id"]) == after_property
    assert group_get(assets, home["id"]) == source
    assert group_get(assets, lab["id"])["updated_at"] == lab["updated_at"]

    assets("update", pi["id"], "--group", lab["id"], answer="n", status="cancelled")
    assert assets("get", pi["id"]) == after_property
    moved = assets("update", pi["id"], "--group", lab["id"], answer="yes")
    assert moved == {
        **after_property, "group_id": lab["id"], "group_name": lab["name"], "updated_at": moved["updated_at"],
    }
    assert moved["updated_at"] > after_property["updated_at"]
    for old, count in ((source, 1), (lab, 1)):
        current = group_get(assets, old["id"])
        assert current["updated_at"] > old["updated_at"] and current["active_asset_count"] == count
    destination = group_get(assets, lab["id"])
    assert assets("update", pi["id"], "--group", "HOMELAB") == moved
    assert group_get(assets, lab["id"]) == destination
    cleared = assets("update", pi["id"], "--clear-group", answer="yes")
    assert cleared["group_id"] is None and cleared["group_name"] is None
    assert assets("update", pi["id"], "--clear-group") == cleared
    assert group_get(assets, lab["id"])["updated_at"] > destination["updated_at"]
    assert assets("list", "--ungrouped")["items"] == [short(pi), short(spare)]

    create_group(assets, "Dnevna kancelarija")
    assets("create", "Ambiguous", "--type", "Server", "--group", "dnevna", error="asset_group_ambiguous")
    assets("create", "Missing", "--type", "Server", "--group", "missing", error="asset_group_not_found")
    assert assets("list")["matching_count"] == 3


def test_group_and_asset_pages_last_order_and_tiebreakers(assets, tmp_path):
    first = create_group(assets, "Workshop")
    second = create_group(assets, "Office")
    third = create_group(assets, "Homelab")
    assets("types", "create", "Server")
    pi = assets("create", "Pi", "--type", "Server", "--group", first["id"])
    router = assets("create", "Router", "--type", "Server", "--group", second["id"])
    spare = assets("create", "Spare", "--type", "Server", "--group", first["id"])

    group_page = assets("groups", "list")
    assert group_page["items"] == [short(first), short(second), short(third)]
    assert group_page["limit"] == 20 and group_page["offset"] == 0
    assert assets("groups", "list", "--last", 1)["items"] == [short(first)]
    assert assets("groups", "list", "--limit", 1, "--offset", 1)["items"] == [short(second)]
    standard = assets("groups", "list", "--view", "standard")["items"][0]
    assert standard["active_asset_count"] == 2 and standard["updated_at"] == group_get(assets, first["id"])["updated_at"]
    assert assets("groups", "list", "--view", "full")["items"][0] == group_get(assets, first["id"])
    assert assets("list", "--last", 2)["items"] == [short(spare), short(router)]
    assert assets("list", "--type", "Server", "--last", 1)["items"] == [short(spare)]
    assert assets("list", "--group", "work", "--last", 1)["items"] == [short(spare)]
    page = assets("list", "--group", "work", "--limit", 1)
    assert page["items"] == [short(spare)]
    assert (page["matching_count"], page["returned_count"], page["limit"], page["offset"], page["next_offset"]) == (
        2, 1, 1, 0, 1,
    )
    remaining = assets("list", "--group", "work", "--limit", 1, "--offset", page["next_offset"])
    assert remaining["items"] == [short(pi)] and remaining["next_offset"] is None

    for command in (("list",), ("groups", "list")):
        assets(*command, "--last", 1, "--limit", 1, error="invalid_arguments")
        assets(*command, "--last", 1, "--offset", 0, error="invalid_arguments")
        assets(*command, "--limit", 0, error={"invalid_arguments", "invalid_pagination"})
        assets(*command, "--last", 10001, error={"invalid_arguments", "invalid_pagination"})
        assets(*command, "--offset", -1, error={"invalid_arguments", "invalid_pagination"})

    with closing(sqlite3.connect(tmp_path / DATABASE)) as db, db:
        db.execute("UPDATE assets SET updated_at=(SELECT min(created_at) FROM assets)")
        db.execute("UPDATE asset_groups SET updated_at=(SELECT min(created_at) FROM asset_groups)")
    assert assets("list", "--last", 2)["items"] == sorted(map(short, (pi, router, spare)), key=lambda row: row["id"])[:2]
    assert assets("groups", "list", "--last", 2)["items"] == sorted(
        map(short, (first, second, third)), key=lambda row: row["id"],
    )[:2]


def test_group_statistics_trash_safety_and_restore_conflicts(cli, assets, server_fields):
    garage = create_group(assets, "Garaža")
    create_group(assets, "Workshop")
    router_type = assets("types", "create", "Router")["id"]
    pi = assets("create", "Pi", "--type", "Server", "--group", garage["id"])
    router = assets("create", "Router", "--type", router_type, "--group", "gara")
    spare = assets("create", "Spare", "--type", "Server")
    assets("delete", spare["id"], "-y")

    counts = assets("groups", "stats", "--limit", 1)
    assert {key: counts[key] for key in (
        "total_active_groups", "total_active_assets", "grouped_asset_count", "ungrouped_asset_count",
    )} == {"total_active_groups": 2, "total_active_assets": 2, "grouped_asset_count": 2, "ungrouped_asset_count": 0}
    assert counts["next_offset"] == 1 and counts["items"][0]["active_asset_count"] == 2
    scoped = assets("groups", "stats", "--group", "GARA")
    assert scoped["group"]["id"] == garage["id"] and scoped["group"]["active_asset_count"] == 2
    assert {item["type_id"]: item["active_asset_count"] for item in scoped["items"]} == {
        router_type: 1, server_fields: 1,
    }

    response = cli("assets", "groups", "delete", garage["id"], "-y", error="asset_group_not_empty")
    assert response["id"] == garage["id"] and response["name"] == garage["name"]
    assert response["active_asset_count"] == 2
    assets("groups", "delete", "gara", "-y", error="asset_group_not_found")
    assets("update", router["id"], "--clear-group", answer="yes")
    stable = group_get(assets, garage["id"])
    deleted_asset = assets("delete", pi["id"], "-y")
    assert deleted_asset["group_id"] == garage["id"]
    after_delete = group_get(assets, garage["id"])
    assert after_delete["updated_at"] > stable["updated_at"] and after_delete["active_asset_count"] == 0
    assets("restore", pi["id"])
    after_restore = group_get(assets, garage["id"])
    assert after_restore["updated_at"] > after_delete["updated_at"] and after_restore["active_asset_count"] == 1
    assets("delete", pi["id"], "-y")

    assets("groups", "delete", garage["id"], error="confirmation_required")
    assets("groups", "delete", garage["id"], input="yes\n", error="confirmation_required")
    gone = assets("groups", "delete", "GARAŽA", "-y")
    assert gone["id"] == garage["id"] and gone["updated_at"] == gone["deleted_at"]
    assert [item["id"] for item in assets("groups", "trash", "list", "--last", 1)["items"]] == [garage["id"]]
    assert assets("groups", "trash", "list", "--view", "full")["items"] == [gone]
    assert assets("groups", "stats")["total_active_groups"] == 1
    assert assets("groups", "stats")["ungrouped_asset_count"] == 1
    assets("restore", pi["id"], error="asset_group_deleted")
    assert assets("get", pi["id"], "--include-deleted")["group_id"] == garage["id"]
    assets("create", "Deleted group", "--type", "Server", "--group", garage["id"], error="asset_group_deleted")
    assets("update", router["id"], "--group", garage["id"], error="asset_group_deleted")
    replacement = create_group(assets, "garaža")
    assets("groups", "restore", "GARAŽA", error="asset_group_ambiguous")
    response = cli("assets", "groups", "delete", "GARAŽA", "-y", error="asset_group_ambiguous")
    assert {candidate["id"] for candidate in response["candidates"]} == {garage["id"], replacement["id"]}
    assets("groups", "restore", garage["id"], error="asset_group_name_conflict")
    assets("groups", "update", replacement["id"], "--name", "Parking")
    restored = assets("groups", "restore", garage["id"])
    assert restored["id"] == garage["id"] and restored["deleted_at"] is None
    assert restored["created_at"] == garage["created_at"]
    assert assets("restore", pi["id"])["group_id"] == garage["id"]
    assert assets("groups", "trash", "list")["items"] == []


def test_migrate_frozen_a3_with_graph_relationship_and_retry(
    cli, assets, a2_database, tmp_path, monkeypatch,
):
    from cerebro.core.modules import install_module
    from cerebro.module_sdk import ModuleError
    from cerebro.modules.assets import storage

    path, _, active, deleted = a2_database
    old_schema_rows = path.read_bytes()
    cli("modules", "install", "assets")
    cli("modules", "install", "notes")
    note = cli("notes", "create", "--title", "Archive", "--content", "Equipment records")["data"]
    active_ref = f"assets:asset:{active}"
    deleted_ref = f"assets:asset:{deleted}"
    resolve = ("graph", "nodes", "resolve")
    old_nodes = [cli(*resolve, ref)["data"] for ref in (active_ref, deleted_ref)]
    link = cli("graph", "relate", "create", "--from", active_ref, "--to", f"notes:note:{note['id']}",
               "--type", "RELATED_TO")["data"]
    path.write_bytes(old_schema_rows)
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript((PROJECT / "tests/fixtures/assets_a3.sql").read_text())
        db.execute("INSERT INTO graph_outbox VALUES (?,?)", (deleted, "legacy-pending-revision"))
    old_receipt = tmp_path / ".cerebro/modules/assets/module.json"
    old_graph = tmp_path / ".cerebro/graph.sqlite3"
    with closing(sqlite3.connect(old_graph)) as db, db:
        db.execute("UPDATE graph_modules SET module_schema_version=3 WHERE module_name='assets'")
    original_bytes, receipt_bytes, graph_bytes = path.read_bytes(), old_receipt.read_bytes(), old_graph.read_bytes()
    history = _historical_rows(path)

    assets("groups", "list", error="assets_upgrade_required")
    with monkeypatch.context() as patch:
        patch.setitem(storage.SCHEMA_V4_ADDITIONS, "fail", "CREATE TABLE assets (already_exists TEXT)")
        with pytest.raises(ModuleError, match="existing data was not reset"):
            install_module(tmp_path, "assets")
    assert (path.read_bytes(), old_receipt.read_bytes(), old_graph.read_bytes()) == (
        original_bytes, receipt_bytes, graph_bytes,
    )
    assert not (old_receipt.parent.parent / "assets.disabled").exists()

    assert storage.install_assets(tmp_path)["schema_version"] == 4
    assert _pending(path) == {deleted: "legacy-pending-revision"}
    assert _historical_rows(path) == history
    cli("modules", "install", "assets")
    assert _pending(path) == {}
    with closing(sqlite3.connect(old_graph)) as db:
        assert db.execute(
            "SELECT module_schema_version FROM graph_modules WHERE module_name='assets'",
        ).fetchone() == (4,)
    assert assets("groups", "list")["items"] == []
    assert assets("get", active)["properties"] == {"ram_gb": 8}
    assert assets("get", deleted, "--include-deleted")["properties"] == {"ram_gb": 0}
    assert assets("list", "--status", "all", "--ungrouped")["matching_count"] == 2
    assert [cli(*resolve, ref)["data"] for ref in (active_ref, deleted_ref)] == old_nodes
    assert cli("graph", "relations", "get", link["relationship_uid"])["data"] == link
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("PRAGMA quick_check").fetchone() == ("ok",)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert db.execute("SELECT count(*) FROM assets WHERE group_id IS NOT NULL").fetchone() == (0,)


def test_group_graph_identity_relationships_workspace_and_reinstall(cli, assets, tmp_path):
    cli("modules", "install", "notes")
    note = cli("notes", "create", "--title", "Lighting", "--content", "Maintenance manual")["data"]
    room = create_group(assets, "Living room")
    other = create_group(assets, "Workshop")
    assets("types", "create", "Server")
    asset = assets("create", "Pi", "--type", "Server", "--group", room["id"])
    asset_ref, group_ref = f"assets:asset:{asset['id']}", f"assets:group:{room['id']}"
    note_ref = f"notes:note:{note['id']}"
    resolve = ("graph", "nodes", "resolve")
    relations = ("graph", "relations", "list", "--node")
    assert cli(*relations, group_ref)["data"] == []
    assert cli(*relations, asset_ref)["data"] == []
    group_node, asset_node = (cli(*resolve, ref)["data"] for ref in (group_ref, asset_ref))

    links = {}
    for ref in (asset_ref, group_ref):
        links[ref] = cli("graph", "relate", "create", "--from", ref, "--to", note_ref,
                         "--type", "RELATED_TO")["data"]["relationship_uid"]
    renamed = assets("groups", "update", room["id"], "--name", "Media room")
    assert assets("get", asset["id"])["group_name"] == renamed["name"]
    assert cli(*resolve, group_ref)["data"] == {**group_node, "updated_at": renamed["updated_at"]}
    moved = assets("update", asset["id"], "--group", other["id"])
    assert cli(*resolve, asset_ref)["data"] == {**asset_node, "updated_at": moved["updated_at"]}
    assert cli("graph", "relations", "get", links[asset_ref])["data"]["usable"] is True
    recorder = assets("create", "Recorder", "--type", "Server", "--group", room["id"])
    assets("delete", recorder["id"], "-y")
    assets("groups", "delete", room["id"], "-y")
    assert cli(*resolve, group_ref)["data"]["status"] == "soft_deleted"
    assert cli(*relations, group_ref)["data"] == []
    assert cli("graph", "relations", "get", links[group_ref], "--include-inactive")["data"]["usable"] is False

    cli("modules", "uninstall", "assets", input="DELETE\n")
    cli(*resolve, group_ref, error="graph_module_unavailable")
    assets("groups", "list", error="module_not_installed")
    cli("modules", "install", "assets")
    assert assets("get", asset["id"])["group_id"] == other["id"]
    assert assets("get", recorder["id"], "--include-deleted")["group_id"] == room["id"]
    assert assets("groups", "trash", "list")["items"] == [short(renamed)]
    assets("groups", "restore", room["id"])
    assert cli(*resolve, group_ref)["data"]["node_uid"] == group_node["node_uid"]
    assert cli(*resolve, asset_ref)["data"]["node_uid"] == asset_node["node_uid"]
    assert all(cli("graph", "relations", "get", uid)["data"]["usable"] for uid in links.values())
    assert cli("graph", "check")["data"]["integrity"] == "ok"

    separate = tmp_path / "separate"
    separate.mkdir(mode=0o700)
    nested = tmp_path / "nested"
    nested.mkdir(mode=0o700)
    cli("modules", "install", "assets", "-y", cwd=separate)
    cli("assets", "groups", "get", room["id"], cwd=separate, error="asset_group_not_found")
    cli(*resolve, group_ref, cwd=separate, error="graph_entity_not_found")
    cli("assets", "groups", "list", cwd=nested, error="workspace_not_registered")
    assert cli("assets", "-d", tmp_path, "groups", "get", room["id"], cwd=nested)["data"]["id"] == room["id"]
    assert cli("assets", "groups", "create", "-n", renamed["name"], cwd=separate)["data"]["id"] != room["id"]


def test_membership_timestamps_recover_through_graph_outbox(cli, assets, tmp_path, monkeypatch):
    from typer.testing import CliRunner

    from cerebro.core.main_router import app
    from cerebro.module_sdk import Graph, ModuleError

    assets("types", "create", "Server")
    runner = CliRunner()
    command = ["assets", "-d", str(tmp_path)]

    def failed_sync(*args):
        raise ModuleError("Injected Graph failure.", "graph_error")

    with monkeypatch.context() as patch:
        patch.setattr(Graph, "sync", failed_sync)
        result = runner.invoke(app, [*command, "groups", "create", "-n", "Lab"])
    assert result.exit_code == 1
    error = json.loads(result.stderr)
    assert error["code"] == "graph_sync_pending" and error["committed"]
    group = group_get(assets, error["id"])
    assert group["name"] == "Lab"
    ref = f"assets:group:{group['id']}"
    cli("graph", "nodes", "resolve", ref, error="graph_sync_required")
    cli("graph", "repair", "--apply")
    assert cli("graph", "nodes", "resolve", ref)["data"]["updated_at"] == group["updated_at"]

    with monkeypatch.context() as patch:
        patch.setattr(Graph, "sync", failed_sync)
        result = runner.invoke(app, [*command, "create", "Pi", "--type", "Server", "--group", group["id"]])
    assert result.exit_code == 1
    error = json.loads(result.stderr)
    assert error["code"] == "graph_sync_pending" and error["committed"]
    assert assets("get", error["id"])["group_id"] == group["id"]
    current = group_get(assets, group["id"])
    assert current["updated_at"] > group["updated_at"] and current["active_asset_count"] == 1
    assert set(_pending(tmp_path / DATABASE)) == {error["id"]}
    with closing(sqlite3.connect(tmp_path / DATABASE)) as db:
        assert db.execute("SELECT entity_uid FROM group_graph_outbox").fetchall() == [(group["id"],)]
    assert cli("graph", "reconcile")["data"]["inspected"]["pending_events"] == 2
    cli("graph", "sync")
    assert cli("graph", "nodes", "resolve", ref)["data"]["updated_at"] == current["updated_at"]
    assert _pending(tmp_path / DATABASE) == {}
    with closing(sqlite3.connect(tmp_path / DATABASE)) as db:
        assert db.execute("SELECT entity_uid FROM group_graph_outbox").fetchall() == []


def test_group_deletion_and_asset_assignment_are_serialized(assets, tmp_path):
    from cerebro.module_sdk import ModuleError
    from cerebro.modules.assets import groups, service

    group = create_group(assets, "Garage")
    assets("types", "create", "Server")

    def attempt(action, *args, **kwargs):
        try:
            action(tmp_path, *args, **kwargs)
        except ModuleError as exc:
            return exc.code
        return "success"

    with ThreadPoolExecutor(max_workers=2) as executor:
        assignment = executor.submit(
            attempt, service.create_asset, "Pi", "Server", group=group["id"],
        )
        deletion = executor.submit(attempt, groups.delete_group, group["id"])
        outcome = assignment.result(), deletion.result()
    assert outcome in {("success", "asset_group_not_empty"), ("asset_group_deleted", "success")}
    if outcome[0] == "success":
        assert group_get(assets, group["id"])["active_asset_count"] == 1
        assert assets("list", "--group", group["id"])["matching_count"] == 1
    else:
        assert assets("list")["items"] == []
        assert assets("groups", "trash", "list")["items"] == [short(group)]
