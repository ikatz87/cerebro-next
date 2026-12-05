"""MCP adapters preserve Bills finances and separate Shopping identities."""

import pytest

from cerebro.application.bills import register_bills
from cerebro.application.shopping import register_shopping
from cerebro.core.modules import install_module, install_new_workspace_module
from cerebro.native_tools import Effect, NativeToolEngine, ToolRegistry
from cerebro.modules.bills import service as bills
from cerebro.modules.shopping import queries as shopping


@pytest.fixture
def engine(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    root = tmp_path / "workspace"
    root.mkdir(mode=0o700)
    install_new_workspace_module(root, "bills")
    install_module(root, "shopping")
    registry = ToolRegistry()
    register_bills(registry)
    register_shopping(registry)
    return NativeToolEngine(root, allowed_effects=(Effect.READ, Effect.WRITE), registry=registry), root, registry


def call(engine, tool_name, **fields):
    result = engine.execute("cerebro_" + tool_name, fields)
    assert result["status"] == "ok", result
    return result["data"]


def test_tool_budget_effects_and_read_only_enforcement(engine):
    api, root, registry = engine
    tools = api.list_tools()
    assert len([tool for tool in tools if tool.group == "bills"]) == 9
    assert len([tool for tool in tools if tool.group == "shopping"]) == 6
    assert sum(tool.effect == Effect.READ for tool in tools) == 5
    read_only = NativeToolEngine(root, allowed_effects=(Effect.READ,), registry=registry)
    denied = read_only.execute("cerebro_bills_create", {"name": "Forbidden"})
    assert denied["error"]["code"] == "not_authorized"
    assert bills.list_bills(root)["items"] == []
    assert not any("import" in tool.name or "export" in tool.name for tool in tools)


def test_bills_financial_workflow_and_cli_service_interoperability(engine):
    api, root, _ = engine
    category = call(api, "bills_metadata", kind="category", action="create", name="Utilities")
    provider = call(api, "bills_metadata", kind="provider", action="create", name="Power", description="Electricity")
    bill = call(api, "bills_create", name="December", amount="12.34", currency="EUR", amount_kind="confirmed",
                due_date="2026-12-10", category_id=category["id"], provider_id=provider["id"])
    assert "entity_ref" not in bill
    assert bills.get_bill(root, bill["id"])["amount"] == "12.34"
    changed = call(api, "bills_update", record_id=bill["id"], name="December electricity")
    assert changed["category_id"] == category["id"]
    assert call(api, "bills_search", name="ELECTRICITY")["items"][0]["id"] == bill["id"]
    payment = call(api, "bills_payment", bill_id=bill["id"], amount="2.34", payment_date="2026-12-03",
                   idempotency_key="invoice:one")
    repeated = call(api, "bills_payment", bill_id=bill["id"], amount="2.34", payment_date="2026-12-03",
                    idempotency_key="invoice:one")
    assert payment["id"] == repeated["id"] and repeated["replayed"]
    summary = call(api, "bills_overview", detail="payments", bill_id=bill["id"])
    assert summary["remaining_amount"] == "10.00"
    assert call(api, "bills_search", kind="payment", bill_id=bill["id"])["matching_count"] == 1
    assert call(api, "bills_get", kind="payment", record_id=payment["id"])["amount"] == "2.34"
    for kind, record in (("payment", payment), ("bill", bill), ("category", category), ("provider", provider)):
        deleted = call(api, "bills_lifecycle", kind=kind, record_id=record["id"], action="delete")
        assert deleted["deleted_at"]
        assert call(api, "bills_get", kind=kind, record_id=record["id"], include_deleted=True)["deleted_at"]
        assert call(api, "bills_lifecycle", kind=kind, record_id=record["id"], action="restore")["deleted_at"] is None
    assert call(api, "bills_search", kind="category")["items"][0]["id"] == category["id"]
    assert call(api, "bills_search", kind="provider")["items"][0]["id"] == provider["id"]
    stats = call(api, "bills_overview", detail="statistics", month="2026-12")
    assert stats["from"] == "2026-12-01"


def test_bills_pagination_recurring_generation_and_pause(engine):
    api, _, _ = engine
    for number in range(3):
        call(api, "bills_create", name=f"Bill {number}")
    first = call(api, "bills_search", limit=2)
    second = call(api, "bills_search", limit=2, offset=first["next_offset"])
    assert first["has_more"] and not second["has_more"]
    assert not ({row["id"] for row in first["items"]} & {row["id"] for row in second["items"]})
    template = call(api, "bills_recurring", action="create", name="Rent", frequency="monthly",
                    start_date="2026-12-01", currency="EUR", amount="100", amount_kind="estimated")
    assert call(api, "bills_get", kind="template", record_id=template["id"])["frequency"] == "monthly"
    call(api, "bills_recurring", action="update", template_id=template["id"], notes="Monthly rent")
    upcoming = call(api, "bills_overview", detail="upcoming", template_id=template["id"],
                    from_date="2026-12-01", through="2027-01-01", limit=1)
    assert upcoming["matching_count"] == 2 and upcoming["next_offset"] == 1
    generated = call(api, "bills_recurring", action="generate", template_id=template["id"],
                     from_date="2026-12-01", through="2026-12-01")
    assert generated["created"] == 1
    assert call(api, "bills_recurring", action="generate", template_id=template["id"],
                from_date="2026-12-01", through="2026-12-01")["created"] == 0
    call(api, "bills_recurring", action="pause", template_id=template["id"], effective_date="2027-01-01")
    call(api, "bills_recurring", action="resume", template_id=template["id"], effective_date="2027-02-01")
    assert len(call(api, "bills_get", kind="template", record_id=template["id"])["pauses"]) == 1
    call(api, "bills_lifecycle", kind="template", record_id=template["id"], action="delete")
    call(api, "bills_lifecycle", kind="template", record_id=template["id"], action="restore")


def test_shopping_full_workflow_and_separate_graph_references(engine):
    api, root, _ = engine
    listing = call(api, "shopping_create", kind="list", name="Weekly", list_type="shopping", description="Groceries")
    assert listing["entity_ref"] == f"shopping:list:{listing['id']}"
    item = call(api, "shopping_create", kind="item", list_id=listing["id"], name="Milk", quantity="2.5",
                target_price="1.20", currency="EUR", brand="Local")
    assert item["entity_ref"] == f"shopping:item:{item['id']}"
    assert shopping.get_item(root, item["id"])["quantity"] == "2.5"
    assert call(api, "shopping_get", kind="list", record_id=listing["id"])["name"] == "Weekly"
    call(api, "shopping_update", kind="list", record_id=listing["id"], name="Weekend")
    call(api, "shopping_update", kind="item", record_id=item["id"], quantity="3")
    assert call(api, "shopping_search", kind="list")["matching_count"] == 1
    found = call(api, "shopping_search", kind="item", query="MILK", list_id=listing["id"])
    assert found["items"][0]["entity_ref"] == item["entity_ref"]
    for action in ("delete", "restore"):
        call(api, "shopping_lifecycle", kind="item", record_id=item["id"], action=action)
    purchased = call(api, "shopping_buy", list_id=listing["id"], item_id=item["id"], price="3.60", currency="EUR",
                     purchased_at="2026-12-03T12:00:00Z")
    assert purchased["purchase_price"] == "3.60"
    history = call(api, "shopping_search", kind="item", mode="history", first="2026-12-03", last_date="2026-12-03")
    assert history["items"][0]["id"] == item["id"]
    for action in ("delete", "restore"):
        call(api, "shopping_lifecycle", kind="list", record_id=listing["id"], action=action)
    assert call(api, "shopping_get", kind="item", record_id=item["id"])["list_deleted_at"] is None


@pytest.mark.parametrize(("tool", "fields"), [
    ("shopping_create", {"kind": "item", "name": "Missing list"}),
    ("shopping_create", {"kind": "list", "name": "Invalid", "quantity": "2"}),
    ("shopping_update", {"kind": "list", "record_id": "irrelevant", "brand": "Invalid"}),
    ("shopping_search", {"kind": "list", "mode": "history"}),
    ("bills_recurring", {"action": "create", "name": "Missing schedule"}),
    ("bills_recurring", {"action": "generate"}),
    ("bills_metadata", {"kind": "category", "action": "create", "name": "Invalid", "notes": "Forbidden"}),
    ("bills_search", {"kind": "payment"}),
    ("bills_overview", {"detail": "payments"}),
])
def test_conditional_fields_rejected_before_domain_write(engine, tool, fields):
    api, root, _ = engine
    result = api.execute("cerebro_" + tool, fields)
    assert result["status"] == "rejected", result
    assert result["error"]["code"] == "invalid_arguments"
    assert bills.list_bills(root)["items"] == []
    assert shopping.lists(root)["matching_count"] == 0


def test_bills_and_shopping_domain_failures_are_explicit_precommit_rejections(engine):
    api, root, _ = engine
    invalid = api.execute("cerebro_bills_create", {
        "name": "Too precise", "amount": "1.001", "currency": "EUR", "amount_kind": "confirmed",
    })
    assert invalid["status"] == "rejected" and invalid["error"]["code"] == "invalid_amount_precision"
    assert bills.list_bills(root)["items"] == []
    bill = call(api, "bills_create", name="Bounded", amount="5", currency="EUR", amount_kind="confirmed")
    overpayment = api.execute("cerebro_bills_payment", {
        "bill_id": bill["id"], "amount": "6", "payment_date": "2026-12-03",
    })
    assert overpayment["status"] == "rejected"
    assert overpayment["error"]["code"] == "payment_exceeds_balance"
    assert call(api, "bills_search", kind="payment", bill_id=bill["id"])["items"] == []
    listing = call(api, "shopping_create", kind="list", name="Weekly")
    duplicate = api.execute("cerebro_shopping_create", {"kind": "list", "name": "Weekly"})
    assert duplicate["status"] == "rejected" and duplicate["error"]["code"] == "duplicate_list"
    bad_quantity = api.execute("cerebro_shopping_create", {
        "kind": "item", "list_id": listing["id"], "name": "Invalid", "quantity": "-1",
    })
    assert bad_quantity["status"] == "rejected" and bad_quantity["error"]["code"] == "invalid_quantity"
    assert shopping.items(root, mode="find", status="all")["items"] == []


def test_shopping_committed_pending_sync_retains_exact_identity_for_inspection(engine, monkeypatch):
    from cerebro.module_sdk import Graph

    api, root, _ = engine
    listing = call(api, "shopping_create", kind="list", name="Weekly")

    def unavailable(*args, **kwargs):
        raise RuntimeError("Synthetic Graph synchronization failure")

    monkeypatch.setattr(Graph, "sync", unavailable)
    result = api.execute("cerebro_shopping_create", {
        "kind": "item", "list_id": listing["id"], "name": "Committed item",
    })
    assert result["status"] == "committed_pending_sync", result
    assert result["error"]["code"] == "graph_sync_pending"
    assert result["error"]["retryability"] == "inspect_state"
    assert "Do not blindly repeat writes." in result["error"]["recovery"]
    rows = shopping.items(root, mode="find", status="all")["items"]
    assert len(rows) == 1
    assert result["data"] == {"id": rows[0]["id"], "entity_ref": f"shopping:item:{rows[0]['id']}"}
    inspected = call(api, "shopping_get", kind="item", record_id=rows[0]["id"])
    assert inspected["id"] == rows[0]["id"]
    assert inspected["entity_ref"] == f"shopping:item:{rows[0]['id']}"
    assert inspected["name"] == "Committed item"
    from cerebro.core.profiles import require_registration
    from cerebro.recovery_snapshots import generations

    report = generations(require_registration(root)["profile_id"])
    assert not report["invalid"]
    pending = [entry for entry in report["valid"] if entry["state"]["state"] == "recoverable_pending"]
    assert len(pending) == 1
    assert pending[0]["state"]["databases"]["shopping"]["pending_outbox"]["graph_outbox"] == 1
