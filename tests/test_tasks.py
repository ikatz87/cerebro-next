"""Tasks T1 CLI, storage, and Graph regression checks in disposable workspaces."""

import builtins
from contextlib import closing
from datetime import UTC, datetime
import io
import json
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import stat
import subprocess
from uuid import UUID, uuid4

import pytest
from typer.testing import CliRunner

from cerebro.core.main_router import app
from cerebro.module_sdk import Graph, ModuleError
from cerebro.modules.tasks.graph_adapter import TasksSession


DATABASE = Path(".cerebro/tasks/tasks.sqlite3")
GRAPH_DATABASE = Path(".cerebro/graph.sqlite3")


def _assert_error_code(payload, expected):
    diagnostic = payload["error"] if isinstance(payload.get("error"), dict) else payload
    expected_codes = {expected} if isinstance(expected, str) else expected
    if diagnostic["code"] == "mutation_partial_commit":
        assert diagnostic["original_code"] in expected_codes, payload
        assert diagnostic["domain_changes_may_be_committed"] is True, payload
        assert diagnostic["recovery_published"] is True, payload
        assert diagnostic["generation_id"], payload
    else:
        assert diagnostic["code"] in expected_codes, payload


@pytest.fixture
def cli(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)

    def invoke(*args, input="", error=None, status="success"):
        result = CliRunner().invoke(app, [str(arg) for arg in args], input=input)
        assert result.exit_code == (1 if error else 0), (args, result.output, result.exception)
        if error:
            assert not result.stdout
            response = json.loads(result.stderr.splitlines()[-1])
            diagnostic = response["error"] if isinstance(response["error"], dict) else response
            assert response["status"] == "error", response
            _assert_error_code(response, error)
            assert diagnostic["message"]
        else:
            response = json.loads(result.stdout)
            assert response["status"] == status, response
        return response

    return invoke


@pytest.fixture
def tasks(cli):
    cli("modules", "install", "tasks", "--yes")

    def invoke(*args, **kwargs):
        response = cli("tasks", *args, **kwargs)
        return response["data"] if response["status"] == "success" else response

    return invoke


def pending_events(root):
    with closing(sqlite3.connect(root / DATABASE)) as db:
        return dict(db.execute("SELECT entity_uid, revision FROM graph_outbox"))


def test_discovery_install_authorization_and_fresh_schema(cli, tmp_path):
    def inventory():
        return next(row for row in cli("modules", "list", "--json")["modules"] if row["name"] == "tasks")

    row = inventory()
    assert row["status"] == "available"
    assert row["integration"]["module_version"] == "1.0.0"
    assert row["integration"]["graph_protocol"] == "1.0.0"
    assert row["integration"]["entity_types"] == ["task"]
    other = tmp_path / "selected"
    other.mkdir(mode=0o700)
    cli("tasks", "list", error="workspace_not_registered")
    cli("modules", "install", "tasks", "-d", tmp_path, error="confirmation_required")
    cli("modules", "install", "tasks", "-d", tmp_path, input=f"D\n{other}\n", error="confirmation_required")
    cli("modules", "install", "tasks", "-d", tmp_path, input="n\n", status="cancelled")
    assert set(tmp_path.iterdir()) == {other}
    assert list(other.iterdir()) == []

    installed = cli("modules", "install", "tasks", "-d", tmp_path, input="yes\n")
    assert installed["installation"] == "installed" and installed["schema_version"] == 1
    assert inventory()["status"] == "installed"
    db_path = tmp_path / DATABASE
    assert stat.S_IMODE(db_path.stat().st_mode) == 0o600
    assert stat.S_IMODE(db_path.parent.stat().st_mode) == 0o700
    with closing(sqlite3.connect(db_path)) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (1,)
        assert db.execute("PRAGMA quick_check").fetchone() == ("ok",)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        columns = {column[1] for column in db.execute("PRAGMA table_info(tasks)")}
    assert {"id", "title", "description", "priority", "activity_key", "due_at", "started_at", "completed_at",
            "created_at", "updated_at", "deleted_at"} <= columns
    assert "status" not in columns
    assert cli("modules", "tasks", "list")["data"]["items"] == []
    markdown = cli("tasks", "skill")["data"]["markdown"]
    assert "Cerebro Tasks" in markdown and "graph" in markdown
    before = db_path.read_bytes()
    assert cli("modules", "install", "tasks")["installation"] == "already_installed"
    assert db_path.read_bytes() == before


