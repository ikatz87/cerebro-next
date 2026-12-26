"""Exercise Shopping S1 through its public CLI and Graph adapter."""

from concurrent.futures import ProcessPoolExecutor
import json
from pathlib import Path
import sqlite3
from uuid import UUID, uuid4

import pytest
from cli_terminal import local_terminal
from typer.testing import CliRunner

from cerebro.core.main_router import app
from cerebro.module_sdk import Graph, ModuleError
from cerebro.modules.shopping import service, storage
from cerebro.modules.shopping.graph_adapter import ShoppingAdapter, ShoppingSession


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


def invoke(root, *args, error=None, input=None):
    result = CliRunner().invoke(app, ["-d", str(root), *args], input=input, catch_exceptions=False)
    assert result.exit_code == (1 if error else 0), result.output
    return json.loads(result.stderr.splitlines()[-1] if error else result.stdout)


@pytest.fixture
def root(tmp_path):
    invoke(tmp_path, "modules", "install", "shopping", "--yes")
    return tmp_path


def shop(root, *args, error=None, input=None):
    result = invoke(root, "shopping", *args, error=error, input=input)
    if error:
        _assert_error_code(result, error)
        return result
    return result.get("data", result)


def create(root, name="Lidl", *args):
    return shop(root, "create", "-n", name, *args)


def add(root, name="Milk", *args, selector="Lidl", error=None):
    return shop(root, "add", "--list", selector, "-n", name, *args, error=error)


def test_names_identity_and_metadata(root):
    listing = create(root, "Čaj Straße", "--category", "Kućno", "--description", "Jedan\nDva")
    assert str(UUID(listing["id"], version=4)) == listing["id"]
    assert create(root, "Tools", "--type", "wishlist")["type"] == "wishlist"
    assert shop(root, "create", "-n", "c\u030cAJ STRASSE", error="duplicate_list")["existing_list"] == {
        "id": listing["id"], "name": "Čaj Straße",
    }
    assert shop(root, "get", "čaj STRASSE") == shop(root, "get", listing["id"].upper())
    uuid_named = create(root, listing["id"])
    assert shop(root, "get", listing["id"], error="ambiguous_list")["matches"][1]["id"] == uuid_named["id"]
    assert shop(root, "get", "name:" + listing["id"])["list"]["id"] == uuid_named["id"]
    assert shop(root, "get", "id:" + listing["id"])["list"]["id"] == listing["id"]
    random_name = str(uuid4())
    assert shop(root, "get", random_name, error="shopping_list_not_found")
    named = create(root, random_name)
    assert shop(root, "get", random_name)["list"]["id"] == named["id"]
    assert shop(root, "list", "--category", "KUĆNO")["items"] == [{"id": listing["id"], "name": listing["name"]}]
    assert shop(root, "update", listing["name"], error="invalid_arguments")
    unchanged = shop(root, "update", listing["name"], "--category", "Kućno")
    assert not unchanged["changed"] and unchanged["updated_at"] == listing["updated_at"]
    updated = shop(root, "update", listing["name"], "--name", "Weekly", "--clear", "category")
    assert updated["created_at"] == listing["created_at"] and updated["category"] is None
    assert shop(root, "get", "Weekly", "--view", "full")["list"]["description"] == "Jedan\nDva"


def test_duplicate_rules_and_explicit_edits(root):
    listing = create(root)
    first = add(root, "Čokolada", "--quantity", "2", "--unit", "kg", "--brand", "Štark")
    duplicate = add(root, "C\u030cOKOLADA", "--quantity", "9", "--unit", "KG", "--brand", "štark",
                    selector=listing["id"], error="duplicate_item")
    assert duplicate["existing_item"] == {
        "id": first["id"], "name": "Čokolada", "quantity": 2, "unit": "kg",
        "list": {"id": listing["id"], "name": "Lidl"},
    }
    assert add(root, "Čokolada", "--unit", "g", "--brand", "Štark")["id"] != first["id"]
    other = add(root, "Čokolada", "--unit", "kg")
    assert shop(root, "edit", other["id"], "--brand", "Štark", error="duplicate_item")
    assert shop(root, "edit", first["id"], "--quantity", "2.500000")["quantity"] == "2.5"
    assert shop(root, "edit", first["id"], "--quantity", "2.50")["changed"] is False
    assert shop(root, "edit", first["id"], "--clear", "brand", error="duplicate_item")
    assert add(root, selector="Missing", error="shopping_list_not_found")


