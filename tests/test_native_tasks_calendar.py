"""NG6.2 service reuse, temporal, authorization and interoperability checks."""

import pytest

from cerebro.core.modules import install_new_workspace_module
from cerebro.module_sdk import Graph, ModuleError
from cerebro.native_tools import Effect, NativeToolEngine
from cerebro.modules.tasks import service as tasks
from cerebro.modules.calendar import service as calendar


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    for group in ("tasks", "calendar"):
        install_new_workspace_module(tmp_path, group)
    return tmp_path


def call(root, group, operation, **arguments):
    result = NativeToolEngine(root, allowed_effects=(Effect.READ, Effect.WRITE)).execute(
        f"cerebro_{group}_{operation}", arguments)
    assert result["status"] == "ok", result
    return result["data"]


def test_tasks_lifecycle_history_stats_and_references(workspace):
    task = call(workspace, "tasks", "create", title="Čitanje", activity_key="study.read", due_at="2026-12-01T12:00:00+01:00")
    identifier = task["id"]
    uid = Graph(workspace).resolve(task["entity_ref"])["node_uid"]
    assert tasks.get_task(workspace, identifier)["due_at"] == "2026-12-01T11:00:00.000000Z"
    assert call(workspace, "tasks", "search", query="ČITANJE")["items"][0]["entity_ref"] == task["entity_ref"]
    call(workspace, "tasks", "update", task_id=identifier, priority="high", description="Text")
    call(workspace, "tasks", "start", task_id=identifier, started_at="2026-11-01T10:00:00Z")
    finished = call(workspace, "tasks", "finish", task_id=identifier, completed_at="2026-11-01T11:00:00Z")
    assert finished["status"] == "finished" and finished["started_at"]
    assert call(workspace, "tasks", "search", status="finished", activity_key="study.read")["items"][0]["id"] == identifier
    stats = call(workspace, "tasks", "stats", from_date="2026-11-01", to_date="2026-11-01", timezone="Europe/Belgrade", group_by="activity")
    assert stats["finished_count"] == 1
    assert stats["finished_by_activity"] == {"study.read": 1}
    assert stats["average_elapsed_seconds"] == 3600
    call(workspace, "tasks", "delete", task_id=identifier, expected_updated_at=finished["updated_at"])
    assert call(workspace, "tasks", "search", deleted=True, status="all")["items"][0]["entity_ref"] == task["entity_ref"]
    call(workspace, "tasks", "restore", task_id=identifier)
    reopened = call(workspace, "tasks", "reopen", task_id=identifier)
    assert reopened["started_at"] is None and reopened["completed_at"] is None
    assert Graph(workspace).resolve(reopened["entity_ref"])["node_uid"] == uid


def test_calendar_timed_all_day_queries_and_lifecycle(workspace):
    event = call(workspace, "calendar", "create", title="Meeting", start_at="2026-11-01T10:00:00+01:00", end_at="2026-11-01T11:00:00+01:00", timezone="Europe/Belgrade", event_type="meeting")
    identifier = event["id"]
    assert calendar.get_event(workspace, identifier)["start_at"].startswith("2026-11-01T09:00:00")
    assert Graph(workspace).resolve(event["entity_ref"])
    page = call(workspace, "calendar", "search", from_date="2026-11-01", to_date="2026-11-01", timezone="Europe/Belgrade", query="MEET")
    assert page["items"][0]["entity_ref"] == event["entity_ref"]
    updated = call(workspace, "calendar", "update", event_id=identifier, all_day=True, start_date="2026-11-02")
    assert updated["start_at"] is None and updated["end_date"] == "2026-11-03"
    assert not call(workspace, "calendar", "search", from_date="2026-11-03", to_date="2026-11-03")["items"]
    assert call(workspace, "calendar", "search", kind="upcoming", days=3)["reference_datetime"]
    assert call(workspace, "calendar", "now", timezone="Europe/Belgrade")["timezone"] == "Europe/Belgrade"
    call(workspace, "calendar", "delete", event_id=identifier, expected_updated_at=updated["updated_at"])
    assert call(workspace, "calendar", "search", kind="trash_list")["items"][0]["entity_ref"] == event["entity_ref"]
    assert call(workspace, "calendar", "get", event_id=identifier, include_deleted=True)["deleted_at"]
    assert call(workspace, "calendar", "restore", event_id=identifier)["deleted_at"] is None


