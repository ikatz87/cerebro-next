"""TL-1 first-boundary integration checks using disposable registered workspaces."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import chdir
import json

import pytest
from click.testing import CliRunner
import sys

from cerebro.next_cli import main
from cerebro.module_sdk import Graph, ModuleError
from cerebro.native_tools import Effect, NativeToolEngine
from cerebro.modules.timeline import queries, service, storage


def cli(root, *arguments, code=0, input=None):
    with chdir(root), CliRunner().isolation(input=input) as (stdout, stderr, _):
        with pytest.raises(SystemExit) as exit_info:
            main(root, [*map(str, arguments), "--json"])
        sys.stdout.flush()
        sys.stderr.flush()
        assert exit_info.value.code == code, stderr.getvalue().decode()
        return json.loads((stdout.getvalue() if not code else stderr.getvalue()).decode().splitlines()[-1])


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    cli(tmp_path, "init", "--yes")
    return tmp_path


def call(root, operation, **arguments):
    result = NativeToolEngine(root, allowed_effects=(Effect.READ, Effect.WRITE)).execute(
        f"cerebro_timeline_{operation}", arguments)
    assert result["status"] == "ok", result
    return result["data"]


def error(code, function, *args, **kwargs):
    with pytest.raises(ModuleError) as caught:
        function(*args, **kwargs)
    assert caught.value.code == code


def timeline(root, title="Renovation"):
    return call(root, "create", kind="timeline", title=title)


def branch(root, owner, title="Bathroom", **fields):
    return call(root, "create", kind="branch", title=title, timeline_id=owner["id"], **fields)


def event(root, owner, title="Tiles bought", **fields):
    return call(root, "create", kind="event", title=title, timeline_id=owner["id"],
                occurred_at=fields.pop("occurred_at", "1998-05-03"), **fields)


def snapshot(root):
    return {str(path.relative_to(root)): path.read_bytes() for path in root.rglob("*") if path.is_file()}


@pytest.fixture(params=[("timeline",), ("modules", "timeline")], ids=["direct", "modules"])
def timeline_route(request):
    return request.param


@pytest.mark.parametrize("status", [None, "active", "paused", "completed", "cancelled"])
def test_cli_create_timeline_status(root, timeline_route, status):
    options = [] if status is None else ["--status", status]
    item = cli(root, *timeline_route, "create", "CLI Timeline", *options)["data"]
    assert item["kind"] == "timeline"
    assert item["status"] == (status or "active")
    assert cli(root, *timeline_route, "get", item["id"])["data"] == {**item, "description": None}
    assert Graph(root).resolve(item["entity_ref"])["local_id"] == item["id"]


def test_cli_create_branch_and_event_without_status(root, timeline_route):
    owner = cli(root, *timeline_route, "create", "CLI Timeline")["data"]
    child = cli(root, *timeline_route, "create", "CLI Branch", "--kind", "branch",
                "--timeline-id", owner["id"])["data"]
    event = cli(root, *timeline_route, "create", "CLI Event", "--kind", "event",
                "--timeline-id", owner["id"], "--branch-id", child["id"],
                "--occurred-at", "1998-05-03")["data"]
    assert child["kind"] == "branch" and child["timeline_id"] == owner["id"]
    assert event["kind"] == "event" and event["timeline_id"] == owner["id"]
    assert event["branch_id"] == child["id"] and event["occurred_at"] == "1998-05-03"
    for item in (child, event):
        assert "status" not in item
        parent_path = "CLI Timeline" if item is child else "CLI Timeline / CLI Branch"
        assert cli(root, *timeline_route, "get", item["id"])["data"] == {
            **item, "description": None, "parent_path": parent_path,
        }
        assert Graph(root).resolve(item["entity_ref"])["local_id"] == item["id"]


@pytest.mark.parametrize("kind", ["branch", "event"])
@pytest.mark.parametrize("status", ["active", "paused", "completed", "cancelled"])
def test_cli_reject_non_timeline_status_without_partial_records(root, timeline_route, kind, status):
    owner = cli(root, *timeline_route, "create", "CLI Timeline")["data"]
    options = ["--occurred-at", "1998-05-03"] if kind == "event" else []
    before = snapshot(root)
    result = cli(root, *timeline_route, "create", "Rejected", "--kind", kind,
                 "--timeline-id", owner["id"], "--status", status, *options, code=1)
    assert result["code"] == "invalid_arguments"
    assert "Only Timeline accepts status" in result["message"]
    assert snapshot(root) == before
    items = cli(root, *timeline_route, "search", "--kind", "all")["data"]
    assert items["total"] == 1
    assert [item["id"] for item in items["items"]] == [owner["id"]]


def test_init_authorization_and_timeline_identity(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    assert cli(tmp_path, "modules", "install", "timeline", "--yes", code=1)["code"] == "builtin_module"
    result = cli(tmp_path, "init", code=1)
    assert result["code"] == "confirmation_required"
    assert not list(tmp_path.iterdir())
    cli(tmp_path, "init", "--yes")
    item = timeline(tmp_path, "Legal proceedings")
    assert "started_at" not in item and "ended_at" not in item
    assert (tmp_path / ".cerebro/timeline/timeline.sqlite3").is_file()
    original = Graph(tmp_path).resolve(item["entity_ref"])
    call(tmp_path, "update", entity_id=item["id"], title="Renamed")
    assert Graph(tmp_path).resolve(item["entity_ref"])["node_uid"] == original["node_uid"]
    assert queries.structure(tmp_path, item["id"])["items"] == []
    assert cli(tmp_path, "entity", "get", item["entity_ref"])["data"]["record"]["title"] == "Renamed"
    assert cli(tmp_path, "search", "--query", "Renamed", "--module", "timeline")["data"]["items"]
    before = snapshot(tmp_path)
    assert Graph(tmp_path).reconcile()["integrity"] == "ok"
    assert snapshot(tmp_path) == before


def test_nested_move_cycles_ownership_and_paths(root):
    owner, other = timeline(root), timeline(root, "Other")
    a = branch(root, owner)
    b = branch(root, owner, "Tiles", parent_id=a["id"])
    external = branch(root, other)
    original = Graph(root).resolve(b["entity_ref"])["node_uid"]
    error("timeline_cycle", service.update, root, a["id"], parent_id=b["id"], expected_updated_at=a["updated_at"])
    error("timeline_cycle", service.update, root, a["id"], parent_id=a["id"], expected_updated_at=a["updated_at"])
    error("timeline_ownership_mismatch", service.update, root, b["id"], parent_id=external["id"],
          expected_updated_at=b["updated_at"])
    error("timeline_ownership_mismatch", service.create, root, kind="event", title="Bad", timeline_id=owner["id"],
          branch_id=external["id"], occurred_at="1990-01-01")
    found = call(root, "search", kind="branch", query="Tiles")["items"][0]
    assert found["path"] == "Renovation / Bathroom / Tiles"
    call(root, "update", entity_id=b["id"], parent_id=None, title="Floor", expected_updated_at=b["updated_at"])
    assert Graph(root).resolve(b["entity_ref"])["node_uid"] == original
    assert call(root, "search", kind="branch", query="Floor")["items"][0]["path"] == "Renovation / Floor"
    page = call(root, "structure", timeline_id=owner["id"], limit=1)
    assert page["truncated"] and page["next_offset"] == 1 and page["total"] == 2
    assert not call(root, "structure", timeline_id=owner["id"], offset=1)["truncated"]


def test_historical_events_dates_filters_and_corrections(root):
    owner = timeline(root)
    a = branch(root, owner)
    first = event(root, owner, occurred_at="1990-01-02T03:00:00+02:00")
    second = event(root, owner, occurred_at="2001-05-04", branch_id=a["id"])
    assert first["occurred_at"] == "1990-01-02T01:00:00.000000Z"
    assert second["occurred_at"] == "2001-05-04" and second["created_at"] != second["occurred_at"]
    assert [x["id"] for x in queries.events(root, owner["id"], descendants=False)["items"]] == [first["id"]]
    assert [x["id"] for x in queries.events(root, owner["id"], descendants=True)["items"]] == [first["id"], second["id"]]
    assert queries.events(root, a["id"])["items"][0]["id"] == second["id"]
    assert queries.events(root, owner["id"], descendants=True, occurred_to="1990-01-02")["total"] == 1
    call(root, "update", entity_id=second["id"], occurred_at="1980-03-01", branch_id=None,
         expected_updated_at=second["updated_at"])
    assert queries.events(root, owner["id"])["items"][0]["id"] == second["id"]
    for value in ("2099-01-01", "2024-02-30", "2020-01-01T12:00:00", "tomorrow"):
        error("invalid_timeline_date", service.create, root, kind="event", title="Bad", timeline_id=owner["id"], occurred_at=value)


def test_safe_lifecycle_restoration_and_graph_edges(root):
    owner = timeline(root)
    a = branch(root, owner)
    b = branch(root, owner, "Tiles", parent_id=a["id"])
    e = event(root, owner, branch_id=b["id"])
    peer = timeline(root, "Independent")
    edges = {x["id"]: Graph(root).relate(x["entity_ref"], peer["entity_ref"], "RELATED_TO")
             for x in (owner, a, b, e)}
    error("timeline_has_children", service.lifecycle, root, owner["id"], action="delete", expected_updated_at=owner["updated_at"])
    error("timeline_entity_changed", service.lifecycle, root, e["id"], action="delete", expected_updated_at="stale")
    nodes = {x["id"]: Graph(root).resolve(x["entity_ref"])["node_uid"] for x in (owner, a, b, e)}
    for item in (e, b, a, owner):
        call(root, "lifecycle", entity_id=item["id"], action="delete", expected_updated_at=item["updated_at"])
    error("timeline_entity_deleted", service.lifecycle, root, b["id"], action="restore")
    for item in (owner, a, b, e):
        call(root, "lifecycle", entity_id=item["id"], action="restore")
        assert Graph(root).resolve(item["entity_ref"])["node_uid"] == nodes[item["id"]]
        assert Graph(root).relations(node=item["entity_ref"])[0]["relationship_uid"] == edges[item["id"]]["relationship_uid"]
    assert service.get_entity(root, peer["id"])["title"] == "Independent"


def test_graph_pending_identity_and_sync_recovery(root, monkeypatch):
    original = Graph.sync
    def failed(*args):
        raise RuntimeError("Injected link failure")
    monkeypatch.setattr(Graph, "sync", failed)
    response = NativeToolEngine(root, allowed_effects=(Effect.WRITE,)).execute(
        "cerebro_timeline_create", {"kind": "timeline", "title": "Committed"})
    assert response["status"] == "committed_pending_sync"
    reference = response["data"]["entity_ref"]
    with storage.database(root) as db:
        assert db.execute("SELECT count(*) FROM graph_outbox").fetchone()[0] == 1
    monkeypatch.setattr(Graph, "sync", original)
    Graph(root).sync("timeline")
    assert Graph(root).resolve(reference)["status"] == "active"
    assert queries.list_entities(root)["total"] == 1


def test_missing_graph_requires_recovery_without_reinitialization(root):
    graph = root / ".cerebro/graph.sqlite3"
    saved = graph.with_suffix(".retained")
    graph.rename(saved)
    response = NativeToolEngine(root, allowed_effects=(Effect.WRITE,)).execute(
        "cerebro_timeline_create", {"kind": "timeline", "title": "Retained source"})
    assert response["status"] == "committed_pending_sync"
    assert not graph.exists()
    saved.rename(graph)
    Graph(root).sync("timeline")
    assert Graph(root).resolve(response["data"]["entity_ref"])["status"] == "active"


def test_output_budget_readonly_and_flat_cli(root):
    owner = timeline(root)
    for i in range(14):
        branch(root, owner, str(i) + "a" * 190)
    before = snapshot(root)
    page = call(root, "structure", timeline_id=owner["id"], output_budget=2048)
    assert page["truncated"] and len(page["items"]) < page["total"]
    assert queries.size(page) <= 2048
    assert call(root, "search", kind="all", output_budget=2048)["truncated"]
    assert cli(root, "timeline", "structure", owner["id"], "--output-budget", "2048")["data"] == page
    assert snapshot(root) == before
    error("invalid_pagination", queries.events, root, owner["id"], limit=501)


def test_authorization_unavailable_isolation_and_unsafe_storage(root, tmp_path):
    owner = timeline(root)
    denied = NativeToolEngine(root, allowed_effects=(Effect.READ,))
    assert denied.execute("cerebro_timeline_create", {"kind": "timeline", "title": "Denied"})["error"]["code"] == "not_authorized"
    foreign = root / "foreign"
    foreign.mkdir(mode=0o700)
    cli(foreign, "init", "--yes")
    assert queries.list_entities(foreign)["total"] == 0
    error("timeline_entity_not_found", service.get_entity, foreign, owner["id"])
    path = root / ".cerebro/timeline/timeline.sqlite3"
    saved = path.with_suffix(".saved")
    path.rename(saved)
    path.symlink_to(saved)
    with pytest.raises(ModuleError):
        service.get_entity(root, owner["id"])


def test_concurrent_cycle_attempts_do_not_corrupt_hierarchy(root):
    owner = timeline(root)
    a, b = branch(root, owner, "A"), branch(root, owner, "B")
    def move(left, right):
        try:
            service.update(root, left["id"], parent_id=right["id"], expected_updated_at=left["updated_at"])
            return "ok"
        except ModuleError as exc:
            return exc.code
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(lambda pair: move(*pair), [(a, b), (b, a)]))
    assert "ok" in outcomes
    assert set(outcomes) <= {"ok", "timeline_cycle", "recovery_busy"}
    assert outcomes != ["ok", "ok"]