def _concurrent_add(root):
    try:
        return "created", service.add_item(root, "Lidl", name="Yogurt")["id"]
    except ModuleError as exc:
        assert exc.code in {"duplicate_item", "recovery_busy"}
        return exc.code, exc.details["existing_item"]["id"] if exc.code == "duplicate_item" else None


def test_concurrent_adds_share_one_identity(root):
    create(root)
    with ProcessPoolExecutor(max_workers=5) as pool:
        results = list(pool.map(_concurrent_add, [root] * 10))
    assert [status for status, _ in results].count("created") == 1
    assert all(status in {"created", "duplicate_item", "recovery_busy"} for status, _ in results)
    assert len({identifier for status, identifier in results if status != "recovery_busy"}) == 1
    with storage.database(root, write=True) as db:
        fields = dict(db.execute("SELECT * FROM items").fetchone())
        fields["id"] = str(uuid4())
        columns = ", ".join(fields)
        values = ", ".join(f":{field}" for field in fields)
        with pytest.raises(sqlite3.IntegrityError, match="UNIQUE constraint"):
            db.execute(f"INSERT INTO items ({columns}) VALUES ({values})", fields)


@pytest.mark.parametrize(("options", "error"), [
    (("--quantity", "0"), "invalid_quantity"),
    (("--quantity", "-1"), "invalid_quantity"),
    (("--quantity", "1e-1"), "invalid_quantity"),
    (("--quantity", "0.0000001"), "invalid_quantity"),
    (("--quantity", "1000000000000"), "invalid_quantity"),
    (("--target-price", "10"), "currency_required"),
    (("--currency", "EUR"), "price_required"),
    (("--target-price", "10", "--currency", "XYZ"), "invalid_currency"),
    (("--target-price", "1.1", "--currency", "JPY"), "invalid_amount_precision"),
    (("--target-price", "-1", "--currency", "RSD"), "invalid_amount"),
    (("--target-price", "999999999999999", "--currency", "RSD"), "invalid_amount"),
    (("--url", "file:///etc/passwd"), "invalid_url"),
])
def test_input_validation(root, options, error):
    create(root)
    assert add(root, "Milk", *options, error=error)
    assert shop(root, "get", "Lidl")["matching_count"] == 0


def test_retrieval_views_order_and_filters(root):
    listing = create(root, "Lidl", "--category", "Market")
    wish = create(root, "Tools", "--type", "wishlist")
    note = "Želim  više\n" * 800
    item = add(root, "Jogurt", "--note", note, "--unit", "l", "--category", "Dairy", "--brand", "Mačka")
    add(root, "Flour", "--category", "Pantry")
    add(root, "Drill", "--note", "cordless", selector=wish["id"])
    assert shop(root, "list")["items"] == [{"id": wish["id"], "name": "Tools"}, {"id": listing["id"], "name": "Lidl"}]
    assert shop(root, "list", "--last", "1")["items"][0]["id"] == wish["id"]
    assert shop(root, "list", "--type", "shopping", "--view", "standard")["items"][0]["pending_count"] == 2
    assert shop(root, "list", "--view", "full")["items"][0] == wish
    assert shop(root, "list", "--last", "1", "--limit", "1", error="invalid_arguments")
    assert shop(root, "list", "--last", "1", "--offset", "0", error="invalid_arguments")
    assert shop(root, "list", "--limit", "101", error="invalid_arguments")
    first = shop(root, "get", "Lidl", "--limit", "1")
    assert (first["matching_count"], first["next_offset"]) == (2, 1)
    compact = {"id": item["id"], "name": "Jogurt", "quantity": 1, "unit": "l"}
    assert shop(root, "get", "Lidl", "--offset", "1")["items"] == [compact]
    assert shop(root, "get", "Lidl", "--category", "DAIRY", "--view", "standard")["items"][0]["note"] == note
    assert shop(root, "get", "Lidl", "--view", "full", "--offset", "1")["items"] == [item]
    assert shop(root, "find", error="invalid_arguments")
    assert shop(root, "find", "--query", " ", error="invalid_arguments")
    assert shop(root, "find", "--category", "dAiRy")["items"] == [{**compact, "list": first["list"]}]
    assert shop(root, "find", "--query", "MAČKA", "--category", "dairy", "--list", "lidl")["matching_count"] == 1
    assert shop(root, "find", "--query", "više", "--type", "wishlist")["matching_count"] == 0
    assert shop(root, "find", "--type", "wishlist")["items"][0]["name"] == "Drill"
    assert shop(root, "find", "--status", "all")["items"][0]["status"] == "pending"


