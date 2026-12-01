"""Contextual LINK boundary: no domain mutation, no name-only identity inference."""

import pytest

from cerebro.module_sdk import Graph
from cerebro.native_tools import Effect, NativeToolEngine
from cerebro.integrations.native_bridge import dispatch
from cerebro.modules.timeline import queries

from tests.test_timeline import branch, call, cli, event, snapshot, timeline


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    cli(tmp_path, "modules", "install", "timeline", "--yes")
    return tmp_path


def execute(root, **arguments):
    return NativeToolEngine(root, allowed_effects=(Effect.READ, Effect.WRITE)).execute(
        "cerebro_context_contacts", arguments)


def contact(root, name="Marko", **fields):
    result = NativeToolEngine(root, allowed_effects=(Effect.READ, Effect.WRITE)).execute(
        "cerebro_contacts_create", {"name": name, **fields})
    assert result["status"] == "ok", result
    return result["data"]


def test_context_links_all_kinds_idempotency_and_provenance(root):
    cli(root, "modules", "install", "contacts", "--yes")
    owner = timeline(root)
    a = branch(root, owner)
    e = event(root, owner, branch_id=a["id"])
    peer = contact(root)
    for item in (owner, a, e):
        result = execute(root, context_ref=item["entity_ref"], entity_ref=peer["entity_ref"])
        assert result["status"] == "ok", result
        again = execute(root, context_ref=item["entity_ref"], entity_ref=peer["entity_ref"])
        assert again["data"]["relationship"]["relationship_uid"] == result["data"]["relationship"]["relationship_uid"]
    direct = call(root, "context", entity_id=owner["id"])
    assert direct["total"] == 1 and direct["items"][0]["provenance"] == "direct"
    context = call(root, "context", entity_id=owner["id"], descendants=True)
    assert context["total"] == 3
    assert {item["source_ref"] for item in context["items"]} == {item["entity_ref"] for item in (owner, a, e)}
    assert {item["provenance"] for item in context["items"]} == {"direct", "descendant"}
    assert len(context["entities"]) == 1
    assert all(item["name"] == "Marko" for item in context["entities"].values())
    assert all("notes" not in item for item in context["entities"].values())
    assert queries.size(context) <= context["budget_bytes"]
    assert call(root, "context", entity_id=a["id"], descendants=True)["total"] == 2
    changed = call(root, "update", entity_id=a["id"], title="Renamed")
    assert Graph(root).relations(node=changed["entity_ref"])


def test_find_or_link_never_infers_name_identity(root):
    cli(root, "modules", "install", "contacts", "--yes")
    owner = timeline(root)
    before = snapshot(root)
    missing = execute(root, context_ref=owner["entity_ref"], mode="find_or_link", query="Nobody")
    assert missing["data"]["outcome"] == "not_found" and snapshot(root) == before
    peer = contact(root)
    before = snapshot(root)
    one = execute(root, context_ref=owner["entity_ref"], mode="find_or_link", query="Marko")
    assert one["data"]["outcome"] == "clarification_required" and snapshot(root) == before
    contact(root)
    before = snapshot(root)
    many = execute(root, context_ref=owner["entity_ref"], mode="find_or_link", query="Marko")
    assert many["data"]["outcome"] == "ambiguous" and snapshot(root) == before
    assert execute(root, context_ref=owner["entity_ref"], mode="find_or_link")["data"]["outcome"] == "clarification_required"
    selected = execute(root, context_ref=owner["entity_ref"], mode="find_or_link", entity_ref=peer["entity_ref"])
    assert selected["data"]["outcome"] == "linked"


def test_permissions_invalid_context_target_and_relationship_failure(root, monkeypatch):
    cli(root, "modules", "install", "contacts", "--yes")
    owner = timeline(root)
    peer = contact(root)
    args = {"context_ref": owner["entity_ref"], "entity_ref": peer["entity_ref"]}
    before = snapshot(root)
    for grants in ((), (Effect.READ,), (Effect.WRITE,)):
        result = NativeToolEngine(root, allowed_effects=grants).execute("cerebro_context_contacts", args)
        assert result["error"]["code"] == "not_authorized"
    invalid = execute(root, **{**args, "context_ref": "timeline:timeline:00000000-0000-4000-8000-000000000000"})
    assert invalid["status"] == "rejected"
    wrong = execute(root, **{**args, "entity_ref": owner["entity_ref"]})
    assert wrong["error"]["code"] == "invalid_context_target"
    unknown = execute(root, **args, relation_type="MADE_UP")
    assert unknown["error"]["code"] == "relationship_type_not_found"
    assert snapshot(root) == before
    original = Graph.relate
    monkeypatch.setattr(Graph, "relate", lambda *args: (_ for _ in ()).throw(RuntimeError("injected")))
    failed = execute(root, **args)
    assert failed["status"] != "ok"
    monkeypatch.setattr(Graph, "relate", original)
    assert execute(root, **args)["data"]["outcome"] == "linked"
    assert len(Graph(root).relations(node=owner["entity_ref"])) == 1
    assert len(NativeToolEngine(root, allowed_effects=(Effect.READ,)).execute(
        "cerebro_contacts_search", {"query": "Marko"})["data"]) == 1


