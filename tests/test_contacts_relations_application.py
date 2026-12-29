"""UX009 source-level application and in-process MCP checks in disposable workspaces."""

import asyncio
import json

from mcp.types import CallToolRequestParams
import pytest

from cerebro.core import modules, profiles
from cerebro.integrations import mcp_bindings, mcp_server
from cerebro.integrations.mcp_registry import production_registry
from cerebro.modules import contacts
from cerebro.native_tools import Effect, NativeToolEngine


PREFIX = "cerebro_contacts_"
READS = {"relation_types", "relations", "exclusion_preview"}
WRITES = {
    "relation_register", "relation_rename", "relation_alias", "relation_retire",
    "relation_add", "relation_replace", "relation_end", "exclusion_propose", "exclusion_activate",
}


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    root = tmp_path / "workspace"
    root.mkdir(mode=0o700)
    modules.install_new_workspace_module(root, "contacts")
    contacts.create_contact(root, "First")
    contacts.create_contact(root, "Second")
    return root


def snapshot(root):
    return {path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()}


def engine(root, *, effects=(Effect.READ, Effect.WRITE), allowed=("contacts",), expected=None):
    return NativeToolEngine(root, registry=production_registry(), allowed_modules=allowed,
                            allowed_effects=effects, expected_profile_id=expected, authorization_first=True)


def call(api, operation, *, error=None, **arguments):
    result = api.execute(PREFIX + operation, arguments)
    if error:
        assert result["status"] == "rejected" and result["error"]["code"] == error, result
        assert "data" not in result
        return result["error"]
    assert result["status"] == "ok", result
    return result["data"]


