"""Integration tests for the test-only module at Engine composition boundaries."""

import asyncio
import json

import pytest

from mcp.types import CallToolRequestParams

from cerebro import recovery_snapshots
from cerebro.application.operations import Effect, Operation, Parameter
from cerebro.core.entity import get_entity
from cerebro.core.main_router import app
from cerebro.core.modules import install_module
from cerebro.core.profiles import ProfileError, require_registration
from cerebro.core.search import search_entities
from cerebro.integrations import mcp_bindings, mcp_server
from cerebro.integrations.mcp_registry import production_registry
from cerebro.module_sdk import Graph
from cerebro.native_tools import NativeToolEngine, ToolGroup

from . import example_inventory as example
from .test_reference_module import runner, snapshot


def module_command(root, command, *options, success=True, input=None):
    result = runner.invoke(app, ["modules", command, example.KEY, "-d", str(root), *options], input=input)
    assert result.exit_code == (0 if success else 1), result.output
    return result


def test_migration_automatic_generations_and_historical_restore(example_module, tmp_path, monkeypatch):
    root = tmp_path / "workspace"
    root.mkdir(mode=0o700)
    with monkeypatch.context() as previous:
        previous.setattr(example, "SCHEMA_VERSION", 1)
        previous.setattr(example.Adapter, "schema_version", 1)
        module_command(root, "install", input="Y\n")
        workspace_id = require_registration(root)["profile_id"]
        installed = recovery_snapshots.generations(workspace_id)["valid"][0]
        uid = example.create(root, "one", "Original")
        example.create(root, "two")
        graph = Graph(root)
        ref = example.entity_reference("one")
        node = graph.resolve(ref)
        edge = graph.relate(ref, example.entity_reference("two"), "RELATED_TO")
        history = recovery_snapshots.generations(workspace_id)["valid"][0]
        assert history["state"]["state"] == "synchronized"
        assert history["state"]["databases"][example.KEY]["schema_version"] == 1
        assert history["manifest"]["generation_id"] != installed["manifest"]["generation_id"]

    module_command(root, "disable")
    before = snapshot(root)
    assert "migration_required" in module_command(root, "enable", success=False).output
    assert snapshot(root) == before
    module_command(root, "install")
    assert example.get(root, "one")["quantity"] == 0
    assert graph.resolve(ref)["node_uid"] == node["node_uid"]
    assert graph.relations(node=ref)[0]["relationship_uid"] == edge["relationship_uid"]
    example.update(root, "one", name="Newer")
    latest = recovery_snapshots.generations(workspace_id)["valid"][0]
    assert latest["state"]["databases"][example.KEY]["schema_version"] == 2

    restored = recovery_snapshots.restore(
        workspace_id, generation_id=history["manifest"]["generation_id"],
        offline=True, replace=True, yes=True,
    )
    assert restored["generation_id"] == history["manifest"]["generation_id"]
    module_command(root, "install")  # A restored v1 store requires explicit migration again.
    row = get_entity(root, ref)["record"]
    assert row["name"] == "Original" and row["entity_uid"] == uid
    assert graph.resolve(ref)["node_uid"] == node["node_uid"]
    assert graph.relations(node=ref)[0]["relationship_uid"] == edge["relationship_uid"]
    module_command(root, "disable")
    assert search_entities(root, "Original", modules=[example.KEY])["items"] == []
    with pytest.raises(ProfileError) as denied:
        example.get(root, "one")
    assert denied.value.code == "module_disabled"
    module_command(root, "enable")
    assert search_entities(root, "Original", modules=[example.KEY])["items"][0]["reference"] == ref
    result = runner.invoke(app, ["-d", str(root), "entity", "get", ref])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["data"]["record"]["entity_uid"] == uid
    capabilities = runner.invoke(app, ["-d", str(root), "capabilities", "--module", example.KEY])
    assert capabilities.exit_code == 0, capabilities.output
    assert json.loads(capabilities.stdout)["modules"][0]["searchable_entity_types"] == ["item"]


