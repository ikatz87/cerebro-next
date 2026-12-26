"""Learning concept lifecycle and Graph delivery in disposable workspaces."""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from cli_terminal import local_terminal
from typer.testing import CliRunner

from cerebro.core.graph import registry
from cerebro.core.main_router import app
from cerebro.core.modules import build_module_plan, execute_module_plan
from cerebro.module_sdk import Graph, ModuleError
from cerebro.modules.learning import concepts
from cerebro.modules.learning.graph_adapter import ConceptSession
from cerebro.modules.learning.storage import transaction


def invoke(*args, input=None):
    return CliRunner().invoke(app, list(args), input=input)


def success(result):
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout)


def error(result, code):
    assert result.exit_code == 1 and not result.stdout, result.output
    data = json.loads(result.stderr.splitlines()[-1])
    assert data["code"] == code
    return data


def install(root):
    success(invoke("modules", "install", "learning", "-d", str(root), "--yes"))


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    folder = tmp_path / "concepts"
    folder.mkdir(mode=0o700)
    install(folder)
    return folder


def command(root, *args, input=None):
    return invoke("learning", "-d", str(root), "concepts", *args, input=input)


def create(root, name="MQTT", *options):
    return success(command(root, "create", name, *options))["data"]


def reference(concept_id):
    return f"learning:concept:{concept_id}"


def pending(root):
    with transaction(root) as (db, _):
        return ConceptSession(db).pending()


def database_bytes(root):
    storage = root / ".cerebro"
    return tuple((storage / name).read_bytes() for name in ("learning/learning.sqlite3", "graph.sqlite3"))


def test_crud_relationship_lifecycle_and_reinstall(root):
    original = create(root, "MQTT", "--description", "A protocol")
    other = create(root, "TCP/IP")
    concept_id = original["id"]
    assert UUID(concept_id).version == UUID(original["entity_uid"]).version == 4
    assert concept_id != str(UUID(original["entity_uid"]))
    graph = Graph(root)
    first = graph.resolve(reference(concept_id))
    edge = graph.relate(reference(concept_id), reference(other["id"]), "DEPENDS_ON")
    assert first["entity_uid"] == original["entity_uid"] and not pending(root)
    assert success(command(root, "show", concept_id))["data"] == original
    edited = success(command(root, "update", concept_id, "--name", "MQTT protocol", "--namespace", "iot"))["data"]
    assert edited["version"] == 2 and edited["namespace"] == "iot"
    assert graph.resolve(reference(concept_id))["node_uid"] == first["node_uid"]
    assert success(command(root, "update", concept_id))["data"] == edited
    before = database_bytes(root)
    error(command(root, "delete", concept_id), "confirmation_required")
    error(command(root, "delete", concept_id, input="yes\n"), "confirmation_required")
    assert database_bytes(root) == before
    with local_terminal():
        deleted = success(command(root, "delete", concept_id))["data"]
    assert deleted["deleted_at"] is not None and deleted["version"] == 3
    assert graph.resolve(reference(concept_id))["status"] == "soft_deleted"
    assert [item["id"] for item in success(command(root, "list"))["data"]["items"]] == [other["id"]]
    assert len(success(command(root, "list", "--include-deleted"))["data"]["items"]) == 2
    assert not graph.relations(node=reference(other["id"]))
    assert graph.relations(node=reference(other["id"]), include_inactive=True)[0]["usable"] is False
    plan = build_module_plan(root, "learning")
    execute_module_plan(root, "learning", plan)
    with pytest.raises(ModuleError) as exc:
        graph.resolve(reference(concept_id))
    assert exc.value.code == "graph_module_unavailable"
    install(root)
    assert success(command(root, "show", concept_id))["data"] == deleted
    restored = success(command(root, "restore", concept_id))["data"]
    assert restored["deleted_at"] is None and restored["version"] == 4
    assert all(restored[key] == original[key] for key in ("id", "created_at", "entity_uid"))
    assert graph.resolve(reference(concept_id))["node_uid"] == first["node_uid"]
    assert graph.relations(node=reference(concept_id))[0]["relationship_uid"] == edge["relationship_uid"]