def test_discovery_and_authorization_precede_workspace_access(tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Discovery or denied access tried to open a workspace")

    monkeypatch.setattr("cerebro.application.operations.resolve_workspace", forbidden)
    reader = engine(tmp_path, effects=(Effect.READ,))
    writer = engine(tmp_path, effects=(Effect.WRITE,))
    denied = engine(tmp_path, allowed=())
    native = NativeToolEngine(tmp_path)
    for name in READS | WRITES:
        operation = reader.get_tool(PREFIX + name)
        assert operation.group == "contacts"
        assert operation.effect is (Effect.READ if name in READS else Effect.WRITE)
        assert operation.input_schema["additionalProperties"] is False
        assert "workspace" not in operation.input_schema["properties"]
        assert native.get_tool(PREFIX + name) is None
        call(denied, name, error="module_not_authorized")
        call(writer, name, error="not_authorized")
        if name in WRITES:
            call(reader, name, error="not_authorized")
    schema = reader.get_tool(PREFIX + "relation_replace").input_schema
    assert set(schema["required"]) == {"contact_id", "target_id", "old_type", "new_type", "expected_id"}
    assert "enum" not in schema["properties"]["new_type"]
    assert not list(tmp_path.iterdir())


def test_application_bulk_and_single_changes_share_validation_and_history(workspace):
    api = engine(workspace)
    pair = {"contact_id": 2, "target_id": 1}
    bulk = {"contact_id": 2, "target_ids": [1]}
    before = snapshot(workspace)
    assert len(call(api, "relation_types")["types"]) == 20
    call(api, "relations_replace", **bulk, relation_types=["unknown"], error="invalid_relation")
    ambiguity = call(api, "relation_add", **pair, relation_type="student", error="ambiguous_relation")
    assert "explicit" in ambiguity["message"]
    call(api, "search", relation_type="partner", error="ambiguous_relation")
    assert snapshot(workspace) == before

    call(api, "relations_replace", contact_id=2, target_ids=[1, 1, 1],
         relation_types=["good friends", "friend", "colleague"])
    rows = call(api, "relations", **pair)["relationships"]
    assert sorted(row["type"] for row in rows) == ["colleague", "friend"]
    friend = next(row for row in rows if row["type"] == "friend")
    assert (friend["entity_ref"], friend["target_ref"]) == ("contacts:contact:2", "contacts:contact:1")
    before = snapshot(workspace)
    call(api, "relation_add", contact_id=1, target_id=2, relation_type="spouse", error="invalid_relation")
    call(api, "relations_replace", contact_id=2, target_ids=[1, 1],
         relation_types=["friend", "spouse"], error="invalid_relation")
    assert snapshot(workspace) == before
    replacement = call(api, "relation_replace", **pair, old_type="friend", new_type="spouse",
                       expected_id=friend["id"], event_date="2026-01-02")
    assert replacement["event_date"] == "2026-01-02"
    call(api, "relation_replace", **pair, old_type="friend", new_type="romantic_partner",
         expected_id=friend["id"], error="relation_conflict")
    assert [item["id"] for item in call(api, "search", relation=1, relation_type="romantic_partner")] == [2]
    current = call(api, "relations", **pair)["relationships"]
    assert sorted(row["type"] for row in current) == ["colleague", "spouse"]
    call(api, "relation_end", **pair, relation_type="spouse", expected_id=replacement["id"])
    assert call(api, "relations_remove", **pair)["removed"] == 1
    assert not call(api, "relations", **pair)["relationships"]
    history = call(api, "relations", **pair, history=True)["relationships"]
    assert len(history) == 3 and all(not row["active"] for row in history)
    assert next(row for row in history if row["id"] == friend["id"])["end_event_date"] == "2026-01-02"


@pytest.mark.parametrize("current,other", [("spouse", "romantic_partner"), ("romantic_partner", "spouse")])
def test_application_partnership_rejects_parallel_roles(workspace, current, other):
    api = engine(workspace)
    pair = {"contact_id": 2, "target_id": 1}
    original = call(api, "relation_add", contact_id=1, target_id=2, relation_type=current)
    colleague = call(api, "relation_add", **pair, relation_type="colleague")
    before = snapshot(workspace)
    call(api, "relation_add", **pair, relation_type=f"symmetric:{other}", error="invalid_relation")
    call(api, "relations_replace", contact_id=2, target_ids=[1, 1],
         relation_types=[current, other], error="invalid_relation")
    retry = call(api, "relation_add", **pair, relation_type=current)
    assert not retry["changed"] and retry["id"] == original["id"]
    assert snapshot(workspace) == before
    history = call(api, "relations", **pair, history=True)["relationships"]
    assert [(row["type"], row["id"], row["active"]) for row in history] == [
        (current, original["id"], True), ("colleague", colleague["id"], True),
    ]
    assert [row["id"] for row in call(api, "search", relation=1, relation_type="romantic_partner")] == [2]
    transition = dict(pair, old_type=current, new_type=other, expected_id=original["id"])
    replacement = call(api, "relation_replace", **transition)
    assert replacement["changed"] and replacement["type"] == other
    assert not call(api, "relation_replace", **transition)["changed"]
    history = call(api, "relations", **pair, history=True)["relationships"]
    assert [(row["id"], row["active"]) for row in history] == [
        (original["id"], False), (colleague["id"], True), (replacement["id"], True),
    ]


def test_directional_vocabulary_and_exclusion_preview(workspace):
    api = engine(workspace)
    pair = {"contact_id": 2, "target_id": 1}
    call(api, "relation_register", type_id="coach", name="Coach", inverse="Trainee")
    call(api, "relation_alias", type_id="coach", alias="Team trainee", inverse=True)
    call(api, "relation_add", contact_id=1, target_id=2, relation_type="Team trainee")
    call(api, "relation_rename", type_id="coach", name="Lead coach", inverse="Trainee")
    coach, = call(api, "relations", **pair)["relationships"]
    assert (coach["type"], coach["display_name"]) == ("coach", "Lead coach")
    assert call(api, "get", contact_id=1)["relations"][0]["type"] == "inverse:coach"
    friend = call(api, "relation_add", **pair, relation_type="friend")
    proposal = call(api, "exclusion_propose", first_type="coach", second_type="friend")
    assert "conflicts" not in proposal
    proposal_id = proposal["proposal_id"]
    preview = call(api, "exclusion_preview", proposal_id=proposal_id)
    conflict, = preview["conflicts"]
    assert {conflict["entity_ref"], conflict["target_ref"]} == {"contacts:contact:1", "contacts:contact:2"}
    call(api, "exclusion_activate", proposal_id=proposal_id, revision=preview["revision"], error="exclusion_conflict")
    call(api, "relation_end", **pair, relation_type="friend", expected_id=friend["id"])
    call(api, "exclusion_activate", proposal_id=proposal_id, revision=preview["revision"], error="exclusion_conflict")
    fresh = call(api, "exclusion_preview", proposal_id=proposal_id)
    assert fresh["conflicts"] == []
    call(api, "exclusion_activate", proposal_id=proposal_id, revision=fresh["revision"])
    call(api, "relation_add", **pair, relation_type="friend", error="invalid_relation")
    call(api, "relation_retire", type_id="coach")
    assert call(api, "relations", **pair)["relationships"][0]["id"] == coach["id"]
    call(api, "relation_add", contact_id=1, target_id=2, relation_type="coach", error="invalid_relation")


def test_disabled_or_wrong_workspace_rejects_reads_and_writes(workspace, tmp_path):
    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    modules.install_new_workspace_module(other, "contacts")
    api = engine(other, expected=profiles.require_registration(workspace)["profile_id"])
    before = snapshot(tmp_path)
    call(api, "relations", contact_id=1, history=True, error="binding_invalid")
    call(api, "relation_register", type_id="coach", name="Coach", error="binding_invalid")
    assert snapshot(tmp_path) == before
    modules.set_module_enabled(workspace, "contacts", False)
    api = engine(workspace)
    before = snapshot(tmp_path)
    call(api, "relation_types", error="module_disabled")
    call(api, "relations", contact_id=1, history=True, error="module_disabled")
    call(api, "relation_add", contact_id=1, target_id=2, relation_type="friend", error="module_disabled")
    assert snapshot(tmp_path) == before


def test_live_mcp_minimum_grants_revocation_and_workspace_isolation(workspace, tmp_path):
    # Only the synthetic binding receipt is needed. No launcher, installation or subprocess.
    prefix = tmp_path / "synthetic-prefix"
    prefix.mkdir(mode=0o700)
    receipt = prefix / "next-installation.json"
    receipt.write_text(json.dumps({"prefix": str(prefix)}), encoding="utf-8")
    receipt.chmod(0o600)
    modules.install_module(workspace, "notes")

    def grant(modules, *, write=False, identity=None):
        binding = mcp_bindings.authorize(prefix, workspace, "synthetic", modules, allow_write=write, identity=identity)
        return binding, mcp_server.create_server(workspace, binding=binding, install_prefix=prefix, allow_write=write)

    async def request(server, name, **fields):
        response = await server.get_request_handler("tools/call").handler(
            None, CallToolRequestParams(name=PREFIX + name, arguments=fields))
        assert response.structured_content == json.loads(response.content[0].text)
        assert response.is_error == (response.structured_content["status"] != "ok")
        return response.structured_content

    async def listed(server):
        result = await server.get_request_handler("tools/list").handler(None, None)
        return {item.name.removeprefix(PREFIX) for item in result.tools if item.name.startswith(PREFIX)}

    async def check():
        pair = {"contact_id": 1, "target_id": 2}
        initial, denied = grant(["notes"], write=True)
        before = snapshot(workspace)
        assert not await listed(denied)
        assert (await request(denied, "relations", **pair, history=True))["error"]["code"] == "module_not_authorized"
        assert (await request(denied, "relation_add", **pair, relation_type="friend"))["error"]["code"] == "module_not_authorized"
        binding, reader = grant(["contacts"], identity=initial["id"])
        names = await listed(reader)
        assert READS <= names and WRITES.isdisjoint(names)
        assert (await request(reader, "relations", **pair, history=True))["data"]["relationships"] == []
        assert (await request(reader, "relation_add", **pair, relation_type="friend"))["error"]["code"] == "not_authorized"
        assert (await request(reader, "relation_types", workspace="other"))["error"]["code"] == "invalid_arguments"
        assert snapshot(workspace) == before
        writable, writer = grant(["contacts"], identity=binding["id"], write=True)
        assert (await request(reader, "relation_types"))["error"]["code"] == "binding_invalid"
        assert READS | WRITES <= await listed(writer)
        added = await request(writer, "relation_add", **pair, relation_type="good friend")
        assert added["data"]["type"] == "friend"
        assert (await request(writer, "relation_add", **pair, relation_type="spouse"))["error"]["code"] == "invalid_relation"
        result = await request(writer, "relation_replace", **pair, old_type="friend", new_type="spouse",
                               expected_id=added["data"]["id"])
        assert result["data"]["type"] == "spouse"
        before = snapshot(workspace)
        redundant = await request(writer, "relation_add", contact_id=2, target_id=1, relation_type="romantic_partner")
        assert redundant["status"] == "rejected" and redundant["error"]["code"] == "invalid_relation"
        assert snapshot(workspace) == before
        modules.set_module_enabled(workspace, "contacts", False)
        before = snapshot(workspace)
        assert not await listed(writer)
        assert (await request(writer, "relations", **pair, history=True))["error"]["code"] == "module_not_authorized"
        assert (await request(writer, "relations_remove", **pair))["error"]["code"] == "module_not_authorized"
        assert snapshot(workspace) == before
        modules.set_module_enabled(workspace, "contacts", True)
        assert (await request(writer, "relations", **pair))["data"]["relationships"][0]["type"] == "spouse"
        mcp_bindings.revoke(prefix, writable["id"])
        before = snapshot(workspace)
        assert (await request(writer, "relations", **pair, history=True))["error"]["code"] == "binding_invalid"
        assert (await request(writer, "relations_remove", **pair))["error"]["code"] == "binding_invalid"
        assert snapshot(workspace) == before

    asyncio.run(check())