def test_identity_duplicate_titles_and_sql_immutability(tasks, tmp_path):
    first = tasks("create", "--title", "Čitaj", "--description", "Prvi red\nDrugi red\t📚")
    second = tasks("create", "--title", first["title"])
    identifier = UUID(first["id"])
    assert identifier.version == 4 and identifier != UUID(second["id"])
    assert first["description"] == "Prvi red\nDrugi red\t📚"
    assert first["status"] == "active" and first["priority"] == "normal"
    assert all(first[key] is None for key in ("activity_key", "started_at", "completed_at", "due_at", "deleted_at"))
    assert first["created_at"] == first["updated_at"]
    assert datetime.fromisoformat(first["created_at"]).tzinfo == UTC
    assert tasks("get", str(identifier).upper()) == first
    assert tasks("get", identifier.hex) == first
    tasks("get", "not-a-uuid", error="invalid_uuid")
    tasks("get", str(uuid4()), error="task_not_found")
    tasks("update", first["id"], "--id", str(uuid4()), error="invalid_arguments")
    tasks("update", first["id"], "--created-at", "2020-01-01T00:00:00Z", error="invalid_arguments")
    with closing(sqlite3.connect(tmp_path / DATABASE)) as db:
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE tasks SET id=? WHERE id=?", (str(uuid4()), first["id"]))
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE tasks SET created_at=? WHERE id=?", ("2020-01-01T00:00:00Z", first["id"]))
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("DELETE FROM tasks WHERE id=?", (first["id"],))
    assert tasks("get", first["id"]) == first


def test_lifecycle_is_temporally_consistent_and_idempotent(tasks):
    original = tasks("create", "--title", "Backup", "--priority", "high", "--activity-key", "maintenance.backup")
    identifier = original["id"]
    start = tasks("start", identifier, "--started-at", "2021-01-01T10:00:00+02:00")
    assert start["changed"] is True and start["status"] == "active" and start["completed_at"] is None
    assert datetime.fromisoformat(start["started_at"]) == datetime(2021, 1, 1, 8, tzinfo=UTC)
    repeat = tasks("start", identifier, "--started-at", "2021-01-01T06:00:00Z")
    assert repeat == start | {"changed": False, "reason": "already_started"}
    tasks("finish", identifier, "--completed-at", "2021-01-01T07:59:59Z", error="invalid_time_range")
    assert tasks("get", identifier) == {key: value for key, value in start.items() if key != "changed"}

    finish = tasks("finish", identifier, "--completed-at", "2021-01-01T04:30:00-04:00")
    assert finish["changed"] is True and finish["status"] == "finished"
    assert datetime.fromisoformat(finish["completed_at"]) == datetime(2021, 1, 1, 8, 30, tzinfo=UTC)
    assert finish["id"] == identifier and finish["created_at"] == original["created_at"]
    assert tasks("finish", identifier) == finish | {"changed": False, "reason": "already_finished"}
    tasks("start", identifier, error="task_finished")
    assert tasks("stats")["average_elapsed_seconds"] == 1800

    reopen = tasks("reopen", identifier)
    assert reopen["changed"] is True and reopen["status"] == "active"
    assert reopen["started_at"] is reopen["completed_at"] is None
    for key in ("id", "title", "activity_key", "priority", "created_at"):
        assert reopen[key] == original[key]
    assert tasks("reopen", identifier) == reopen | {"changed": False, "reason": "already_active"}
    assert tasks("stats")["finished_count"] == 0
    no_start = tasks("finish", identifier)
    assert no_start["started_at"] is None
    assert datetime.fromisoformat(original["created_at"]) <= datetime.fromisoformat(no_start["completed_at"])
    assert datetime.fromisoformat(no_start["completed_at"]) <= datetime.fromisoformat(no_start["updated_at"])
    report = tasks("stats")
    assert report["unknown_duration_count"] == 1 and report["average_elapsed_seconds"] is None


