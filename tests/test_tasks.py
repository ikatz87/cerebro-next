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


def test_create_and_get_preserve_leap_day_due_date_without_time(cli):
    cli("init", "--yes")
    created = cli("tasks", "create", "--title", "Leap day", "--due-date", "2028-02-29")["data"]
    assert created["due_date"] == "2028-02-29"
    assert created["due_at"] is None

    retrieved = cli("tasks", "get", created["id"])["data"]
    assert retrieved["due_date"] == "2028-02-29"
    assert retrieved["due_at"] is None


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
    tasks("delete", identifier, input="yes\n", error="confirmation_required")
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
    tasks("delete", identifier, "--yes")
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


def test_update_replaces_deadline_and_preserves_leap_day(cli):
    cli("init", "--yes")
    original = "2024-02-10T00:00:00+02:00"
    created = cli("tasks", "create", "--title", "Planned", "--due-at", original)["data"]
    identifier = created["id"]
    assert datetime.fromisoformat(created["due_at"]) == datetime.fromisoformat(original)
    assert created["due_date"] is None

    def update_and_read(*args):
        updated = cli("tasks", "update", identifier, *args)["data"]
        stored = cli("tasks", "get", identifier)["data"]
        assert updated == stored | {"changed": True}
        return stored

    dated = update_and_read("--due-date", "2028-02-29")
    assert dated["due_date"] == "2028-02-29"
    assert dated["due_at"] is None

    renamed = update_and_read("--title", "Revised")
    assert renamed == dated | {"title": "Revised", "updated_at": renamed["updated_at"]}

    repeated = cli("tasks", "update", identifier, "--due-date", "2028-02-29")["data"]
    assert repeated == renamed | {"changed": False, "reason": "no_change"}
    assert cli("tasks", "get", identifier)["data"] == renamed

    replacement = "2021-01-01T04:30:00-04:00"
    timed = update_and_read("--due-at", replacement)
    assert datetime.fromisoformat(timed["due_at"]) == datetime.fromisoformat(replacement)
    assert timed["due_date"] is None


@pytest.mark.parametrize(("field", "value"), [
    ("due-date", "2028-02-29"),
    ("due-at", "2024-02-10T00:00:00+02:00"),
], ids=["date", "instant"])
def test_update_clears_deadline(cli, field, value):
    cli("init", "--yes")
    created = cli("tasks", "create", "--title", "Planned", f"--{field}", value)["data"]
    assert created[field.replace("-", "_")] is not None
    cleared = cli("tasks", "update", created["id"], "--clear", field)["data"]
    stored = cli("tasks", "get", created["id"])["data"]
    assert cleared == stored | {"changed": True}
    assert stored == created | {"due_date": None, "due_at": None, "updated_at": stored["updated_at"]}


@pytest.mark.parametrize(("args", "error"), [
    (("--due-date", "2027-02-29"), "invalid_date"),
    (("--due-date", "2028-02-29", "--due-at", "2021-01-01T04:30:00-04:00"), "invalid_arguments"),
    (("--due-date", "2028-02-29", "--clear", "due-date"), "invalid_arguments"),
    (("--due-at", "2021-01-01T04:30:00-04:00", "--clear", "due-at"), "invalid_arguments"),
], ids=["impossible-date", "dual-deadlines", "set-clear-date", "set-clear-instant"])
def test_invalid_deadline_update_is_atomic(cli, args, error):
    cli("init", "--yes")
    created = cli("tasks", "create", "--title", "Planned", "--due-at", "2024-02-10T00:00:00+02:00")["data"]
    identifier = created["id"]
    before = cli("tasks", "get", identifier)["data"]
    cli("tasks", "update", identifier, "--title", "Unexpected", *args, error=error)
    assert cli("tasks", "get", identifier)["data"] == before


def _deadline_filter_tasks(cli, *, trash=False):
    cli("init", "--yes")

    def create(*args):
        # Equal titles keep search rank tied, so creation order decides every page.
        identifier = cli("tasks", "create", "--title", "Deadline", *args)["data"]["id"]
        if trash:
            cli("tasks", "delete", identifier, "--yes")
        return identifier

    return {
        "lower": create("--due-date", "2024-11-02"),
        "early": create("--due-date", "2024-11-01"),
        "upper": create("--due-date", "2024-11-04"),
        "middle": create("--due-date", "2024-11-03"),
        "late": create("--due-date", "2024-11-05"),
        "instant": create("--due-at", "2024-11-03T09:00:00Z"),
        "undated": create(),
    }