def test_purchased_identity_money_history_and_repeat(root):
    listing = create(root)
    other = create(root, "Other")
    item = add(root, "Yogurt", "--target-price", "150.20", "--currency", "rsd")
    args = ("buy", "--list", "Lidl", "--item", item["id"])
    assert shop(root, "buy", "--list", other["id"], "--item", item["id"], error="item_list_mismatch")
    assert shop(root, *args, "--price", "14", "--currency", "EUR", error="currency_conflict")
    assert shop(root, *args, "--purchased-at", "2020-11-01T00:00:00", error="invalid_purchase_time")
    assert shop(root, *args, "--purchased-at", "9999-11-01T00:00:00Z", error="invalid_purchase_time")
    bought = shop(root, *args, "--price", "149.05", "--purchased-at", "2020-11-01T01:30:00+01:00")
    assert (bought["id"], bought["created_at"], bought["purchased_at"]) == (
        item["id"], item["created_at"], "2020-11-01T00:30:00.000000Z",
    )
    assert bought["purchase_price"] == "149.05" and bought["target_price"] == "150.20"
    assert shop(root, *args, "--price", "1", error="already_purchased")["item"]["purchase_price"] == "149.05"
    assert shop(root, "edit", item["id"], "--quantity", "3", error="item_not_pending")
    assert shop(root, "remove", item["id"], "--yes", error="item_not_pending")
    assert shop(root, "get", listing["id"])["items"] == []
    assert shop(root, "get", "Lidl", "--status", "purchased")["items"][0]["id"] == item["id"]
    repeated = add(root, "Yogurt", "--target-price", "10", "--currency", "EUR")
    assert repeated["id"] != item["id"]
    newer = shop(root, "buy", "--list", listing["id"], "--item", repeated["id"],
                 "--purchased-at", "2020-11-30T23:59:59.999999Z")
    assert newer["purchase_price"] is None and newer["target_price"] == "10.00"
    history = shop(root, "history", "--list", "Lidl", "--query", "yogurt", "--from", "2020-11-01",
                   "--to", "2020-11-30")["items"]
    assert [record["id"] for record in history] == [newer["id"], bought["id"]]
    assert "currency" not in history[0] and "purchase_price" not in history[0]
    assert history[1]["purchase_price"] == "149.05"
    assert shop(root, "history", "--last", "1")["items"] == history[:1]
    assert shop(root, "history", "--from", "2020-11-02")["items"] == history[:1]
    assert shop(root, "history", "--to", "2020-11-29")["items"] == history[1:]
    assert shop(root, "history", "--last", "1", "--limit", "1", error="invalid_arguments")
    assert shop(root, "history", "--from", "2020-12-01", "--to", "2020-11-01", error="invalid_time_range")


