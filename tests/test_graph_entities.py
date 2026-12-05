"""Graph 0.4.1 workflows use private disposable real module databases."""

from contextlib import contextmanager
import json
import os
import sqlite3

import pytest
from typer.testing import CliRunner

from cerebro.core.graph import migrations, registry
from cerebro.core.graph.registry import get_node, list_entities, resolve_entity, synchronize
from cerebro.core.graph.protocol import Entity
from cerebro.core.graph.storage import database, read_status
from cerebro.core.main_router import app
from cerebro.core.modules import build_module_plan, execute_module_plan, install_module, _storage, _marker
from cerebro.core.profiles import ProfileError, register_profile
from cerebro.modules import contacts
from cerebro.modules.graph_adapters import ContactsSession, available_modules, sync_contacts, sync_workspace


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    root = tmp_path / "workspace"
    root.mkdir(mode=0o700)
    register_profile(root)
    install_module(root, "contacts")
    return root


def local_db(root):
    return sqlite3.connect(root / ".cerebro/contacts/contacts.sqlite3")


def pending(root):
    with local_db(root) as db:
        return db.execute("SELECT * FROM graph_outbox").fetchall()


def all_nodes(root):
    return list_entities(root, status=None)


def test_contacts_create_update_trash_restore_identity(root):
    contact = contacts.create_contact(root, "First")
    first, = all_nodes(root)
    assert first["module_key"] == "contacts" and first["entity_type"] == "contact"
    assert first["status"] == "active" and not pending(root)
    with local_db(root) as db:
        assert db.execute("SELECT entity_uid FROM contacts").fetchone()[0] == first["entity_uid"]
    contacts.update_contact(root, contact["id"], name="Renamed")
    assert all_nodes(root)[0]["node_uid"] == first["node_uid"]
    contacts.change_trash_state(root, contact["id"], delete=True,
                                expected=contacts.deletion_preview(root, contact["id"]))
    assert not list_entities(root)
    deleted, = all_nodes(root)
    assert deleted["status"] == "soft_deleted" and deleted["deleted_at"]
    contacts.change_trash_state(root, contact["id"])
    restored, = list_entities(root)
    assert restored["node_uid"] == first["node_uid"] and restored["deleted_at"] is None
    assert restored["created_at"] == first["created_at"]
    assert resolve_entity(root, "contacts", "contact", first["entity_uid"]) == restored
    assert get_node(root, first["node_uid"]) == restored


def test_repeat_sync_is_byte_idempotent_and_identity_is_immutable(root, monkeypatch):
    contacts.create_contact(root, "Stable")
    paths = [root / ".cerebro/graph.sqlite3", root / ".cerebro/contacts/contacts.sqlite3"]
    before = [path.read_bytes() for path in paths]

    def unexpected_new_id():
        pytest.fail("Unchanged node was submitted for an upsert")

    monkeypatch.setattr(registry, "uuid4", unexpected_new_id)
    for _ in range(3):
        sync_workspace(root)
    assert [path.read_bytes() for path in paths] == before
    with database(root, install=True) as (db, *_):
        for field in ("node_id", "owner_module", "entity_uid", "entity_type"):
            with pytest.raises(sqlite3.IntegrityError, match="immutable"):
                db.execute(f"UPDATE graph_nodes SET {field}='other'")
        with pytest.raises(sqlite3.IntegrityError, match="retained"):
            db.execute("DELETE FROM graph_nodes")
    assert len(all_nodes(root)) == 1


@pytest.mark.parametrize("after_commit", [False, True])
def test_interrupted_delivery_recovers_without_duplicates(root, monkeypatch, after_commit):
    def fail(*args, **kwargs):
        raise ProfileError("Injected interruption", "injected")
    with monkeypatch.context() as patch:
        if after_commit:
            patch.setattr(ContactsSession, "acknowledge", fail)
        else:
            patch.setattr("cerebro.modules.graph_adapters.synchronize", fail)
        with pytest.raises(ProfileError, match="write committed") as error:
            contacts.create_contact(root, "Durable")
        assert error.value.code == "graph_sync_pending"
    assert len(contacts.list_contacts(root)) == 1 and len(pending(root)) == 1
    assert len(all_nodes(root)) == int(after_commit)
    saved = all_nodes(root)
    sync_workspace(root)
    assert len(all_nodes(root)) == 1 and not pending(root)
    if saved:
        assert all_nodes(root) == saved


def test_outbox_rollback_and_conditional_ack(root):
    contacts.create_contact(root, "Original")
    with local_db(root) as db:
        with pytest.raises(RuntimeError):
            with db:
                db.execute("UPDATE contacts SET name='Rolled back'")
                assert db.execute("SELECT count(*) FROM graph_outbox").fetchone()[0] == 1
                raise RuntimeError("rollback")
        assert not db.execute("SELECT * FROM graph_outbox").fetchall()
        db.execute("UPDATE contacts SET name='Committed'")
        first = dict(db.execute("SELECT * FROM graph_outbox"))
        db.execute("UPDATE contacts SET name='Newer'")
        session = ContactsSession(db)
        session.acknowledge(first)
        assert session.pending() and session.pending() != first
    sync_contacts(root)
    assert not pending(root)