def test_instant_bounds_stay_inclusive_and_exclude_date_only_tasks(cli):
    ids = _deadline_filter_tasks(cli)
    instant = "2024-11-03T09:00:00Z"
    for bounds in (("--due-after", instant), ("--due-before", instant),
                   ("--due-after", instant, "--due-before", instant)):
        page = cli("tasks", "list", *bounds)["data"]
        assert [item["id"] for item in page["items"]] == [ids["instant"]]
        assert page["next_offset"] is None


@pytest.mark.parametrize("command", [
    ("list",),
    ("find", "--query", "Deadline"),
    ("search", "--query", "Deadline"),
    ("trash", "list"),
], ids=["list", "find", "search", "trash-list"])
def test_due_date_bounds_filter_before_pagination(cli, command):
    ids = _deadline_filter_tasks(cli, trash=command[0] == "trash")

    def check_page(expected, *bounds, limit=2, offset=0, next_offset=None):
        page = cli("tasks", *command, *bounds, "--limit", limit, "--offset", offset)["data"]
        assert [item["id"] for item in page["items"]] == [ids[key] for key in expected]
        assert (page["limit"], page["offset"], page["next_offset"]) == (limit, offset, next_offset)

    # Exercise each existing command and its pagination syntax before adding date flags.
    check_page(["undated", "instant"], next_offset=2)
    check_page(["late", "middle"], offset=2, next_offset=4)
    check_page(["instant"], "--due-after", "2024-11-03T09:00:00Z", "--due-before", "2024-11-03T09:00:00Z")

    after = ("--due-date-after", "2024-11-02")
    before = ("--due-date-before", "2024-11-04")
    check_page(["middle", "upper"], *after, *before, next_offset=2)
    check_page(["lower"], *after, *before, offset=2)
    check_page(["late", "middle", "upper", "lower"], *after, limit=5)
    check_page(["middle", "upper", "early", "lower"], *before, limit=5)
    check_page(["middle"], "--due-date-after", "2024-11-03", "--due-date-before", "2024-11-03")


@pytest.mark.parametrize(("bounds", "error"), [
    (("--due-date-after", "2024-11-02", "--due-before", "2024-11-03T09:00:00Z"), "invalid_arguments"),
    (("--due-after", "2024-11-03T09:00:00Z", "--due-date-before", "2024-11-04"), "invalid_arguments"),
    (("--due-date-after", "2027-02-29"), "invalid_date"),
    (("--due-date-before", "2024-11-03T09:00:00Z"), "invalid_date"),
    (("--due-date-after", "2024-11-04", "--due-date-before", "2024-11-02"), "invalid_time_range"),
], ids=["mixed-lower-date", "mixed-upper-date", "impossible-date", "timestamp-as-date", "reversed"])
def test_invalid_due_date_bounds_are_rejected(cli, bounds, error):
    cli("init", "--yes")
    if error == "invalid_arguments":
        # An unknown option must not count as rejection of mixed deadline kinds.
        cli("tasks", "list", "--due-date-after", "2024-11-02", "--due-date-before", "2024-11-04")
    cli("tasks", "list", *bounds, error=error)


def _set_task_clock(monkeypatch, instant):
    fixed = datetime.fromisoformat(instant)

    class FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return fixed.astimezone(tz) if tz is not None else fixed.replace(tzinfo=None)

    monkeypatch.setattr("cerebro.modules.tasks.service.datetime", FixedDatetime)