def test_direct_completion_preserves_history_and_unknown_start(tasks, tmp_path):
    recorded = tasks("create", "--title", "Buy burek", "--status", "finished", "--activity-key", "food.burek",
                     "--completed-at", "2022-02-09T07:00:00+01:00")
    assert datetime.fromisoformat(recorded["completed_at"]) == datetime(2022, 2, 9, 6, tzinfo=UTC)
    assert recorded["status"] == "finished" and recorded["started_at"] is None
    assert datetime.fromisoformat(recorded["created_at"]) > datetime.fromisoformat(recorded["completed_at"])
    assert recorded["created_at"] == recorded["updated_at"]
    with closing(sqlite3.connect(tmp_path / DATABASE)) as db:
        assert db.execute("SELECT id FROM tasks").fetchall() == [(recorded["id"],)]
    immediate = tasks("create", "--title", "Buy burek", "--status", "finished")
    assert immediate["created_at"] == immediate["completed_at"] and immediate["started_at"] is None
    assert tasks("list")["items"] == []
    assert [row["id"] for row in tasks("list", "--status", "finished")["items"]] == [immediate["id"], recorded["id"]]
    report = tasks("stats")
    assert report["finished_count"] == 2 and report["known_duration_count"] == 0
    assert report["unknown_duration_count"] == 2 and report["unclassified_finished_count"] == 1
    assert report["finished_by_activity"] == {"food.burek": 1}


@pytest.mark.parametrize(("args", "error"), [
    (("create", "--title", " "), "invalid_arguments"),
    (("create", "--title", "x" * 201), "invalid_arguments"),
    (("create", "--title", "Valid", "--description", "č" * 4001), "invalid_arguments"),
    (("create", "--title", "Valid", "--activity-key", "x" * 65), "invalid_arguments"),
    (("create", "--title", "Valid", "--priority", "urgent"), "invalid_arguments"),
    (("create", "--title", "Valid", "--activity-key", "shopping yogurt"), "invalid_arguments"),
    (("create", "--title", "Valid", "--activity-key", "Shopping.yogurt"), "invalid_arguments"),
    (("create", "--title", "Valid", "--activity-key", "shopping..yogurt"), "invalid_arguments"),
    (("create", "--title", "Valid", "--due-at", "2024-01-01"), "invalid_timestamp"),
    (("create", "--title", "Valid", "--status", "finished", "--completed-at", "2024-01-01T13:30:00"),
     "invalid_timestamp"),
    (("create", "--title", "Valid", "--completed-at", "2024-01-01T13:30:00Z"), "invalid_time_range"),
    (("create", "--title", "Valid", "--status", "finished", "--started-at", "2024-01-01T14:30:00Z",
      "--completed-at", "2024-01-01T13:30:00Z"), "invalid_time_range"),
    (("find",), "invalid_arguments"),
    (("list", "--limit", "0"), "invalid_arguments"),
    (("list", "--offset", "-1"), "invalid_arguments"),
    (("list", "--view", "raw"), "invalid_arguments"),
    (("trash", "purge"), "invalid_arguments"),
])
def test_invalid_input_does_not_write(tasks, tmp_path, args, error):
    before = (tmp_path / DATABASE).read_bytes()
    tasks(*args, error=error)
    assert (tmp_path / DATABASE).read_bytes() == before


def test_update_is_partial_atomic_and_clears_nullable_fields(tasks):
    task = tasks("create", "--title", "Planned", "--description", "Alpha", "--activity-key", "maintenance.server",
                 "--due-at", "2024-02-10T00:00:00+02:00")
    identifier = task["id"]
    tasks("update", identifier, error="invalid_arguments")
    tasks("update", identifier, "--description", "Conflicting", "--clear", "description", error="invalid_arguments")
    tasks("update", identifier, "--title", "Unexpected", "--activity-key", "bad key", error="invalid_arguments")
    tasks("update", identifier, "--completed-at", "2024-01-01T00:00:00Z", error="invalid_arguments")
    tasks("update", identifier, "--status", "finished", error="invalid_arguments")
    assert tasks("get", identifier) == task

    updated = tasks("update", identifier, "--title", "Ready", "--priority", "low")
    assert updated == task | {"title": "Ready", "priority": "low", "changed": True,
                              "updated_at": updated["updated_at"]}
    assert datetime.fromisoformat(updated["updated_at"]) > datetime.fromisoformat(task["updated_at"])
    no_op = tasks("update", identifier, "--title", "Ready", "--due-at", "2024-02-09T22:00:00Z")
    assert no_op == updated | {"changed": False, "reason": "no_change"}
    cleared = tasks("update", identifier, "--clear", "description", "--clear", "activity-key", "--clear", "due-at")
    assert cleared == updated | {"description": None, "activity_key": None, "due_at": None,
                                 "updated_at": cleared["updated_at"]}


