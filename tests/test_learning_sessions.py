"""Learning Sessions acceptance through the CLI and disposable SQLite databases."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
import sqlite3
from uuid import UUID, uuid4

import pytest

from cerebro.module_sdk import Graph
from cerebro.modules.learning import concepts, migrations, sessions, storage
from test_learning_areas import error, install, snapshot
from test_learning_classification import command, run


AT = "2026-11-20T10:30:00+01:00"
UTC_AT = "2026-11-20T09:30:00.000000+00:00"
DATABASE = Path(".cerebro/learning") / storage.FILENAME


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    workspace = tmp_path / "sessions"
    workspace.mkdir(mode=0o700)
    install(workspace)
    return workspace


def invoke(root, operation, *args):
    return command(root, "sessions", operation, *args)


def fail(root, code, operation, *args):
    return error(run(root, "sessions", operation, *args), code)


def test_v6_migration_preserves_prior_schema_rows_and_rolls_back(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    workspace = tmp_path / "old"
    workspace.mkdir(mode=0o700)
    prior = migrations.MIGRATIONS[:6]
    with monkeypatch.context() as patched:
        patched.setattr(storage, "SCHEMA_VERSION", 6)
        patched.setattr(storage, "validate_history", lambda db: migrations.validate_history(db, prior))
        patched.setattr(storage, "migrate", lambda db, **kwargs: migrations.migrate(db, migrations=prior, **kwargs))
        assert install(workspace)["schema_upgrade"]["to"] == 6
        concept = command(workspace, "concepts", "create", "Existing")["id"]
        command(workspace, "progress", "set", concept, "learning")
        command(workspace, "concepts", "verify", concept, "--expected-revision", "1", "--verifier", "Reviewer")
        record = storage.read_status(workspace)

    before = snapshot(workspace)
    upgrade = fail(workspace, "learning_upgrade_required", "list")
    assert (upgrade["schema_version"], upgrade["supported_schema_version"]) == (6, 8)
    assert snapshot(workspace) == before
    latest = migrations.MIGRATIONS[-1]
    invalid_step = replace(latest, statements=(*latest.statements, "SELECT * FROM absent_table"))
    with monkeypatch.context() as patched:
        patched.setattr(storage, "migrate",
                        lambda db, **kwargs: migrations.migrate(db, migrations=(*migrations.MIGRATIONS[:-1], invalid_step), **kwargs))
        with pytest.raises(storage.ProfileError, match="rolled back"):
            storage.install_storage(workspace)
    assert snapshot(workspace) == before

    with sqlite3.connect(workspace / DATABASE) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (6,)
        old_dump = set(db.iterdump())
    assert install(workspace)["schema_upgrade"] == {"from": 6, "to": 8, "applied": True}
    assert install(workspace)["schema_upgrade"] == {"from": 8, "to": 8, "applied": False}
    assert storage.read_status(workspace) == {**record, "schema_version": 8, "supported_schema_version": 8}
    with storage.transaction(workspace) as (db, _):
        assert old_dump <= set(db.iterdump())
        migrations.check_integrity(db)
    assert command(workspace, "progress", "show", concept)["status"] == "learning"
    assert invoke(workspace, "list")["items"] == []


def test_create_update_clear_and_show(root):
    minimal = invoke(root, "create", "Read", "--at", AT)
    assert UUID(minimal["id"]).version == 4
    assert minimal["activity_at"] == UTC_AT and minimal["title"] == "Read"
    assert minimal["created_at"] == minimal["updated_at"] and minimal["created_at"].endswith("+00:00")
    assert all(minimal[field] is None for field in
               ("duration_minutes", "description", "notes", "actor_kind", "actor_ref", "deleted_at"))
    assert invoke(root, "show", minimal["id"]) == {**minimal, "concept_ids": [], "next_concept_offset": None}

    created = invoke(root, "create", " Practice ", "--at", AT, "--duration-minutes", "90",
                     "--description", "Exercises", "--notes", "First\nSecond", "--actor-kind", "imported",
                     "--actor-ref", "notebook:18")
    assert created["title"] == "Practice"
    assert (created["duration_minutes"], created["description"], created["notes"]) == (90, "Exercises", "First\nSecond")
    assert (created["actor_kind"], created["actor_ref"]) == ("imported", "notebook:18")
    session_id = created["id"]
    updated = invoke(root, "update", session_id, "--title", "Review", "--at", "2026-11-21T09:00Z",
                     "--duration-minutes", "12", "--description", "Edited", "--notes", "Note")
    assert (updated["id"], updated["created_at"]) == (created["id"], created["created_at"])
    assert updated["title"] == "Review" and updated["activity_at"] == "2026-11-21T09:00:00.000000+00:00"
    assert (updated["duration_minutes"], updated["description"], updated["notes"]) == (12, "Edited", "Note")
    assert (updated["actor_kind"], updated["actor_ref"]) == ("imported", "notebook:18")
    cleared = invoke(root, "update", session_id, "--duration-minutes", "", "--description", "", "--notes", "")
    assert cleared == {**updated, "duration_minutes": None, "description": None, "notes": None,
                       "updated_at": cleared["updated_at"]}
    assert invoke(root, "update", session_id) == cleared


@pytest.mark.parametrize(("title", "at", "options", "code"), [
    ("  ", AT, (), "invalid_session"),
    ("Title", "2026-11-20", (), "invalid_activity_at"),
    ("Title", "2026-11-20T10:30:00", (), "invalid_activity_at"),
    ("Title", "2026-02-30T10:30:00Z", (), "invalid_activity_at"),
    ("Title", "2026-11-20T10:30:00+00:99", (), "invalid_activity_at"),
    ("Title", "0001-01-01T00:00:00+00:01", (), "invalid_activity_at"),
    ("Title", AT, ("--duration-minutes=0",), "invalid_duration_minutes"),
    ("Title", AT, ("--duration-minutes=-1",), "invalid_duration_minutes"),
    ("Title", AT, ("--duration-minutes=1.2",), "invalid_duration_minutes"),
    ("Title", AT, ("--duration-minutes=9223372036854775808",), "invalid_duration_minutes"),
    ("Title", AT, ("--duration-minutes=",), "invalid_duration_minutes"),
    ("Title", AT, ("--actor-kind", "unknown"), "invalid_actor_kind"),
    ("Title", AT, ("--actor-ref", "a" * 1025), "invalid_actor_ref"),
])
def test_invalid_input_does_not_write(root, title, at, options, code):
    before = snapshot(root)
    fail(root, code, "create", title, "--at", at, *options)
    assert snapshot(root) == before


def test_update_validation_and_workspace_isolation(root, tmp_path):
    session_id = invoke(root, "create", "Read", "--at", AT)["id"]
    concept_id = command(root, "concepts", "create", "MQTT")["id"]
    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    install(other)
    other_session = invoke(other, "create", "Different", "--at", AT)["id"]
    before = snapshot(root), snapshot(other)
    fail(root, "invalid_session", "update", session_id, "--title", "", "--notes", "ignored")
    fail(root, "invalid_activity_at", "update", session_id, "--at", "today")
    fail(root, "invalid_duration_minutes", "update", session_id, "--duration-minutes", "0")
    fail(root, "invalid_session_id", "show", session_id[:8])
    fail(other, "session_not_found", "show", session_id)
    fail(other, "session_not_found", "add-concept", session_id, concept_id)
    fail(other, "concept_not_found", "add-concept", other_session, concept_id)
    fail(root, "invalid_concept_id", "list", "--concept", concept_id[:8])
    assert (snapshot(root), snapshot(other)) == before


def test_session_and_concept_pages(root):
    older = invoke(root, "create", "Older", "--at", "2026-11-19T16:00Z")["id"]
    equal = [invoke(root, "create", title, "--at", at)["id"] for title, at in
             (("One", AT), ("Two", "2026-11-20T09:30:00Z"))]
    newer = invoke(root, "create", "Newer", "--at", "2026-11-20T09:30:00.000001Z")["id"]
    expected = [newer, *sorted(equal), older]
    first = invoke(root, "list", "--limit", "2")
    second = invoke(root, "list", "--limit", "2", "--offset", str(first["next_offset"]))
    assert [row["id"] for row in first["items"] + second["items"]] == expected
    assert first["next_offset"] == 2 and second["next_offset"] is None
    assert invoke(root, "list")["limit"] == 50
    assert invoke(root, "list", "--offset", "9223372036854775807")["items"] == []
    fail(root, "invalid_pagination", "list", "--offset", "9223372036854775808")
    fail(root, "invalid_arguments", "list", "--limit", "201")
    fail(root, "invalid_arguments", "concepts", newer, "--offset", "-1")

    ids = []
    for index in range(51):
        concept = concepts.create_concept(root, f"Concept {index}")["id"]
        sessions.change_membership(root, newer, concept, add=True)
        ids.append(concept)
    ids.sort()
    detail = invoke(root, "show", newer)
    assert detail["concept_ids"] == ids[:50] and detail["next_concept_offset"] == 50
    first = invoke(root, "concepts", newer)
    second = invoke(root, "concepts", newer, "--offset", str(first["next_offset"]))
    assert [row["id"] for row in first["items"] + second["items"]] == ids
    assert second["next_offset"] is None
    invoke(root, "add-concept", older, ids[0])
    filtered = invoke(root, "list", "--concept", ids[0], "--limit", "1")
    assert [row["id"] for row in filtered["items"]] == [newer]
    assert filtered["next_offset"] == 1
    assert [row["id"] for row in invoke(root, "list", "--concept", ids[0], "--offset", "1")["items"]] == [older]


def test_membership_and_endpoint_lifecycle(root):
    session_id = invoke(root, "create", "Practice", "--at", AT, "--notes", "Retained note")["id"]
    active, removed, retained = [command(root, "concepts", "create", name)["id"]
                                 for name in ("Active", "Removed", "Retained")]
    first = invoke(root, "add-concept", session_id, active)
    assert first["changed"] and first["deleted_at"] is None
    assert invoke(root, "add-concept", session_id, active) == {**first, "changed": False}
    never = invoke(root, "remove-concept", session_id, retained)
    assert not never["changed"] and never["created_at"] is None
    for concept in (removed, retained):
        invoke(root, "add-concept", session_id, concept)
    removal = invoke(root, "remove-concept", session_id, active)
    assert removal["changed"] and removal["deleted_at"] is not None
    assert invoke(root, "remove-concept", session_id, active) == {**removal, "changed": False}
    assert invoke(root, "add-concept", session_id, active) == first
    invoke(root, "remove-concept", session_id, removed)

    before = snapshot(root)
    fail(root, "confirmation_required", "delete", session_id)
    assert snapshot(root) == before
    deleted = invoke(root, "delete", session_id, "--yes")
    assert deleted["changed"] and deleted["deleted_at"] is not None
    assert invoke(root, "delete", session_id, "--yes") == {**deleted, "changed": False}
    assert invoke(root, "list")["items"] == []
    assert invoke(root, "show", session_id)["concept_ids"] == sorted([active, retained])
    fail(root, "session_deleted", "update", session_id, "--title", "Other")
    fail(root, "session_deleted", "add-concept", session_id, removed)
    assert invoke(root, "remove-concept", session_id, retained)["changed"]
    restored = invoke(root, "restore", session_id)
    assert restored["changed"] and restored["id"] == session_id and restored["deleted_at"] is None
    assert restored["created_at"] == deleted["created_at"] and restored["notes"] == "Retained note"
    assert invoke(root, "restore", session_id) == {**restored, "changed": False}
    assert invoke(root, "show", session_id)["concept_ids"] == [active]

    for concept in (active, removed):
        command(root, "concepts", "delete", concept, "--yes")
    assert invoke(root, "concepts", session_id)["items"] == []
    assert invoke(root, "list", "--concept", active)["items"] == []
    assert invoke(root, "show", session_id)["notes"] == "Retained note"
    fail(root, "concept_deleted", "add-concept", session_id, active)
    for concept in (active, removed):
        command(root, "concepts", "restore", concept)
    assert invoke(root, "show", session_id)["concept_ids"] == [active]
    with storage.transaction(root) as (db, _):
        memberships = dict(db.execute("SELECT concept_id, deleted_at FROM session_concepts"))
        assert set(memberships) == {active, removed, retained}
        assert memberships[active] is None and memberships[removed] and memberships[retained]


def test_sessions_leave_learning_state_and_graph_unchanged(root, monkeypatch):
    concept_id = command(root, "concepts", "create", "MQTT")["id"]
    command(root, "progress", "set", concept_id, "learning")
    command(root, "concepts", "verify", concept_id, "--expected-revision", "1", "--verifier", "Reviewer")
    area_id = command(root, "areas", "create", "Protocols")["id"]
    command(root, "concepts", "add-area", concept_id, area_id)
    reference = f"learning:concept:{concept_id}"
    node = Graph(root).resolve(reference)
    before_files = {path: data for path, data in snapshot(root).items() if path != DATABASE}
    with storage.transaction(root) as (db, _):
        before_rows = set(db.iterdump())

    with monkeypatch.context() as patched:
        def unexpected_sync(*args, **kwargs):
            pytest.fail("Sessions must not synchronize Graph")
        patched.setattr(Graph, "sync", unexpected_sync)
        session_id = invoke(root, "create", "Practice", "--at", AT, "--duration-minutes", "90")["id"]
        invoke(root, "add-concept", session_id, concept_id)
        invoke(root, "update", session_id, "--notes", "Edited")
        assert invoke(root, "show", session_id)["concept_ids"] == [concept_id]
        invoke(root, "remove-concept", session_id, concept_id)
        invoke(root, "add-concept", session_id, concept_id)
        invoke(root, "delete", session_id, "--yes")
        invoke(root, "restore", session_id)

    assert before_files == {path: data for path, data in snapshot(root).items() if path != DATABASE}
    with storage.transaction(root) as (db, _):
        after_rows = {line for line in db.iterdump() if not line.startswith(
            ('INSERT INTO "learning_sessions"', 'INSERT INTO "session_concepts"')
        )}
    assert after_rows == before_rows
    assert command(root, "progress", "show", concept_id)["status"] == "learning"
    assert Graph(root).resolve(reference) == node


def test_membership_foreign_keys_rollback_and_concurrent_retry(root, monkeypatch):
    session_id = invoke(root, "create", "Practice", "--at", AT)["id"]
    concept_id = command(root, "concepts", "create", "MQTT")["id"]
    with storage.transaction(root, write=True) as (db, _):
        assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        for missing in ((session_id, str(uuid4())), (str(uuid4()), concept_id)):
            with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
                db.execute("INSERT INTO session_concepts VALUES (?, ?, ?, NULL)", (*missing, UTC_AT))

    before = snapshot(root)

    @contextmanager
    def fail_after_write(*args, **kwargs):
        with storage.transaction(*args, **kwargs) as (db, metadata):
            yield db, metadata
            assert db.execute("SELECT COUNT(*) FROM session_concepts").fetchone()[0] == 1
            db.execute("SELECT * FROM absent_table")

    with monkeypatch.context() as patched:
        patched.setattr(sessions, "transaction", fail_after_write)
        fail(root, "learning_database_error", "add-concept", session_id, concept_id)
    assert snapshot(root) == before
    with ThreadPoolExecutor(max_workers=2) as executor:
        calls = [executor.submit(sessions.change_membership, root, session_id, concept_id, add=True) for _ in range(2)]
        results = [call.result(timeout=10) for call in calls]
    assert sum(result["changed"] for result in results) == 1
    assert results[0]["created_at"] == results[1]["created_at"]
    with storage.transaction(root) as (db, _):
        assert db.execute("SELECT COUNT(*) FROM session_concepts").fetchone()[0] == 1
        migrations.check_integrity(db)
