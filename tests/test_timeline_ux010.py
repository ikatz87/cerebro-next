"""UX010 source checks. Run only in a fresh, private VM test lab."""

import asyncio
from importlib.resources import files
import json
from pathlib import Path
import shlex

from mcp.types import CallToolRequestParams
import pytest
from rich.cells import cell_len

from cerebro.core.access import invocation_scope, require_local_owner
from cerebro.integrations import mcp_bindings, mcp_server
from cerebro.integrations.mcp_registry import production_registry
from cerebro.module_sdk import Graph, ModuleError
from cerebro.modules.timeline import queries, service, storage
from cerebro.native_tools import Effect, NativeToolEngine
from test_declarative_definitions_cli import _empty_workspace, _run
from test_next_cli import success
from tests.test_timeline import branch, call, cli, error, event, snapshot, timeline


@pytest.fixture
def root(tmp_path, monkeypatch):
    workspace = _empty_workspace(tmp_path, monkeypatch)
    monkeypatch.chdir(workspace)
    cli(workspace, "init", "--yes")
    return workspace


def ids(page, field="id"):
    return [row[field] for row in page["items"]]


def peer(root):
    response = NativeToolEngine(root, allowed_effects=(Effect.READ, Effect.WRITE)).execute(
        "cerebro_contacts_create", {"name": "Synthetic", "surname": "Visitor"})
    assert response["status"] == "ok", response
    return response["data"]["entity_ref"]


def follow(root, step):
    operation = production_registry().get(step["operation"])
    assert operation and operation.effect == Effect.READ
    assert operation.validate(step["arguments"]) is None
    response = NativeToolEngine(root, allowed_effects=(Effect.READ,)).execute(step["operation"], step["arguments"])
    assert response["status"] == "ok", response
    page = response["data"]
    assert queries.size(page) <= step["arguments"]["output_budget"]
    return page


def collect(root, result, section, route, field, **filters):
    page = result.get(section, result)
    found = ids(page, field)
    total = page["total"]
    while page["truncated"]:
        step = result["continuations"][section]
        assert step["operation"] == f"cerebro_timeline_{route}"
        arguments = step["arguments"]
        assert arguments.items() >= filters.items()
        assert arguments["offset"] == page["next_offset"] == len(found)
        if not page["items"]:
            assert arguments["output_budget"] > page["budget_bytes"] or page is not result
        result = page = follow(root, step)
        assert page["items"] and page["offset"] == len(found)
        found.extend(ids(page, field))
        if route == "events":
            section = "events"
        elif route == "context":
            section = "relationships"
    assert page["next_offset"] is None and len(found) == total == len(set(found))
    return found


def test_defaults_direct_event_and_empty_scopes(root):
    owner = timeline(root)
    bath = branch(root, owner)
    tiles = branch(root, owner, "Tiles", parent_id=bath["id"])
    kitchen = branch(root, owner, "Kitchen")
    other = branch(root, owner, "Tiles", parent_id=kitchen["id"])
    last = event(root, owner, "Last", occurred_at="2001-03-03", branch_id=tiles["id"])
    first = event(root, owner, "First", occurred_at="2001-01-01", branch_id=bath["id"])
    middle = event(root, owner, "Middle", occurred_at="2001-02-02", branch_id=other["id"])
    contact = peer(root)
    for item in (owner, bath, last):
        Graph(root).relate(item["entity_ref"], contact, "RELATED_TO")
    before = snapshot(root)
    for target, direct, history, edge_total in (
        (owner, False, [first, middle, last], 3), (owner, True, [], 1),
        (bath, False, [first, last], 2), (bath, True, [first], 1),
        (last, False, [last], 1), (last, True, [last], 1), (kitchen, True, [], 0),
    ):
        arguments = ["--no-descendants"] if direct else []
        expected = [row["id"] for row in history]
        scope = {"entity_ref": target["entity_ref"], "descendants": not direct and target is not last}
        for view in ("events", "context", "overview"):
            result = cli(root, "timeline", view, target["id"], *arguments)["data"]
            assert result["scope"] == scope
            assert result["complete"] and not result["incomplete_sections"] and not result["continuations"]
            assert result == call(root, view, entity_id=target["id"], descendants=not direct)
            if view == "events":
                assert ids(result) == expected
                assert result["filters"] == {"recent": False, "occurred_from": None, "occurred_to": None}
            else:
                preview = result["history" if view == "context" else "recent_events"]
                assert ids(preview) == expected[::-1] and preview["scope"] == scope
                assert preview["filters"]["recent"] is True
                connections = result if view == "context" else result["connections"]
                assert connections["total"] == edge_total
                if view == "overview":
                    assert result["event_count"] == len(history)
    assert cli(root, "modules", "timeline", "events", owner["id"], "--descendants")["data"]["total"] == 3
    assert {row["path"] for row in call(root, "search", query="Tiles", kind="branch")["items"]} == {
        "Renovation / Bathroom / Tiles", "Renovation / Kitchen / Tiles",
    }
    assert snapshot(root) == before