def test_search_filters_views_and_deterministic_pagination(tasks):
    date = "2024-11-03T09:00:00Z"
    first = tasks("create", "--title", "Straße Čaj", "--description", "first\nline %_", "--priority", "high",
                  "--due-at", date, "--activity-key", "shopping.yogurt")
    second = tasks("create", "--title", "Other", "--description", "Another straße", "--priority", "low",
                   "--due-at", "2024-11-04T09:00:00Z", "--activity-key", "shopping.yogurt.later")
    third = tasks("create", "--title", "Straße", "--status", "finished", "--activity-key", "shopping.yogurt")
    first_id, second_id, third_id = (row["id"] for row in (first, second, third))

    def identifiers(*args):
        return [row["id"] for row in tasks(*args)["items"]]

    assert identifiers("find", "--query", "STRASSE") == [second_id, first_id]
    assert identifiers("find", "--query", "c\u030cAJ") == [first_id]
    assert identifiers("find", "--query", "%_") == [first_id]
    assert identifiers("find", "--query", "' OR 1=1 --", "--status", "all") == []
    assert identifiers("find", "--query", "strasse", "--status", "finished") == [third_id]
    assert identifiers("list", "--status", "all", "--activity-key", "shopping.yogurt") == [third_id, first_id]
    assert identifiers("list", "--priority", "high", "--query", "straße", "--due-before", date, "--due-after", date) == [first_id]
    assert identifiers("list", "--due-after", "2024-11-03T09:00:01Z") == [second_id]
    assert identifiers("list", "--due-before", "2024-11-03T08:59:59Z") == []
    assert identifiers("list", "--status", "all") == [third_id, second_id, first_id]

    page = tasks("list", "--status", "all", "--limit", 2, "--view", "short")
    assert page == tasks("list", "--status", "all", "--limit", 2, "--view", "short")
    assert page["next_offset"] == 2 and page["offset"] == 0 and page["limit"] == 2
    assert [row["id"] for row in page["items"]] == [third_id, second_id]
    assert set(page["items"][0]) == {"id", "title", "priority", "status", "due_at", "deleted_at"}
    last = tasks("list", "--status", "all", "--limit", 2, "--offset", 2, "--view", "full")
    assert last["items"] == [first] and last["next_offset"] is None
    standard = tasks("get", first_id, "--view", "standard")
    assert set(page["items"][0]) < set(standard) and standard["created_at"] == first["created_at"]
    assert standard["description_preview"] == first["description"] and standard["description_truncated"] is False
    assert tasks("get", first_id, "--view", "full") == first


def test_statistical_eligibility_for_delete_restore_and_reopen(tasks):
    row = tasks("create", "--title", "Check server", "--status", "finished", "--priority", "high",
                "--activity-key", "maintenance.server", "--started-at", "2023-02-05T16:30:00Z",
                "--completed-at", "2023-02-05T17:00:00Z")
    identifier = row["id"]
    assert tasks("stats")["finished_count"] == 1
    tasks("delete", identifier, error="confirmation_required")
    assert tasks("delete", identifier, input="n\n", status="cancelled")["operation"] == "delete"
    assert tasks("get", identifier) == row
    deleted = tasks("delete", identifier, "-y")
    assert deleted["deleted_at"] is not None and deleted["status"] == "finished"
    assert tasks("delete", identifier) == deleted | {"changed": False, "reason": "already_deleted"}
    assert tasks("list", "--status", "all")["items"] == []
    assert tasks("find", "--query", "server", "--status", "all")["items"] == []
    tasks("get", identifier, error="task_deleted")
    for command in ("start", "finish", "reopen"):
        tasks(command, identifier, error="task_deleted")
    tasks("update", identifier, "--title", "Other", error="task_deleted")
    in_trash = {field: value for field, value in deleted.items() if field != "changed"}
    assert tasks("get", identifier, "--include-deleted") == in_trash
    assert tasks("trash", "list", "--view", "full")["items"] == [in_trash]
    report = tasks("stats")
    assert report["finished_count"] == report["active_count"] == 0
    assert report["average_elapsed_seconds"] is None

    restored = tasks("restore", identifier)
    assert restored == row | {"changed": True, "updated_at": restored["updated_at"]}
    assert tasks("trash", "list")["items"] == []
    report = tasks("stats")
    assert report["finished_count"] == report["known_duration_count"] == 1
    assert report["finished_by_activity"] == {"maintenance.server": 1}
    assert report["average_elapsed_seconds"] == 1800
    tasks("reopen", identifier)
    report = tasks("stats")
    assert report["finished_count"] == 0 and report["active_count"] == 1
    assert report["average_elapsed_seconds"] is None