@pytest.mark.parametrize("command", ["get", "list"])
@pytest.mark.parametrize(("day", "start", "last", "midnight"), [
    ("2024-03-31", "2024-03-30T23:00:00Z", "2024-03-31T21:59:59.999999Z", "2024-03-31T22:00:00Z"),
    ("2024-10-27", "2024-10-26T22:00:00Z", "2024-10-27T22:59:59.999999Z", "2024-10-27T23:00:00Z"),
], ids=["spring", "autumn"])
def test_overdue_follows_local_due_day_across_dst(cli, monkeypatch, command, day, start, last, midnight):
    cli("init", "--yes")
    _set_task_clock(monkeypatch, start)
    created = cli("tasks", "create", "--title", "Local day", "--due-date", day)["data"]
    identifier = created["id"]
    assert cli("tasks", "get", identifier)["data"] == created
    args = ("get", identifier) if command == "get" else ("list",)

    for instant, zone, expected in (
        (start, "Europe/Belgrade", False),
        (last, "Europe/Belgrade", False),
        (midnight, "Europe/Belgrade", True),
        (midnight, "America/New_York", False),
    ):
        _set_task_clock(monkeypatch, instant)
        data = cli("tasks", *args, "--timezone", zone)["data"]
        row = data if command == "get" else data["items"][0]
        assert row["id"] == identifier and row["overdue"] is expected
        assert row["due_date"] == day and row["due_at"] is None
        assert row["status"] == "active"
        assert row["created_at"] == created["created_at"] and row["updated_at"] == created["updated_at"]

    _set_task_clock(monkeypatch, start)
    assert cli("tasks", "get", identifier)["data"] == created


def test_overdue_short_views_compare_instants_and_skip_finished_and_undated(cli, monkeypatch):
    cli("init", "--yes")
    _set_task_clock(monkeypatch, "2024-04-01T03:29:59Z")

    def create(title, *args):
        return cli("tasks", "create", "--title", title, *args)["data"]

    timed = create("Exact", "--due-at", "2024-03-31T23:30:00-04:00")
    dated = create("Yesterday", "--due-date", "2024-03-31")
    finished = create("Done", "--due-date", "2024-03-30", "--status", "finished")
    undated = create("Open")
    for instant, expected in (("2024-04-01T03:29:59Z", False), ("2024-04-01T03:30:00Z", False),
                              ("2024-04-01T03:30:00.000001Z", True)):
        _set_task_clock(monkeypatch, instant)
        options = ("--view", "short", "--timezone", "Europe/Belgrade")
        page = cli("tasks", "list", "--status", "all", *options)["data"]
        rows = {row["id"]: row for row in page["items"]}
        for task, overdue in ((timed, expected), (dated, True), (finished, False), (undated, False)):
            row = rows[task["id"]]
            assert row["overdue"] is overdue
            assert row["due_date"] == task["due_date"] and row["due_at"] == task["due_at"]
            assert row["status"] == task["status"]
        exact = cli("tasks", "get", timed["id"], "--view", "short", "--timezone", "America/New_York")["data"]
        assert exact["overdue"] is expected and exact["due_at"] == timed["due_at"]
        assert exact["due_date"] is None

    _set_task_clock(monkeypatch, "2024-04-01T03:29:59Z")
    for task in (timed, dated, finished, undated):
        assert cli("tasks", "get", task["id"])["data"] == task


@pytest.mark.parametrize("command", ["get", "list"])
def test_overdue_rejects_invalid_timezone(cli, monkeypatch, command):
    cli("init", "--yes")
    _set_task_clock(monkeypatch, "2024-03-31T22:00:00Z")
    created = cli("tasks", "create", "--title", "Local day", "--due-date", "2024-03-31")["data"]
    args = ("get", created["id"]) if command == "get" else ("list",)
    cli("tasks", *args, "--timezone", "Not/AZone", error="invalid_timezone")


@pytest.fixture
def local_review_task(tmp_path, monkeypatch):
    from test_next_cli import success

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    monkeypatch.setenv("COLUMNS", "120")
    monkeypatch.setenv("TZ", "Europe/Belgrade")
    _set_task_clock(monkeypatch, "2024-03-31T21:59:59.999999Z")
    success(None, "init", "--yes", "--json")
    return json.loads(success(None, "tasks", "create", "--title", "Local deadline",
                              "--due-date", "2024-03-31", "--json"))["data"]


@pytest.mark.parametrize("command", ["get", "list"])
def test_human_task_review_uses_local_midnight_and_explicit_zone(local_review_task, monkeypatch, command):
    import re

    from test_next_cli import success

    args = ("get", local_review_task["id"]) if command == "get" else ("list",)

    def review(late, *options):
        text = success(None, "tasks", *args, *options)
        assert not text.lstrip().startswith("{") and "Local deadline" in text
        assert "Due date: 2024-03-31" in text and "Due at:" not in text
        assert not re.search(r"\d{1,2}:\d{2}", text), text
        assert ("Overdue: yes" in text) is late, text
        if not late:
            assert "Overdue" not in text or "Overdue: no" in text, text

    review(False)
    _set_task_clock(monkeypatch, "2024-03-31T22:00:00Z")
    review(True)
    review(False, "--timezone", "America/New_York")
    monkeypatch.setenv("TZ", "America/New_York")
    review(False)
    review(True, "--timezone", "Europe/Belgrade")

    # An unresolved local zone is not an explicit choice of UTC.
    monkeypatch.setenv("TZ", "Not/AZone")
    _set_task_clock(monkeypatch, "2024-04-01T00:00:00Z")
    assert "Overdue: yes" not in success(None, "tasks", *args)
    review(True, "--timezone", "UTC")