def inventory_registry():
    registry = production_registry()
    registry.register_group(ToolGroup(example.KEY, "Manage disposable Inventory items."))
    identifier = Parameter("string", "Opaque item ID.", min_length=1, max_length=128)
    name = Parameter("string", "Item name.", min_length=1, max_length=120)

    def create(root, local_id, name):
        return {"entity_uid": example.create(root, local_id, name),
                "entity_ref": example.entity_reference(local_id)}

    registry.register(Operation("cerebro_example_inventory_get", "Read an item.", example.KEY,
                                Effect.READ, example.get, {"local_id": identifier}, ("local_id",)))
    registry.register(Operation("cerebro_example_inventory_create", "Create an item.", example.KEY,
                                Effect.WRITE, create, {"local_id": identifier, "name": name},
                                ("local_id", "name")))
    return registry


def test_mcp_binding_requires_explicit_module_and_write_grants(example_module, tmp_path, monkeypatch):
    root = tmp_path / "workspace"
    root.mkdir(mode=0o700)
    register = runner.invoke(app, ["modules", "install", "notes", "-d", str(root), "--yes"])
    assert register.exit_code == 0, register.output
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    prefix = tmp_path / "installation"
    prefix.mkdir(mode=0o700)
    receipt = prefix / "next-installation.json"
    receipt.write_text(json.dumps({"prefix": str(prefix)}))
    receipt.chmod(0o600)
    previous = mcp_bindings.authorize(prefix, root, "client", ["all"])
    install_module(root, example.KEY)
    item = "opaque/key:α"
    example.create(root, item, "Inventory initial item")
    ref = example.entity_reference(item)
    native = NativeToolEngine(root, allowed_effects=(Effect.READ,), registry=inventory_registry())
    assert native.execute("cerebro_example_inventory_get", {"local_id": item})["data"]["entity_ref"] == ref

    def server(binding, **kwargs):
        return mcp_server.create_server(root, binding=binding, install_prefix=prefix,
                                        registry=inventory_registry(), **kwargs)

    async def call(instance, tool, **arguments):
        handler = instance.get_request_handler("tools/call")
        result = await handler.handler(None, CallToolRequestParams(name=tool, arguments=arguments))
        return result.structured_content

    async def discovered(instance):
        handler = instance.get_request_handler("tools/list")
        return {tool.name for tool in (await handler.handler(None, None)).tools}

    async def check():
        read = "cerebro_example_inventory_get"
        write = "cerebro_example_inventory_create"
        old = server(previous)
        before = snapshot(root)
        assert read not in await discovered(old)
        denied = await call(old, read, local_id=item)
        assert denied["error"]["code"] == "module_not_authorized"
        assert (await call(old, "cerebro_entity_get", reference=ref))["error"]["code"] == "module_not_authorized"
        assert (await call(old, "cerebro_search", query="Inventory"))["data"]["items"] == []
        grant = mcp_bindings.authorize(prefix, root, "client", [example.KEY], identity=previous["id"])
        reader = server(grant)
        assert {read, write} & await discovered(reader) == {read}
        assert (await call(reader, read, local_id=item))["data"]["entity_ref"] == ref
        assert (await call(reader, write, local_id="denied", name="Denied"))["error"]["code"] == "not_authorized"
        assert (await call(reader, "cerebro_search", query="Inventory", modules=[example.KEY]))[
            "data"]["items"][0]["reference"] == ref
        assert snapshot(root) == before

        grant = mcp_bindings.authorize(prefix, root, "client", [example.KEY], identity=grant["id"], allow_write=True)
        writer = server(grant, allow_write=True)
        assert {read, write} <= await discovered(writer)
        assert (await call(writer, write, local_id="new", name="Authorized"))["status"] == "ok"
        assert (await call(writer, read, local_id="new"))["data"]["name"] == "Authorized"

    asyncio.run(check())
