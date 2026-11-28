"""Learning native operation tests with registered disposable workspaces."""

import json
import subprocess
import sys
from uuid import uuid4

import pytest

from cerebro.application.learning import register_learning
from cerebro.core.modules import install_new_workspace_module
from cerebro.module_sdk import Graph
from cerebro.modules.learning import concepts
from cerebro.native_tools import Effect, NativeToolEngine, ToolRegistry


TIMESTAMP = "2026-01-10T12:30:00Z"


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    install_new_workspace_module(tmp_path, "learning")
    return tmp_path


def engine(root, *effects):
    registry = ToolRegistry()
    register_learning(registry)
    return NativeToolEngine(root, allowed_effects=effects, registry=registry)


def call(native, operation, **arguments):
    return native.execute(f"cerebro_learning_{operation}", arguments)


def data(native, operation, **arguments):
    result = call(native, operation, **arguments)
    assert result["status"] == "ok", result
    return result["data"]


def snapshot(root):
    return {path.relative_to(root): (path.stat().st_mtime_ns, path.read_bytes() if path.is_file() else None)
            for path in root.rglob("*")}


def test_native_learning_workflow_interoperates_with_cli_and_graph(workspace):
    native = engine(workspace, Effect.READ, Effect.WRITE)

    def cli(*arguments):
        completed = subprocess.run(
            [sys.executable, "-c",
             "import sys; from pathlib import Path; from cerebro.next_cli import main; "
             "main(Path(sys.argv[1]), sys.argv[2:])",
             str(workspace), "learning", *arguments, "--json"],
            capture_output=True, text=True, timeout=30,
        )
        assert completed.returncode == 0, completed.stderr
        return json.loads(completed.stdout)["data"]

    area = data(native, "area_create", name="Sistemi")
    assert cli("areas", "show", area["id"])["id"] == area["id"]
    first = cli("concepts", "create", "Redovi")
    second = data(native, "concept_create", name="Redovi", namespace="other")
    concept_id = first["id"]
    reference = f"learning:concept:{concept_id}"
    graph = Graph(workspace)
    identity = graph.resolve(reference)["node_uid"]

    before = snapshot(workspace)
    matches = data(native, "concept_search", query="redovi")["items"]
    assert {item["id"] for item in matches} == {first["id"], second["id"]}
    assert data(native, "concept_search", query="Unknown")["items"] == []
    failure = call(native, "concept_update", concept_id="Redovi", description="Ambiguous")
    assert failure["status"] == "rejected"
    assert snapshot(workspace) == before
    assert data(native, "concept_list", namespace="other")["items"][0]["id"] == second["id"]
    current = data(native, "concept_update", concept_id=concept_id, description="Message queues")
    assert current["id"] == concept_id and current["entity_uid"] == first["entity_uid"]
    assert cli("concepts", "show", concept_id)["description"] == "Message queues"

    session = data(native, "session_create", title="Queue exercise", activity_at=TIMESTAMP, duration_minutes=30)
    session_id = session["id"]
    session_updated = data(native, "session_update", session_id=session_id, duration_minutes=None, notes="Completed")
    assert session_updated["duration_minutes"] is None
    assert session_updated["notes"] == "Completed"

    evidence = data(native, "evidence_create", title="Round-trip", evidence_type="practical_task",
                    occurred_at=TIMESTAMP, session_id=session_id, result="Observed")
    evidence_id = evidence["id"]
    assert data(native, "evidence_get", evidence_id=evidence_id)["session_state"] == "active"

    for related_type, record in (("area", area), ("session", session), ("evidence", evidence)):
        link = {"related_type": related_type, "related_id": record["id"]}
        assert data(native, "set_membership", concept_id=concept_id, add=True, **link)["changed"]
        assert data(native, "linked_concepts", **link)["items"][0]["id"] == concept_id

    assert data(native, "session_get", session_id=session_id)["concept_ids"] == [concept_id]
    assert data(native, "session_list", concept_id=concept_id)["items"][0]["id"] == session_id
    assert data(native, "evidence_list", session_id=session_id, concept_id=concept_id)["items"][0]["id"] == evidence_id
    data(native, "progress_set", concept_id=concept_id, status="practicing", actor_kind="ai", reason="Exercise")
    assert data(native, "progress_get", concept_id=concept_id)["status"] == "practicing"
    assert data(native, "progress_history", concept_id=concept_id)["items"][0]["to_status"] == "practicing"
    assert data(native, "concept_search", area_id=area["id"], status="practicing")["items"][0]["id"] == concept_id
    data(native, "concept_verify", concept_id=concept_id, expected_revision=current["content_revision"],
         verifier="Reviewer")
    history = data(native, "verification_history", concept_id=concept_id)
    assert history["items"][0]["declared_verifier"] == "Reviewer"
    assert history["items"][0]["authenticated"] is False

    reopened = engine(workspace, Effect.READ)
    before = snapshot(workspace)
    context = data(reopened, "concept_context", concept_id=concept_id)
    cli_context = cli("context", concept_id)
    cli_context["concept"]["entity_ref"] = reference
    assert context == cli_context
    assert context["areas"]["items"][0]["id"] == area["id"]
    assert context["sessions"]["items"][0]["id"] == session_id
    assert context["evidence"]["items"][0]["id"] == evidence_id
    assert data(reopened, "concept_get", concept_id=concept_id)["current_verification"] == history["items"][0]
    reads = {
        "area_get": {"area_id": area["id"]},
        "area_list": {},
        "concept_list": {},
        "concept_search": {"query": "redovi"},
        "evidence_get": {"evidence_id": evidence_id},
        "evidence_list": {"session_id": session_id},
        "linked_concepts": {"related_type": "area", "related_id": area["id"]},
        "progress_get": {"concept_id": concept_id},
        "progress_history": {"concept_id": concept_id},
        "session_get": {"session_id": session_id},
        "session_list": {"concept_id": concept_id},
        "verification_history": {"concept_id": concept_id},
    }
    assert {tool.name.removeprefix("cerebro_learning_") for tool in reopened.list_tools()
            if tool.effect is Effect.READ} == reads.keys() | {"concept_context", "concept_get"}
    for operation, arguments in reads.items():
        assert data(reopened, operation, **arguments)
    assert snapshot(workspace) == before
    assert graph.resolve(reference)["node_uid"] == identity
    assert graph.reconcile()["integrity"] == "ok"