def test_statistics_exact_key_counts_elapsed_average_and_stable_output(tasks):
    for key in ("shopping.yogurt", "food.burek"):
        tasks("create", "--title", "Upcoming", "--activity-key", key, "--due-at", "2020-01-01T00:00:00Z")
    for key, start, finish in (
        ("shopping.yogurt", "13:00:00Z", "13:30:00Z"),
        ("shopping.yogurt", None, "14:00:00Z"),
        ("food.burek", "16:00:00Z", "17:00:00Z"),
        (None, "18:00:00Z", "18:00:00Z"),
        (None, None, "19:00:00Z"),
    ):
        args = ["create", "--title", "Same title", "--status", "finished", "--completed-at", f"2024-05-01T{finish}"]
        if key is not None:
            args.extend(("--activity-key", key))
        if start is not None:
            args.extend(("--started-at", f"2024-05-01T{start}"))
        tasks(*args)
    report = tasks("stats", "--group-by", "activity")
    assert report == tasks("stats", "--group-by", "activity")
    assert report["timezone"] == "UTC" and "second" in report["duration_unit"]
    assert report["active_count"] == 2 and report["finished_count"] == 5
    assert report["known_duration_count"] == 3 and report["unknown_duration_count"] == 2
    assert report["average_elapsed_seconds"] == 1800
    assert report["finished_by_activity"] == {"food.burek": 1, "shopping.yogurt": 2}
    assert report["unclassified_finished_count"] == 2
    assert report["groups"] == report["finished_by_activity"]
    assert report["coverage"] and report["counting_rules"]
    chosen = tasks("stats", "--activity-key", "shopping.yogurt")
    assert chosen["filters"]["activity_key"] == "shopping.yogurt"
    assert chosen["active_count"] == 1 and chosen["finished_count"] == 2
    assert chosen["known_duration_count"] == chosen["unknown_duration_count"] == 1
    assert chosen["finished_by_activity"] == {"shopping.yogurt": 2}
    assert chosen["unclassified_finished_count"] == 0


@pytest.mark.parametrize(("day", "before", "start", "local_hour", "finish", "after", "hour", "expected_hours"), [
    ("2024-03-31", "2024-03-30T22:59:59Z", "2024-03-30T23:00:00Z", "2024-03-31T01:15:00Z",
     "2024-03-31T21:59:59Z", "2024-03-31T22:00:00Z", "03", 23),
    ("2024-10-27", "2024-10-26T21:59:59Z", "2024-10-26T22:00:00Z", "2024-10-27T00:15:00Z",
     "2024-10-27T22:59:59Z", "2024-10-27T23:00:00Z", "02", 25),
])
def test_completion_period_uses_local_calendar_boundaries_at_dst(
    tasks, day, before, start, local_hour, finish, after, hour, expected_hours,
):
    tasks("create", "--title", "Active outside any completion period")
    moments = [before, start, local_hour, finish, after]
    if expected_hours == 25:
        moments.append("2024-10-27T01:15:00Z")  # Repeated 02:15 wall-clock hour, after the offset change.
    for moment in moments:
        tasks("create", "--title", moment, "--status", "finished", "--completed-at", moment)
    args = ("stats", "--from", day, "--to", day, "--timezone", "Europe/Belgrade")
    weekday = tasks(*args, "--group-by", "weekday")
    count = 3 if expected_hours == 23 else 4
    assert weekday["timezone"] == "Europe/Belgrade"
    assert weekday["finished_count"] == count and weekday["unknown_duration_count"] == count
    assert weekday["active_count"] == 1 and "Only the activity filter applies" in weekday["counting_rules"]["active"]
    assert weekday["average_elapsed_seconds"] is None
    assert weekday["groups"] == dict.fromkeys(("monday", "tuesday", "wednesday", "thursday", "friday", "saturday"), 0) | {
        "sunday": count,
    }
    assert weekday["filters"]["from"] == weekday["filters"]["to"] == day
    lower = datetime.fromisoformat(weekday["period"]["start_utc"])
    upper = datetime.fromisoformat(weekday["period"]["end_utc_exclusive"])
    assert lower == datetime.fromisoformat(start) and upper == datetime.fromisoformat(after)
    assert (upper - lower).total_seconds() == expected_hours * 3600
    by_hour = tasks(*args, "--group-by", "hour")
    assert list(by_hour["groups"]) == [f"{hour:02d}" for hour in range(24)]
    assert sum(by_hour["groups"].values()) == count
    assert by_hour["groups"][hour] == count - 2
    assert by_hour["groups"]["00"] == by_hour["groups"]["23"] == 1
    if expected_hours == 23:
        assert by_hour["groups"]["02"] == 0