def test_follow_all_sections_and_unchanged_context_preview(root):
    owner = timeline(root)
    bath = branch(root, owner)
    branch(root, owner, "Unrelated")
    contact = peer(root)
    children = [branch(root, owner, f"{n} " + "Ž" * 180, parent_id=bath["id"]) for n in range(7)]
    history = []
    for n, child in enumerate(children, 1):
        history.append(event(root, owner, f"Day {n} " + "界" * 175, branch_id=child["id"],
                             occurred_at=f"2001-02-0{n}"))
        Graph(root).relate(child["entity_ref"], contact, "RELATED_TO")
    event(root, owner, "Outside", occurred_at="2001-02-08")
    selection = {"entity_id": bath["id"], "descendants": True}
    structure = {"timeline_id": owner["id"], "branch_id": bath["id"]}
    before = snapshot(root)
    expected = [row["id"] for row in reversed(history)]
    all_branches = sorted(row["entity_ref"] for row in children)
    full = call(root, "context", **selection, output_budget=262144)
    all_edges = ids(full, "relationship_uid")
    assert len(all_edges) == len(children) and len(full["entities"]) == 1
    assert not full["truncated"] and not full["complete"] and full["incomplete_sections"] == ["history"]
    first = call(root, "context", **selection, limit=1)
    second = follow(root, first["continuations"]["relationships"])
    assert first["history"] == second["history"] and first["history"]["offset"] == 0
    assert ids(first, "relationship_uid") != ids(second, "relationship_uid")
    for budget in (2048, 4096):
        view = call(root, "overview", **selection, output_budget=budget)
        assert queries.size(view) <= budget and not view["complete"]
        assert set(view["incomplete_sections"]) == {"connections", "branches", "recent_events"}
        assert collect(root, view, "recent_events", "events", "id", **selection, recent=True) == expected
        assert collect(root, view, "connections", "context", "relationship_uid", **selection) == all_edges
        assert collect(root, view, "branches", "structure", "entity_ref", **structure) == all_branches
        edges = call(root, "context", **selection, limit=2, output_budget=budget)
        assert queries.size(edges) <= budget and not edges["complete"]
        assert collect(root, edges, "relationships", "context", "relationship_uid", **selection) == all_edges
        assert collect(root, edges, "history", "events", "id", **selection, recent=True) == expected
        tree = call(root, "structure", **structure, limit=2, output_budget=budget)
        assert queries.size(tree) <= budget
        assert collect(root, tree, "branches", "structure", "entity_ref", **structure) == all_branches
        filtered = call(root, "events", **selection, occurred_from="2001-02-02T00:30:00+01:00",
                        occurred_to="2001-02-06", recent=True, limit=2, output_budget=budget)
        assert queries.size(filtered) <= budget and filtered["scope"] == view["scope"]
        filters = {"recent": True, "occurred_from": "2001-02-01T23:30:00.000000Z", "occurred_to": "2001-02-06"}
        assert filtered["filters"] == filters
        assert collect(root, filtered, "events", "events", "id", **selection, **filters) == expected[1:-1]
    end = call(root, "events", **selection, offset=6)
    assert end["complete"] and end["total"] == 7 and len(end["items"]) == 1
    assert snapshot(root) == before