def test_headless_delete_and_restore_repeat_without_extra_writes(root, tmp_path):
    original = create(root)
    concept_id = original["id"]
    graph = Graph(root)
    node = graph.resolve(reference(concept_id))
    result = subprocess.run(
        [sys.executable, "-m", "cerebro", "learning", "-d", str(root), "concepts", "delete", concept_id, "--yes"],
        cwd=Path(__file__).resolve().parents[1], stdin=subprocess.DEVNULL,
        capture_output=True, text=True, timeout=10,
    )
    assert result.returncode == 0 and result.stderr == "", (result.stdout, result.stderr)
    deleted = json.loads(result.stdout)
    assert deleted["status"] == "success" and deleted["operation"] == "delete"
    assert deleted["data"]["deleted_at"] is not None and deleted["data"]["version"] == original["version"] + 1
    tombstone = graph.resolve(reference(concept_id))
    assert tombstone["status"] == "soft_deleted" and tombstone["node_uid"] == node["node_uid"]
    before = database_bytes(root)
    assert success(command(root, "delete", concept_id, "--yes")) == deleted
    assert success(command(root, "delete", concept_id)) == deleted
    assert database_bytes(root) == before

    other = tmp_path / "isolated"
    other.mkdir(mode=0o700)
    install(other)
    other_before = database_bytes(other)
    error(command(other, "delete", concept_id, "--yes"), "concept_not_found")
    error(command(other, "restore", concept_id), "concept_not_found")
    error(command(root, "delete", "../not-a-uuid", "--yes"), "invalid_concept_id")
    assert database_bytes(other) == other_before and database_bytes(root) == before

    restored = success(command(root, "restore", concept_id))["data"]
    assert restored["deleted_at"] is None and restored["version"] == deleted["data"]["version"] + 1
    assert all(restored[field] == original[field] for field in ("id", "entity_uid", "name", "created_at"))
    assert graph.resolve(reference(concept_id))["node_uid"] == node["node_uid"]
    before = database_bytes(root)
    error(command(root, "restore", concept_id), "already_active")
    assert database_bytes(root) == before


def test_normalized_active_uniqueness_restore_conflict_and_pagination(root, tmp_path):
    old = create(root, "  Straße   Café ")
    graph = Graph(root)
    original_node = graph.resolve(reference(old["id"]))
    equivalent = "STRASSE Cafe\u0301"
    conflict = error(command(root, "create", equivalent), "name_conflict")
    assert conflict["conflicting_id"] == old["id"]
    scoped = create(root, equivalent, "--namespace", "iot")
    assert scoped["name_key"] == old["name_key"]
    with local_terminal():
        success(command(root, "delete", old["id"]))
    new = create(root, equivalent)
    assert new["entity_uid"] != old["entity_uid"]
    before = database_bytes(root)
    conflict = error(command(root, "restore", old["id"]), "name_conflict")
    assert conflict["conflicting_id"] == new["id"] and not pending(root)
    assert database_bytes(root) == before
    assert success(command(root, "show", old["id"]))["data"]["deleted_at"] is not None
    restored = success(command(root, "restore", old["id"], "--name", "Original text"))["data"]
    assert restored["id"] == old["id"] and restored["deleted_at"] is None
    assert restored["name"] == "Original text" and restored["entity_uid"] == old["entity_uid"]
    assert graph.resolve(reference(old["id"]))["node_uid"] == original_node["node_uid"]
    page = success(command(root, "list", "--limit", "1"))["data"]
    assert [item["id"] for item in page["items"]] == [old["id"]] and page["next_offset"] == 1
    remainder = success(command(root, "list", "--offset", "1"))["data"]
    assert [item["id"] for item in remainder["items"]] == [new["id"], scoped["id"]]
    error(command(root, "list", "--limit", "201"), "invalid_arguments")
    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    install(other)
    assert create(other, equivalent)["id"] != new["id"]
    error(command(other, "show", new["id"]), "concept_not_found")


