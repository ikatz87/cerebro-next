"""MCP-only Assets and Links adapters execute real domain workflows."""

from copy import deepcopy

import pytest

from cerebro.application.assets import register_assets
from cerebro.application.links import register_links
from cerebro.core.modules import install_module, install_new_workspace_module
from cerebro.module_sdk import Graph
from cerebro.native_tools import Effect, NativeToolEngine, ToolRegistry


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    install_new_workspace_module(tmp_path, "assets")
    install_module(tmp_path, "links")
    return tmp_path


@pytest.fixture
def engine(workspace):
    registry = ToolRegistry()
    register_assets(registry)
    register_links(registry)
    return NativeToolEngine(workspace, allowed_effects=(Effect.READ, Effect.WRITE), registry=registry)


def call(engine, operation_name, **arguments):
    result = engine.execute(f"cerebro_{operation_name}", arguments)
    assert result["status"] == "ok", result
    return result["data"]


def test_assets_full_workflow_and_graph_identity(engine, workspace):
    kind = call(engine, "assets_catalog_write", action="create_type", name="Device")
    field = call(engine, "assets_catalog_write", action="add_field", asset_type=kind["id"], name="voltage", data_type="integer")
    call(engine, "assets_catalog_write", action="add_field", asset_type=kind["id"], name="portable", data_type="boolean")
    assert "entity_ref" not in field
    assert call(engine, "assets_catalog", action="type", type_id=kind["id"])["name"] == "Device"
    assert call(engine, "assets_catalog", action="fields", asset_type=kind["id"])["matching_count"] == 2
    assert call(engine, "assets_catalog", action="field", asset_type="Device", name="voltage")["data_type"] == "integer"
    group = call(engine, "assets_group_save", action="create", name="Lab")
    asset = call(engine, "assets_save", action="create", name="Power supply", asset_type=kind["id"], group=group["id"],
                 properties=[{"name": "voltage", "value": "12"}, {"name": "portable", "value": "true"}])
    assert asset["properties"] == {"voltage": 12, "portable": True}
    assert asset["entity_ref"] == f"assets:asset:{asset['id']}"
    assert call(engine, "assets_query", action="get", asset_id=asset["id"])["id"] == asset["id"]
    assert call(engine, "assets_query", name="power", group=group["id"],
                properties=[{"name": "voltage", "value": "12"}])["items"][0]["id"] == asset["id"]
    changed = call(engine, "assets_save", action="update", asset_id=asset["id"], location="Desk", clear_properties=["portable"])
    assert changed["properties"] == {"voltage": 12}
    assert call(engine, "assets_groups", action="get", group_id=group["id"])["active_asset_count"] == 1
    assert call(engine, "assets_groups", action="stats", group_id=group["id"])["items"][0]["active_asset_count"] == 1
    assert call(engine, "assets_group_save", action="update", group_id=group["id"], description="Testing")["description"] == "Testing"
    deleted = call(engine, "assets_lifecycle", kind="asset", action="delete", entity_id=asset["id"], expected_updated_at=changed["updated_at"])
    assert deleted["deleted_at"]
    assert call(engine, "assets_query", status="soft_deleted")["matching_count"] == 1
    call(engine, "assets_lifecycle", kind="group", action="delete", entity_id=group["id"])
    call(engine, "assets_lifecycle", kind="group", action="restore", entity_id=group["id"])
    restored = call(engine, "assets_lifecycle", kind="asset", action="restore", entity_id=asset["id"])
    assert restored["entity_ref"] == asset["entity_ref"]
    assert Graph(workspace).resolve(asset["entity_ref"])["entity_uid"] == asset["id"]


def test_assets_listing_pagination_and_catalog_bounds(engine):
    for index in range(3):
        call(engine, "assets_catalog_write", action="create_type", name=f"Type {index}")
        call(engine, "assets_save", action="create", name=f"Asset {index}", asset_type=f"Type {index}")
        call(engine, "assets_group_save", action="create", name=f"Group {index}")
    first = call(engine, "assets_query", limit=2)
    second = call(engine, "assets_query", limit=2, offset=first["next_offset"])
    assert first["matching_count"] == 3 and second["next_offset"] is None
    assert len({item["id"] for item in first["items"] + second["items"]}) == 3
    assert call(engine, "assets_catalog", limit=2)["next_offset"] == 2
    assert call(engine, "assets_groups", limit=2)["next_offset"] == 2


