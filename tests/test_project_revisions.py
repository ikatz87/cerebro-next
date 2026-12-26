"""Projects revision history, rollback, and transaction regression tests."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime
import sqlite3
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from cli_terminal import local_terminal

from cerebro.module_sdk import ModuleError
from cerebro.modules.projects import records, storage
from test_project_records import create, memory as memory
from test_projects import DATABASE, cli as cli, projects as projects


def history(run, record_id, *args):
    return run("history", record_id, *args)["data"]


def revision(run, revision_id, *args):
    return run("revisions", "get", revision_id, *args)["data"]


def rollback_args(record_id, revision_id, expected):
    return ("rollback", record_id, "--to-revision", revision_id, "--expected-revision", expected,
            "--change-reason", "Restore reviewed project memory")


def current_version(record):
    return record["current_revision_number"], record["current_revision_id"]


def materialized(record):
    return {field: value for field, value in record.items() if not field.startswith("current_revision_")}


@pytest.fixture
def p2_database(memory, projects, tmp_path):
    run, project_id = memory
    first = create(run, project_id, record_type="rationale", title="Disk layout", content="Čitač\nKeep this.",
                   extra=("--source", "./notes.md", "--created-by", "Origin"))
    active = run("update", first["id"], "--title", "Disk layout revised")["data"]
    deleted = create(run, project_id, record_type="problem", content="Older issue")
    deleted = run("delete", deleted["id"], "--yes")["data"]
    hidden_project = projects("create", "--name", "Old project", "--notes", "Keep the project metadata.")["data"]
    hidden = create(run, hidden_project["id"], record_type="finding", content="Hidden with parent")
    hidden_project = projects("delete", hidden_project["id"], "--yes")["data"]

    path = tmp_path / DATABASE
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("DROP TRIGGER projects_graph_insert")
        db.execute("DROP TRIGGER projects_graph_update")
        db.execute("DROP TABLE graph_outbox")
        db.execute("DROP TABLE project_record_revisions")
        db.execute("PRAGMA user_version=2")
        old_projects = db.execute("SELECT * FROM projects ORDER BY id").fetchall()
        old_records = db.execute("SELECT * FROM project_records ORDER BY id").fetchall()
    return path, active, deleted, hidden, hidden_project, old_projects, old_records


def test_schema_two_migration_preserves_rows_and_baselines_all_records(cli, projects, memory, p2_database):
    run, _ = memory
    path, active, deleted, hidden, hidden_project, old_projects, old_records = p2_database
    before = path.read_bytes()
    run("get", active["id"], error="projects_schema_upgrade_required")
    assert path.read_bytes() == before

    start = datetime.now(UTC)
    assert cli("modules", "install", "projects")["schema_version"] == 4
    end = datetime.now(UTC)
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (4,)
        assert db.execute("SELECT * FROM projects ORDER BY id").fetchall() == old_projects
        assert db.execute("SELECT * FROM project_records ORDER BY id").fetchall() == old_records
        assert db.execute("SELECT count(*) FROM project_record_revisions").fetchone() == (3,)
    for previous in (active, deleted):
        key = previous["id"]
        view = ("--include-deleted",)
        after = run("get", key, *view)["data"]
        assert materialized(after) == materialized(previous)
        assert after["current_revision_number"] == 1
        baseline = history(run, key, "--view", "full", *view)["items"][0]
        assert baseline["id"] == after["current_revision_id"]
        assert UUID(baseline["id"]).version == 4
        assert baseline["operation"] == "migration_baseline"
        assert baseline["revision_number"] == 1
        assert baseline["content"] == previous["content"]
        assert baseline["record_updated_at"] == previous["updated_at"]
        assert baseline["record_deleted_at"] == previous["deleted_at"]
        assert baseline["record_created_at"] == previous["created_at"]
        assert baseline["record_created_by"] == previous["created_by"]
        assert baseline["changed_by"] is None and baseline["change_reason"] is None
        assert start <= datetime.fromisoformat(baseline["created_at"]) <= end
    migrated = path.read_bytes()
    assert cli("modules", "install", "projects")["installation"] == "already_installed"
    assert path.read_bytes() == migrated

    run("history", hidden["id"], "--include-deleted", error="project_deleted")
    assert projects("trash", "list")["data"]["items"] == [hidden_project]
    projects("restore", hidden_project["id"])
    assert materialized(run("get", hidden["id"])["data"]) == materialized(hidden)
    hidden_history = history(run, hidden["id"])
    assert hidden_history["total"] == 1
    assert hidden_history["items"][0]["operation"] == "migration_baseline"


def test_schema_two_migration_failure_rolls_back_database_and_receipt(cli, p2_database, tmp_path, monkeypatch):
    path, active, *_ = p2_database
    receipt = tmp_path / ".cerebro/modules/projects/module.json"
    before = path.read_bytes(), receipt.read_bytes()
    migrate = storage._migrate_v2

    def fail_after_baselines(db):
        migrate(db)
        assert db.execute("SELECT count(*) FROM project_record_revisions").fetchone()[0] == 3
        db.execute("INSERT INTO missing_migration_table DEFAULT VALUES")

    with monkeypatch.context() as patch:
        patch.setattr(storage, "_migrate_v2", fail_after_baselines)
        cli("modules", "install", "projects", error="projects_database_error")
    assert (path.read_bytes(), receipt.read_bytes()) == before
    assert cli("modules", "install", "projects")["schema_version"] == 4
    assert cli("projects", "records", "history", active["id"])["data"]["total"] == 1


def test_older_schema_ceiling_rejects_new_database_without_writes(memory, cli, tmp_path, monkeypatch):
    run, project_id = memory
    first = create(run, project_id)
    path = tmp_path / DATABASE
    before = path.read_bytes()
    monkeypatch.setattr(storage, "SCHEMA_VERSION", 2)
    run("update", first["id"], "--title", "Older writer", error="projects_schema_unsupported")
    cli("modules", "install", "projects", error="projects_schema_unsupported")
    assert path.read_bytes() == before


def test_history_views_paging_metadata_and_read_only_integrity(memory, tmp_path):
    run, project_id = memory
    original = "Živ 🧪\r\n" + "č" * 600 + "\nEnd."
    first = create(run, project_id, title="Origin", content=original,
                   extra=("--created-by", "Vera", "--source", "Repo", "--change-reason", "Initial notes"))
    key = first["id"]
    assert current_version(first)[0] == 1
    assert UUID(first["current_revision_id"]).version == 4

    initial = revision(run, first["current_revision_id"])
    assert initial["created_at"].endswith("Z")
    assert initial["record_created_at"] == first["created_at"]
    assert initial["record_updated_at"] == first["updated_at"]
    assert initial["record_deleted_at"] is None
    assert initial["record_created_by"] == "Vera"
    assert initial["changed_by"] == "Vera"
    assert initial["change_reason"] == "Initial notes"
    assert initial["is_current"] is True
    assert initial["content"] == original
    updated = run("update", key, "--title", "Reviewed", "--content", "Other\ntext", "--type", "finding",
                  "--clear", "source", "--changed-by", "Miloš", "--change-reason", "Consolidate",
                  "--expected-revision", 1)["data"]
    assert updated["source"] is None
    assert current_version(updated)[0] == 2
    assert UUID(updated["current_revision_id"]).version == 4
    assert updated["current_revision_id"] != first["current_revision_id"]

    path = tmp_path / DATABASE
    before = path.read_bytes()
    assert run("update", key, "--title", "Reviewed", "--changed-by", "Someone else",
               "--change-reason", "Metadata alone", "--expected-revision", 2)["data"] == updated

    short = history(run, key, "--view", "short", "--limit", 1)
    assert {field: short[field] for field in ("record_id", "project_id", "current_revision_number",
                                            "current_revision_id", "total", "count", "limit", "offset")} == {
        "record_id": key, "project_id": project_id, "current_revision_number": 2,
        "current_revision_id": updated["current_revision_id"], "total": 2, "count": 1, "limit": 1, "offset": 0,
    }
    newest = short["items"][0]
    assert newest["revision_number"] == 2 and newest["operation"] == "update"
    assert newest["title"] == "Reviewed" and newest["is_current"] is True
    assert newest["id"] == updated["current_revision_id"]
    assert not ({"content", "content_preview", "source", "changed_by", "record_type"} & newest.keys())
    standard = history(run, key, "--offset", 1)
    assert standard["limit"] == 10 and standard["count"] == 1
    oldest = standard["items"][0]
    assert oldest["revision_number"] == 1 and oldest["operation"] == "create"
    assert oldest["is_current"] is False
    assert oldest["content_preview"] == original[:512] and oldest["content_truncated"] is True
    assert oldest["record_type"] == "decision" and oldest["source"] == "Repo"
    assert oldest["changed_by"] == "Vera" and oldest["change_reason"] == "Initial notes"
    assert oldest["record_deleted_at"] is None
    assert "content" not in oldest
    full = history(run, key, "--view", "full")
    assert [row["revision_number"] for row in full["items"]] == [2, 1]
    assert revision(run, first["current_revision_id"]) == initial | {"is_current": False}
    assert full["items"][1] == initial | {"is_current": False}
    assert full["items"][0]["changed_by"] == "Miloš" and full["items"][0]["change_reason"] == "Consolidate"
    assert full["items"][0]["record_type"] == "finding" and full["items"][0]["content"] == "Other\ntext"
    assert revision(run, initial["id"], "--view", "standard") == oldest
    assert revision(run, newest["id"], "--view", "short") == newest
    assert history(run, key, "--offset", 2)["items"] == []
    assert run("get", key)["data"] == updated
    assert "current_revision_id" not in run("get", key, "--view", "short")["data"]
    assert path.read_bytes() == before


@pytest.mark.parametrize("options", [
    ("--limit", 0), ("--limit", 101), ("--offset", -1), ("--offset", 1000001), ("--view", "wide"),
])
def test_history_validates_pagination_and_view(memory, options):
    run, project_id = memory
    first = create(run, project_id)
    run("history", first["id"], *options, error="invalid_arguments")


@pytest.mark.parametrize("options", [
    ("--changed-by", "x" * 201), ("--changed-by", " "), ("--changed-by", "control\x01"),
    ("--change-reason", "x" * 4097), ("--change-reason", " "), ("--expected-revision", 0),
    ("--expected-revision", -1),
])
def test_revision_mutation_rejects_invalid_metadata(memory, tmp_path, options):
    run, project_id = memory
    key = create(run, project_id)["id"]
    path = tmp_path / DATABASE
    before = path.read_bytes()
    run("update", key, "--title", "Candidate", *options, error="invalid_arguments")
    assert path.read_bytes() == before


def test_preview_then_rollback_restores_exact_content_and_keeps_history(memory, projects, tmp_path):
    run, project_id = memory
    original_text = "Prior architecture\n" + "č🙂" * 400
    first = create(run, project_id, title="Original", content=original_text, extra=("--created-by", "Original author"))
    key = first["id"]
    target = first["current_revision_id"]
    second = run("update", key, "--type", "reference", "--title", "Redirected",
                 "--source", "https://example.invalid", "--content", "Interim architecture")["data"]
    third = run("update", key, "--content", "Latest architecture")["data"]

    path = tmp_path / DATABASE
    unchanged = path.read_bytes()
    before_history = history(run, key, "--view", "full")["items"]
    preview = run("rollback", key, "--to-revision", target, "--dry-run")["data"]
    assert preview == run("rollback", key, "--to-revision", target, "--dry-run")["data"]
    assert preview["record_id"] == key and preview["project_id"] == project_id
    assert preview["current_revision_number"] == 3 and preview["current_revision_id"] == third["current_revision_id"]
    assert preview["target_revision_number"] == 1 and preview["target_revision_id"] == target
    assert preview["confirmation_required"] is True and preview["can_execute"] is True
    assert preview["no_change"] is False
    assert set(preview["changes"]) == {"record_type", "title", "content", "source"}
    assert preview["changes"]["source"]["current"] == "https://example.invalid"
    assert preview["changes"]["source"]["proposed"] is None
    assert preview["changes"]["content"] == {
        "current": "Latest architecture", "proposed": original_text[:512],
        "current_truncated": False, "proposed_truncated": True,
    }
    assert path.read_bytes() == unchanged

    executed = run(*rollback_args(key, target, 3), "--changed-by", "Test operator", "--yes")["data"]
    assert executed["record_id"] == key
    assert executed["previous_revision_number"] == 3 and executed["previous_revision_id"] == third["current_revision_id"]
    assert executed["target_revision_number"] == 1 and executed["target_revision_id"] == target
    assert executed["no_change"] is False
    restored = executed["record"]
    assert restored["updated_at"] > third["updated_at"]
    assert current_version(restored) == (4, executed["current_revision_id"])
    assert executed["current_revision_number"] == 4
    assert materialized(restored) == materialized(first) | {"updated_at": restored["updated_at"]}
    assert run("get", key)["data"] == restored
    after_history = history(run, key, "--view", "full")["items"]
    assert [row["revision_number"] for row in after_history] == [4, 3, 2, 1]
    assert after_history[1:] == [row | {"is_current": False} for row in before_history]
    assert after_history[0]["operation"] == "rollback" and after_history[0]["restored_from_revision_id"] == target
    assert after_history[0]["changed_by"] == "Test operator"
    assert after_history[0]["change_reason"] == "Restore reviewed project memory"
    assert after_history[0]["content"] == original_text
    assert run("find", "--project-id", project_id, "--query", "Prior architecture")["data"]["items"]
    assert not run("find", "--project-id", project_id, "--query", "Latest architecture")["data"]["items"]
    context = projects("context", project_id)["data"]
    assert "Prior architecture" in str(context) and "Latest architecture" not in str(context)

    for same in (target, restored["current_revision_id"]):
        before = path.read_bytes()
        same_preview = run("rollback", key, "--to-revision", same, "--dry-run")["data"]
        assert same_preview["no_change"] is True and not same_preview["changes"]
        noop = run(*rollback_args(key, same, 4), "--yes")["data"]
        assert noop["no_change"] is True and noop["record"] == restored
        assert noop["current_revision_id"] == noop["previous_revision_id"] == restored["current_revision_id"]
        assert path.read_bytes() == before
    run(*rollback_args(key, second["current_revision_id"], 4), "--yes")
    with local_terminal("yes"):
        again = run(*rollback_args(key, restored["current_revision_id"], 5))["data"]
    assert current_version(again["record"])[0] == 6
    assert again["record"]["content"] == original_text
    assert revision(run, again["current_revision_id"])["restored_from_revision_id"] == restored["current_revision_id"]


def test_rollback_requires_complete_authorization_and_valid_target(memory, tmp_path):
    run, project_id = memory
    first = create(run, project_id)
    key = first["id"]
    target = first["current_revision_id"]
    updated = run("update", key, "--content", "New")["data"]
    other = create(run, project_id)
    path = tmp_path / DATABASE
    before = path.read_bytes()

    base = ("rollback", key, "--to-revision", target)
    run(*base, "--yes", "--expected-revision", 2, error="invalid_arguments")
    run(*base, "--yes", "--change-reason", "Reason", error="invalid_arguments")
    run(*base, "--yes", "--expected-revision", 2, "--change-reason", " \t", error="invalid_arguments")
    run(*rollback_args(key, target, 2), error="confirmation_required")
    with local_terminal("n") as question:
        run(*rollback_args(key, target, 2), "--yes", status="cancelled")
    assert question.call_count == 1
    run(*rollback_args(key, other["current_revision_id"], 2), "--yes", error="revision_record_mismatch")
    run(*rollback_args(key, uuid4(), 2), "--yes", error="revision_not_found")
    run(*rollback_args(key, "not-a-uuid", 2), "--yes", error="invalid_uuid")
    run(*rollback_args("not-a-uuid", target, 2), "--yes", error="invalid_uuid")
    run("revisions", "get", "--", "' OR 1=1 --", error="invalid_uuid")
    assert run("get", key)["data"] == updated
    assert history(run, key)["total"] == 2
    assert path.read_bytes() == before


def test_stale_update_delete_restore_and_rollback_are_rejected(memory, tmp_path):
    run, project_id = memory
    first = create(run, project_id)
    key = first["id"]
    second = run("update", key, "--content", "More complete", "--expected-revision", 1)["data"]
    path = tmp_path / DATABASE
    before = path.read_bytes()

    for args in (
        ("update", key, "--content", "Stale content", "--expected-revision", 1),
        ("update", key, "--content", "More complete", "--expected-revision", 1),
        ("delete", key, "--yes", "--expected-revision", 1),
        ("delete", key, "--expected-revision", 1),
        (*rollback_args(key, first["current_revision_id"], 1), "--yes"),
        rollback_args(key, first["current_revision_id"], 1),
    ):
        error = run(*args, error="revision_conflict")
        assert error["record_id"] == key and error["expected_revision"] == 1
        assert error["actual_revision"] == 2 and error["current_revision_id"] == second["current_revision_id"]
    stale_preview = run("rollback", key, "--to-revision", first["current_revision_id"], "--dry-run",
                        "--expected-revision", 1)["data"]
    assert stale_preview["can_execute"] is False and stale_preview["blocked_code"] == "revision_conflict"
    assert path.read_bytes() == before
    assert history(run, key)["total"] == 2

    with local_terminal():
        deleted = run("delete", key, "--expected-revision", 2)["data"]
    before = path.read_bytes()
    for args in (("restore", key), ("update", key, "--content", "Stale after deletion")):
        error = run(*args, "--expected-revision", 2, error="revision_conflict")
        assert error["current_revision_id"] == deleted["current_revision_id"]
        assert error["actual_revision"] == 3
    assert path.read_bytes() == before


def test_deleted_states_are_independent_of_content_rollback(memory, projects, cli, tmp_path):
    run, project_id = memory
    origin = create(run, project_id, content="Historical content")
    key = origin["id"]
    first_target = origin["current_revision_id"]
    deleted = run("delete", key, "--expected-revision", 1, "--yes", "--changed-by", "Operator",
                  "--change-reason", "Superseded")["data"]
    deleted_target = deleted["current_revision_id"]

    assert current_version(deleted)[0] == 2
    run("history", key, error="record_deleted")
    run("revisions", "get", first_target, error="record_deleted")
    run(*rollback_args(key, first_target, 2), "--yes", error="record_deleted")
    run("rollback", key, "--to-revision", first_target, "--dry-run", error="record_deleted")
    deleted_history = history(run, key, "--include-deleted", "--view", "full")
    assert [row["operation"] for row in deleted_history["items"]] == ["delete", "create"]
    assert deleted_history["items"][0]["record_deleted_at"] == deleted["deleted_at"]
    assert deleted_history["items"][0]["changed_by"] == "Operator"
    assert deleted_history["items"][0]["change_reason"] == "Superseded"
    assert revision(run, deleted_target, "--include-deleted") == deleted_history["items"][0]

    restored = run("restore", key, "--expected-revision", 2, "--changed-by", "Reviewer",
                   "--change-reason", "Keep available")["data"]
    restored_revision = revision(run, restored["current_revision_id"])
    assert restored_revision["operation"] == "restore"
    assert restored_revision["changed_by"] == "Reviewer" and restored_revision["change_reason"] == "Keep available"
    assert restored_revision["record_deleted_at"] is None
    assert restored["content"] == origin["content"] and restored["deleted_at"] is None
    latest = run("update", key, "--content", "Replacement")["data"]
    rolled_back = run(*rollback_args(key, deleted_target, 4), "--yes")["data"]
    assert rolled_back["record"]["content"] == origin["content"]
    assert rolled_back["record"]["deleted_at"] is None
    assert rolled_back["record"]["updated_at"] > latest["updated_at"]
    saved = history(run, key, "--view", "full")
    assert [row["operation"] for row in saved["items"]] == ["rollback", "update", "restore", "delete", "create"]
    assert saved["items"][0]["restored_from_revision_id"] == deleted_target
    assert saved["items"][0]["record_deleted_at"] is None

    sibling_id = projects("create", "--name", "Another active project")["data"]["id"]
    sibling = create(run, sibling_id)
    projects("delete", project_id, "--yes")
    run(*rollback_args(sibling["id"], first_target, 1), "--yes", error="revision_not_found")
    run("history", key, "--include-deleted", error="project_deleted")
    run("revisions", "get", first_target, "--include-deleted", error="project_deleted")
    run("rollback", key, "--to-revision", first_target, "--dry-run", error="project_deleted")
    run(*rollback_args(key, first_target, 5), "--yes", error="project_deleted")
    projects("restore", project_id)
    assert history(run, key, "--view", "full") == saved

    path = tmp_path / DATABASE
    before = path.read_bytes()
    cli("modules", "uninstall", "projects", input="DELETE\n")
    run("history", key, error="module_not_installed")
    assert path.read_bytes() == before
    assert cli("modules", "install", "projects")["schema_version"] == 4
    assert path.read_bytes() == before
    assert history(run, key, "--view", "full") == saved
    assert revision(run, saved["items"][0]["id"]) == saved["items"][0]


def test_revision_lookup_and_rollback_are_workspace_isolated(memory, cli, tmp_path):
    run, project_id = memory
    first = create(run, project_id)
    key = first["id"]
    target = first["current_revision_id"]
    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    cli("modules", "install", "projects", "-d", other, "--yes")
    other_cli = ("projects", "-d", other)
    other_id = cli(*other_cli, "create", "--name", "Separate workspace")["data"]["id"]
    other_record = cli(*other_cli, "records", "create", "--project-id", other_id, "--type", "finding",
                       "--title", "Independent", "--content", "Other")["data"]
    other_path = other / DATABASE
    path = tmp_path / DATABASE
    before = (path.read_bytes(), other_path.read_bytes())
    cli(*other_cli, "records", "history", key, error="record_not_found")
    cli(*other_cli, "records", "revisions", "get", target, "--include-deleted", error="revision_not_found")
    cli(*other_cli, "records", *rollback_args(other_record["id"], target, 1), "--yes", error="revision_not_found")
    run("revisions", "get", other_record["current_revision_id"], error="revision_not_found")
    run(*rollback_args(key, other_record["current_revision_id"], 1), "--yes", error="revision_not_found")
    assert (path.read_bytes(), other_path.read_bytes()) == before


@pytest.mark.parametrize("operation", ["create", "update", "delete", "restore", "rollback"])
def test_failed_revision_insert_reverts_record_and_history(memory, tmp_path, monkeypatch, operation):
    from cerebro.modules.projects import revisions

    run, project_id = memory
    first = create(run, project_id)
    key = first["id"]
    run("update", key, "--content", "Other")
    if operation == "restore":
        run("delete", key, "--yes")
    args = {
        "update": ("update", key, "--content", "Uncommitted"),
        "delete": ("delete", key, "--yes"),
        "restore": ("restore", key),
        "rollback": (*rollback_args(key, first["current_revision_id"], 2), "--yes"),
    }
    path = tmp_path / DATABASE
    before = path.read_bytes()

    def reject_revision(db, record_id, *args, **kwargs):
        db.execute(
            "INSERT INTO project_record_revisions (id, record_id, revision_number) VALUES (?, ?, 999)",
            (str(uuid4()), record_id),
        )

    with monkeypatch.context() as patch:
        patch.setattr(records, "append_revision", reject_revision)
        if hasattr(revisions, "append_revision"):
            patch.setattr(revisions, "append_revision", reject_revision)
        if operation == "create":
            run("create", "--project-id", project_id, "--type", "decision", "--title", "Uncommitted",
                "--content", "No write", error="projects_database_error")
        else:
            run(*args[operation], error="projects_database_error")
    assert path.read_bytes() == before


def test_revision_database_constraints(memory, tmp_path):
    run, project_id = memory
    first = create(run, project_id)
    second = create(run, project_id)
    source = first["current_revision_id"]

    def insert(db, version=2, record_id=first["id"], operation="update", target=None, revision_id=None):
        db.execute(
            "INSERT INTO project_record_revisions (id, record_id, revision_number, record_type, title, content, "
            "operation, created_at, record_updated_at, restored_from_revision_id) "
            "VALUES (?, ?, ?, 'decision', 'title', 'content', ?, 'now', 'now', ?)",
            (revision_id or str(uuid4()), record_id, version, operation, target),
        )

    with storage.transaction(tmp_path, write=True) as db:
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE project_record_revisions SET title='mutated' WHERE id=?", (source,))
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("DELETE FROM project_record_revisions WHERE id=?", (source,))
        with pytest.raises(sqlite3.IntegrityError):
            insert(db, version=3)
        with pytest.raises(sqlite3.IntegrityError):
            insert(db, version=1)
        with pytest.raises(sqlite3.IntegrityError):
            insert(db, revision_id=source)
        with pytest.raises(sqlite3.IntegrityError):
            insert(db, revision_id="invalid")
        with pytest.raises(sqlite3.IntegrityError):
            insert(db, revision_id=f"{uuid4()}\x00hidden")
        with pytest.raises(sqlite3.IntegrityError):
            insert(db, operation="fabricated")
        with pytest.raises(sqlite3.IntegrityError):
            insert(db, version=1, record_id=str(uuid4()))
        with pytest.raises(sqlite3.IntegrityError):
            insert(db, operation="rollback", target=str(uuid4()))
        with pytest.raises(sqlite3.IntegrityError):
            insert(db, operation="rollback", target=second["current_revision_id"])
        with pytest.raises(sqlite3.IntegrityError):
            insert(db, operation="rollback", target=None)
        with pytest.raises(sqlite3.IntegrityError):
            insert(db, target=source)
    assert history(run, first["id"])["total"] == history(run, second["id"])["total"] == 1


@pytest.mark.parametrize("protected", [False, True])
def test_concurrent_updates_use_distinct_revision_numbers(memory, tmp_path, protected):
    run, project_id = memory
    first = create(run, project_id)
    key = first["id"]
    start = Barrier(2, timeout=5)

    def update(title):
        start.wait()
        try:
            return records.update_record(tmp_path, key, title=title, expected_revision=1 if protected else None)
        except ModuleError as exc:
            return exc

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(update, ("Concurrent one", "Concurrent two")))
    failures = [result for result in results if isinstance(result, ModuleError)]
    assert [failure.code for failure in failures] == (["revision_conflict"] if protected else [])
    successful = [result for result in results if isinstance(result, dict)]
    final = run("get", key)["data"]
    assert final == max(successful, key=lambda record: record["current_revision_number"])
    snapshots = history(run, key, "--view", "full")["items"]
    assert [snapshot["revision_number"] for snapshot in snapshots] == ([2, 1] if protected else [3, 2, 1])
    assert len({snapshot["id"] for snapshot in snapshots}) == len(snapshots)
    assert {snapshot["title"] for snapshot in snapshots} == {first["title"], *(record["title"] for record in successful)}
    assert snapshots[0]["id"] == final["current_revision_id"] and snapshots[0]["title"] == final["title"]


def test_concurrent_rollbacks_from_same_expected_revision_have_one_winner(memory, tmp_path):
    from cerebro.modules.projects import revisions

    run, project_id = memory
    first = create(run, project_id)
    key = first["id"]
    second = run("update", key, "--content", "Middle")["data"]
    third = run("update", key, "--content", "Latest")["data"]
    start = Barrier(2, timeout=5)

    def rollback(target):
        start.wait()
        try:
            return revisions.rollback(tmp_path, key, to_revision=target, expected_revision=3, change_reason="Concurrent")
        except ModuleError as exc:
            return exc

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(rollback, (first["current_revision_id"], second["current_revision_id"])))
    failure = [result for result in results if isinstance(result, ModuleError)]
    assert [result.code for result in failure] == ["revision_conflict"]
    success = next(result for result in results if isinstance(result, dict))
    assert success["previous_revision_id"] == third["current_revision_id"]
    rollback_revision = revision(run, success["current_revision_id"])
    target = revision(run, success["target_revision_id"])
    assert rollback_revision["restored_from_revision_id"] == target["id"]
    assert rollback_revision["content"] == target["content"] == run("get", key)["data"]["content"]
    assert [row["revision_number"] for row in history(run, key)["items"]] == [4, 3, 2, 1]


def test_revision_read_and_rollback_keep_stored_text_passive(memory, tmp_path, monkeypatch):
    run, project_id = memory
    marker = tmp_path / "never-created"
    content = f"printf side-effect > {marker}\n' OR 1=1; DROP TABLE project_records; --"
    source = "https://example.invalid/call\n/etc/never-read"

    def unexpected(*args, **kwargs):
        pytest.fail("Stored data caused an external side effect")

    monkeypatch.setattr("subprocess.Popen", unexpected)
    monkeypatch.setattr("socket.create_connection", unexpected)
    monkeypatch.setattr("urllib.request.urlopen", unexpected)
    first = create(run, project_id, record_type="command", content=content, extra=("--source", source))
    key = first["id"]
    target = first["current_revision_id"]
    run("update", key, "--content", "New content")
    run("rollback", key, "--to-revision", target, "--dry-run")
    outcome = run(*rollback_args(key, target, 2), "--yes", "--changed-by", "' OR 1=1 --")["data"]
    assert outcome["record"]["record_type"] == "command"
    assert outcome["record"]["content"] == content and outcome["record"]["source"] == source
    assert revision(run, target)["content"] == content
    assert revision(run, outcome["current_revision_id"])["changed_by"] == "' OR 1=1 --"
    assert history(run, key)["total"] == 3
    assert not marker.exists()


def test_rollback_revalidates_revision_after_interactive_confirmation(memory, tmp_path, monkeypatch):
    run, project_id = memory
    first = create(run, project_id)
    key = first["id"]
    target = first["current_revision_id"]
    second = run("update", key, "--content", "Review before restoring")["data"]

    def confirm(fd, message):
        assert key in message and target in message and "content" in message
        assert f"revision {second['current_revision_number']}" in message
        records.update_record(tmp_path, key, expected_revision=2, content="Concurrent edit during confirmation")
        return True

    monkeypatch.setattr("cerebro.core.cli_decisions._terminal", lambda: 0)
    monkeypatch.setattr("cerebro.core.cli_decisions._ask", confirm)
    failure = run(*rollback_args(key, target, 2), error="revision_conflict")
    assert failure["actual_revision"] == 3
    versions = history(run, key, "--view", "full")["items"]
    assert [row["operation"] for row in versions] == ["update", "update", "create"]
    assert versions[0]["content"] == "Concurrent edit during confirmation"
    assert failure["current_revision_id"] == versions[0]["id"]