def test_local_period_handles_a_skipped_day_and_a_backward_midnight_jump(tasks):
    for moment in ("2008-11-02T02:30:00Z", "2008-11-02T03:00:00Z", "2008-11-02T03:30:00Z",
                   "2011-12-30T09:59:59Z", "2011-12-30T10:00:00Z"):
        tasks("create", "--title", moment, "--status", "finished", "--completed-at", moment)
    doubled = tasks("stats", "--from", "2008-11-02", "--to", "2008-11-02",
                    "--timezone", "America/St_Johns", "--group-by", "hour")
    assert doubled["finished_count"] == doubled["groups"]["00"] == 2
    day_before = tasks("stats", "--to", "2008-11-01", "--timezone", "America/St_Johns")
    assert day_before["finished_count"] == 1
    assert datetime.fromisoformat(day_before["period"]["end_utc_exclusive"]) == datetime(2008, 11, 2, 3, 30, tzinfo=UTC)
    skipped = tasks("stats", "--from", "2011-12-30", "--to", "2011-12-30", "--timezone", "Pacific/Apia")
    assert skipped["finished_count"] == 0
    assert skipped["period"]["start_utc"] == skipped["period"]["end_utc_exclusive"]


@pytest.mark.parametrize(("args", "error"), [
    (("--from", "2024-02-30"), "invalid_stats_period"),
    (("--from", "2024-03-01", "--to", "2024-02-29"), "invalid_stats_period"),
    (("--timezone", "Not/AZone"), "invalid_timezone"),
])
def test_invalid_stats_filters_are_structured_errors(tasks, args, error):
    tasks("stats", *args, error=error)


def test_graph_identity_lifecycle_and_relationship_persistence(cli, tasks, tmp_path):
    cli("modules", "install", "assets")
    kind = cli("assets", "types", "create", "Server")["data"]
    asset = cli("assets", "create", "Lab server", "--type", kind["id"])["data"]
    item = tasks("create", "--title", "Check lab server")
    identifier = item["id"]
    ref = f"tasks:task:{identifier}"
    asset_ref = f"assets:asset:{asset['id']}"

    def resolve():
        result = cli("graph", "nodes", "resolve", ref)["data"]
        assert result["local_id"] == result["entity_uid"] == identifier
        assert result["module_key"] == "tasks" and result["entity_type"] == "task"
        return result

    node = resolve()
    assert node["status"] == "active" and node["created_at"] == item["created_at"]
    relation = cli("graph", "relate", "create", "--from", ref, "--to", asset_ref, "--type", "RELATED_TO")["data"]
    for operation in ("start", "finish", "reopen", "finish"):
        payload = tasks(operation, identifier)
        actual = resolve()
        assert actual == node | {"updated_at": payload["updated_at"]}
        assert cli("graph", "relations", "list", "--node", ref)["data"] == [relation]

    finished = tasks("get", identifier)
    tasks("delete", identifier, input="yes\n")
    assert resolve()["status"] == "soft_deleted"
    assert cli("graph", "relations", "list", "--node", ref)["data"] == []
    retained, = cli("graph", "relations", "list", "--node", ref, "--include-inactive")["data"]
    assert retained["relationship_uid"] == relation["relationship_uid"] and not retained["usable"]
    restored = tasks("restore", identifier)
    assert restored == finished | {"changed": True, "updated_at": restored["updated_at"]}
    assert resolve()["node_uid"] == node["node_uid"]
    assert cli("graph", "relations", "list", "--node", ref)["data"] == [relation]

    trashed = tasks("create", "--title", "Retain me", "--status", "finished", "--completed-at", "2023-10-01T06:00:00Z")
    trashed_ref = f"tasks:task:{trashed['id']}"
    trashed_node = cli("graph", "nodes", "resolve", trashed_ref)["data"]
    assert trashed_node["status"] == "active" and trashed_node["entity_uid"] == trashed["id"]
    tasks("delete", trashed["id"], "--yes")
    before = (tmp_path / DATABASE).read_bytes()
    assert cli("modules", "uninstall", "tasks", input="DELETE\n")["data_preserved"]
    tasks("get", identifier, error="module_not_installed")
    cli("graph", "nodes", "resolve", ref, error="graph_module_unavailable")
    assert cli("graph", "nodes", "get", node["node_uid"])["data"]["status"] == "unavailable"
    assert (tmp_path / DATABASE).read_bytes() == before
    cli("modules", "install", "tasks")
    assert (tmp_path / DATABASE).read_bytes() == before
    assert tasks("get", identifier)["completed_at"] == finished["completed_at"]
    assert tasks("get", trashed["id"], "--include-deleted")["status"] == "finished"
    assert resolve()["node_uid"] == node["node_uid"]
    assert cli("graph", "nodes", "resolve", trashed_ref)["data"]["node_uid"] == trashed_node["node_uid"]
    assert cli("graph", "relations", "list", "--node", ref)["data"] == [relation]