def test_no_row_fits_requires_progress_or_actionable_budget_error(root):
    owner = timeline(root, "🧱" * 200)
    parent = branch(root, owner, "🧱" * 200)
    child = branch(root, owner, "🧱" * 200, parent_id=parent["id"])
    record = event(root, owner, "🧱" * 200, branch_id=child["id"])
    page = call(root, "events", entity_id=owner["id"], output_budget=2048)
    assert page["truncated"] and not page["items"] and page["next_offset"] == 0
    assert collect(root, page, "events", "events", "id", entity_id=owner["id"], recent=False) == [record["id"]]
    result = NativeToolEngine(root, allowed_effects=(Effect.READ,)).execute(
        "cerebro_timeline_overview", {"entity_id": record["id"], "output_budget": 2048})
    assert result["error"]["code"] == "timeline_output_budget"
    assert "Increase output_budget" in result["error"]["message"]


def test_bounds_are_inclusive_in_utc_and_writes_remain_historical(root):
    owner = timeline(root)
    day = event(root, owner, occurred_at="2000-01-01")
    exact = event(root, owner, occurred_at="2000-01-02T00:59:59.000001+01:00")
    later = event(root, owner, occurred_at="2000-01-01T23:59:59.000002Z")
    before = snapshot(root)

    def read(**fields):
        return ids(call(root, "events", entity_id=owner["id"], **fields))

    assert read(occurred_to="2099-01-01") == [day["id"], exact["id"], later["id"]]
    assert read(occurred_from="2099-01-01T00:00:00Z") == []
    assert read(occurred_from="2000-01-01T23:59:59Z", occurred_to="2000-01-01") == [exact["id"], later["id"]]
    assert read(occurred_to="2000-01-02T00:59:59.000001+01:00") == [day["id"], exact["id"]]
    assert read(occurred_from=exact["occurred_at"], occurred_to=exact["occurred_at"]) == [exact["id"]]
    assert read(occurred_from="2000-01-02T00:00:00+02:00", occurred_to="2000-01-01T23:59:59Z") == []
    for lower, upper in (("2026-03-20", "2026-02-10"), ("2000-01-01T23:00:00Z", "2000-01-02T00:00:00+02:00")):
        denied = cli(root, "timeline", "events", owner["id"], "--occurred-from", lower, "--occurred-to", upper, code=1)
        assert denied["code"] == "invalid_timeline_date" and "on or after" in denied["message"]
    for bound in ("2099-02-29", "2000-01-01T12:00:00", "2000-01-01T11:00:00+01:60"):
        error("invalid_timeline_date", queries.events, root, owner["id"], occurred_to=bound)
    for field in ("started_at", "ended_at", "occurred_at"):
        target = day if field == "occurred_at" else owner
        error("invalid_timeline_date", service.update, root, target["id"], **{field: "2099-01-01"})
    assert snapshot(root) == before