@pytest.mark.parametrize("group", ["tasks", "calendar"])
def test_authorization_schema_validation_missing_module_and_isolation(tmp_path, workspace, group):
    tmp_path = tmp_path / "unregistered"
    tmp_path.mkdir(mode=0o700)
    name = f"cerebro_{group}_create"
    denied = NativeToolEngine(tmp_path, allowed_effects=(Effect.READ,))
    assert denied.execute(name, {"title": "Denied"})["error"]["code"] == "not_authorized"
    invalid = {"title": "Invalid", "priority" if group == "tasks" else "event_type": "guessed"}
    assert denied.execute(name, invalid)["error"]["stage"] == "validation"
    assert not list(tmp_path.iterdir())
    # A separate registered workspace with neither requested module.
    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    install_new_workspace_module(other, "notes")
    args = {"title": "Absent", **({"start_at": "2026-11-01T10:00:00Z"} if group == "calendar" else {})}
    result = NativeToolEngine(other, allowed_effects=(Effect.WRITE,)).execute(name, args)
    assert result["error"]["code"] == "module_not_installed", result
    record = call(workspace, group, "create", **args)
    result = NativeToolEngine(other, allowed_effects=(Effect.READ,)).execute(
        f"cerebro_{group}_get", {"task_id" if group == "tasks" else "event_id": record["id"]})
    assert result["status"] == "rejected"
    install_new_workspace_module(other, group)
    result = NativeToolEngine(other, allowed_effects=(Effect.READ,)).execute(
        f"cerebro_{group}_get", {"task_id" if group == "tasks" else "event_id": record["id"]})
    assert result["error"]["code"] == ("task_not_found" if group == "tasks" else "event_not_found")


@pytest.mark.parametrize("group", ["tasks", "calendar"])
def test_invalid_temporal_and_pending_sync(workspace, monkeypatch, group):
    args = {"title": "Bad", "due_at" if group == "tasks" else "start_at": "2026-01-01T10:00:00"}
    engine = NativeToolEngine(workspace, allowed_effects=(Effect.READ, Effect.WRITE))
    result = engine.execute(f"cerebro_{group}_create", args)
    assert result["status"] == "rejected" and result["error"]["code"] == "invalid_timestamp"
    assert call(workspace, group, "search")["items"] == []
    def fail(*args, **kwargs):
        raise ModuleError("Private diagnostic", "graph_database_error")
    monkeypatch.setattr(Graph, "sync", fail)
    args = {"title": "Committed", **({"start_at": "2026-11-01T10:00:00Z"} if group == "calendar" else {})}
    result = engine.execute(f"cerebro_{group}_create", args)
    assert result["status"] == "committed_pending_sync", result
    assert result["data"]["entity_ref"].startswith(group + ":")
    assert "Private" not in str(result)
    assert len(call(workspace, group, "search")["items"]) == 1


def test_read_only_pagination_guards_and_dst(workspace):
    for title in ("A", "B"):
        call(workspace, "tasks", "create", title=title)
    page = call(workspace, "tasks", "search", limit=1)
    assert page["next_offset"] == 1
    assert call(workspace, "tasks", "search", offset=1, limit=1)["items"][0]["id"] != page["items"][0]["id"]
    task = page["items"][0]
    call(workspace, "tasks", "update", task_id=task["id"], title="Changed")
    engine = NativeToolEngine(workspace, allowed_effects=(Effect.READ, Effect.WRITE))
    result = engine.execute("cerebro_tasks_delete", {"task_id": task["id"], "expected_updated_at": task["updated_at"]})
    assert result["error"]["code"] == "task_changed"
    for arguments in (
        {"start_at": "2026-03-29T02:30:00+01:00", "timezone": "Europe/Belgrade"},
        {"start_at": "2026-11-01T10:00:00Z", "end_at": "2026-11-01T09:00:00Z"},
    ):
        result = engine.execute("cerebro_calendar_create", {"title": "Invalid", **arguments})
        assert result["status"] == "rejected", result
    before = {p: p.read_bytes() for p in workspace.rglob("*") if p.is_file()}
    readonly = NativeToolEngine(workspace, allowed_effects=(Effect.READ,))
    for name, arguments in (
        ("cerebro_tasks_get", {"task_id": task["id"]}),
        ("cerebro_tasks_search", {}), ("cerebro_tasks_stats", {}),
        ("cerebro_calendar_search", {}), ("cerebro_calendar_now", {"timezone": "UTC"}),
    ):
        assert readonly.execute(name, arguments)["status"] == "ok"
    for tool in readonly.list_tools():
        if tool.group in {"tasks", "calendar"} and tool.effect is Effect.WRITE:
            args = {name: "Placeholder" for name in tool.input_schema["required"]}
            if tool.name.endswith("update"):
                args["title"] = "Denied"
            assert readonly.execute(tool.name, args)["error"]["code"] == "not_authorized"
    assert before == {p: p.read_bytes() for p in workspace.rglob("*") if p.is_file()}
