"""Independent SQLite module exercises the public protocol through the real CLI."""

import json
import sqlite3
from urllib.parse import quote

import pytest
from typer.testing import CliRunner

from cerebro.core.main_router import app
from cerebro.core.modules import build_module_plan, execute_module_plan, install_module
from cerebro.core.profiles import ProfileError, register_profile
from cerebro.module_sdk import synchronize
from cerebro.modules.graph_adapters import module_adapters
from . import example_inventory as example


runner = CliRunner()


def invoke(root, *args, success=True):
    result = runner.invoke(app, ["graph", "-d", str(root), *args])
    assert result.exit_code == (0 if success else 1), result.output
    payload = json.loads(result.stdout or result.stderr)
    assert set(payload) == {"status", "data", "error", "warnings"}
    assert payload["status"] == ("success" if success else "error")
    return payload["data"] if success else payload["error"]


def reference(local_id):
    return f"{example.KEY}:item:{quote(local_id, safe='')}"


def snapshot(root):
    return {str(path.relative_to(root)): path.read_bytes() for path in root.rglob("*") if path.is_file()}


@pytest.fixture
def root(example_module, tmp_path):
    root = tmp_path / "workspace"
    root.mkdir(mode=0o700)
    register_profile(root)
    install_module(root, example.KEY)
    return root


def node(root, local_id):
    return invoke(root, "nodes", "resolve", reference(local_id))