@pytest.mark.parametrize("failure", ["graph_write", "acknowledge"])
@pytest.mark.parametrize("keyed", [False, True])
def test_post_commit_failures_replay_with_same_identity(root, monkeypatch, failure, keyed):
    original_ack = ConceptSession.acknowledge

    def fail(*args):
        if failure == "acknowledge":
            original_ack(*args)
            raise RuntimeError("Injected failure after acknowledgement DELETE")
        raise sqlite3.OperationalError("Injected transaction failure")

    graph = Graph(root)
    args = ("create", "Replay", "--request-id", str(uuid4())) if keyed else ("create", "Replay")
    with monkeypatch.context() as patched:
        if failure == "graph_write":
            patched.setattr(registry, "apply_entities", fail)
        else:
            patched.setattr(ConceptSession, "acknowledge", fail)
        result = error(command(root, *args), "graph_sync_pending")
        if keyed:
            assert error(command(root, *args), "graph_sync_pending")["id"] == result["id"]
    assert result["committed"] is True
    concept = success(command(root, "show", result["id"]))["data"]
    assert set(pending(root)) == {concept["entity_uid"]}
    if failure == "graph_write":
        with pytest.raises(ModuleError) as exc:
            graph.resolve(reference(concept["id"]))
        assert exc.value.code == "graph_sync_required"
        prior = None
    else:
        prior = graph.resolve(reference(concept["id"]))["node_uid"]
    assert any(issue["code"] == "PENDING_SYNC_EVENTS" for issue in graph.reconcile()["issues"])
    if keyed:
        assert success(command(root, *args))["data"] == concept
    elif prior is None:
        repair = graph.repair(apply=True)
        assert repair["integrity"] == "ok" and any(name.startswith("learning-before-repair-") for name in repair["backups"])
    else:
        success(invoke("graph", "-d", str(root), "sync"))
    node = graph.resolve(reference(concept["id"]))
    assert prior is None or node["node_uid"] == prior
    assert graph.sync("learning")["acknowledged"] == 0
    assert graph.resolve(reference(concept["id"])) == node and not pending(root)
    if keyed:
        assert success(command(root, *args))["data"] == concept
    graph_nodes = success(invoke("graph", "-d", str(root), "nodes", "list", "--module", "learning", "--status", "all"))
    assert [record["node_uid"] for record in graph_nodes["data"]] == [node["node_uid"]]


def test_identity_retention_and_outbox_revision_conditions(root):
    concept = create(root)
    with transaction(root, write=True) as (db, _):
        for statement in ("UPDATE concepts SET id='replacement'", "UPDATE concepts SET created_at='replacement'",
                          "UPDATE concepts SET entity_uid='replacement'", "DELETE FROM concepts"):
            with pytest.raises(sqlite3.IntegrityError):
                db.execute(statement)
        db.execute("UPDATE concepts SET name='First'")
        session = ConceptSession(db)
        captured = session.pending()
        db.execute("UPDATE concepts SET name='Second'")
        session.acknowledge(captured)
        assert session.pending() != captured and concept["entity_uid"] in session.pending()
    assert Graph(root).sync("learning")["acknowledged"] == 1
    assert not pending(root)


@pytest.mark.parametrize("kind", ["user", "ai", "imported"])
def test_declared_provenance(root, kind):
    concept = create(root, "MQTT", "--source-kind", kind, "--source-ref", " https://example.org/spec ")
    assert concept["source_kind"] == kind and concept["source_ref"] == "https://example.org/spec"
    assert concept["content_revision"] == 1 and concept["current_verification"] is None
    item, = success(command(root, "list"))["data"]["items"]
    assert item["source_kind"] == kind and item["source_ref"] == concept["source_ref"]


@pytest.mark.parametrize(("options", "code"), [
    (("--source-kind", "human"), "invalid_source_kind"),
    (("--source-ref", "https://name:secret@example.org/spec"), "invalid_source_ref"),
    (("--source-ref", "https://example.org/spec?token=secret"), "invalid_source_ref"),
    (("--source-ref", "//user:secret@example.org"), "invalid_source_ref"),
    (("--source-ref", "https://example.org/spec#secret"), "invalid_source_ref"),
    (("--request-id", "1234"), "invalid_request_id"),
])
def test_invalid_creation_metadata_does_not_write(root, options, code):
    before = database_bytes(root)
    error(command(root, "create", "MQTT", *options), code)
    assert database_bytes(root) == before