def test_learning_lifecycle_remains_recoverable_and_preserves_links(workspace):
    native = engine(workspace, Effect.READ, Effect.WRITE)
    parent = data(native, "area_create", name="Parent")["id"]
    area = data(native, "area_create", name="Child", parent_id=parent)
    area_id = area["id"]
    assert data(native, "area_list", parent_id=parent)["items"][0]["id"] == area_id
    data(native, "area_update", area_id=area_id, description="Moved")
    moved = data(native, "area_move", area_id=area_id, parent_id=None)
    assert moved["parent_id"] is None
    assert data(native, "area_get", area_id=area_id) == moved
    confirmation = call(native, "area_set_deleted", area_id=area_id, deleted=True,
                        expected_version=moved["record_version"])
    assert confirmation["status"] == "rejected" and confirmation["error"]["code"] == "confirmation_required"
    assert data(native, "area_get", area_id=area_id)["deleted_at"] is None
    assert data(native, "area_set_deleted", area_id=area_id, deleted=True, confirmed=True,
                expected_version=moved["record_version"])["deleted_at"]
    assert area_id in {item["id"] for item in data(native, "area_list", include_deleted=True)["items"]}
    assert data(native, "area_set_deleted", area_id=area_id, deleted=False, parent_id=parent)["deleted_at"] is None

    concept = data(native, "concept_create", name="Retention")
    concept_id = concept["id"]
    graph = Graph(workspace)
    reference = f"learning:concept:{concept_id}"
    node_uid = graph.resolve(reference)["node_uid"]
    session_id = data(native, "session_create", title="Session", activity_at=TIMESTAMP)["id"]
    evidence_id = data(native, "evidence_create", title="Evidence", evidence_type="other",
                       occurred_at=TIMESTAMP, session_id=session_id)["id"]
    membership = {"concept_id": concept_id, "related_type": "session", "related_id": session_id}
    data(native, "set_membership", add=True, **membership)
    data(native, "session_set_deleted", session_id=session_id, deleted=True, confirmed=True)
    assert data(native, "evidence_get", evidence_id=evidence_id)["session_state"] == "inactive"
    data(native, "session_set_deleted", session_id=session_id, deleted=False)
    assert data(native, "session_get", session_id=session_id)["concept_ids"] == [concept_id]
    assert data(native, "set_membership", add=False, **membership)["changed"]
    updated_evidence = data(native, "evidence_update", evidence_id=evidence_id, session_id=None)
    assert updated_evidence["session_id"] is None
    assert data(native, "evidence_set_deleted", evidence_id=evidence_id, deleted=True, confirmed=True)["deleted_at"]
    assert data(native, "evidence_list")["items"] == []
    restored = data(native, "evidence_set_deleted", evidence_id=evidence_id, deleted=False)
    assert restored["id"] == evidence_id and restored["deleted_at"] is None

    deleted = data(native, "concept_set_deleted", concept_id=concept_id, deleted=True, confirmed=True,
                   expected_version=concept["version"])
    assert deleted["deleted_at"]
    assert data(native, "concept_search", query="Retention")["items"] == []
    assert graph.resolve(reference)["status"] == "soft_deleted"
    restored = data(native, "concept_set_deleted", concept_id=concept_id, deleted=False, name="Still retained")
    assert restored["entity_uid"] == concept["entity_uid"] and restored["deleted_at"] is None
    assert graph.resolve(reference)["node_uid"] == node_uid
    assert graph.reconcile()["integrity"] == "ok"