def test_trash_graph_relationships_and_reinstall(root):
    listing = create(root)
    purchased = add(root, "Milk")
    removed = add(root, "Cookie")
    graph = Graph(root)
    list_ref = f"shopping:list:{listing['id']}"
    item_ref = f"shopping:item:{purchased['id']}"
    removed_ref = f"shopping:item:{removed['id']}"
    node = graph.resolve(item_ref)
    list_node = graph.resolve(list_ref)
    edge = graph.relate(item_ref, list_ref, "RELATED_TO")
    assert shop(root, "remove", removed["id"], input="", error="confirmation_required")
    shop(root, "remove", removed["id"], input="yes\n", error="confirmation_required")
    with local_terminal():
        removed_entry = shop(root, "remove", removed["id"])
    assert removed_entry["deleted_at"]
    replacement = add(root, "Cookie")
    assert shop(root, "restore", removed["id"], "--item", error="duplicate_item")
    shop(root, "remove", replacement["id"], "-y")
    shop(root, "buy", "--list", "Lidl", "--item", purchased["id"])
    assert graph.resolve(item_ref)["node_uid"] == node["node_uid"]
    with local_terminal("n") as question:
        assert shop(root, "delete", listing["id"], "-y")["status"] == "cancelled"
    assert "history" in question.call_args.args[1] and shop(root, "history")["items"]
    with local_terminal("yes") as question:
        shop(root, "delete", listing["id"], "-y")
    assert question.call_count == 1
    assert shop(root, "history")["items"] == []
    assert shop(root, "trash", "list")["items"][0]["id"] == listing["id"]
    item_trash = shop(root, "trash", "list", "--items")["items"]
    assert {item["id"] for item in item_trash} == {removed["id"], replacement["id"]}
    assert graph.resolve(item_ref)["status"] == "soft_deleted"
    assert graph.resolve(removed_ref)["deleted_at"] == removed_entry["deleted_at"]
    assert graph.relations(node=item_ref, include_inactive=True)[0]["usable"] is False
    reused_name = create(root, "lidl")
    assert shop(root, "restore", listing["id"], error="duplicate_list")["existing_list"]["id"] == reused_name["id"]
    shop(root, "delete", reused_name["id"], "-y")
    shop(root, "restore", listing["id"])
    assert graph.resolve(list_ref)["node_uid"] == list_node["node_uid"]
    assert graph.resolve(removed_ref)["status"] == "soft_deleted"
    assert shop(root, "history")["items"][0]["id"] == purchased["id"]
    assert graph.relations(node=item_ref)[0]["relationship_uid"] == edge["relationship_uid"]
    before = (root / ".cerebro/shopping/shopping.sqlite3").read_bytes()
    invoke(root, "modules", "uninstall", "shopping", input="DELETE\n")
    with pytest.raises(ModuleError, match="unavailable"):
        graph.resolve(item_ref)
    invoke(root, "modules", "install", "shopping", "--yes")
    assert (root / ".cerebro/shopping/shopping.sqlite3").read_bytes() == before
    assert graph.relations(node=item_ref)[0]["relationship_uid"] == edge["relationship_uid"]
    assert shop(root, "trash", "list", "--items")["items"] == item_trash
    assert shop(root, "restore", removed["id"], "--item")["id"] == removed["id"]
    assert graph.resolve(removed_ref)["status"] == "active"


def test_graph_recovery_after_source_commit(root, monkeypatch):
    listing = create(root)
    original_sync = Graph.sync

    def interrupted(*args):
        raise OSError("simulated Graph interruption")

    monkeypatch.setattr(Graph, "sync", interrupted)
    error = add(root, "Yogurt", error="graph_sync_pending")
    assert error["committed"] and error["id"] == error["item"]["id"]
    identifier = error["id"]
    assert shop(root, "get", "Lidl")["items"][0]["id"] == identifier
    assert add(root, "yogurt", error="duplicate_item")["existing_item"]["id"] == identifier
    adapter = ShoppingAdapter()
    with adapter.read_session(root) as session:
        assert set(session.pending()) == {f"item:{identifier}"}
    monkeypatch.setattr(Graph, "sync", original_sync)
    invoke(root, "modules", "uninstall", "shopping", input="DELETE\n")
    invoke(root, "modules", "install", "shopping", "--yes")
    assert Graph(root).resolve(f"shopping:item:{identifier}")["status"] == "active"
    with adapter.read_session(root) as session:
        assert not session.pending()
    monkeypatch.setattr(Graph, "sync", interrupted)
    assert shop(root, "delete", listing["id"], "-y", error="graph_sync_pending")["committed"]
    with adapter.read_session(root) as session:
        assert set(session.pending()) == {f"list:{listing['id']}", f"item:{identifier}"}
    monkeypatch.setattr(Graph, "sync", original_sync)
    invoke(root, "graph", "sync")
    assert Graph(root).resolve(f"shopping:item:{identifier}")["status"] == "soft_deleted"
    assert Graph(root).reconcile()["integrity"] == "ok"