def test_verification_history_and_graph_lifecycle(root, monkeypatch):
    original = create(root, "MQTT", "--source-kind", "ai")
    assert original["source_ref"] is None
    peer = create(root, "Peer")
    concept_id = original["id"]
    graph = Graph(root)
    node = graph.resolve(reference(concept_id))
    edge = graph.relate(reference(concept_id), reference(peer["id"]), "RELATED_TO")
    before = database_bytes(root)
    error(command(root, "verify", concept_id, "--verifier", "Reviewer"), "invalid_arguments")
    error(command(root, "verify", concept_id, "--expected-revision", "0", "--verifier", "Reviewer"),
          "invalid_content_revision")
    error(command(root, "verify", concept_id[:8], "--expected-revision", "1", "--verifier", "Reviewer"),
          "invalid_concept_id")
    error(command(root, "verify", concept_id, "--expected-revision", "1", "--verifier", "Reviewer",
                  "--authenticated"), "invalid_arguments")
    assert database_bytes(root) == before
    with monkeypatch.context() as patch:
        def unexpected_sync(*_):
            pytest.fail("Metadata must not invoke Graph delivery")

        patch.setattr(Graph, "sync", unexpected_sync)
        verified = success(command(root, "verify", concept_id, "--expected-revision", "1", "--verifier",
                                   "Authenticated human", "--note", "Checked the specification"))["data"]
        first = verified["current_verification"]
        assert {key: value for key, value in verified.items() if key != "current_verification"} == {
            key: value for key, value in original.items() if key != "current_verification"
        }
        assert first == {"concept_id": concept_id, "content_revision": 1, "declared_verifier": "Authenticated human",
                         "note": "Checked the specification", "confirmed_at": first["confirmed_at"],
                         "authenticated": False}
        assert first["confirmed_at"]
        assert database_bytes(root)[1] == before[1] and not pending(root)
        no_op_before = database_bytes(root)
        assert success(command(root, "update", concept_id, "--name", " MQTT "))["data"] == verified
        assert database_bytes(root) == no_op_before
        metadata = success(command(root, "update", concept_id, "--source-kind", "imported",
                                   "--source-ref", "spec:MQTT"))["data"]
        assert metadata["version"] == 2 and metadata["updated_at"] == original["updated_at"]
        assert metadata["content_revision"] == 1 and metadata["current_verification"] == first
        assert metadata["source_kind"] == "imported" and metadata["source_ref"] == "spec:MQTT"
        cleared = success(command(root, "update", concept_id, "--source-ref", ""))["data"]
        assert cleared["source_ref"] is None and cleared["current_verification"] == first
        assert database_bytes(root)[1] == before[1] and not pending(root)

    updated = success(command(root, "update", concept_id, "--description", "Messaging"))["data"]
    assert updated["content_revision"] == 2 and updated["current_verification"] is None
    moved = success(command(root, "update", concept_id, "--namespace", "iot"))["data"]
    assert moved["content_revision"] == 3 and moved["current_verification"] is None
    before = database_bytes(root)
    stale = error(command(root, "verify", concept_id, "--expected-revision", "1", "--verifier", "agent"),
                  "content_revision_conflict")
    assert (stale["id"], stale["expected_revision"], stale["current_revision"]) == (concept_id, 1, 3)
    assert database_bytes(root) == before
    second = success(command(root, "verify", concept_id, "--expected-revision", "3", "--verifier",
                             "agent"))["data"]["current_verification"]
    assert second["content_revision"] == 3 and second["note"] is None and second["authenticated"] is False
    deleted = success(command(root, "delete", concept_id, "--yes"))["data"]
    assert deleted["current_verification"] == second and deleted["content_revision"] == 3
    error(command(root, "verify", concept_id, "--expected-revision", "3", "--verifier", "agent"), "concept_deleted")
    page = success(command(root, "verification-history", concept_id, "--limit", "1"))["data"]
    assert page == {"items": [second], "offset": 0, "limit": 1, "next_offset": 1}
    assert success(command(root, "verification-history", concept_id, "--offset", "1"))["data"]["items"] == [first]
    error(command(root, "verification-history", concept_id, "--limit", "201"), "invalid_arguments")
    restored = success(command(root, "restore", concept_id))["data"]
    assert restored["current_verification"] == second and restored["content_revision"] == 3
    assert graph.resolve(reference(concept_id))["node_uid"] == node["node_uid"]
    assert graph.relations(node=reference(concept_id))[0]["relationship_uid"] == edge["relationship_uid"]
    success(command(root, "delete", concept_id, "--yes"))
    renamed = success(command(root, "restore", concept_id, "--name", "Renamed"))["data"]
    assert renamed["content_revision"] == 4 and renamed["current_verification"] is None
    assert graph.reconcile()["integrity"] == "ok"


