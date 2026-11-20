"""Progress acceptance with disposable Learning workspaces and real SQLite."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
import sqlite3
from threading import Barrier
from uuid import UUID, uuid4

import pytest

from cerebro.module_sdk import Graph, ModuleError
from cerebro.modules.learning import areas, classification, concepts, migrations, progress, storage
from test_learning_areas import error, install, snapshot
from test_learning_classification import command, run


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    workspace = tmp_path / "progress"
    workspace.mkdir(mode=0o700)
    install(workspace)
    return workspace


def test_upgrade_from_shipped_v5(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    root = tmp_path / "legacy"
    root.mkdir(mode=0o700)
    prior = migrations.MIGRATIONS[:5]
    assert prior[-1].checksum == "07cea5fd2c05e1108aa8781fe53b5dbe86e9cc0e0f41a15e1d2c3770c6883f20"
    with monkeypatch.context() as patched:
        patched.setattr(storage, "SCHEMA_VERSION", 5)
        patched.setattr(storage, "validate_history", lambda db: migrations.validate_history(db, prior))
        patched.setattr(storage, "migrate", lambda db, **kwargs: migrations.migrate(db, migrations=prior, **kwargs))
        assert install(root)["schema_upgrade"]["to"] == 5
        concept_id = concepts.create_concept(root, "Existing", source_kind="imported", request_id=str(uuid4()))["id"]
        retained = concepts.create_concept(root, "Retained")["id"]
        concepts.change_concept(root, retained, operation="delete")
        concepts.verify_concept(root, concept_id, expected_revision=1, verifier="Reviewer")
        area_id = areas.create_area(root, "Existing area")["id"]
        classification.add_area(root, concept_id, area_id)
        reference = f"learning:concept:{concept_id}"
        node = Graph(root).resolve(reference)

    with storage.database(root) as (db, *_):
        assert db.execute("PRAGMA user_version").fetchone()[0] == 5
        old_dump = set(db.iterdump())
    before = snapshot(root)
    error(run(root, "progress", "show", concept_id), "learning_upgrade_required")
    assert snapshot(root) == before
    assert install(root)["schema_upgrade"] == {"from": 5, "to": 7, "applied": True}
    assert install(root)["schema_upgrade"] == {"from": 7, "to": 7, "applied": False}
    with storage.transaction(root) as (db, _):
        assert old_dump <= set(db.iterdump())
        migrations.check_integrity(db)
        assert db.execute("SELECT * FROM concept_progress").fetchall() == []
        assert db.execute("SELECT * FROM progress_events").fetchall() == []
    assert Graph(root).resolve(reference) == node


def test_cli_transitions_history_and_reset(root):
    concept_id = command(root, "concepts", "create", "MQTT")["id"]
    original = command(root, "progress", "show", concept_id)
    assert original == {"concept_id": concept_id, "status": "not_started", "last_event_id": None, "updated_at": None}
    assert command(root, "progress", "history", concept_id)["items"] == []
    assert command(root, "progress", "set", concept_id, "not_started") == {
        **original, "changed": False, "previous_status": "not_started",
    }
    states = ["not_started", "planned", "learning", "proficient", "practicing", "familiar", "not_started"]
    results = []
    for previous, status in zip(states, states[1:]):
        result = command(root, "progress", "set", concept_id, status, "--actor-kind", "ai",
                         "--actor-ref", "agent", "--reason", "Requested by learner")
        assert result["changed"] and result["previous_status"] == previous and result["status"] == status
        assert UUID(result["last_event_id"]).version == 4 and result["updated_at"].endswith("+00:00")
        results.append(result)
        before = snapshot(root)
        assert command(root, "progress", "set", concept_id, status) == {
            **result, "changed": False, "previous_status": status,
        }
        assert snapshot(root) == before
    events = command(root, "progress", "history", concept_id)["items"]
    assert len({event["id"] for event in events}) == len(results)
    for sequence, (event, result) in enumerate(zip(reversed(events), results), 1):
        assert event == {"id": result["last_event_id"], "concept_id": concept_id, "sequence": sequence,
                         "from_status": result["previous_status"], "to_status": result["status"],
                         "recorded_at": result["updated_at"], "actor_kind": "ai", "actor_ref": "agent",
                         "reason": "Requested by learner", "authenticated": False}
    reset = command(root, "progress", "show", concept_id)
    assert reset == {**original, "last_event_id": events[0]["id"], "updated_at": events[0]["recorded_at"]}


def test_validation_and_workspace_isolation(root, tmp_path):
    concept_id = concepts.create_concept(root, "Existing")["id"]
    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    install(other)
    before = snapshot(root)
    error(run(root, "progress", "set", concept_id, "mastered"), "invalid_progress_status")
    error(run(root, "progress", "set", concept_id, "planned", "--actor-kind", "other"), "invalid_actor_kind")
    error(run(root, "progress", "set", concept_id, "planned", "--actor-ref", "a" * 1025), "invalid_actor_ref")
    error(run(root, "progress", "show", concept_id[:8]), "invalid_concept_id")
    error(run(other, "progress", "show", concept_id), "concept_not_found")
    error(run(other, "progress", "set", concept_id, "learning"), "concept_not_found")
    error(run(root, "progress", "history", concept_id, "--limit", "201"), "invalid_pagination")
    error(run(root, "progress", "history", concept_id, "--before-sequence", "0"), "invalid_pagination")
    assert snapshot(root) == before


def test_independence_and_retained_concepts(root, monkeypatch):
    concept_id = concepts.create_concept(root, "Existing")["id"]
    verified = concepts.verify_concept(root, concept_id, expected_revision=1, verifier="Reviewer")
    area_id = areas.create_area(root, "Area")["id"]
    classification.add_area(root, concept_id, area_id)
    reference = f"learning:concept:{concept_id}"
    node = Graph(root).resolve(reference)
    learning_path = Path(".cerebro/learning") / storage.FILENAME
    with storage.transaction(root) as (db, _):
        pending = db.execute("SELECT * FROM graph_outbox").fetchall()
    before = {path: data for path, data in snapshot(root).items() if path != learning_path}
    with monkeypatch.context() as patched:
        def fail(*args, **kwargs):
            pytest.fail("Progress must not synchronize Graph")
        patched.setattr(Graph, "sync", fail)
        progress.set_progress(root, concept_id, "proficient")
    assert before == {path: data for path, data in snapshot(root).items() if path != learning_path}
    with storage.transaction(root) as (db, _):
        assert db.execute("SELECT * FROM graph_outbox").fetchall() == pending
    assert concepts.show_concept(root, concept_id) == verified
    assert classification.list_concept_areas(root, concept_id)["items"][0]["id"] == area_id

    saved = progress.show_progress(root, concept_id)
    history = progress.progress_history(root, concept_id)
    concepts.change_concept(root, concept_id, operation="update", name="Renamed")
    classification.remove_area(root, concept_id, area_id)
    assert progress.show_progress(root, concept_id) == saved
    concepts.change_concept(root, concept_id, operation="delete")
    error(run(root, "progress", "set", concept_id, "proficient"), "concept_deleted")
    assert progress.show_progress(root, concept_id) == saved
    assert progress.progress_history(root, concept_id) == history
    concepts.change_concept(root, concept_id, operation="restore")
    assert progress.show_progress(root, concept_id) == saved
    assert progress.progress_history(root, concept_id) == history
    assert Graph(root).resolve(reference)["node_uid"] == node["node_uid"]


def test_atomic_failure_after_event_insert(root, monkeypatch):
    concept_id = concepts.create_concept(root, "Existing")["id"]
    progress.set_progress(root, concept_id, "planned")
    before = snapshot(root)

    @contextmanager
    def fail_projection(*args, **kwargs):
        with storage.transaction(*args, **kwargs) as (db, metadata):
            db.set_authorizer(lambda action, table, *_: sqlite3.SQLITE_DENY
                              if action == sqlite3.SQLITE_UPDATE and table == "concept_progress" else sqlite3.SQLITE_OK)
            try:
                yield db, metadata
            except sqlite3.DatabaseError:
                assert db.execute("SELECT MAX(sequence) FROM progress_events").fetchone()[0] == 2
                raise

    with monkeypatch.context() as patched:
        patched.setattr(progress, "transaction", fail_projection)
        error(run(root, "progress", "set", concept_id, "learning"), "learning_database_error")
    assert snapshot(root) == before
    result = progress.set_progress(root, concept_id, "learning")
    events = progress.progress_history(root, concept_id)["items"]
    assert [event["sequence"] for event in events] == [2, 1]
    assert result["last_event_id"] == events[0]["id"]


def test_same_concept_fk_append_only_and_projection_consistency(root):
    first = concepts.create_concept(root, "First")["id"]
    second = concepts.create_concept(root, "Second")["id"]
    old = progress.set_progress(root, first, "planned")
    progress.set_progress(root, first, "learning")
    other = progress.set_progress(root, second, "practicing")
    with storage.transaction(root, write=True) as (db, _):
        with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
            db.execute("UPDATE concept_progress SET last_event_id=? WHERE concept_id=?", (other["last_event_id"], first))
        for sql in ("DELETE FROM progress_events", "UPDATE progress_events SET reason='Edited'"):
            with pytest.raises(sqlite3.IntegrityError, match="append-only"):
                db.execute(sql)
        db.execute("UPDATE concept_progress SET status=?, last_event_id=?, updated_at=? WHERE concept_id=?",
                   (old["status"], old["last_event_id"], old["updated_at"], first))
    before = snapshot(root)
    for operation, args in (("show", ()), ("history", ()), ("set", ("planned",))):
        error(run(root, "progress", operation, first, *args), "inconsistent_progress")
    assert snapshot(root) == before


def test_cursor_pages_are_bounded_and_stable_during_new_writes(root):
    concept_id = concepts.create_concept(root, "Existing")["id"]
    for index in range(52):
        progress.set_progress(root, concept_id, ("planned", "learning")[index % 2])
    page = command(root, "progress", "history", concept_id)
    assert page["limit"] == 50 and [item["sequence"] for item in page["items"]] == list(range(52, 2, -1))
    progress.set_progress(root, concept_id, "familiar")
    tail = command(root, "progress", "history", concept_id, "--before-sequence", str(page["next_before_sequence"]))
    assert [item["sequence"] for item in tail["items"]] == [2, 1]
    assert tail["next_before_sequence"] is None


def test_concurrent_writes_serialize_and_same_status_retry_is_noop(root):
    concept_id = concepts.create_concept(root, "Existing")["id"]

    def race(statuses):
        barrier = Barrier(len(statuses))
        def write(status):
            barrier.wait(timeout=5)
            return progress.set_progress(root, concept_id, status)
        with ThreadPoolExecutor(max_workers=len(statuses)) as executor:
            return list(executor.map(write, statuses))

    assert sum(result["changed"] for result in race(["planned", "planned"])) == 1
    assert all(result["changed"] for result in race(["learning", "familiar"]))
    newest, middle, oldest = progress.progress_history(root, concept_id)["items"]
    assert [newest["sequence"], middle["sequence"], oldest["sequence"]] == [3, 2, 1]
    assert newest["from_status"] == middle["to_status"]
    assert middle["from_status"] == oldest["to_status"] == "planned"
    assert newest["actor_kind"] is None
    assert progress.show_progress(root, concept_id)["last_event_id"] == newest["id"]
    with pytest.raises(ModuleError, match="nonnegative"):
        progress.progress_history(root, concept_id, limit=0)