def test_unzoned_task_json_preserves_write_and_short_date(local_review_task, monkeypatch):
    from test_next_cli import success

    _set_task_clock(monkeypatch, "2024-03-31T22:00:00Z")
    get = ("tasks", "get", local_review_task["id"])
    assert "overdue" not in local_review_task
    for zone in ("Europe/Belgrade", "America/New_York"):
        monkeypatch.setenv("TZ", zone)
        assert json.loads(success(None, *get, "--json"))["data"] == local_review_task
        short = json.loads(success(None, *get, "--view", "short", "--json"))["data"]
        page = json.loads(success(None, "tasks", "list", "--view", "short", "--json"))["data"]
        assert page["items"] == [short]
        assert short["id"] == local_review_task["id"] and "overdue" not in short
        assert short["due_date"] == "2024-03-31" and short["due_at"] is None


def test_timeline_connection_tracks_task_deadline_changes(local_review_task):
    import re

    from test_next_cli import success

    def data(*args):
        return json.loads(success(None, *args, "--json"))["data"]

    owner = data("timeline", "create", "Delivery")
    task = local_review_task
    target = f"tasks:task:{task['id']}"
    link = data("graph", "relate", "create", "--from", owner["entity_ref"], "--to", target,
                "--type", "RELATED_TO")
    overview = ("timeline", "overview", owner["id"])

    def connection():
        page = data(*overview)["connections"]
        edge, = page["items"]
        assert edge["source_ref"] == owner["entity_ref"] and edge["provenance"] == "direct"
        assert edge["relationship_uid"] == link["relationship_uid"] and edge["relation_type"] == "RELATED_TO"
        peer = page["entities"][edge["entity_key"]]
        assert peer["node_uid"] == edge["entity_key"] and peer["entity_ref"] == target
        assert peer["availability"] == "active" and peer["title"] == task["title"]
        text = success(None, *overview)
        assert task["title"] in text and "RELATED_TO" in text
        return peer, text

    dated, text = connection()
    assert dated["due_at"] is None
    assert dated.get("due_date") == "2024-03-31", dated
    assert "Due date: 2024-03-31" in text and "Due at:" not in text
    assert not re.search(r"\d{1,2}:\d{2}", text), text

    update = ("tasks", "update", task["id"])
    timed = data(*update, "--due-at", "2024-04-02T10:30:00+02:00")
    peer, text = connection()
    assert peer["due_at"] == timed["due_at"] == "2024-04-02T08:30:00.000000Z"
    assert peer.get("due_date") is None and "2024-03-31" not in text
    assert "Due at: 2024-04-02 10:30:00+02:00 Europe/Belgrade" in text

    data(*update, "--clear", "due-at")
    cleared, text = connection()
    assert cleared["due_at"] is None and cleared.get("due_date") is None
    assert "Due date:" not in text and "Due at:" not in text
    assert "2024-03-31" not in text and "2024-04-02" not in text


@pytest.fixture
def task_operations():
    from cerebro.integrations.mcp_registry import production_registry

    return {op.name: op for op in production_registry().list(group="tasks")}


@pytest.fixture
def task_call(task_operations, tmp_path):
    from cerebro.application.operations import Effect, WorkspaceContext, execute

    def call(name, *, read_only=False, error=None, **args):
        op = task_operations[f"cerebro_tasks_{name}"]
        effects = {Effect.READ} if read_only else {Effect.READ, Effect.WRITE}
        context = WorkspaceContext(tmp_path, frozenset(effects), frozenset({"tasks"}), authorization_first=True)
        result = execute(context, op, args)
        if error:
            stage = "authorization" if read_only else "validation"
            if stage == "validation":
                assert op.validate(args) is None, result  # Reach domain validation with recognized fields.
            assert result["status"] == "rejected", result
            assert (result["error"]["stage"], result["error"]["code"]) == (stage, error), result
            return
        assert result["status"] == "ok", result
        return result["data"]

    return call