def test_pending_outbox_recovery_preserves_committed_task_across_reinstall(cli, tasks, tmp_path, monkeypatch):
    def fail_sync(*_args):
        raise ModuleError("Injected Graph delivery failure.", "graph_error")

    graph_path = tmp_path / GRAPH_DATABASE
    saved_graph = graph_path.with_suffix(".saved")
    graph_path.rename(saved_graph)
    assert tasks("list")["items"] == [] and tasks("stats")["finished_count"] == 0
    assert not graph_path.exists()
    with monkeypatch.context() as patch:
        patch.setattr(Graph, "sync", fail_sync)
        error = tasks("create", "--title", "Committed", "--status", "finished", error="graph_sync_pending")
    identifier = error["id"]
    ref = f"tasks:task:{identifier}"
    assert error["committed"] is True and "cerebro graph sync" in error["message"]
    task = tasks("get", identifier)
    assert error["task"] == task and task["status"] == "finished"
    assert tasks("list", "--status", "finished", "--view", "full")["items"] == [task]
    assert tasks("stats")["finished_count"] == 1
    pending_before = pending_events(tmp_path)
    assert set(pending_before) == {identifier}
    assert not graph_path.exists()
    cli("graph", "sync", error="graph_not_initialized")
    saved_graph.rename(graph_path)
    cli("graph", "sync")
    node = cli("graph", "nodes", "resolve", ref)["data"]
    assert node["entity_uid"] == identifier and pending_events(tmp_path) == {}
    assert tasks("stats")["finished_count"] == 1

    with monkeypatch.context() as patch:
        patch.setattr(Graph, "sync", fail_sync)
        deleted = tasks("delete", identifier, "--yes", error="graph_sync_pending")
        repeat = tasks("delete", identifier, error="graph_sync_pending")
    assert deleted["id"] == repeat["id"] == identifier
    assert deleted["task"]["deleted_at"] == repeat["task"]["deleted_at"]
    assert set(pending_events(tmp_path)) == {identifier}
    assert tasks("stats")["finished_count"] == 0
    cli("graph", "nodes", "resolve", ref, error="graph_sync_required")
    report = cli("graph", "reconcile")["data"]
    assert report["inspected"]["pending_events"] == 1
    cli("graph", "repair", "--apply")
    assert pending_events(tmp_path) == {}
    assert list((tmp_path / ".cerebro").rglob("tasks-before-repair-*.sqlite3"))
    resolved = cli("graph", "nodes", "resolve", ref)["data"]
    assert resolved["node_uid"] == node["node_uid"] and resolved["status"] == "soft_deleted"
    with monkeypatch.context() as patch:
        patch.setattr(Graph, "sync", fail_sync)
        tasks("restore", identifier, error="graph_sync_pending")
    pending_before_uninstall = pending_events(tmp_path)
    assert set(pending_before_uninstall) == {identifier}
    cli("modules", "uninstall", "tasks", input="DELETE\n")
    assert pending_events(tmp_path) == pending_before_uninstall
    cli("modules", "install", "tasks")
    assert pending_events(tmp_path) == {}
    resolved = cli("graph", "nodes", "resolve", ref)["data"]
    assert resolved["node_uid"] == node["node_uid"] and resolved["status"] == "active"
    assert tasks("stats")["finished_count"] == 1