def test_populated_move_clear_assign_reopen_and_individual_trash(root):
    owner = timeline(root)
    bathroom = branch(root, owner)
    tiles = branch(root, owner, "Tiles", parent_id=bathroom["id"], description="Original plan")
    lower = branch(root, owner, "Floor", parent_id=tiles["id"])
    kitchen = branch(root, owner, "Kitchen")
    item = event(root, owner, branch_id=lower["id"], description="All 54 m²")
    graph = Graph(root)
    contact = peer(root)
    nodes = {row["entity_ref"]: graph.resolve(row["entity_ref"])["node_uid"] for row in (tiles, lower, item)}
    links = {reference: graph.relate(reference, contact, "RELATED_TO")["relationship_uid"] for reference in nodes}

    def move(record, **changes):
        result = _run(root, "timeline", "update", record["id"], "--changes", json.dumps(changes),
                      "--expected-updated-at", record["updated_at"])
        assert result.returncode == 0 and not result.stderr, (result.stdout, result.stderr)
        updated = json.loads(result.stdout)["data"]
        assert updated["updated_at"] != record["updated_at"]
        for key in ("id", "entity_ref", "timeline_id", "created_at", "title", "occurred_at"):
            assert updated.get(key) == record.get(key)
        return updated

    moved = move(tiles, parent_id=kitchen["id"])
    assert not ids(call(root, "events", entity_id=bathroom["id"]))
    assert ids(call(root, "events", entity_id=kitchen["id"])) == [item["id"]]
    assert call(root, "get", entity_id=lower["id"])["parent_id"] == tiles["id"]
    assert call(root, "get", entity_id=tiles["id"])["description"] == "Original plan"
    assert call(root, "search", kind="event")["items"][0]["path"] == "Renovation / Kitchen / Tiles / Floor / Tiles bought"
    assert "parent_id" not in move(moved, parent_id=None)
    assert not ids(call(root, "events", entity_id=kitchen["id"]))
    assert ids(call(root, "events", entity_id=tiles["id"])) == [item["id"]]
    cleared = move(item, branch_id=None)
    assert "branch_id" not in cleared and not ids(call(root, "events", entity_id=lower["id"]))
    assert ids(call(root, "events", entity_id=owner["id"], descendants=False)) == [item["id"]]
    assigned = move(cleared, branch_id=bathroom["id"])
    assert ids(call(root, "events", entity_id=bathroom["id"])) == [item["id"]]
    fresh = _run(root, "timeline", "get", item["id"])
    assert fresh.returncode == 0, fresh.stderr
    assert json.loads(fresh.stdout)["data"] == {
        **assigned, "description": "All 54 m²", "parent_path": "Renovation / Bathroom",
    }
    for reference, uid in nodes.items():
        assert graph.resolve(reference)["node_uid"] == uid
        edge, = graph.relations(node=reference, include_inactive=True)
        assert edge["relationship_uid"] == links[reference] and edge["status"] == "active"
    denied = _run(root, "timeline", "delete", item["id"], assigned["updated_at"], stdin="yes\n")
    assert denied.returncode == 1 and json.loads(denied.stderr)["code"] == "confirmation_required"
    cli(root, "timeline", "delete", item["id"], assigned["updated_at"], "--yes")
    assert not ids(call(root, "events", entity_id=owner["id"]))
    assert cli(root, "timeline", "restore", item["id"])["data"]["id"] == item["id"]
    assert graph.relations(node=item["entity_ref"])[0]["relationship_uid"] == links[item["entity_ref"]]
    assert graph.reconcile()["integrity"] == "ok"
    with storage.database(root) as db:
        assert not db.execute("SELECT 1 FROM graph_outbox").fetchone()


def test_atomic_placement_rejections_and_permissions(root):
    owner = timeline(root)
    a = branch(root, owner)
    b = branch(root, owner, "Tiles", parent_id=a["id"])
    foreign = branch(root, timeline(root, "Other"))
    removed = branch(root, owner, "Old")
    call(root, "lifecycle", entity_id=removed["id"], action="delete", expected_updated_at=removed["updated_at"])
    item = event(root, owner, branch_id=b["id"])
    renamed = call(root, "update", entity_id=item["id"], title="Updated")
    assert call(root, "update", entity_id=a["id"], parent_id=None, title="Bath")["title"] == "Bath"
    a = call(root, "get", entity_id=a["id"])
    before = snapshot(root)
    engine = NativeToolEngine(root, allowed_effects=(Effect.READ, Effect.WRITE))
    for target, changes, code in (
        (a, {"parent_id": a["id"]}, "timeline_cycle"),
        (a, {"parent_id": b["id"]}, "timeline_cycle"),
        (a, {"parent_id": foreign["id"]}, "timeline_ownership_mismatch"),
        (b, {"parent_id": item["id"]}, "timeline_entity_not_found"),
        (b, {"parent_id": removed["id"]}, "timeline_entity_deleted"),
        (renamed, {"branch_id": removed["id"]}, "timeline_entity_deleted"),
        (renamed, {"branch_id": owner["id"]}, "timeline_entity_not_found"),
        (renamed, {"branch_id": foreign["id"], "occurred_at": "2002-03-01"}, "timeline_ownership_mismatch"),
        (renamed, {"branch_id": None, "occurred_at": "2099-01-01"}, "invalid_timeline_date"),
        (renamed, {"parent_id": None}, "invalid_arguments"),
    ):
        fields = {"title": "Must never persist", **changes}
        rejected = cli(root, "timeline", "update", target["id"], "--changes", json.dumps(fields),
                       "--expected-updated-at", target["updated_at"], code=1)
        assert rejected["code"] == code
        result = engine.execute("cerebro_timeline_update", {"entity_id": target["id"],
                                "expected_updated_at": target["updated_at"], **fields})
        assert result["status"] == "rejected" and result["error"]["code"] == code
    for target, changes in ((b, {"parent_id": None}), (renamed, {"branch_id": None})):
        for options in ([], ["--expected-updated-at", item["updated_at"]]):
            result = cli(root, "timeline", "update", target["id"], "--changes", json.dumps(changes), *options, code=1)
            assert result["code"] == "timeline_entity_changed" and "expected_updated_at" in result["message"]
    change = {"entity_id": b["id"], "expected_updated_at": b["updated_at"], "parent_id": None}
    for effects, modules, code in (((Effect.READ,), {"timeline"}, "not_authorized"),
                                   ((Effect.READ, Effect.WRITE), {"contacts"}, "module_not_authorized")):
        api = NativeToolEngine(root, allowed_effects=effects, allowed_modules=modules)
        assert api.execute("cerebro_timeline_update", change)["error"]["code"] == code
        with invocation_scope(modules, effects):
            error(code, service.update, root, **change)
            denied = cli(root, "timeline", "update", b["id"], "--changes", '{"parent_id":null}',
                         "--expected-updated-at", b["updated_at"], code=1)
            assert denied["code"] == code
    with invocation_scope({"timeline"}, {"read", "write"}):
        error("not_authorized", require_local_owner)
    assert snapshot(root) == before


