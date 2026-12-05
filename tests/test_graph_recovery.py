"""Recover interrupted deliveries with backups, retained identities and retries."""

from contextlib import contextmanager
import sqlite3

import pytest

from cerebro.core.graph.reconcile import reconcile
from cerebro.core.graph.registry import list_entities
from cerebro.core.graph.relationships import create_relationship, get_relationship
from cerebro.core.graph.repair import repair
from cerebro.core.graph.protocol import Entity
from cerebro.core.graph.storage import ensure_graph
from cerebro.core.modules import build_module_plan, execute_module_plan, install_module
from cerebro.core.profiles import ProfileError, register_profile
from cerebro.modules import contacts
from cerebro.modules.graph_adapters import ContactsAdapter, ContactsSession, module_adapters
from test_graph_entities import root as root
from test_graph_foundation import snapshot
from test_graph_integrity import SnapshotAdapter, codes, raw_graph


def recover(root, **kwargs):
    return repair(root, adapters=module_adapters(), **kwargs)


def nodes(root):
    return list_entities(root, status=None)


def contact_db(root):
    return sqlite3.connect(root / ".cerebro/contacts/contacts.sqlite3")


def pending(root):
    with contact_db(root) as db:
        return dict(db.execute("SELECT entity_uid, revision FROM graph_outbox"))


def interrupted_create(root, monkeypatch, *, after_commit=False):
    def fail(*args, **kwargs):
        raise ProfileError("Injected Graph delivery interruption", "injected")
    with monkeypatch.context() as patch:
        if after_commit:
            patch.setattr(ContactsSession, "acknowledge", fail)
        else:
            patch.setattr("cerebro.modules.graph_adapters.synchronize", fail)
        with pytest.raises(ProfileError) as error:
            contacts.create_contact(root, "Committed domain record")
        assert error.value.code == "mutation_partial_commit"
        assert error.value.details["original_code"] == "graph_sync_pending"
        assert error.value.details["recovery_published"] is True


def test_dry_run_is_byte_read_only_and_reports_no_applied_changes(root, monkeypatch):
    interrupted_create(root, monkeypatch)
    saved = snapshot(root)
    report = recover(root)
    assert report["mode"] == "dry_run" and not report["applied"]
    assert snapshot(root) == saved
    assert pending(root) and nodes(root) == []


@pytest.mark.parametrize("after_commit", [False, True])
def test_safe_missing_registration_repair_and_duplicate_delivery_retry(root, monkeypatch, after_commit):
    interrupted_create(root, monkeypatch, after_commit=after_commit)
    before = nodes(root)
    authoritative_uid, = pending(root)
    report = recover(root, apply=True)
    assert report["mode"] == "apply" and report["applied"]
    assert len(nodes(root)) == 1 and nodes(root)[0]["entity_uid"] == authoritative_uid
    assert not pending(root)
    if before:
        assert nodes(root) == before
    saved = snapshot(root)
    second = recover(root, apply=True)
    assert not second["applied"] and snapshot(root) == saved