def test_graph_retry_after_commit_before_acknowledgement_reuses_node(cli, tasks, tmp_path, monkeypatch):
    def fail_acknowledgement(*_args):
        raise ModuleError("Injected acknowledgement interruption.", "graph_error")

    with monkeypatch.context() as patch:
        patch.setattr(TasksSession, "acknowledge", fail_acknowledgement)
        response = tasks("create", "--title", "Committed to both databases", error="graph_sync_pending")
    identifier = response["id"]
    ref = f"tasks:task:{identifier}"
    node = cli("graph", "nodes", "resolve", ref)["data"]
    assert response["committed"] is True and node["entity_uid"] == identifier
    assert set(pending_events(tmp_path)) == {identifier}
    cli("graph", "sync")
    assert pending_events(tmp_path) == {}
    assert cli("graph", "nodes", "resolve", ref)["data"] == node
    assert [row["id"] for row in tasks("list")["items"]] == [identifier]


def test_workspace_isolation_and_foreign_storage_rejection(cli, tasks, tmp_path):
    first = tasks("create", "--title", "Shared text")
    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    cli("modules", "install", "tasks", "-d", other, "-y")
    assert cli("tasks", "-d", other, "list")["data"]["items"] == []
    cli("tasks", "-d", other, "get", first["id"], error="task_not_found")
    cli("tasks", "-d", other, "finish", first["id"], error="task_not_found")
    second = cli("tasks", "-d", other, "create", "--title", first["title"])["data"]
    assert second["id"] != first["id"]
    ref = f"tasks:task:{first['id']}"
    cli("graph", "-d", other, "nodes", "resolve", ref, error="graph_entity_not_found")
    nested = tmp_path / "nested"
    nested.mkdir(mode=0o700)
    cli("tasks", "-d", nested, "list", error="workspace_not_registered")
    foreign_target = other / DATABASE
    shutil.copyfile(tmp_path / DATABASE, foreign_target)
    before = foreign_target.read_bytes()
    cli("tasks", "-d", other, "list", error="tasks_profile_mismatch")
    cli("modules", "install", "tasks", "-d", other, error="tasks_profile_mismatch")
    assert foreign_target.read_bytes() == before
    assert tasks("get", first["id"]) == first


@pytest.mark.parametrize("damage", ["symlink", "hardlink", "permissions"])
def test_unsafe_task_database_is_refused_without_mutation(cli, tasks, tmp_path, damage):
    tasks("create", "--title", "Original")
    database = tmp_path / DATABASE
    before = database.read_bytes()
    if damage == "permissions":
        database.chmod(0o644)
    else:
        external = tmp_path / "outside.sqlite3"
        database.rename(external)
        if damage == "symlink":
            database.symlink_to(external)
        else:
            database.hardlink_to(external)
    tasks("list", error="unsafe_database")
    cli("modules", "install", "tasks", error="unsafe_database")
    assert database.read_bytes() == before


def test_task_content_is_passive_and_sql_search_is_literal(tasks, tmp_path, monkeypatch):
    payload_file = tmp_path / "reference.txt"
    payload_file.write_text("keep this", encoding="utf-8")
    marker = tmp_path / "unexpected-execution"
    title = f"$(touch {marker})'; DROP TABLE tasks; --"
    description = f"Read {payload_file}\nFetch https://example.invalid\nLaunch a local application"
    def guarded_open(original):
        def checked_open(path, *args, **kwargs):
            assert str(path) != str(payload_file), "Task content caused a file access"
            return original(path, *args, **kwargs)
        return checked_open

    def unexpected_side_effect(*_args, **_kwargs):
        pytest.fail("Task content caused an external operation")

    with monkeypatch.context() as patch:
        for module in (builtins, io, os):
            patch.setattr(module, "open", guarded_open(module.open))
        patch.setattr(os, "system", unexpected_side_effect)
        patch.setattr(subprocess, "Popen", unexpected_side_effect)
        patch.setattr(socket.socket, "connect", unexpected_side_effect)
        item = tasks("create", "--title", title, "--description", description)
        identifier = item["id"]
        tasks("start", identifier)
        tasks("finish", identifier)
        tasks("delete", identifier, "--yes")
        restored = tasks("restore", identifier)
    assert restored["title"] == title and restored["description"] == description
    assert not marker.exists() and payload_file.read_text(encoding="utf-8") == "keep this"
    assert tasks("find", "--status", "all", "--query", "'; DROP TABLE tasks; --")["items"][0]["id"] == identifier
    assert tasks("find", "--status", "all", "--query", "' OR 1=1 --")["items"] == []