def test_pending_sync_preserves_committed_move(root, monkeypatch):
    owner = timeline(root)
    parent = branch(root, owner)
    item = event(root, owner, branch_id=parent["id"])

    def unavailable(*args):
        raise RuntimeError("Injected sync failure")

    with monkeypatch.context() as change:
        change.setattr(Graph, "sync", unavailable)
        result = NativeToolEngine(root, allowed_effects=(Effect.WRITE,)).execute("cerebro_timeline_update", {
            "entity_id": item["id"], "branch_id": None, "expected_updated_at": item["updated_at"],
        })
    assert result["status"] == "committed_pending_sync" and result["error"]["code"] == "graph_sync_pending"
    assert result["data"]["id"] == item["id"] and "branch_id" not in result["data"]
    assert service.get_entity(root, item["id"])["updated_at"] == result["data"]["updated_at"]
    with storage.database(root) as db:
        assert [row[0] for row in db.execute("SELECT entity_uid FROM graph_outbox")] == [item["id"]]
    Graph(root).sync("timeline")
    assert Graph(root).reconcile()["integrity"] == "ok"


def test_in_process_mcp_binding_revision_and_revocation(root, tmp_path):
    owner = timeline(root)
    child = branch(root, owner)
    item = event(root, owner, branch_id=child["id"])
    restricted = peer(root)
    Graph(root).relate(item["entity_ref"], restricted, "RELATED_TO")
    prefix = tmp_path / "synthetic-prefix"
    prefix.mkdir(mode=0o700)
    receipt = prefix / "next-installation.json"
    receipt.write_text(json.dumps({"prefix": str(prefix)}), encoding="utf-8")
    receipt.chmod(0o600)

    def grant(identity=None, *, write=False):
        binding = mcp_bindings.authorize(prefix, root, "synthetic", ["timeline"], allow_write=write, identity=identity)
        instance = mcp_server.create_server(root, binding=binding, install_prefix=prefix, allow_write=write)
        return binding, instance

    async def request(server, operation="update", **fields):
        result = await server.get_request_handler("tools/call").handler(
            None, CallToolRequestParams(name=f"cerebro_timeline_{operation}", arguments=fields))
        assert result.structured_content == json.loads(result.content[0].text)
        return result.structured_content

    async def check():
        binding, reader = grant()
        args = {"entity_id": item["id"], "branch_id": None}
        before = snapshot(root)
        view = await request(reader, "overview", entity_id=owner["id"])
        assert view["data"]["event_count"] == 1 and view["data"]["connections"]["total"] == 0
        assert restricted not in json.dumps(view) and "Visitor" not in json.dumps(view)
        assert (await request(reader, **args))["error"]["code"] == "not_authorized"
        writable, writer = grant(binding["id"], write=True)
        assert (await request(reader, **args))["error"]["code"] == "binding_invalid"
        assert (await request(writer, **args))["error"]["code"] == "timeline_entity_changed"
        args["expected_updated_at"] = item["updated_at"]
        wrong = await request(writer, **{**args, "branch_id": owner["id"]})
        assert wrong["error"]["code"] == "timeline_entity_not_found"
        assert snapshot(root) == before
        moved = await request(writer, **args)
        assert moved["status"] == "ok" and "branch_id" not in moved["data"]
        assert (await request(writer, **args))["error"]["code"] == "timeline_entity_changed"
        mcp_bindings.revoke(prefix, writable["id"])
        before = snapshot(root)
        assert (await request(writer, **args))["error"]["code"] == "binding_invalid"
        assert snapshot(root) == before

    asyncio.run(check())