def test_reconciliation_repairs_missing_stale_and_absent_entities(root):
    contacts.create_contact(root, "One")
    first, = all_nodes(root)
    with database(root, install=True) as (db, *_), db:
        db.execute("UPDATE graph_nodes SET status='soft_deleted', deleted_at='stale', updated_at='stale'")
    # No outbox entry: explicit full reconciliation must still repair it.
    assert not pending(root)
    sync_contacts(root)
    repaired, = list_entities(root)
    assert repaired == first
    with local_db(root) as db:
        db.execute("INSERT INTO contacts(name) VALUES ('Pre-integration')")
        db.execute("DELETE FROM graph_outbox")
    sync_contacts(root)
    assert len(list_entities(root)) == 2
    with local_db(root) as db:
        db.execute("DELETE FROM contacts WHERE name='Pre-integration'")
    sync_contacts(root)
    assert len(list_entities(root)) == 1
    assert len(list_entities(root, status="unavailable")) == 1


def test_uninstall_reinstall_and_interrupted_disabled_marker(root):
    contact = contacts.create_contact(root, "Preserved")
    contacts.change_trash_state(root, contact["id"], delete=True,
                                expected=contacts.deletion_preview(root, contact["id"]))
    first, = all_nodes(root)
    with _storage(root) as (canonical, profile, modules_fd):
        _marker(modules_fd, "contacts", canonical, profile, create=True)
    assert "contacts" not in available_modules(root)
    assert list_entities(root) == []
    result = CliRunner().invoke(app, ["graph", "-d", str(root), "nodes", "list", "--status", "all"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["data"][0]["status"] == "unavailable"
    sync_workspace(root)
    assert all_nodes(root)[0]["status"] == "unavailable"
    install_module(root, "contacts")
    assert all_nodes(root)[0] == first
    execute_module_plan(root, "contacts", build_module_plan(root, "contacts"))
    assert all_nodes(root)[0]["status"] == "unavailable"
    install_module(root, "contacts")
    assert all_nodes(root)[0] == first


def test_two_workspaces_and_missing_learning(root, tmp_path):
    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    register_profile(other)
    install_module(other, "contacts")
    assert contacts.create_contact(root, "A")["id"] == contacts.create_contact(other, "B")["id"] == 1
    assert all_nodes(root)[0]["node_uid"] != all_nodes(other)[0]["node_uid"]
    assert all_nodes(root)[0]["entity_uid"] != all_nodes(other)[0]["entity_uid"]
    sync_workspace(other)
    assert len(all_nodes(root)) == len(all_nodes(other)) == 1
    learning = tmp_path / "learning"
    learning.mkdir(mode=0o700)
    register_profile(learning)
    install_module(learning, "learning")
    sync_workspace(learning)
    assert all_nodes(learning) == []
    assert read_status(learning)["modules"][0]["module_name"] == "learning"


def test_upgrade_foundation_and_contacts_v7(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    root = tmp_path / "old"
    root.mkdir(mode=0o700)
    register_profile(root)
    folder = root / ".cerebro/contacts"
    folder.mkdir(mode=0o700)
    path = folder / "contacts.sqlite3"
    path.touch(mode=0o600)
    uid = "a" * 32
    with sqlite3.connect(path) as db:
        for statement in contacts.SCHEMA_V7.values():
            db.execute(statement)
        db.execute("INSERT INTO profile VALUES (1, ?, ?, ?, 7, 'contacts')",
                   (str(root), os.getuid(), "091ec5a1-80d9-438f-8380-0d172101f143"))
        db.execute("INSERT INTO contacts(id, name, entity_uid, deleted_at) VALUES (7, 'Old', ?, 'deleted')", (uid,))
        timestamp = db.execute("SELECT updated_at FROM contacts").fetchone()[0]
    from cerebro.core.profiles import require_registration
    registration = require_registration(root)
    graph = root / ".cerebro/graph.sqlite3"
    graph.touch(mode=0o600)
    with sqlite3.connect(graph) as db:
        def initialize(connection):
            connection.execute("INSERT INTO graph_meta VALUES (1, ?, ?, ?, ?, ?)",
                               ("bd7644ab-1dda-4f98-b750-8c6b0cc532dc", registration["profile_id"],
                                str(root), os.getuid(), "old"))
        migrations.migrate(db, migrations=migrations.MIGRATIONS[:1], initialize=initialize)
        db.execute("INSERT INTO graph_modules VALUES ('contacts', 7, 'installed', 'old', 'old')")
    install_module(root, "contacts")
    node, = all_nodes(root)
    assert node["entity_uid"] == uid and node["status"] == "soft_deleted"
    assert node["updated_at"] == timestamp
    assert read_status(root)["schema_version"] == migrations.SCHEMA_VERSION
    backup, = folder.glob("contacts-before-v8-*.sqlite3")
    with sqlite3.connect(backup) as db:
        assert db.execute("SELECT schema_version FROM profile").fetchone()[0] == 7
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    install_module(root, "contacts")
    assert all_nodes(root) == [node] and len(list(folder.glob("contacts-before-v8-*"))) == 1


def test_cli_nodes_filters_get_sync_and_no_writes(root):
    contacts.create_contact(root, "CLI")
    node, = all_nodes(root)
    runner = CliRunner()
    prefix = ["graph", "-d", str(root)]
    graph = root / ".cerebro/graph.sqlite3"
    before = graph.read_bytes()
    for command in (["nodes", "list", "--module", "contacts", "--entity-type", "contact"],
                    ["nodes", "get", node["node_uid"]]):
        result = runner.invoke(app, prefix + command)
        assert result.exit_code == 0, result.output
        assert json.loads(result.stdout)["status"] == "success"
        assert graph.read_bytes() == before
    result = runner.invoke(app, prefix + ["nodes", "get", "missing"])
    assert result.exit_code == 1 and json.loads(result.stderr)["error"]["code"] == "graph_node_not_found"
    result = runner.invoke(app, prefix + ["nodes", "list", "--status", "wrong"])
    assert result.exit_code == 1
    result = runner.invoke(app, prefix + ["sync"])
    assert result.exit_code == 0, result.output


def test_universal_adapter_multiple_types_and_failed_snapshot(root):
    class Session:
        def entities(self):
            return [Entity(kind, "same-local-uid", "created", "updated") for kind in ("item", "list")]

        def pending(self):
            return {}

        def acknowledge(self, revisions):
            pass

    class Adapter:
        module_key = "shopping"
        schema_version = 1
        entity_types = ("item", "list")

        @contextmanager
        def session(self, root):
            yield Session()

    synchronize(root, Adapter())
    nodes = all_nodes(root)
    assert len(nodes) == 2 and len({n["node_uid"] for n in nodes}) == 2
    synchronize(root, Adapter())
    assert all_nodes(root) == nodes

    class Broken(Adapter):
        @contextmanager
        def session(self, root):
            raise ProfileError("Corrupt source", "database_error")
            yield

    with pytest.raises(ProfileError, match="Corrupt"):
        synchronize(root, Broken())
    assert all_nodes(root) == nodes


def test_partial_graph_transaction_rolls_back_then_replays(root, monkeypatch):
    class Collision:
        hex = "forced-collision"

    with monkeypatch.context() as patch:
        patch.setattr("cerebro.core.graph.registry.uuid4", Collision)
        with pytest.raises(ProfileError, match="write committed"):
            with contacts._database(root) as db, db:
                db.execute("INSERT INTO contacts(name) VALUES ('One')")
                db.execute("INSERT INTO contacts(name) VALUES ('Two')")
    assert len(contacts.list_contacts(root)) == 2
    assert len(pending(root)) == 2 and all_nodes(root) == []
    sync_workspace(root)
    assert len(list_entities(root)) == 2 and not pending(root)


def test_same_external_uid_is_isolated_between_workspaces(root, tmp_path):
    other = tmp_path / "second"
    other.mkdir(mode=0o700)
    register_profile(other)
    install_module(other, "contacts")
    for workspace in (root, other):
        with contacts._database(workspace) as db, db:
            db.execute("INSERT INTO contacts(id,name,entity_uid) VALUES (1, 'Same', ?)", ("b" * 32,))
    first, = all_nodes(root)
    second, = all_nodes(other)
    assert first["entity_uid"] == second["entity_uid"] and first["node_uid"] != second["node_uid"]


def test_pending_delete_and_restore_reconcile_authoritative_state(root, monkeypatch):
    contact = contacts.create_contact(root, "Trash recovery")
    first, = all_nodes(root)
    def fail(*args):
        raise ProfileError("Graph offline", "injected")
    with monkeypatch.context() as patch:
        patch.setattr("cerebro.modules.graph_adapters.synchronize", fail)
        with pytest.raises(ProfileError, match="write committed"):
            contacts.change_trash_state(root, contact["id"], delete=True,
                                        expected=contacts.deletion_preview(root, contact["id"]))
    sync_workspace(root)
    assert all_nodes(root)[0]["status"] == "soft_deleted"
    with monkeypatch.context() as patch:
        patch.setattr("cerebro.modules.graph_adapters.synchronize", fail)
        with pytest.raises(ProfileError, match="write committed"):
            contacts.change_trash_state(root, contact["id"])
    sync_workspace(root)
    assert list_entities(root)[0]["node_uid"] == first["node_uid"]
    assert list_entities(root)[0]["deleted_at"] is None


def test_invalid_source_lifecycle_blocks_write_before_commit(root):
    contacts.create_contact(root, "Existing")
    with local_db(root) as db:
        db.execute("UPDATE contacts SET updated_at='' WHERE id=1")
    before = pending(root)
    with pytest.raises(ProfileError, match="Invalid authoritative entity identity") as error:
        contacts.create_contact(root, "Rejected")
    assert error.value.code == "recovery_initialization_failed"
    assert len(contacts.list_contacts(root)) == 1 and pending(root) == before
