"""Evidence acceptance through the public CLI and disposable SQLite workspaces."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from threading import Barrier
from uuid import UUID, uuid4
import sqlite3

import pytest
from cli_terminal import local_terminal

from cerebro.module_sdk import Graph
from cerebro.modules.learning import evidence, migrations, storage
from test_learning_areas import error, install, snapshot
from test_learning_classification import command, run
from test_learning_sessions import AT, DATABASE, UTC_AT


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    workspace = tmp_path / "evidence"
    workspace.mkdir(mode=0o700)
    install(workspace)
    return workspace


def invoke(root, operation, *args):
    return command(root, "evidence", operation, *args)


def fail(root, code, operation, *args):
    return error(run(root, "evidence", operation, *args), code)


def create(root, title="Exercise", *args, at=AT):
    return invoke(root, "create", title, "--type", "practical_task", "--at", at, *args)


def populate_previous_domains(root):
    concept = command(root, "concepts", "create", "MQTT")["id"]
    command(root, "concepts", "verify", concept, "--expected-revision", "1", "--verifier", "Reviewer")
    command(root, "progress", "set", concept, "learning")
    area = command(root, "areas", "create", "Protocols")["id"]
    command(root, "concepts", "add-area", concept, area)
    session = command(root, "sessions", "create", "Practice", "--at", AT)["id"]
    command(root, "sessions", "add-concept", session, concept)
    return concept, session


def test_v7_migration_is_additive_and_atomic(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    prior = migrations.MIGRATIONS[:7]
    with monkeypatch.context() as patched:
        patched.setattr(storage, "SCHEMA_VERSION", 7)
        patched.setattr(storage, "migrate", lambda db, **kwargs: migrations.migrate(db, migrations=prior, **kwargs))
        assert install(tmp_path)["schema_upgrade"] == {"from": 0, "to": 7, "applied": True}
        concept, session = populate_previous_domains(tmp_path)
        previous_status = storage.read_status(tmp_path)
        with storage.transaction(tmp_path) as (db, _):
            old_dump = set(db.iterdump())
    before = snapshot(tmp_path)
    required = fail(tmp_path, "learning_upgrade_required", "list")
    assert (required["schema_version"], required["supported_schema_version"]) == (7, 8)
    assert snapshot(tmp_path) == before

    latest = migrations.MIGRATIONS[-1]
    broken = replace(latest, statements=(*latest.statements, "SELECT * FROM absent_table"))
    with monkeypatch.context() as patched:
        patched.setattr(storage, "migrate",
                        lambda db, **kwargs: migrations.migrate(db, migrations=(*prior, broken), **kwargs))
        with pytest.raises(storage.ProfileError, match="all pending changes were rolled back"):
            storage.install_storage(tmp_path)
    assert snapshot(tmp_path) == before
    assert install(tmp_path)["schema_upgrade"] == {"from": 7, "to": 8, "applied": True}
    assert install(tmp_path)["schema_upgrade"] == {"from": 8, "to": 8, "applied": False}
    assert storage.read_status(tmp_path) == {**previous_status, "schema_version": 8, "supported_schema_version": 8}
    with storage.transaction(tmp_path) as (db, _):
        assert old_dump <= set(db.iterdump())
        migrations.check_integrity(db)
    assert command(tmp_path, "sessions", "show", session)["concept_ids"] == [concept]
    assert invoke(tmp_path, "list")["items"] == []


def test_create_show_update_and_clear(root):
    minimal = create(root)
    assert UUID(minimal["id"]).version == 4
    assert minimal["title"] == "Exercise" and minimal["occurred_at"] == UTC_AT
    assert minimal["created_at"] == minimal["updated_at"] and minimal["created_at"].endswith("+00:00")
    assert all(minimal[field] is None for field in
               ("result", "description", "artifact_ref", "session_id", "session_state", "actor_kind",
                "actor_ref", "deleted_at"))
    session = command(root, "sessions", "create", "Lab", "--at", AT)["id"]
    full = create(root, " Demo ", "--result", "Passed", "--description", "First\nSecond",
                  "--artifact-ref", "https://invalid.example/never-fetched", "--session", session,
                  "--actor-kind", "imported", "--actor-ref", "notebook:18")
    identifier = full["id"]
    assert full["title"] == "Demo" and full["session_state"] == "active" and full["session_id"] == session
    assert full["artifact_ref"] == "https://invalid.example/never-fetched"
    assert (full["result"], full["description"], full["actor_kind"], full["actor_ref"]) == (
        "Passed", "First\nSecond", "imported", "notebook:18",
    )
    assert invoke(root, "show", identifier) == full
    assert invoke(root, "concepts", identifier)["items"] == []
    updated = invoke(root, "update", identifier, "--title", "Revised", "--type", "project",
                     "--at", "2026-11-21T09:00Z", "--result", "Complete", "--artifact-ref", "./lab.txt",
                     "--description", "Edited")
    assert updated == {**full, "title": "Revised", "evidence_type": "project", "result": "Complete",
                       "artifact_ref": "./lab.txt", "description": "Edited", "updated_at": updated["updated_at"],
                       "occurred_at": "2026-11-21T09:00:00.000000+00:00"}
    with local_terminal("yes") as question:
        cleared = invoke(root, "update", identifier, "--session", "", "--artifact-ref", "", "--result", "",
                         "--description", "")
    assert question.call_count == 1
    assert cleared == {**updated, "session_id": None, "session_state": None, "artifact_ref": None, "result": None,
                       "description": None, "updated_at": cleared["updated_at"]}
    assert invoke(root, "update", identifier) == cleared


@pytest.mark.parametrize(("title", "kind", "at", "options", "code"), [
    (" ", "project", AT, (), "invalid_evidence_title"),
    ("x" * 201, "project", AT, (), "invalid_evidence_title"),
    ("Title", "unknown", AT, (), "invalid_evidence_type"),
    ("Title", "other", "2026-11-20", (), "invalid_occurred_at"),
    ("Title", "other", "2026-11-20T09:00", (), "invalid_occurred_at"),
    ("Title", "other", "2026-02-30T09:00Z", (), "invalid_occurred_at"),
    ("Title", "other", "0001-01-01T00:00+00:01", (), "invalid_occurred_at"),
    ("Title", "other", AT, ("--session", "bad"), "invalid_session_id"),
    ("Title", "other", AT, ("--session", str(uuid4())), "session_not_found"),
    ("Title", "other", AT, ("--result", "x" * 1001), "invalid_evidence_field"),
    ("Title", "other", AT, ("--artifact-ref", "x\ny"), "invalid_evidence_field"),
    ("Title", "other", AT, ("--actor-kind", "unknown"), "invalid_actor_kind"),
    ("Title", "other", AT, ("--actor-ref", "x" * 1025), "invalid_actor_ref"),
])
def test_invalid_create_has_no_writes(root, title, kind, at, options, code):
    before = snapshot(root)
    fail(root, code, "create", title, "--type", kind, "--at", at, *options)
    assert snapshot(root) == before


def test_list_and_membership_pages(root):
    session = command(root, "sessions", "create", "Practice", "--at", AT)["id"]
    older = create(root, "Older", "--session", session, at="2026-11-19T16:00Z")["id"]
    equal = [create(root, title, at=at)["id"] for title, at in (("One", AT), ("Two", UTC_AT))]
    newer = create(root, "Newer", "--session", session, at="2026-11-20T09:30:00.000001Z")["id"]
    first = invoke(root, "list", "--limit", "2")
    second = invoke(root, "list", "--limit", "2", "--offset", str(first["next_offset"]))
    assert [row["id"] for row in first["items"] + second["items"]] == [newer, *sorted(equal), older]
    assert first["next_offset"] == 2 and second["next_offset"] is None
    assert invoke(root, "list")["limit"] == 50
    assert invoke(root, "list", "--limit", "200")["limit"] == 200
    fail(root, "invalid_arguments", "list", "--limit", "201")
    fail(root, "invalid_pagination", "list", "--offset", "9223372036854775808")
    fail(root, "invalid_arguments", "concepts", newer, "--offset", "-1")

    links = sorted(command(root, "concepts", "create", name)["id"] for name in ("MQTT", "QoS", "Broker"))
    for concept in links:
        invoke(root, "add-concept", newer, concept)
    invoke(root, "add-concept", older, links[0])
    invoke(root, "add-concept", equal[0], links[0])
    first = invoke(root, "concepts", newer, "--limit", "1")
    second = invoke(root, "concepts", newer, "--offset", str(first["next_offset"]))
    assert [row["id"] for row in first["items"] + second["items"]] == links
    assert second["next_offset"] is None
    assert "concept_ids" not in invoke(root, "show", newer)
    assert [row["id"] for row in invoke(root, "list", "--concept", links[0])["items"]] == [newer, equal[0], older]
    for filters in (("--session", session), ("--session", session, "--concept", links[0])):
        filtered = invoke(root, "list", *filters, "--limit", "1")
        assert [row["id"] for row in filtered["items"]] == [newer] and filtered["next_offset"] == 1
        assert [row["id"] for row in invoke(root, "list", *filters, "--offset", "1")["items"]] == [older]
    invoke(root, "remove-concept", equal[0], links[0])
    assert [row["id"] for row in invoke(root, "list", "--concept", links[0])["items"]] == [newer, older]


def test_evidence_concept_and_session_lifecycle(root):
    session = command(root, "sessions", "create", "Lab", "--at", AT)["id"]
    item = create(root, "Exercise", "--session", session)
    identifier = item["id"]
    active, removed = [command(root, "concepts", "create", name)["id"] for name in ("Active", "Removed")]
    never = invoke(root, "remove-concept", identifier, active)
    assert never == {"evidence_id": identifier, "concept_id": active, "changed": False,
                     "created_at": None, "deleted_at": None}
    first = invoke(root, "add-concept", identifier, active)
    assert first["changed"] and first["deleted_at"] is None
    assert invoke(root, "add-concept", identifier, active) == {**first, "changed": False}
    removal = invoke(root, "remove-concept", identifier, active)
    assert removal["changed"] and removal["deleted_at"] and removal["created_at"] == first["created_at"]
    assert invoke(root, "remove-concept", identifier, active) == {**removal, "changed": False}
    assert invoke(root, "add-concept", identifier, active) == first
    invoke(root, "add-concept", identifier, removed)
    invoke(root, "remove-concept", identifier, removed)
    assert invoke(root, "show", identifier) == item

    before = snapshot(root)
    fail(root, "confirmation_required", "delete", identifier)
    assert snapshot(root) == before
    deleted = invoke(root, "delete", identifier, "--yes")
    assert deleted["changed"] and deleted["deleted_at"]
    assert invoke(root, "delete", identifier, "-y") == {**deleted, "changed": False}
    assert not invoke(root, "list")["items"]
    fail(root, "evidence_deleted", "update", identifier, "--title", "Other")
    fail(root, "evidence_deleted", "add-concept", identifier, removed)

    command(root, "sessions", "delete", session, "--yes")
    assert invoke(root, "show", identifier)["session_state"] == "inactive"
    restored = invoke(root, "restore", identifier)
    assert restored == {**item, "changed": True, "session_state": "inactive", "updated_at": restored["updated_at"]}
    assert invoke(root, "restore", identifier) == {**restored, "changed": False}
    assert invoke(root, "list", "--session", session)["items"][0]["session_state"] == "inactive"
    assert command(root, "sessions", "show", session)["deleted_at"] is not None
    fail(root, "session_deleted", "create", "Invalid", "--type", "other", "--at", AT, "--session", session)
    other_id = create(root)["id"]
    fail(root, "session_deleted", "update", other_id, "--session", session)
    assert invoke(root, "update", identifier, "--title", "Changed")["session_state"] == "inactive"
    assert invoke(root, "update", identifier, "--session", session)["session_id"] == session
    command(root, "sessions", "restore", session)
    assert invoke(root, "show", identifier)["session_state"] == "active"
    assert invoke(root, "update", other_id, "--session", session)["session_id"] == session

    for concept in active, removed:
        command(root, "concepts", "delete", concept, "--yes")
    assert invoke(root, "concepts", identifier)["items"] == []
    assert invoke(root, "list", "--concept", active)["items"] == []
    fail(root, "concept_deleted", "add-concept", identifier, active)
    for concept in active, removed:
        command(root, "concepts", "restore", concept)
    assert [row["id"] for row in invoke(root, "concepts", identifier)["items"]] == [active]
    assert invoke(root, "concepts", identifier)["items"][0]["created_at"] == first["created_at"]


def test_reference_errors_and_workspace_isolation(root, tmp_path):
    identifier = create(root)["id"]
    concept, session = populate_previous_domains(root)
    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    install(other)
    foreign_evidence = create(other)["id"]
    before = snapshot(root), snapshot(other)
    fail(root, "invalid_evidence_id", "show", identifier[:8])
    fail(other, "evidence_not_found", "show", identifier)
    fail(other, "invalid_concept_id", "add-concept", foreign_evidence, concept[:8])
    fail(other, "concept_not_found", "add-concept", foreign_evidence, concept)
    fail(other, "session_not_found", "update", foreign_evidence, "--session", session, "--title", "Uncommitted")
    fail(other, "session_not_found", "list", "--session", session)
    fail(root, "invalid_evidence_type", "update", identifier, "--type", "unknown")
    fail(root, "invalid_evidence_title", "update", identifier, "--title", "")
    fail(root, "invalid_occurred_at", "update", identifier, "--at", "today")
    assert (snapshot(root), snapshot(other)) == before


def test_evidence_leaves_existing_domains_and_graph_unchanged(root, monkeypatch):
    concept, session = populate_previous_domains(root)
    reference = f"learning:concept:{concept}"
    graph = Graph(root)
    node = graph.resolve(reference)
    before_files = {path: data for path, data in snapshot(root).items() if path != DATABASE}
    with storage.transaction(root) as (db, _):
        before_rows = set(db.iterdump())

    with monkeypatch.context() as patched:
        def unexpected_sync(*args, **kwargs):
            pytest.fail("Evidence operations must not synchronize Graph")

        from cerebro.core.graph import registry
        patched.setattr(Graph, "sync", unexpected_sync)
        patched.setattr(registry, "synchronize", unexpected_sync)
        identifier = create(root, "Exercise", "--session", session)["id"]
        invoke(root, "add-concept", identifier, concept)
        invoke(root, "update", identifier, "--result", "Passed")
        invoke(root, "show", identifier)
        invoke(root, "list", "--session", session)
        invoke(root, "concepts", identifier)
        invoke(root, "remove-concept", identifier, concept)
        invoke(root, "add-concept", identifier, concept)
        invoke(root, "delete", identifier, "--yes")
        invoke(root, "restore", identifier)

    assert before_files == {path: data for path, data in snapshot(root).items() if path != DATABASE}
    with storage.transaction(root) as (db, _):
        after_rows = {line for line in db.iterdump() if not line.startswith(
            ('INSERT INTO "learning_evidence"', 'INSERT INTO "evidence_concepts"')
        )}
    assert after_rows == before_rows
    assert command(root, "progress", "show", concept)["status"] == "learning"
    graph.sync("learning")
    assert graph.reconcile()["integrity"] == "ok"
    assert graph.resolve(reference) == node


def test_foreign_keys_retention_rollback_and_concurrent_writes(root, monkeypatch):
    concept, _ = populate_previous_domains(root)
    identifier = create(root)["id"]
    missing = str(uuid4())
    with storage.transaction(root, write=True) as (db, _):
        assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        for pair in ((identifier, missing), (missing, concept)):
            with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
                db.execute("INSERT INTO evidence_concepts VALUES (?, ?, ?, NULL)", (*pair, UTC_AT))
        with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
            db.execute("UPDATE learning_evidence SET session_id=? WHERE id=?", (missing, identifier))
        with pytest.raises(sqlite3.IntegrityError, match="must be retained"):
            db.execute("DELETE FROM learning_evidence WHERE id=?", (identifier,))

    before = snapshot(root)

    @contextmanager
    def fail_after_write(*args, **kwargs):
        with storage.transaction(*args, **kwargs) as (db, metadata):
            yield db, metadata
            assert db.execute("SELECT COUNT(*) FROM evidence_concepts").fetchone()[0] == 1
            db.execute("SELECT * FROM absent_table")

    with monkeypatch.context() as patched:
        patched.setattr(evidence, "transaction", fail_after_write)
        fail(root, "learning_database_error", "add-concept", identifier, concept)
    assert snapshot(root) == before

    barrier = Barrier(2)

    def write(**changes):
        barrier.wait(timeout=10)
        evidence.update_evidence(root, identifier, **changes)
        return evidence.change_membership(root, identifier, concept, add=True)

    with ThreadPoolExecutor(max_workers=2) as executor:
        title = executor.submit(write, title="New title")
        result = executor.submit(write, result="New result")
        results = [future.result(timeout=10) for future in (title, result)]
    assert sum(result["changed"] for result in results) == 1
    assert results[0]["created_at"] == results[1]["created_at"]
    item = invoke(root, "show", identifier)
    assert (item["title"], item["result"]) == ("New title", "New result")
    with storage.transaction(root, write=True) as (db, _):
        assert db.execute("SELECT COUNT(*) FROM evidence_concepts").fetchone()[0] == 1
        with pytest.raises(sqlite3.IntegrityError, match="must be retained"):
            db.execute("DELETE FROM evidence_concepts WHERE evidence_id=?", (identifier,))
        migrations.check_integrity(db)