def test_exact_source_and_edge_caps_with_real_entities(root):
    owner = timeline(root)
    child = branch(root, owner)
    events = [event(root, owner, f"Recorded {n}", branch_id=child["id"]) for n in range(98)]
    graph = Graph(root)
    graph.relate(owner["entity_ref"], peer(root), "RELATED_TO")
    page = call(root, "overview", entity_id=owner["id"])
    assert page["event_count"] == 98 and page["connections"]["total"] == 1
    assert page["incomplete_sections"] == ["recent_events"]
    events.append(event(root, owner, "Latest", branch_id=child["id"], occurred_at="2008-08-08"))
    before = snapshot(root)
    limited = call(root, "overview", entity_id=owner["id"])
    assert not limited["complete"] and set(limited["incomplete_sections"]) == {"recent_events", "connections"}
    assert limited["event_count"] == 99 and ids(limited["recent_events"])[0] == events[-1]["id"]
    assert ids(limited["branches"], "entity_ref") == [child["entity_ref"]]
    connections = limited["connections"]
    assert connections["total"] is None and connections["availability"] == "limited"
    assert connections["reason"] == "source_limit"
    narrower = follow(root, limited["continuations"]["connections"])
    assert narrower["scope"] == {"entity_ref": owner["entity_ref"], "descendants": False}
    assert narrower["total"] == 1 and narrower["complete"]
    error("timeline_traversal_limit", queries.context, root, owner["id"])
    assert snapshot(root) == before

    # Internal peers still consume Graph's per-source enumeration allowance.
    for row in events:
        graph.relate(owner["entity_ref"], row["entity_ref"], "RELATED_TO")
    direct = call(root, "context", entity_id=owner["id"], descendants=False)
    assert direct["total"] == 1 and direct["complete"]
    graph.relate(owner["entity_ref"], child["entity_ref"], "RELATED_TO")
    limited = call(root, "overview", entity_id=owner["id"], descendants=False)
    assert limited["event_count"] == 0 and limited["incomplete_sections"] == ["connections"]
    assert not limited["complete"] and limited["connections"]["total"] is None
    assert limited["connections"]["reason"] == "edge_limit"
    guidance = f"graph relations list --node {owner['entity_ref']} --limit 50 --offset 0"
    assert limited["connections"]["guidance"] == "cerebro " + guidance
    assert cli(root, *shlex.split(guidance))["status"] == "success"
    error("timeline_traversal_limit", queries.context, root, owner["id"], descendants=False)
    combined = call(root, "overview", entity_id=owner["id"])
    assert combined["connections"]["direct_reason"] == "edge_limit"
    assert "connections" not in combined["continuations"]
    assert combined["event_count"] == 99 and combined["connections"]["total"] is None


def test_only_explicit_enumeration_limits_degrade_overview(root, monkeypatch):
    owner = timeline(root)
    for code in ("not_authorized", "timeline_database_error", "timeline_traversal_limit", "graph_node_not_found"):
        def fail(*args, **kwargs):
            raise ModuleError("Injected Graph failure", code)

        monkeypatch.setattr(Graph, "relations", fail)
        error(code, queries.overview, root, owner["id"])

    def unexpected(*args, **kwargs):
        raise RuntimeError("Injected unexpected failure")

    monkeypatch.setattr(Graph, "relations", unexpected)
    with pytest.raises(RuntimeError, match="unexpected failure"):
        queries.overview(root, owner["id"])