def test_installation_authorization_and_reference_registration(example_module, tmp_path):
    root = tmp_path / "fresh"
    root.mkdir(mode=0o700)
    denied = runner.invoke(app, ["modules", "install", example.KEY, "-d", str(root)], input="")
    assert denied.exit_code == 1
    assert "confirmation_required" in denied.output
    assert list(root.iterdir()) == []
    result = runner.invoke(app, ["modules", "install", example.KEY, "-d", str(root), "--yes"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["status"] == "success"
    uid = example.create(root, "opaque/key:α")
    resolved = node(root, "opaque/key:α")
    assert resolved["entity_uid"] == uid
    assert resolved["local_id"] == "opaque/key:α"
    assert resolved["module_key"] == example.KEY and resolved["entity_type"] == "item"
    assert invoke(root, "check")["integrity"] == "ok"
    assert set(module_adapters()) >= {example.KEY, "contacts", "learning"}


def test_update_delete_restore_preserve_identity_and_full_snapshot(root):
    uid = example.create(root, "same-local-id")
    first = node(root, "same-local-id")
    example.update(root, "same-local-id", name="Renamed")
    assert node(root, "same-local-id")["node_uid"] == first["node_uid"]
    example.update(root, "same-local-id", deleted=True)
    assert invoke(root, "nodes", "list") == []
    deleted = node(root, "same-local-id")
    assert deleted["status"] == "soft_deleted" and deleted["entity_uid"] == uid
    example.update(root, "same-local-id", deleted=False)
    restored = node(root, "same-local-id")
    assert restored["node_uid"] == first["node_uid"] and restored["status"] == "active"
    assert restored["created_at"] == first["created_at"] and not example.pending(root)
    before = snapshot(root)
    for _ in range(2):
        invoke(root, "sync")
    assert snapshot(root) == before
    with example.database(root) as db:
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE items SET entity_uid='replacement'")
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("DELETE FROM items")
    unsupported = invoke(root, "nodes", "resolve", f"{example.KEY}:unsupported:same-local-id", success=False)
    assert unsupported["code"] == "graph_entity_type_unsupported"


def test_intra_cross_module_relationship_identity_query_and_traversal(root):
    example.create(root, "a")
    example.create(root, "b")
    first, second = node(root, "a"), node(root, "b")
    edge = invoke(root, "relate", "create", "--from", reference("a"), "--to", reference("b"), "--type", "KNOWS")
    duplicate = invoke(root, "relate", "create", "--from", reference("b"), "--to", reference("a"), "--type", "KNOWS")
    assert edge["relationship_uid"] == duplicate["relationship_uid"]
    install_module(root, "contacts")
    created = runner.invoke(app, ["contacts", "-d", str(root), "create", "--name", "Synthetic person"])
    assert created.exit_code == 0, created.output
    contact = json.loads(created.stdout)["contact"]
    cross = invoke(root, "relate", "create", "--from", reference("a"), "--to",
                   f"contacts:contact:{contact['id']}", "--type", "RELATED_TO")
    links = invoke(root, "relations", "list", "--node", reference("a"))
    assert {row["relationship_uid"] for row in links} == {edge["relationship_uid"], cross["relationship_uid"]}
    context = invoke(root, "context", "--node", reference("a"), "--depth", "2")
    assert len(context["nodes"]) == 3 and len(context["relationships"]) == 2
    example.update(root, "b", deleted=True)
    assert len(invoke(root, "relations", "list", "--node", reference("a"))) == 1
    historical = invoke(root, "relations", "get", edge["relationship_uid"], "--include-inactive")
    assert not historical["usable"]
    example.update(root, "b", deleted=False)
    assert node(root, "b")["node_uid"] == second["node_uid"]
    assert invoke(root, "relations", "get", edge["relationship_uid"])["usable"]
    assert node(root, "a")["node_uid"] == first["node_uid"]


def test_uninstall_reinstall_preserves_domain_nodes_and_relationships(root):
    example.create(root, "a")
    example.create(root, "b")
    originals = invoke(root, "nodes", "list")
    edge = invoke(root, "relate", "create", "--from", reference("a"), "--to", reference("b"), "--type", "KNOWS")
    example.update(root, "b", deleted=True)
    data_path = root / f".cerebro/{example.KEY}/{example.KEY}.sqlite3"
    before = data_path.read_bytes()
    execute_module_plan(root, example.KEY, build_module_plan(root, example.KEY))
    assert data_path.read_bytes() == before
    assert all(row["status"] == "unavailable" for row in invoke(root, "nodes", "list", "--status", "all"))
    assert invoke(root, "nodes", "resolve", reference("a"), success=False)["code"] == "graph_module_unavailable"
    report = invoke(root, "reconcile")
    assert "MODULE_UNAVAILABLE" in {issue["code"] for issue in report["issues"]}
    assert report["integrity"] != "error"
    install_module(root, example.KEY)
    restored = invoke(root, "nodes", "list", "--status", "all")
    assert {row["node_uid"] for row in restored} == {row["node_uid"] for row in originals}
    assert node(root, "b")["status"] == "soft_deleted"
    assert invoke(root, "relations", "get", edge["relationship_uid"], "--include-inactive")["relationship_uid"] == edge["relationship_uid"]
    example.update(root, "b", deleted=False)
    assert invoke(root, "relations", "get", edge["relationship_uid"])["usable"]


@pytest.mark.parametrize("after_graph_commit", [False, True])
def test_interrupted_synchronization_retry_and_identity(root, monkeypatch, after_graph_commit):
    uid = example.create(root, "pending", sync=False)
    if after_graph_commit:
        def interrupt(self, revisions):
            raise RuntimeError("Injected interruption after Graph commit")
        with monkeypatch.context() as patch:
            patch.setattr(example.Session, "acknowledge", interrupt)
            with pytest.raises(ProfileError, match="Injected") as failure:
                synchronize(root, example.ADAPTER)
            assert failure.value.code == "mutation_partial_commit"
            assert failure.value.details["recovery_published"] is True
    assert example.pending(root)
    before = invoke(root, "nodes", "list")
    assert len(before) == int(after_graph_commit)
    invoke(root, "sync")
    current = node(root, "pending")
    assert current["entity_uid"] == uid and not example.pending(root)
    if before:
        assert current["node_uid"] == before[0]["node_uid"]
    assert invoke(root, "check")["integrity"] == "ok"


def test_reconcile_dry_run_safe_repair_backups_and_idempotency(root):
    uid = example.create(root, "missing-registration", sync=False)
    before = snapshot(root)
    for args in [("reconcile",), ("repair", "--dry-run")]:
        report = invoke(root, *args)
        assert "MISSING_GRAPH_NODE" in {issue["code"] for issue in report["issues"]}
        assert snapshot(root) == before
    report = invoke(root, "repair", "--apply")
    assert report["integrity"] == "ok" and report["backups"]
    assert node(root, "missing-registration")["entity_uid"] == uid and not example.pending(root)
    for name in report["backups"]:
        path = root / ".cerebro" / name
        assert path.stat().st_mode & 0o777 == 0o600
        with sqlite3.connect(path) as db:
            assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    saved = snapshot(root)
    assert not invoke(root, "repair", "--apply")["applied"]
    assert snapshot(root) == saved


def test_interrupted_repair_recovers_original_node(root, monkeypatch):
    example.create(root, "pending", sync=False)
    def interrupt(self, revisions):
        raise RuntimeError("Injected repair acknowledgement failure")
    with monkeypatch.context() as patch:
        patch.setattr(example.Session, "acknowledge", interrupt)
        report = runner.invoke(app, ["graph", "-d", str(root), "repair", "--apply"])
        assert report.exit_code == 1, report.output
    assert example.pending(root)
    original = node(root, "pending")["node_uid"]
    report = invoke(root, "repair", "--apply")
    assert report["integrity"] == "ok" and not example.pending(root)
    assert node(root, "pending")["node_uid"] == original


def test_stale_lifecycle_repair_preserves_identity(root):
    example.create(root, "stale")
    original = node(root, "stale")
    with example.database(root) as db, db:
        db.execute("UPDATE items SET deleted_at='2026-11-19T12:00:00Z' WHERE local_id='stale'")
    report = invoke(root, "reconcile")
    assert "LIFECYCLE_MISMATCH" in {issue["code"] for issue in report["issues"]}
    assert invoke(root, "repair", "--apply")["integrity"] == "ok"
    repaired = node(root, "stale")
    assert repaired["node_uid"] == original["node_uid"] and repaired["status"] == "soft_deleted"


def test_workspace_isolation_and_identical_local_ids(root, tmp_path):
    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    register_profile(other)
    install_module(other, example.KEY)
    example.create(root, "same")
    example.create(other, "same")
    assert node(root, "same")["entity_uid"] != node(other, "same")["entity_uid"]
    assert node(root, "same")["node_uid"] != node(other, "same")["node_uid"]
    saved = snapshot(other)
    example.update(root, "same", deleted=True)
    invoke(root, "repair", "--apply")
    assert snapshot(other) == saved
    foreign_uid = node(root, "same")["node_uid"]
    assert invoke(other, "nodes", "get", foreign_uid, success=False)["code"] == "graph_node_not_found"


def test_graph_rejects_destructive_recovery_and_damage(root):
    example.create(root, "retained")
    with sqlite3.connect(root / ".cerebro/graph.sqlite3") as db:
        with pytest.raises(sqlite3.IntegrityError, match="retained"):
            db.execute("DELETE FROM graph_nodes")
        db.execute("DROP TABLE graph_relationships")
    before = snapshot(root)
    result = runner.invoke(app, ["graph", "-d", str(root), "repair", "--apply"])
    assert result.exit_code == 1
    report = json.loads(result.stdout)["data"]
    assert report["integrity"] == "error" and not report["applied"]
    assert snapshot(root) == before


def test_public_workspace_facade_supports_module_integration(root):
    from cerebro.module_sdk import Graph, workspace

    example.create(root, "left")
    example.create(root, "right")
    graph = Graph(root)
    assert graph.resolve(reference("left"))["local_id"] == "left"
    edge = graph.relate(reference("left"), reference("right"), "RELATED_TO")
    assert graph.relations(node=reference("left"))[0]["relationship_uid"] == edge["relationship_uid"]
    assert len(graph.context(reference("left"))["nodes"]) == 2
    assert graph.sync(example.KEY)["entities"] == 2
    assert graph.reconcile()["integrity"] == "ok"
    assert graph.repair()["mode"] == "dry_run"
    with workspace(root) as canonical:
        assert canonical == root


def test_outbox_is_transactional_and_conditional(root):
    example.create(root, "one")
    with example.database(root) as db:
        with pytest.raises(RuntimeError, match="rollback"):
            with db:
                db.execute("UPDATE items SET name='Rolled back'")
                assert example.Session(db).pending()
                raise RuntimeError("rollback")
        assert not example.Session(db).pending()
        with db:
            db.execute("UPDATE items SET name='First revision'")
            first = example.Session(db).pending()
            db.execute("UPDATE items SET name='Second revision'")
            example.Session(db).acknowledge(first)
            assert example.Session(db).pending() and example.Session(db).pending() != first
    synchronize(root, example.ADAPTER)
    assert not example.pending(root)


def test_invalid_protocol_fails_before_new_workspace_writes(example_module, tmp_path, monkeypatch):
    from dataclasses import replace
    import importlib

    root = tmp_path / "unsupported"
    root.mkdir(mode=0o700)
    registry = importlib.import_module("cerebro.module_sdk.registration")
    monkeypatch.setitem(registry._REGISTRATIONS, example.KEY, replace(
        example_module, declaration=replace(example_module.declaration, graph_protocol="2.0.0")))
    result = runner.invoke(app, ["modules", "install", example.KEY, "-d", str(root), "--yes"])
    assert result.exit_code == 1 and "incompatible_graph_protocol" in result.output
    assert list(root.iterdir()) == []


def test_failed_install_sync_is_incomplete_and_retry_preserves_node(root, monkeypatch):
    example.create(root, "existing")
    original = node(root, "existing")["node_uid"]
    execute_module_plan(root, example.KEY, build_module_plan(root, example.KEY))
    def interrupt(self, revisions):
        raise RuntimeError("Injected install synchronization failure")
    with monkeypatch.context() as patch:
        patch.setattr(example.Session, "acknowledge", interrupt)
        with pytest.raises(ProfileError, match="Injected") as failure:
            install_module(root, example.KEY)
        assert failure.value.code == "mutation_partial_commit"
        assert failure.value.details["recovery_published"] is True
    from cerebro.core.modules import available_module_keys, list_modules
    assert example.KEY not in available_module_keys(root)
    assert next(entry for entry in list_modules(root) if entry["name"] == example.KEY)["status"] == "incomplete"
    install_module(root, example.KEY)
    assert node(root, "existing")["node_uid"] == original


def test_reference_storage_rejects_copied_database(root, tmp_path):
    example.create(root, "bound-to-workspace")
    other = tmp_path / "copied"
    other.mkdir(mode=0o700)
    register_profile(other)
    install_module(other, example.KEY)
    source = root / f".cerebro/{example.KEY}/{example.KEY}.sqlite3"
    destination = other / f".cerebro/{example.KEY}/{example.KEY}.sqlite3"
    destination.write_bytes(source.read_bytes())
    saved = snapshot(root)
    with pytest.raises(ProfileError) as caught:
        example.ADAPTER.resolve_local(other, "item", "bound-to-workspace")
    assert caught.value.code == "example_profile_mismatch"
    report = invoke(other, "reconcile")
    assert "MODULE_CONSISTENCY_UNVERIFIABLE" in {issue["code"] for issue in report["issues"]}
    assert snapshot(root) == saved


@pytest.mark.parametrize("damage", ["schema", "bytes"])
def test_reference_storage_damage_returns_json_without_reset(root, damage):
    example.create(root, "one")
    path = root / f".cerebro/{example.KEY}/{example.KEY}.sqlite3"
    if damage == "schema":
        with sqlite3.connect(path) as db:
            db.execute("DROP TABLE graph_outbox")
    else:
        path.write_bytes(b"invalid SQLite database bytes")
    before = snapshot(root)
    error = invoke(root, "nodes", "resolve", reference("one"), success=False)
    assert error["code"] in {"invalid_example_schema", "database_error"}
    assert snapshot(root) == before