def test_schema_and_authorization_fail_without_storage_access(tmp_path):
    reader = engine(tmp_path, Effect.READ)
    result = call(reader, "area_create", name="Forbidden")
    assert result["status"] == "rejected" and result["error"]["code"] == "not_authorized"
    for name, arguments in (
        ("concept_search", {"workspace": "/external", "query": "x"}),
        ("concept_search", {"status": "made-up"}),
        ("concept_search", {"limit": True}),
        ("concept_context", {"concept_id": str(uuid4()), "areas_limit": 51}),
        ("area_move", {"area_id": str(uuid4())}),
        ("session_update", {"session_id": str(uuid4())}),
        ("evidence_create", {"title": "Example", "evidence_type": "unknown", "occurred_at": TIMESTAMP}),
        ("set_membership", {"concept_id": str(uuid4()), "related_type": "graph",
                            "related_id": str(uuid4()), "add": True}),
    ):
        result = call(reader, name, **arguments)
        assert result["status"] == "rejected" and result["error"]["stage"] == "validation"
        assert "/external" not in json.dumps(result)
    assert list(tmp_path.iterdir()) == []


def test_learning_graph_failure_returns_committed_identity_and_only_attempts_once(workspace, monkeypatch):
    native = engine(workspace, Effect.READ, Effect.WRITE)
    original_sync = concepts.Graph.sync
    attempts = []

    def fail(root_graph, module):
        attempts.append(module)
        raise RuntimeError("Private diagnostic")

    with monkeypatch.context() as patch:
        patch.setattr(concepts.Graph, "sync", fail)
        result = call(native, "concept_create", name="Pending")
    assert attempts == ["learning"]
    assert result["status"] == "committed_pending_sync"
    assert result["error"]["code"] == "graph_sync_pending"
    assert "Private diagnostic" not in json.dumps(result)
    matches = data(native, "concept_search", query="Pending")["items"]
    identifier = result["data"]["id"]
    assert result["data"]["entity_ref"] == f"learning:concept:{identifier}"
    assert [item["id"] for item in matches] == [identifier]
    original_sync(Graph(workspace), "learning")
    graph = Graph(workspace)
    assert graph.resolve(f"learning:concept:{identifier}")["status"] == "active"
    assert graph.reconcile()["integrity"] == "ok"