def test_unavailable_peer_keeps_the_edge_and_marks_incomplete(root, monkeypatch):
    owner = timeline(root)
    contact = peer(root)
    link = Graph(root).relate(owner["entity_ref"], contact, "RELATED_TO")
    relations = Graph.relations

    def unavailable(graph, **fields):
        edges = relations(graph, **fields)
        for edge in edges:
            for endpoint in ("source", "target"):
                if edge[endpoint]["module_key"] == "contacts":
                    edge[endpoint]["status"] = "unavailable"
        return edges

    monkeypatch.setattr(Graph, "relations", unavailable)
    for operation, section in (("context", "relationships"), ("overview", "connections")):
        result = call(root, operation, entity_id=owner["id"])
        assert result["incomplete_sections"] == [section] and not result["complete"]
        page = result.get("connections", result)
        assert page["total"] == 1 and ids(page, "relationship_uid") == [link["relationship_uid"]]
        summary, = page["entities"].values()
        assert summary["availability"] == "unavailable"
        assert contact not in json.dumps(result) and "Visitor" not in json.dumps(result)


def test_localized_readable_output_and_complete_json(root, monkeypatch):
    monkeypatch.setenv("TZ", "America/New_York")
    owner = timeline(root)
    parents = [branch(root, owner, name) for name in ("Kitchen", "Bathroom")]
    tiles = [branch(root, owner, "Tiles", parent_id=parent["id"]) for parent in parents]
    note = "First [blue] line\n" + "Ž" * 600 + "\nLast line"
    item = event(root, owner, "Delivered", branch_id=tiles[0]["id"], description=note,
                 occurred_at="2001-01-01T09:00:00Z")
    event(root, owner, "Order", branch_id=tiles[1]["id"], occurred_at="2000-12-31")
    engine = NativeToolEngine(root, allowed_effects=(Effect.READ, Effect.WRITE))
    calendar = engine.execute("cerebro_calendar_create", {"title": "Visit", "start_at": "2001-01-01T10:00:00+01:00",
                                                         "timezone": "Europe/Belgrade"})["data"]
    Graph(root).relate(item["entity_ref"], calendar["entity_ref"], "RELATED_TO")
    args = ("timeline", "overview", owner["id"])
    raw = cli(root, *args)["data"]
    assert raw["connections"]["items"][0]["source_ref"] == item["entity_ref"]
    summary, = raw["connections"]["entities"].values()
    assert summary["start_at"] == "2001-01-01T09:00:00.000000Z"
    assert raw["recent_events"]["items"][0]["occurred_at"] == item["occurred_at"]
    for width in (36, 160):
        monkeypatch.setenv("COLUMNS", str(width))
        plain = success(root, *args)
        details = success(root, *args, "--details")
        assert "\x1b" not in plain + details
        assert all(cell_len(line) <= width for line in (plain + details).splitlines())
        compact = "".join(plain.split())
        for text in ("Kitchen", "Bathroom", "Tiles", "Visit", "active", "Delivered", "04:00:00-05:00",
                     "America/New_York", "10:00:00+01:00", "Europe/Belgrade", "2000-12-31"):
            assert text in compact
        assert "2000-12-31T" not in compact
        for text in (item["id"], item["updated_at"], owner["entity_ref"], tiles[0]["entity_ref"], item["occurred_at"]):
            assert text not in compact and text in "".join(details.split())
        assert cli(root, *args, "--details")["data"] == raw
        partial = success(root, "timeline", "events", owner["id"], "--limit", "1")
        normalized = "".join(partial.split())
        assert normalized.count("Incompleteresult") == 1 and "--offset1" in normalized
    assert "".join(note.split()) in "".join(success(root, "timeline", "get", item["id"]).split())
    monkeypatch.setenv("TZ", "Unknown/NoSuchZone")
    assert "09:00:00+00:00 UTC" in success(root, "timeline", "get", item["id"])