def test_create_request_retries_preserve_edits_verification_and_tombstone(root, tmp_path):
    request_id = str(uuid4())
    args = ("--request-id", request_id, "--source-kind", "ai")
    original = create(root, " MQTT ", *args, "--description", " Protocol ")
    graph = Graph(root)
    concept_id = original["id"]
    node = graph.resolve(reference(concept_id))
    before = database_bytes(root)
    assert create(root, "MQTT", *args, "--description", "Protocol") == original
    assert database_bytes(root) == before
    success(command(root, "update", concept_id, "--name", "MQTT messaging"))
    verified = success(command(root, "verify", concept_id, "--expected-revision", "2", "--verifier", "agent"))["data"]
    before = database_bytes(root)
    error(command(root, "create", "MQTT messaging", *args, "--description", "Protocol"), "idempotency_conflict")
    error(command(root, "create", "MQTT", *args, "--description", "Protocol", "--source-ref", "new"),
          "idempotency_conflict")
    assert create(root, "MQTT", *args, "--description", "Protocol") == verified
    assert database_bytes(root) == before and not pending(root)
    deleted = success(command(root, "delete", concept_id, "--yes"))["data"]
    replacement = create(root, "MQTT")
    assert create(root, "MQTT", *args, "--description", "Protocol") == deleted
    assert graph.resolve(reference(concept_id))["node_uid"] == node["node_uid"]
    items = success(command(root, "list", "--include-deleted"))["data"]["items"]
    assert {item["id"] for item in items} == {concept_id, replacement["id"]}
    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    install(other)
    assert create(other, "MQTT", *args)["id"] != concept_id
    error(command(other, "verification-history", concept_id), "concept_not_found")


def test_create_request_rolls_back_concept_request_and_outbox_together(root, monkeypatch):
    before = database_bytes(root)
    request_id = str(uuid4())

    def fail(*_):
        raise RuntimeError("Injected failure before Learning commit")

    with monkeypatch.context() as patch:
        patch.setattr(concepts, "_read", fail)
        with pytest.raises(RuntimeError, match="Injected failure"):
            concepts.create_concept(root, "Uncommitted", request_id=request_id)
    assert database_bytes(root) == before
    assert create(root, "Different", "--request-id", request_id)["name"] == "Different"


def test_concurrent_creates_and_verification_revision_race(root):
    request_id = str(uuid4())
    barrier = Barrier(2, timeout=10)

    def create_request():
        barrier.wait()
        return concepts.create_concept(root, "MQTT", request_id=request_id)

    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(create_request)
        second = pool.submit(create_request)
        assert first.result(timeout=10) == second.result(timeout=10)
    concept_id = first.result()["id"]
    assert len(concepts.list_concepts(root)["items"]) == 1
    barrier = Barrier(2, timeout=10)

    def review():
        barrier.wait()
        return concepts.verify_concept(root, concept_id, expected_revision=1, verifier="agent")

    def edit():
        barrier.wait()
        return concepts.change_concept(root, concept_id, operation="update", description="Updated")

    with ThreadPoolExecutor(2) as pool:
        review_future = pool.submit(review)
        edited = pool.submit(edit).result(timeout=10)
        assert edited["content_revision"] == 2 and edited["current_verification"] is None
        try:
            reviewed = review_future.result(timeout=10)
        except concepts.ContentRevisionConflict as exc:
            assert exc.details["current_revision"] == 2
            assert not concepts.verification_history(root, concept_id)["items"]
        else:
            assert reviewed["content_revision"] == 1
            assert concepts.verification_history(root, concept_id)["items"] == [reviewed["current_verification"]]