def test_links_and_observations_full_workflow(engine, workspace):
    link = call(engine, "links_save", action="create", url="https://example.com/one", title="One", tags=["docs"])
    assert link["entity_ref"] == f"links:link:{link['id']}"
    observation = call(engine, "links_observation_save", action="create", link_id=link["id"], content="Observed locally", observed_at="1999-01-01T10:00:00Z")
    assert "entity_ref" not in observation
    assert call(engine, "links_query", action="get", link_id=link["id"])["title"] == "One"
    assert call(engine, "links_observations", action="get", observation_id=observation["id"])["content"] == "Observed locally"
    assert call(engine, "links_observations", link_id=link["id"], text="LOCALLY")["matching_count"] == 1
    changed = call(engine, "links_save", action="update", link_id=link["id"], category="Reference")
    assert call(engine, "links_query", category="reference", tags=["DOCS"])["matching_count"] == 1
    observation = call(engine, "links_observation_save", action="update", observation_id=observation["id"], content="Revised")
    assert observation["content"] == "Revised"
    call(engine, "links_observation_lifecycle", action="delete", observation_id=observation["id"], expected_updated_at=observation["updated_at"])
    assert not call(engine, "links_observations", link_id=link["id"])["items"]
    call(engine, "links_observation_lifecycle", action="restore", observation_id=observation["id"])
    call(engine, "links_lifecycle", action="delete", link_id=link["id"], expected_updated_at=changed["updated_at"])
    assert not call(engine, "links_observations")["items"]
    assert call(engine, "links_query", status="soft_deleted")["items"][0]["id"] == link["id"]
    restored = call(engine, "links_lifecycle", action="restore", link_id=link["id"])
    assert restored["entity_ref"] == link["entity_ref"]
    assert Graph(workspace).resolve(link["entity_ref"])["entity_uid"] == link["id"]
    assert call(engine, "links_observations")["matching_count"] == 1


def test_links_stable_pagination(engine):
    for index in range(3):
        call(engine, "links_save", action="create", url=f"https://example.com/{index}", title=f"Title {index}")
    first = call(engine, "links_query", limit=2)
    second = call(engine, "links_query", offset=first["next_offset"], limit=2)
    assert first["matching_count"] == 3 and second["next_offset"] is None
    assert len({row["id"] for row in first["items"] + second["items"]}) == 3


@pytest.mark.parametrize(("name", "arguments"), [
    ("assets_save", {"action": "create", "name": "Missing type"}),
    ("assets_save", {"action": "create", "name": "Invalid property", "asset_type": "x", "properties": [{"name": "a", "value": 1}]}),
    ("assets_query", {"action": "get", "name": "Not a UUID"}),
    ("assets_catalog_write", {"action": "add_field", "name": "x"}),
    ("links_save", {"action": "create", "title": "Missing URL"}),
    ("links_query", {"action": "get", "url": "https://example.com"}),
    ("links_observation_save", {"action": "create", "content": "Missing owner"}),
    ("links_observation_save", {"action": "update", "observation_id": "x", "link_id": "y"}),
])
def test_conditional_validation(engine, name, arguments):
    result = engine.execute(f"cerebro_{name}", arguments)
    assert result["status"] == "rejected", result
    assert result["error"]["code"] == "invalid_arguments"


def test_write_tools_are_not_read_classified(engine, workspace):
    definitions = engine.list_tools()
    assert len([tool for tool in definitions if tool.group == "assets"]) == 7
    assert len([tool for tool in definitions if tool.group == "links"]) == 6
    assert len([tool for tool in definitions if tool.effect is Effect.READ]) == 5
    registry = ToolRegistry()
    register_assets(registry)
    register_links(registry)
    reader = NativeToolEngine(workspace, allowed_effects=(Effect.READ,), registry=registry)
    before = deepcopy(call(engine, "assets_catalog"))
    result = reader.execute("cerebro_assets_catalog_write", {"action": "create_type", "name": "Denied"})
    assert result["error"]["code"] == "not_authorized"
    assert call(engine, "assets_catalog") == before