def test_same_parent_namesakes_and_subtree_ownership(root):
    owner = timeline(root)
    first, second = branch(root, owner, "Tiles"), branch(root, owner, "Tiles")
    human = "".join(success(root, "timeline", "structure", owner["id"]).split())
    for row in (first, second):
        assert row["id"][-8:] in human and row["id"] not in human
    assert human.count("IDhint:") == 2
    other = timeline(root, "Other")
    error("timeline_ownership_mismatch", queries.structure, root, other["id"], branch_id=first["id"])
    error("timeline_entity_not_found", queries.structure, root, owner["id"], branch_id=owner["id"])


def test_help_skills_and_published_arguments(root, monkeypatch):
    monkeypatch.setenv("COLUMNS", "160")
    engine = NativeToolEngine(root)
    for route in ("events", "context", "overview"):
        tool = engine.get_tool(f"cerebro_timeline_{route}")
        assert "default true" in tool.input_schema["properties"]["descendants"]["description"]
        help_text = success(root, "timeline", route, "--help")
        assert "--no-descendants" in help_text and "--descendants" in help_text
    fields = engine.get_tool("cerebro_timeline_events").input_schema["properties"]
    assert "Future bounds" in fields["occurred_to"]["description"]
    assert "historical" in engine.get_tool("cerebro_timeline_create").input_schema["properties"]["occurred_at"]["description"].lower()
    assert "branch_id" in engine.get_tool("cerebro_timeline_structure").input_schema["properties"]
    assert "--yes" not in success(root, "timeline", "update", "--help")
    module = success(root, "timeline", "skill")
    assert module.strip() == files("cerebro.modules").joinpath("catalog/timeline/SKILL.md").read_text().strip()
    for text in (module, success(root, "skill")):
        assert all(term in text for term in ("--no-descendants", "incomplete_sections", "--expected-updated-at"))


def test_serbian_walkthrough_in_order(root):
    guide = Path(__file__).resolve().parents[1] / "docs/user-guide/TIMELINE.sr.md"
    lines = iter(line for line in guide.read_text(encoding="utf-8").splitlines() if line.startswith("cerebro "))
    values = {}

    def command(reviewed):
        # Run only fixed arguments, never arbitrary file contents.
        assert next(lines) == f"cerebro timeline {reviewed} --json"
        for token, value in values.items():
            reviewed = reviewed.replace(token, value)
        return cli(root, "timeline", *shlex.split(reviewed))["data"]

    values["ROOT_ID"] = command('create "Renoviranje"')["id"]
    values["BATH_ID"] = command('create "Kupatilo" --kind branch --timeline-id ROOT_ID')["id"]
    values["TILES_ID"] = command('create "Pločice" --kind branch --timeline-id ROOT_ID --parent-id BATH_ID')["id"]
    purchase = command('create "Kupovina" --kind event --timeline-id ROOT_ID --branch-id TILES_ID --occurred-at 2020-02-10')
    delivery = command('create "Isporuka" --kind event --timeline-id ROOT_ID --branch-id TILES_ID --occurred-at 2020-02-12')
    assert command("overview ROOT_ID")["event_count"] == 2
    assert ids(command("events ROOT_ID --limit 1")) == [purchase["id"]]
    assert ids(command("events ROOT_ID --limit 1 --offset 1")) == [delivery["id"]]
    assert command("events ROOT_ID --no-descendants")["total"] == 0
    assert ids(command("events ROOT_ID --recent --occurred-to 2099-01-01")) == [delivery["id"], purchase["id"]]
    assert ids(command("context BATH_ID")["history"]) == [delivery["id"], purchase["id"]]
    assert command("structure ROOT_ID --branch-id BATH_ID")["total"] == 1
    values["EVENT_ID"] = delivery["id"]
    values["REVISION"] = command("get EVENT_ID")["updated_at"]
    cleared = command("""update EVENT_ID --changes '{"branch_id":null}' --expected-updated-at REVISION""")
    assert cleared["id"] == delivery["id"] and "branch_id" not in cleared
    assert ids(command("events ROOT_ID --no-descendants")) == [delivery["id"]]
    values["REVISION"] = command("get EVENT_ID")["updated_at"]
    restored = command("""update EVENT_ID --changes '{"branch_id":"TILES_ID"}' --expected-updated-at REVISION""")
    assert restored["id"] == delivery["id"] and restored["branch_id"] == values["TILES_ID"]
    assert command("overview BATH_ID")["event_count"] == 2
    assert next(lines, None) is None