def test_task_operation_deadline_schemas(task_operations):
    from cerebro.application.operations import Effect

    for name, fields in (
        ("create", ("due_at", "due_date")),
        ("update", ("due_at", "due_date")),
        ("get", ("timezone",)),
        ("search", ("due_after", "due_before", "due_date_after", "due_date_before", "timezone")),
    ):
        op = task_operations[f"cerebro_tasks_{name}"]
        assert op.effect is (Effect.WRITE if name in {"create", "update"} else Effect.READ)
        schema = op.schema()
        assert schema["additionalProperties"] is False
        for field in fields:
            assert field not in schema["required"]
            assert schema["properties"][field]["type"] in ("string", ["string", "null"])
        if name == "update":
            assert schema["properties"]["due_date"]["type"] == ["string", "null"]


def test_task_operation_deadline_replacement_and_clear(cli, task_call):
    cli("init", "--yes")
    dated = task_call("create", title="Plan", due_date="2028-02-29")
    identifier = dated["id"]
    assert dated["due_date"] == "2028-02-29" and dated["due_at"] is None
    assert task_call("get", task_id=identifier) == dated

    def replace(day, instant, **changes):
        updated = task_call("update", task_id=identifier, **changes)
        stored = task_call("get", task_id=identifier)
        assert updated == stored | {"changed": True}
        assert (stored["due_date"], stored["due_at"]) == (day, instant)

    replace("2028-02-29", None, title="Revised")
    replace(None, "2028-03-01T08:00:00.000000Z", due_at="2028-03-01T09:00:00+01:00")
    replace("2028-03-02", None, due_date="2028-03-02")
    replace(None, None, due_date=None)


def test_task_operation_inclusive_date_search(cli, task_call):
    ids = _deadline_filter_tasks(cli)

    def matches(**bounds):
        page = task_call("search", query="Deadline", read_only=True, **bounds)
        return {row["id"] for row in page["items"]}

    assert matches() == set(ids.values())
    assert matches(due_date_after="2024-11-02", due_date_before="2024-11-04") == {
        ids["lower"], ids["middle"], ids["upper"],
    }
    assert matches(due_date_after="2024-11-03", due_date_before="2024-11-03") == {ids["middle"]}


@pytest.mark.parametrize("name", ["get", "search"])
def test_task_operation_local_overdue(local_review_task, task_call, monkeypatch, name):
    identifier = local_review_task["id"]
    args = {"task_id": identifier} if name == "get" else {"view": "full"}

    def read(**options):
        data = task_call(name, read_only=True, **args, **options)
        return data if name == "get" else data["items"][0]

    before = read()
    assert before["id"] == identifier and "overdue" not in before
    assert read(timezone="Europe/Belgrade") == before | {"overdue": False}
    _set_task_clock(monkeypatch, "2024-03-31T22:00:00Z")
    assert read(timezone="Europe/Belgrade") == before | {"overdue": True}
    assert read(timezone="UTC") == before | {"overdue": False}
    assert read() == before


@pytest.mark.parametrize(("deadline", "error"), [
    ({"due_date": "2028-02-29", "due_at": "2028-02-29T12:00:00Z"}, "invalid_arguments"),
    ({"due_date": "2027-02-29"}, "invalid_date"),
], ids=["dual", "invalid-date"])
def test_task_operation_invalid_deadline_is_atomic(cli, task_call, deadline, error):
    cli("init", "--yes")
    original = task_call("create", title="Original", due_at="2028-01-01T12:00:00Z")
    task_call("create", title="Unexpected", error=error, **deadline)
    task_call("update", task_id=original["id"], title="Unexpected", error=error, **deadline)
    assert task_call("search", view="full")["items"] == [original]


def test_task_operation_read_only_denies_deadline_writes(cli, task_call):
    cli("init", "--yes")
    original = cli("tasks", "create", "--title", "Original", "--due-date", "2028-02-29")["data"]
    before = task_call("get", task_id=original["id"], read_only=True)
    assert before["due_date"] == "2028-02-29"
    task_call("create", title="Denied", due_date="2028-03-01", read_only=True, error="not_authorized")
    task_call("update", task_id=original["id"], due_date=None, read_only=True, error="not_authorized")
    assert task_call("search", view="full", read_only=True)["items"] == [before]