def test_recovery_after_graph_commit_keeps_node_and_backs_up_outbox(root, monkeypatch):
    create(root)

    def interrupted(*args):
        raise OSError("simulated acknowledgement interruption")

    with monkeypatch.context() as context:
        context.setattr(ShoppingSession, "acknowledge", interrupted)
        committed = add(root, "Yogurt", error="graph_sync_pending")
    identifier = committed["id"]
    graph = Graph(root)
    reference = f"shopping:item:{identifier}"
    node_uid = graph.resolve(reference)["node_uid"]
    assert graph.reconcile()["integrity"] == "warning"
    report = graph.repair(apply=True)
    assert report["integrity"] == "ok"
    backup_records = report["backups"]
    assert any("shopping-before-repair-" in str(entry) for entry in backup_records)
    assert graph.resolve(reference)["node_uid"] == node_uid
    assert graph.sync("shopping")["acknowledged"] == 0


def test_help_gate_workspace_isolation_and_passive_data(tmp_path, monkeypatch):
    root, other = [tmp_path / name for name in ("first", "second")]
    root.mkdir(mode=0o700)
    other.mkdir(mode=0o700)
    runner = CliRunner()
    assert "shopping" not in runner.invoke(app, ["-d", str(root), "--help"]).stdout
    gate = invoke(root, "modules", "install", "shopping", error="confirmation_required", input="")
    assert gate["code"] == "confirmation_required" and not (root / ".cerebro").exists()
    invoke(root, "modules", "install", "shopping", input="Y\n")
    assert "shopping" in runner.invoke(app, ["-d", str(root), "--help"]).stdout
    assert "shopping" not in runner.invoke(app, ["-d", str(other), "--help"]).stdout
    invoke(other, "modules", "install", "shopping", "--yes")
    nested = root / "nested"
    nested.mkdir()
    monkeypatch.chdir(nested)
    assert "shopping" not in runner.invoke(app, ["--help"]).stdout
    note = "$(touch should-not-exist)\n\u010cuvaj \x60literal\x60\n"
    listing = create(root)
    item = add(root, "Žito \"puno\"", "--note", note, "--url", "https://example.invalid/a?x=%24")
    assert shop(root, "find", "--query", "$(touch", "--view", "full")["items"] == [
        {**item, "list": {"id": listing["id"], "name": "Lidl"}}
    ]
    assert not Path("should-not-exist").exists()
    assert shop(other, "get", listing["id"], error="shopping_list_not_found")
    assert create(other)["id"] != listing["id"]
    assert "wishlist" in shop(root, "skill")["markdown"]
    invoke(root, "modules", "uninstall", "shopping", input="DELETE\n")
    assert "shopping" not in runner.invoke(app, ["-d", str(root), "--help"]).stdout
    assert runner.invoke(app, ["-d", str(root), "shopping", "--help"]).exit_code == 0
    invoke(root, "modules", "install", "shopping", "--yes")
    assert "shopping" in runner.invoke(app, ["-d", str(root), "--help"]).stdout


@pytest.mark.parametrize("replacement", ["symlink", "hardlink", "foreign", "public_mode"])
def test_rejects_unsafe_or_foreign_database(root, replacement):
    peer = root / "peer"
    peer.mkdir(mode=0o700)
    invoke(peer, "modules", "install", "shopping", "--yes")
    relative = Path(".cerebro/shopping/shopping.sqlite3")
    source = peer / relative
    target = root / relative
    snapshot = source.read_bytes()
    if replacement != "public_mode":
        target.rename(target.with_suffix(".preserved"))
    if replacement == "symlink":
        target.symlink_to(source)
    elif replacement == "hardlink":
        target.hardlink_to(source)
    elif replacement == "foreign":
        target.write_bytes(snapshot)
        target.chmod(0o600)
    else:
        target.chmod(0o644)
    result = invoke(root, "shopping", "create", "-n", "Test", error=True)
    assert result["code"] in {"unsafe_permissions", "unsafe_database", "shopping_profile_mismatch"}
    assert source.read_bytes() == snapshot