def test_repair_creates_private_verified_backups_before_writes(root, monkeypatch):
    interrupted_create(root, monkeypatch)
    before_pending = pending(root)
    report = recover(root, apply=True)
    assert report["backups"]
    backups = [path for path in (root / ".cerebro").glob("*.sqlite3") if "before" in path.name]
    assert len(backups) >= 2
    counts = []
    for path in backups:
        assert path.stat().st_mode & 0o777 == 0o600
        with sqlite3.connect(path) as db:
            assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert not db.execute("PRAGMA foreign_key_check").fetchall()
            tables = {row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
            if "graph_nodes" in tables:
                counts.append(db.execute("SELECT count(*) FROM graph_nodes").fetchone()[0])
            if "graph_outbox" in tables:
                assert dict(db.execute("SELECT * FROM graph_outbox")) == before_pending
    assert counts == [0]


def test_lifecycle_correction_preserves_node_and_relationship_uids(root, monkeypatch):
    first = contacts.create_contact(root, "One")
    contacts.create_contact(root, "Two")
    originals = nodes(root)
    edge = create_relationship(root, originals[0]["node_uid"], originals[1]["node_uid"], "KNOWS")
    with monkeypatch.context() as patch:
        def fail(*args, **kwargs):
            raise ProfileError("Injected", "injected")
        patch.setattr("cerebro.modules.graph_adapters.synchronize", fail)
        with pytest.raises(ProfileError):
            contacts.change_trash_state(root, first["id"], delete=True,
                                        expected=contacts.deletion_preview(root, first["id"]))
    report = reconcile(root, adapters=module_adapters())
    assert "LIFECYCLE_MISMATCH" in codes(report)
    recover(root, apply=True)
    after = nodes(root)
    assert {node["node_uid"] for node in after} == {node["node_uid"] for node in originals}
    assert len(list_entities(root)) == 1
    assert get_relationship(root, edge["relationship_uid"], include_inactive=True)["relationship_uid"] == edge["relationship_uid"]
    contacts.change_trash_state(root, first["id"])
    recover(root, apply=True)
    assert len(list_entities(root)) == 2
    assert get_relationship(root, edge["relationship_uid"])["usable"]


def test_missing_authoritative_entity_is_manual_and_never_deleted_or_hidden(root):
    contacts.create_contact(root, "Missing outside Cerebro")
    original = nodes(root)
    with contact_db(root) as db:
        db.execute("DELETE FROM contacts")
    before_graph = (root / ".cerebro/graph.sqlite3").read_bytes()
    report = recover(root, apply=True)
    assert report["skipped"] and "MISSING_AUTHORITATIVE_ENTITY" in codes(reconcile(root, adapters=module_adapters()))
    assert nodes(root) == original
    assert (root / ".cerebro/graph.sqlite3").read_bytes() == before_graph
    assert pending(root)


def test_conflicting_creation_identity_is_not_silently_overwritten(root):
    contacts.create_contact(root, "Conflict")
    with raw_graph(root) as db:
        db.execute("UPDATE graph_nodes SET created_at='conflicting-created-at'")
    saved = snapshot(root)
    report = recover(root, apply=True)
    assert report["integrity"] == "error" and not report["applied"]
    assert "ENTITY_IDENTITY_CONFLICT" in codes(reconcile(root, adapters=module_adapters()))
    assert snapshot(root) == saved


def test_arbitrary_schema_damage_is_not_repaired(root):
    with raw_graph(root) as db:
        db.execute("DROP TABLE graph_relationships")
    saved = snapshot(root)
    report = recover(root, apply=True)
    assert report["integrity"] == "error" and not report["applied"]
    assert snapshot(root) == saved


def test_interrupted_repair_after_graph_commit_can_replay_same_uid(root, monkeypatch):
    interrupted_create(root, monkeypatch)
    def fail(*args, **kwargs):
        raise ProfileError("Injected acknowledgement interruption", "injected")
    with monkeypatch.context() as patch:
        patch.setattr(ContactsSession, "acknowledge", fail)
        report = recover(root, apply=True)
    assert report["skipped"]
    assert pending(root)
    saved_nodes = nodes(root)
    assert len(saved_nodes) == 1
    recover(root, apply=True)
    assert nodes(root) == saved_nodes and not pending(root)


def test_failed_module_commit_does_not_claim_pending_events_were_acknowledged(root, monkeypatch):
    interrupted_create(root, monkeypatch)
    original_session = ContactsAdapter.session
    @contextmanager
    def interrupted_session(self, selected_root):
        with original_session(self, selected_root) as session:
            yield session
            raise sqlite3.OperationalError("Injected interruption before module commit")
    with monkeypatch.context() as patch:
        patch.setattr(ContactsAdapter, "session", interrupted_session)
        report = recover(root, apply=True)
    assert report["integrity"] == "error" and pending(root)
    assert not any(action["action"] == "replay_pending" for action in report["applied"])
    assert len(nodes(root)) == 1
    recover(root, apply=True)
    assert not pending(root) and len(nodes(root)) == 1


def test_module_backup_failure_prevents_module_and_graph_writes(root, monkeypatch):
    interrupted_create(root, monkeypatch)
    before_graph = (root / ".cerebro/graph.sqlite3").read_bytes()
    before_module = (root / ".cerebro/contacts/contacts.sqlite3").read_bytes()
    def fail(*args, **kwargs):
        raise ProfileError("Injected backup failure", "graph_backup_failed")
    with monkeypatch.context() as patch:
        patch.setattr(ContactsSession, "backup", fail)
        report = recover(root, apply=True)
    assert report["integrity"] == "error" and not report["applied"]
    assert (root / ".cerebro/graph.sqlite3").read_bytes() == before_graph
    assert (root / ".cerebro/contacts/contacts.sqlite3").read_bytes() == before_module


def test_partial_module_failure_does_not_undo_other_committed_recovery(root, monkeypatch):
    interrupted_create(root, monkeypatch)
    ensure_graph(root, "fixture", 1)
    class FailingAdapter(SnapshotAdapter):
        reads = 0
        @contextmanager
        def read_session(self, root):
            self.reads += 1
            if self.reads == 2:
                raise ProfileError("Injected fixture module failure", "fixture_unreadable")
            yield self
    entity = Entity("item", "opaque/key:α", "t", "t")
    adapters = {**module_adapters(), "fixture": FailingAdapter([entity])}
    report = repair(root, apply=True, adapters=adapters, available_modules={"contacts", "fixture"})
    assert report["integrity"] == "error" and report["skipped"]
    assert any(action["module"] == "contacts" for action in report["applied"])
    assert not pending(root)
    original_contact_node, = nodes(root)
    adapters["fixture"] = SnapshotAdapter([entity])
    repair(root, apply=True, adapters=adapters, available_modules={"contacts", "fixture"})
    with raw_graph(root) as db:
        assert db.execute("SELECT count(*) FROM graph_nodes").fetchone()[0] == 2
        assert db.execute("SELECT node_id FROM graph_nodes WHERE owner_module='contacts'").fetchone()[0] == original_contact_node["node_uid"]


def test_report_caps_do_not_limit_execution_or_hide_actual_action_counts(root, monkeypatch):
    interrupted_create(root, monkeypatch)
    class PendingAdapter(SnapshotAdapter):
        def pending(self):
            return {self.snapshot[0].entity_uid: "pending-revision"}
    adapters = module_adapters()
    for module in ("alpha", "beta"):
        ensure_graph(root, module, 1)
        adapter = PendingAdapter([Entity("item", f"{module}-uid", "t", "t")])
        adapter.module_key = module
        adapters[module] = adapter
    report = repair(root, apply=True, adapters=adapters,
                    available_modules={"contacts", "alpha", "beta"}, limit=1)
    expected_counts = {"actions": 3, "applied": 4, "skipped": 2, "backups": 2}
    for field, expected in expected_counts.items():
        assert len(report[field]) == 1
        assert report[f"{field}_count"] == expected
        assert report[f"{field}_truncated"]
    assert not pending(root)
    with raw_graph(root) as db:
        assert db.execute("SELECT owner_module, count(*) FROM graph_nodes GROUP BY owner_module "
                          "ORDER BY owner_module").fetchall() == [("alpha", 1), ("beta", 1), ("contacts", 1)]


def test_module_uninstall_reinstall_preserves_source_trash_and_edges(root):
    contact = contacts.create_contact(root, "Deleted but preserved")
    contacts.create_contact(root, "Peer")
    originals = nodes(root)
    edge = create_relationship(root, originals[0]["node_uid"], originals[1]["node_uid"], "KNOWS")
    contacts.change_trash_state(root, contact["id"], delete=True,
                                expected=contacts.deletion_preview(root, contact["id"]))
    deleted_nodes = nodes(root)
    execute_module_plan(root, "contacts", build_module_plan(root, "contacts"))
    assert not list_entities(root)
    assert all(node["status"] == "unavailable" for node in nodes(root))
    assert "MODULE_UNAVAILABLE" in codes(reconcile(root, adapters=module_adapters()))
    recover(root, apply=True)
    install_module(root, "contacts")
    assert nodes(root) == deleted_nodes
    assert get_relationship(root, edge["relationship_uid"], include_inactive=True)["relationship_uid"] == edge["relationship_uid"]


def test_repair_workspace_isolation(root, tmp_path, monkeypatch):
    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    register_profile(other)
    install_module(other, "contacts")
    contacts.create_contact(other, "Untouched")
    saved = snapshot(other)
    interrupted_create(root, monkeypatch)
    recover(root, apply=True)
    assert snapshot(other) == saved


def test_legacy_adapter_without_read_only_session_is_not_executed(root):
    class LegacyAdapter(SnapshotAdapter):
        read_session = None
        def session(self, root):
            raise AssertionError("Diagnostics must not enter a writable legacy adapter")
    adapter = LegacyAdapter([])
    report = reconcile(root, adapters={"contacts": adapter})
    assert "MODULE_CONSISTENCY_UNVERIFIABLE" in codes(report)


def test_sync_refuses_reused_uid_without_changing_node_or_acknowledging(root):
    from cerebro.core.graph.registry import synchronize
    contacts.create_contact(root, "Original identity")
    original = nodes(root)
    with contact_db(root) as db:
        db.execute("UPDATE contacts SET created_at='reused-identity'")
    deliveries = pending(root)
    with pytest.raises(ProfileError) as error:
        synchronize(root, ContactsAdapter())
    assert error.value.code == "graph_entity_identity_conflict"
    assert nodes(root) == original
    assert pending(root) == deliveries


def test_composite_delivery_key_repair_preserves_orphan_events(root):
    from cerebro.core.graph.registry import synchronize
    class CompositeAdapter(SnapshotAdapter):
        def delivery_key(self, entity):
            return f"{entity.entity_type}:{entity.entity_uid}"

        def pending(self):
            return self.deliveries.copy()

        def acknowledge(self, revisions):
            for key, revision in revisions.items():
                if self.deliveries.get(key) == revision:
                    del self.deliveries[key]

        def backup(self, directory_fd):
            # No module DB writes here: this synthetic session owns only memory.
            return "synthetic-backup"

    adapter = CompositeAdapter([Entity("item", "opaque-uid", "t", "t")])
    adapter.deliveries = {"item:opaque-uid": "revision", "item:missing": "orphan"}
    report = repair(root, apply=True, adapters={"fixture": adapter, **module_adapters()},
                    available_modules={"contacts", "fixture"})
    assert report["applied"]
    assert adapter.deliveries == {"item:missing": "orphan"}
    synchronize(root, adapter)
    assert adapter.deliveries == {"item:missing": "orphan"}
