"""Exercise native Projects against real disposable managed workspaces."""

import json
import sys

from click.testing import CliRunner
import pytest

from cerebro.module_sdk import Graph
from cerebro.modules.projects.fields import RecordType
from cerebro.native_tools import Effect, NativeToolEngine
from cerebro.next_cli import main


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    _cli(tmp_path, "modules", "install", "projects", "--yes")
    return tmp_path


def _cli(workspace, *arguments):
    with CliRunner().isolation() as (stdout, stderr, _):
        with pytest.raises(SystemExit) as exit_info:
            main(workspace, [*arguments, "--json"])
        sys.stdout.flush()
        sys.stderr.flush()
        assert exit_info.value.code == 0, stderr.getvalue().decode()
        return json.loads(stdout.getvalue())


def _engine(workspace):
    return NativeToolEngine(workspace, allowed_effects=(Effect.READ, Effect.WRITE))


def _call(engine, operation, **arguments):
    result = engine.execute(f"cerebro_projects_{operation}", arguments)
    assert result["status"] == "ok", result
    return result["data"]


def _reject(engine, operation, code, *, stage="execution", **arguments):
    result = engine.execute(f"cerebro_projects_{operation}", arguments)
    assert result["status"] == "rejected", result
    assert result["error"]["code"] == code, result
    assert result["error"]["stage"] == stage, result


def _snapshot(root):
    return {
        item.relative_to(root): (item.stat().st_mtime_ns, item.read_bytes() if item.is_file() else None)
        for item in root.rglob("*")
    }


def test_projects_interoperate_with_cli_and_preserve_ambiguous_identities(workspace):
    engine = _engine(workspace)
    native = _call(engine, "create", name="Čitač", description="Native project", local_path="/literal-reference")
    cli = _cli(workspace, "projects", "create", "--name", "Čitač", "--status", "active")["data"]
    project_id = native["id"]
    assert {**_cli(workspace, "projects", "get", project_id)["data"], "entity_ref": native["entity_ref"]} == native
    assert _call(engine, "get", project_id=cli["id"].replace("-", "").upper()) == {**cli, "entity_ref": f"projects:project:{cli["id"]}"}
    assert Graph(workspace).resolve(f"projects:project:{project_id}")["entity_uid"] == project_id

    snapshot = _snapshot(workspace)
    assert {item["id"] for item in _call(engine, "search", query="čITAČ")["items"]} == {project_id, cli["id"]}
    assert _call(engine, "search", query="absent")["items"] == []
    _reject(engine, "get", "invalid_uuid", stage="validation", project_id="Čitač")
    assert _snapshot(workspace) == snapshot

    updated = _call(engine, "update", project_id=project_id, status="completed", description=None)
    assert updated["id"] == project_id
    assert updated["description"] is None
    assert updated["local_path"] == "/literal-reference"
    assert {**_cli(workspace, "projects", "get", project_id)["data"], "entity_ref": updated["entity_ref"]} == updated
    assert _call(_engine(workspace), "get", project_id=project_id) == updated
    assert _cli(workspace, "graph", "check")["data"]["integrity"] == "ok"


def test_record_types_search_context_statistics_and_revisions(workspace):
    engine = _engine(workspace)
    project_id = _call(engine, "create", name="NG5")["id"]
    created = {
        kind: _call(engine, "record_create", project_id=project_id, record_type=kind.value,
                    title=f"Typed {kind}", content="Shared context" * 60, source="Source")
        for kind in RecordType
    }
    decision = created[RecordType.DECISION]
    record_id = decision["id"]
    assert _cli(workspace, "projects", "records", "get", record_id)["data"] == decision
    edited = _cli(workspace, "projects", "records", "update", record_id, "--content", "Revised through CLI")["data"]
    updated = _call(engine, "record_update", record_id=record_id, source=None,
                    expected_revision=edited["current_revision_number"], change_reason="Clear previous source")
    assert updated["id"] == record_id and updated["current_revision_number"] == 3

    snapshot = _snapshot(workspace)
    assert _call(engine, "record_get", record_id=record_id)["content"] == "Revised through CLI"
    recent = _call(engine, "record_search", project_id=project_id, limit=1)
    assert recent["items"][0]["id"] == record_id
    filtered = _call(engine, "record_search", project_id=project_id, query="shared", types=["rationale", "command"])
    assert filtered["count"] == 2
    assert all(item["content_truncated"] for item in filtered["items"])
    assert _call(engine, "record_search", project_id=project_id, offset=99)["items"] == []
    context = _call(engine, "context", project_id=project_id, types=["milestone"], max_chars=1)
    assert context["records"] == [] and context["truncation"]["omitted_by_budget"] == 1
    summary = _call(engine, "overview", project_id=project_id)
    assert summary["memory"]["active_records"] == len(RecordType)
    statistics = _call(engine, "overview", project_id=project_id, detail="statistics")
    assert all(counts["active"] == 1 for counts in statistics["counts_by_type"].values())

    history = _call(engine, "record_history", record_id=record_id, limit=2)
    assert (history["count"], history["total"]) == (2, 3)
    original_id = decision["current_revision_id"]
    previous = _call(engine, "record_revision_get", revision_id=original_id)
    assert previous["record_id"] == record_id and previous["content"] == decision["content"]
    preview = _call(engine, "record_rollback_preview", record_id=record_id, to_revision=original_id)
    assert preview["current_revision_number"] == 3
    assert preview["changes"]["content"]["proposed_truncated"]
    assert _snapshot(workspace) == snapshot

    rollback_args = dict(record_id=record_id, to_revision=original_id, expected_revision=3,
                         change_reason="Restore original text")
    _reject(engine, "record_rollback", "confirmation_required", confirmed=False, **rollback_args)
    _reject(engine, "record_rollback", "revision_conflict", confirmed=True, **(rollback_args | {"expected_revision": 1}))
    assert _snapshot(workspace) == snapshot
    rollback = _call(engine, "record_rollback", confirmed=True, **rollback_args)
    assert rollback["record"]["id"] == record_id
    assert rollback["current_revision_number"] == 4
    assert _call(_engine(workspace), "record_get", record_id=record_id)["content"] == decision["content"]


