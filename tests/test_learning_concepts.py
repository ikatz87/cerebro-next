"""Learning concept lifecycle and Graph delivery in disposable workspaces."""

import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from uuid import UUID

import pytest
from typer.testing import CliRunner

from cerebro.core.graph import registry
from cerebro.core.main_router import app
from cerebro.core.modules import build_module_plan, execute_module_plan
from cerebro.module_sdk import Graph, ModuleError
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
    assert success(command(root, "delete", concept_id, input="n\n"))["status"] == "cancelled"
    assert database_bytes(root) == before
    deleted = success(command(root, "delete", concept_id, input="yes\n"))["data"]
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
    success(command(root, "delete", old["id"], input="Y\n"))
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
def test_post_commit_failures_replay_with_same_identity(root, monkeypatch, failure):
    original_ack = ConceptSession.acknowledge

    def fail(*args):
        if failure == "acknowledge":
            original_ack(*args)
            raise RuntimeError("Injected failure after acknowledgement DELETE")
        raise sqlite3.OperationalError("Injected transaction failure")

    graph = Graph(root)
    with monkeypatch.context() as patched:
        if failure == "graph_write":
            patched.setattr(registry, "apply_entities", fail)
        else:
            patched.setattr(ConceptSession, "acknowledge", fail)
        result = error(command(root, "create", "Replay"), "graph_sync_pending")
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
    if prior is None:
        repair = graph.repair(apply=True)
        assert repair["integrity"] == "ok" and any(name.startswith("learning-before-repair-") for name in repair["backups"])
    else:
        success(invoke("graph", "-d", str(root), "sync"))
    node = graph.resolve(reference(concept["id"]))
    assert prior is None or node["node_uid"] == prior
    assert graph.sync("learning")["acknowledged"] == 0
    assert graph.resolve(reference(concept["id"])) == node and not pending(root)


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
