"""Focused A6-R2 QA over public adapters and real CLI interoperability."""

import json

import pytest
from typer.testing import CliRunner

from cerebro.core.main_router import app
from cerebro.core.modules import install_module, install_new_workspace_module
from cerebro.integrations.mcp_registry import production_registry
from cerebro.modules.bills import service as bills
from cerebro.modules.shopping import queries as shopping
from cerebro.native_tools import Effect, NativeToolEngine


@pytest.fixture
def reviewed(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    root = tmp_path / "workspace"
    root.mkdir(mode=0o700)
    install_new_workspace_module(root, "notes")
    for module in ("assets", "bills", "links", "shopping", "contacts", "timeline"):
        install_module(root, module)
    registry = production_registry()
    return root, NativeToolEngine(root, allowed_effects=(Effect.READ, Effect.WRITE), registry=registry), registry


def ok(api, tool_name, **arguments):
    result = api.execute("cerebro_" + tool_name, arguments)
    assert result["status"] == "ok", result
    return result["data"]


def cli(root, *arguments):
    result = CliRunner().invoke(app, ["-d", str(root), *arguments])
    assert result.exit_code == 0, (result.stdout, result.exception)
    value = json.loads(result.stdout)
    assert value["status"] == "success", value
    return value["data"]


def test_mcp_bills_and_shopping_records_round_trip_through_public_cli(reviewed):
    root, api, _ = reviewed
    bill = ok(api, "bills_create", name="QA invoice", amount="1234567890.12", currency="EUR", amount_kind="confirmed")
    assert cli(root, "bills", "get", bill["id"])["amount"] == "1234567890.12"
    assert "entity_ref" not in bill
    from_cli = cli(root, "bills", "create", "--name", "CLI invoice", "--amount", "0.01", "--currency", "EUR", "--amount-kind", "confirmed")
    assert ok(api, "bills_get", kind="bill", record_id=from_cli["id"])["amount"] == "0.01"
    listing = ok(api, "shopping_create", kind="list", name="QA grocery")
    assert cli(root, "shopping", "lists", "get", listing["id"])["name"] == listing["name"]
    item = ok(api, "shopping_create", kind="item", list_id=listing["id"], name="Tea", target_price="0.01", currency="EUR")
    assert cli(root, "shopping", "items", "get", item["id"])["target_price"] == "0.01"
    assert item["entity_ref"] != listing["entity_ref"]


def test_read_only_registry_rejects_every_new_write_before_mutation(reviewed):
    root, _, registry = reviewed
    reader = NativeToolEngine(root, allowed_effects=(Effect.READ,), registry=registry, authorization_first=True)
    new_groups = {"assets", "bills", "links", "shopping"}
    writes = [tool for tool in reader.list_tools() if tool.group in new_groups and tool.effect is Effect.WRITE]
    assert len(writes) == 18
    for tool in writes:
        result = reader.execute(tool.name, {})
        assert result["error"]["code"] == "not_authorized", tool.name
    assert bills.list_bills(root)["items"] == []
    assert shopping.lists(root)["items"] == []


@pytest.mark.parametrize(("tool", "arguments", "field"), [
    ("assets_save", {"action": "create", "name": "Missing type"}, "asset_type"),
    ("assets_query", {"action": "get"}, "asset_id"),
    ("links_observation_save", {"action": "create", "content": "Missing parent"}, "link_id"),
    ("bills_search", {"kind": "payment"}, "bill_id"),
    ("bills_recurring", {"action": "pause"}, "template_id"),
    ("shopping_create", {"kind": "item", "name": "Missing list"}, "list_id"),
])
def test_conditional_validation_identifies_correctable_field(reviewed, tool, arguments, field):
    _, api, _ = reviewed
    result = api.execute("cerebro_" + tool, arguments)
    assert result["status"] == "rejected", result
    assert result["error"]["retryability"] == "after_correction"
    assert result["error"]["field"] == field
    assert field in result["error"]["message"]


def test_shopping_history_cannot_return_unpurchased_items(reviewed):
    _, api, _ = reviewed
    listing = ok(api, "shopping_create", kind="list", name="History QA")
    item = ok(api, "shopping_create", kind="item", list_id=listing["id"], name="Unpurchased")
    assert ok(api, "shopping_search", kind="item", mode="history")["items"] == []
    for status in ("pending", "all"):
        result = api.execute("cerebro_shopping_search", {"kind": "item", "mode": "history", "status": status})
        assert result["status"] == "rejected", (item["id"], result)
        assert result["error"]["field"] == "status"


def test_known_bills_future_schema_rejection_is_not_uncertain_commit(reviewed, monkeypatch):
    from cerebro.module_sdk import ModuleError

    _, api, _ = reviewed
    def future_schema(*args, **kwargs):
        raise ModuleError("Bills database requires a newer Engine.", "bills_schema_unsupported")
    monkeypatch.setattr(bills, "_records", future_schema)
    result = api.execute("cerebro_bills_create", {"name": "Blocked"})
    assert result["status"] == "rejected", result
    assert result["error"]["code"] == "bills_schema_unsupported"
    assert result["error"]["retryability"] != "inspect_state"


@pytest.mark.parametrize(("fields", "field"), [
    ({"started_at": "1900-01-01"}, "started_at"),
    ({"ended_at": "1900-01-01"}, "ended_at"),
    ({"status": "paused"}, "status"),
])
def test_timeline_branch_forbidden_fields_identify_correction(reviewed, fields, field):
    _, api, _ = reviewed
    owner = ok(api, "timeline_create", kind="timeline", title="QA history")
    result = api.execute("cerebro_timeline_create", {"kind": "branch", "title": "Rejected branch", "timeline_id": owner["id"], **fields})
    assert result["status"] == "rejected", result
    assert result["error"]["field"] == field
    assert result["error"]["retryability"] == "after_correction"


def test_timeline_invalid_occurrence_explains_expected_format(reviewed):
    _, api, _ = reviewed
    owner = ok(api, "timeline_create", kind="timeline", title="QA history")
    result = api.execute("cerebro_timeline_create", {"kind": "event", "title": "Rejected event", "timeline_id": owner["id"], "occurred_at": "not-a-date"})
    assert result["status"] == "rejected", result
    assert result["error"]["field"] == "occurred_at"
    assert "YYYY-MM-DD" in result["error"]["message"]


def test_notes_restore_rejects_unsupported_revision_guard(reviewed):
    _, api, _ = reviewed
    note = ok(api, "notes_create", title="QA note", content="Preserve")
    ok(api, "notes_lifecycle", note_id=note["id"], action="delete")
    result = api.execute("cerebro_notes_lifecycle", {"note_id": note["id"], "action": "restore", "expected_updated_at": "stale"})
    assert result["status"] == "rejected", result
    assert result["error"]["field"] == "expected_updated_at"
    assert ok(api, "notes_search")["matching_count"] == 0


@pytest.mark.parametrize("module", ["assets", "links", "shopping"])
def test_new_graph_module_pending_sync_retains_committed_identity(reviewed, monkeypatch, module):
    from cerebro.module_sdk import Graph

    root, api, _ = reviewed
    if module == "assets":
        ok(api, "assets_catalog_write", action="create_type", name="QA type")
    def failed_sync(*args, **kwargs):
        raise RuntimeError("modeled delivery interruption; private diagnostic")
    monkeypatch.setattr(Graph, "sync", failed_sync)
    tool, arguments = {
        "assets": ("cerebro_assets_save", {"action": "create", "name": "Pending asset", "asset_type": "QA type"}),
        "links": ("cerebro_links_save", {"action": "create", "url": "https://example.com/qa", "title": "Pending link"}),
        "shopping": ("cerebro_shopping_create", {"kind": "list", "name": "Pending list"}),
    }[module]
    result = api.execute(tool, arguments)
    assert result["status"] == "committed_pending_sync", result
    assert result["error"]["retryability"] == "inspect_state"
    assert "private diagnostic" not in json.dumps(result)
    record_id = result["data"]["id"]
    if module == "assets":
        from cerebro.modules.assets.service import get_asset
        assert get_asset(root, record_id)["name"] == "Pending asset"
    elif module == "links":
        from cerebro.modules.links.service import get_link
        assert get_link(root, record_id)["title"] == "Pending link"
        assert result["data"]["entity_ref"] == f"links:link:{record_id}"
    else:
        assert shopping.get_list(root, record_id)["name"] == "Pending list"
        assert result["data"]["entity_ref"] == f"shopping:list:{record_id}"