def test_bridge_cli_discovery_and_unsupported_creation(root):
    cli(root, "modules", "install", "contacts", "--yes")
    owner = timeline(root)
    peer = contact(root)
    linked = cli(root, "context", "contacts", owner["entity_ref"], "--entity-ref", peer["entity_ref"])
    assert linked["data"]["outcome"] == "linked"
    engine = NativeToolEngine(root, allowed_effects=(Effect.READ, Effect.WRITE))
    listed = dispatch(engine, {"protocol": 1, "action": "discover"}, groups=("timeline", "contacts"))
    assert listed["status"] == "ok"
    assert {tool["group"] for tool in listed["data"]["tools"]} == {"timeline", "contacts"}
    tool = next(tool for tool in listed["data"]["tools"] if tool["schema"]["name"] == "cerebro_context_contacts")
    bridged = dispatch(engine, {"protocol": 1, "action": "execute", "name": "cerebro_context_contacts",
                              "revision": tool["revision"], "arguments": {
                                  "context_ref": owner["entity_ref"], "entity_ref": peer["entity_ref"]}},
                       groups=("contacts",))
    assert bridged["data"]["relationship"]["relationship_uid"] == linked["data"]["relationship"]["relationship_uid"]
    result = execute(root, context_ref=owner["entity_ref"], mode="create")
    assert result["error"]["code"] == "invalid_arguments"
    definition = engine.get_tool("cerebro_context_contacts")
    assert definition.input_schema["properties"]["mode"]["enum"] == ["link", "find_or_link", "create", "find_or_create"]
    assert "endpoint_constraints" in cli(root, "context", "types")["data"]


def test_commit_then_failure_retries_and_unavailable_summaries(root, monkeypatch):
    cli(root, "modules", "install", "contacts", "--yes")
    owner = timeline(root)
    peer = contact(root)
    original = Graph.relate
    def fail_after_commit(*args):
        original(*args)
        raise RuntimeError("Injected interruption after Graph commit")
    monkeypatch.setattr(Graph, "relate", fail_after_commit)
    args = {"context_ref": owner["entity_ref"], "entity_ref": peer["entity_ref"]}
    assert execute(root, **args)["status"] == "commit_unknown"
    monkeypatch.setattr(Graph, "relate", original)
    assert execute(root, **args)["data"]["outcome"] == "linked"
    assert len(Graph(root).relations(node=owner["entity_ref"])) == 1
    before = snapshot(root)
    call(root, "overview", entity_id=owner["id"], output_budget=2048)
    call(root, "context", entity_id=owner["id"], output_budget=2048)
    assert snapshot(root) == before
    cli(root, "modules", "uninstall", "contacts", input="DELETE\n")
    unavailable = call(root, "context", entity_id=owner["id"])
    assert unavailable["entities"][unavailable["items"][0]["entity_key"]]["availability"] == "unavailable"
    assert execute(root, **args)["error"]["code"] == "module_not_installed"
    cli(root, "modules", "install", "contacts", "--yes")
    assert execute(root, **args)["data"]["outcome"] == "linked"
    cli(root, "modules", "uninstall", "timeline", input="DELETE\n")
    result = NativeToolEngine(root, allowed_effects=(Effect.READ,)).execute("cerebro_timeline_get", {"entity_id": owner["id"]})
    assert result["error"]["code"] == "module_not_installed"
    cli(root, "modules", "install", "timeline", "--yes")
    assert call(root, "get", entity_id=owner["id"])["entity_ref"] == owner["entity_ref"]


def test_authorized_task_calendar_resolution_without_contextual_creation(root):
    for module in ("tasks", "calendar"):
        cli(root, "modules", "install", module, "--yes")
    owner = timeline(root)
    engine = NativeToolEngine(root, allowed_effects=(Effect.READ, Effect.WRITE))
    def domain(name, **fields):
        response = engine.execute(name, fields)
        assert response["status"] == "ok", response
        return response["data"]
    active = domain("cerebro_tasks_create", title="Active work")
    finished = domain("cerebro_tasks_create", title="Completed work", status="finished")
    scheduled = domain("cerebro_calendar_create", title="Scheduled visit", all_day=True, start_date="2027-01-15")
    for entity in (active, finished, scheduled):
        Graph(root).relate(owner["entity_ref"], entity["entity_ref"], "RELATED_TO")
    response = call(root, "overview", entity_id=owner["id"])
    summaries = list(response["connections"]["entities"].values())
    assert {item["status"] for item in summaries if "status" in item} == {"active", "finished"}
    assert next(item for item in summaries if item["entity_ref"] == scheduled["entity_ref"])["start_date"] == "2027-01-15"
    assert all("description" not in item for item in summaries)