def test_lifecycle_preserves_project_graph_node_and_record_id(workspace):
    engine = _engine(workspace)
    original = _call(engine, "create", name="Lifecycle")
    project_id = original["id"]
    reference = f"projects:project:{project_id}"
    graph = Graph(workspace)
    node_id = graph.resolve(reference)["node_uid"]
    record = _call(engine, "record_create", project_id=project_id, record_type="finding",
                   title="Native record", content="A finding")
    record_id = record["id"]

    _reject(engine, "record_lifecycle", "confirmation_required", record_id=record_id, action="trash")
    deleted = _call(engine, "record_lifecycle", record_id=record_id, action="trash", confirmed=True,
                    expected_revision=record["current_revision_number"])
    _reject(engine, "record_get", "record_deleted", record_id=record_id)
    assert _call(engine, "record_search", project_id=project_id, visibility="trash")["items"][0]["id"] == record_id
    assert _call(engine, "record_lifecycle", record_id=record_id, action="restore",
                 expected_revision=deleted["current_revision_number"])["id"] == record_id

    _reject(engine, "lifecycle", "confirmation_required", project_id=project_id, action="trash")
    _reject(engine, "lifecycle", "project_changed", project_id=project_id, action="trash", confirmed=True,
            expected_updated_at="2000-01-01T00:00:00Z")
    trashed = _call(engine, "lifecycle", project_id=project_id, action="trash", confirmed=True,
                    expected_updated_at=original["updated_at"])
    assert trashed["id"] == project_id and trashed["deleted_at"]
    assert _call(engine, "search", trash=True)["items"][0]["id"] == project_id
    _reject(engine, "record_get", "project_deleted", record_id=record_id)
    assert _call(engine, "lifecycle", project_id=project_id, action="restore")["deleted_at"] is None
    assert graph.resolve(reference)["node_uid"] == node_id
    assert _call(engine, "record_get", record_id=record_id)["id"] == record_id
    assert _cli(workspace, "graph", "check")["data"]["integrity"] == "ok"


def test_invalid_and_unauthorized_project_calls_do_not_create_workspace(tmp_path):
    engine = _engine(tmp_path)
    for name, arguments in (
        ("create", {"name": "Valid", "workspace": "/ignored"}),
        ("create", {"name": "Valid", "status": "typo"}),
        ("record_create", {"project_id": "id", "record_type": "typo", "title": "Valid", "content": "Valid"}),
        ("record_search", {"project_id": "id", "types": [False]}),
        ("record_search", {"project_id": "id", "limit": 101}),
        ("record_update", {"record_id": "id"}),
        ("record_rollback", {"record_id": "id", "to_revision": "id", "confirmed": True}),
    ):
        _reject(engine, name, "invalid_arguments", stage="validation", **arguments)
    read_only = NativeToolEngine(tmp_path, allowed_effects=(Effect.READ,))
    _reject(read_only, "create", "not_authorized", stage="authorization", name="Valid")
    _reject(NativeToolEngine(tmp_path), "search", "not_authorized", stage="authorization")
    _reject(engine, "search", "workspace_not_registered")
    assert not _snapshot(tmp_path)


def test_project_graph_sync_failure_reports_committed_id_without_retry(workspace, monkeypatch):
    attempts = []

    def fail_sync(self, module):
        attempts.append(module)
        raise OSError(f"Private Graph failure at {workspace}")

    with monkeypatch.context() as patch:
        patch.setattr(Graph, "sync", fail_sync)
        engine = _engine(workspace)
        result = engine.execute("cerebro_projects_create", {"name": "Pending"})
        assert result["status"] == "committed_pending_sync", result
        assert result["error"]["code"] == "graph_sync_pending"
        assert str(workspace) not in json.dumps(result)
        project_id = result["data"]["id"]
        assert result["data"]["entity_ref"] == f"projects:project:{project_id}"
        snapshot = _snapshot(workspace)
        assert _call(engine, "get", project_id=project_id)["name"] == "Pending"
        assert _call(engine, "search", query="Pending")["count"] == 1
        assert _snapshot(workspace) == snapshot

    assert attempts == ["projects"]
    assert Graph(workspace).sync("projects")["acknowledged"] == 1
    assert Graph(workspace).resolve(f"projects:project:{project_id}")["node_uid"]
    assert _cli(workspace, "graph", "check")["data"]["integrity"] == "ok"
