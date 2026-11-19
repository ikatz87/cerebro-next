"""Maintenance diagnostics inspect damaged disposable databases without writes."""

from contextlib import contextmanager
import json
import sqlite3

import pytest

from cerebro.core.graph.integrity import check_graph
from cerebro.core.graph.migrations import IDENTITY_SQL, RELATIONSHIP_SCHEMA
from cerebro.core.graph.protocol import Entity
from cerebro.core.graph.reconcile import reconcile
from cerebro.core.graph.repair import repair
from cerebro.core.graph.storage import ensure_graph
from cerebro.modules import contacts
from cerebro.modules.graph_adapters import ContactsAdapter, module_adapters
from test_graph_entities import root as root
from test_graph_foundation import snapshot
from test_graph_traversal import graph as graph, link


def codes(report):
    return {issue["code"] for issue in report["issues"]}


def raw_graph(root):
    return sqlite3.connect(root / ".cerebro/graph.sqlite3")


def diagnostic(root, **kwargs):
    return check_graph(root, adapters=module_adapters(), **kwargs)


def test_healthy_check_and_repeated_reconciliation_are_read_only(root):
    contacts.create_contact(root, "Stable")
    saved = snapshot(root)
    report = diagnostic(root)
    assert report["integrity"] == "ok" and report["issues_found"] == 0
    assert report["inspected"]["nodes"] == report["inspected"]["module_entities"] == 1
    first = reconcile(root, adapters=module_adapters())
    assert first == reconcile(root, adapters=module_adapters())
    assert first["mode"] == "read_only"
    assert snapshot(root) == saved


@pytest.mark.parametrize("table", ["graph_nodes", "graph_relationships", "graph_relationship_types", "graph_modules"])
def test_missing_graph_tables_are_diagnosed_without_initialization(graph, table):
    with raw_graph(graph) as db:
        db.execute(f"DROP TABLE {table}")
    saved = snapshot(graph)
    report = check_graph(graph, available_modules={"fixture"})
    assert report["integrity"] == "error"
    assert "MISSING_GRAPH_TABLE" in codes(report)
    assert any(issue.get("table") == table for issue in report["issues"])
    assert snapshot(graph) == saved


def test_unsupported_schema_is_not_upgraded(graph):
    with raw_graph(graph) as db:
        db.execute("PRAGMA user_version=999")
    saved = snapshot(graph)
    report = check_graph(graph, available_modules={"fixture"})
    assert report["checks"]["schema"] == "error"
    assert "UNSUPPORTED_GRAPH_SCHEMA" in codes(report)
    assert snapshot(graph) == saved


def test_sqlite_corruption_is_reported_without_reset(graph):
    path = graph / ".cerebro/graph.sqlite3"
    path.write_bytes(b"deliberately invalid SQLite")
    saved = snapshot(graph)
    report = check_graph(graph)
    assert report["integrity"] == "error" and report["checks"]["sqlite"] == "error"
    assert snapshot(graph) == saved


@pytest.mark.parametrize("damage,expected", [
    ("endpoint", "BROKEN_RELATIONSHIP_REFERENCE"),
    ("type", "INVALID_RELATIONSHIP_TYPE_REFERENCE"),
    ("node_state", "INVALID_NODE_LIFECYCLE"),
    ("relationship_state", "INVALID_RELATIONSHIP_LIFECYCLE"),
    ("registration", "MISSING_MODULE_REGISTRATION"),
    ("identity", "INVALID_NODE_REFERENCE"),
])
def test_semantic_damage_has_specific_stable_codes(graph, damage, expected):
    link(graph, 0, 1)
    with raw_graph(graph) as db:
        db.execute("PRAGMA ignore_check_constraints=ON")
        if damage == "endpoint":
            db.execute("DROP TRIGGER graph_relationship_identity")
            db.execute("UPDATE graph_relationships SET target_node_uid='missing'")
        elif damage == "type":
            db.execute("DROP TRIGGER graph_relationship_identity")
            db.execute("UPDATE graph_relationships SET relation_type='MISSING'")
        elif damage == "node_state":
            db.execute("UPDATE graph_nodes SET status='broken' WHERE node_id='0'")
        elif damage == "relationship_state":
            db.execute("UPDATE graph_relationships SET status='broken'")
        elif damage == "registration":
            db.execute("DELETE FROM graph_modules")
        else:
            db.execute("DROP TRIGGER graph_node_identity")
            db.execute("UPDATE graph_nodes SET entity_uid='' WHERE node_id='0'")
    saved = snapshot(graph)
    report = check_graph(graph, available_modules={"fixture"})
    assert report["integrity"] == "error" and expected in codes(report)
    assert snapshot(graph) == saved


@pytest.mark.parametrize("table,code", [("graph_nodes", "DUPLICATE_LOGICAL_ENTITY"),
                                        ("graph_relationships", "DUPLICATE_ACTIVE_RELATIONSHIP")])
def test_duplicate_detection_survives_weakened_schema(graph, table, code):
    link(graph, 0, 1)
    with raw_graph(graph) as db:
        # Deliberately remove constraints only in this disposable corrupted database.
        db.execute(f"CREATE TABLE replacement AS SELECT * FROM {table}")
        db.execute(f"DROP TABLE {table}")
        db.execute(f"ALTER TABLE replacement RENAME TO {table}")
        if table == "graph_nodes":
            db.execute("INSERT INTO graph_nodes SELECT 'duplicate', owner_module, entity_type, entity_uid, "
                       "status, label_cache, created_at, updated_at, deleted_at FROM graph_nodes WHERE node_id='0'")
        else:
            db.execute("INSERT INTO graph_relationships SELECT 'duplicate', source_node_uid, target_node_uid, "
                       "relation_type, status, created_at, updated_at, deleted_at FROM graph_relationships")
    report = check_graph(graph, available_modules={"fixture"})
    assert report["checks"]["schema"] == "error" and code in codes(report)


def test_unavailable_module_is_warning_not_database_corruption(root):
    contacts.create_contact(root, "Retained")
    saved = snapshot(root)
    report = diagnostic(root, available_modules=set())
    assert report["integrity"] == "warning"
    assert report["checks"]["sqlite"] == report["checks"]["schema"] == "ok"
    assert "MODULE_UNAVAILABLE" in codes(report)
    assert snapshot(root) == saved


def test_unavailable_module_database_does_not_look_like_empty_snapshot(root):
    contacts.create_contact(root, "Retained")
    path = root / ".cerebro/contacts/contacts.sqlite3"
    path.rename(path.with_suffix(".preserved"))
    saved = snapshot(root)
    report = diagnostic(root, available_modules={"contacts"})
    assert "MODULE_CONSISTENCY_UNVERIFIABLE" in codes(report)
    assert "MISSING_AUTHORITATIVE_ENTITY" not in codes(report)
    assert snapshot(root) == saved


def test_pending_events_and_missing_registration_are_identified(root):
    with sqlite3.connect(root / ".cerebro/contacts/contacts.sqlite3") as db:
        db.execute("INSERT INTO contacts(name) VALUES ('Interrupted')")
    saved = snapshot(root)
    report = reconcile(root, adapters=module_adapters())
    assert {"MISSING_GRAPH_NODE", "PENDING_SYNC_EVENTS"} <= codes(report)
    assert report["inspected"]["pending_events"] == 1
    assert snapshot(root) == saved


def test_read_only_adapter_never_uses_writable_session(root, monkeypatch):
    def fail(*args):
        raise AssertionError("Writable session used for a diagnostic")
    monkeypatch.setattr(ContactsAdapter, "session", fail)
    assert diagnostic(root)["integrity"] == "ok"
    assert reconcile(root, adapters=module_adapters())["integrity"] == "ok"


class SnapshotAdapter:
    """Schema-independent protocol example; test domain identities stay opaque."""

    module_key = "fixture"
    schema_version = 1
    entity_types = ("item",)

    def __init__(self, entities):
        self.snapshot = entities

    @contextmanager
    def read_session(self, root):
        yield self

    session = read_session

    def entities(self):
        return iter(self.snapshot)

    def pending(self):
        return {}

    def acknowledge(self, revisions):
        assert not revisions


def test_multiple_module_snapshots_are_compared_in_batches(root):
    contacts.create_contact(root, "Contact")
    ensure_graph(root, "fixture", 1)
    adapter = SnapshotAdapter([Entity("item", "opaque/key:α", "created", "updated")])
    report = reconcile(root, adapters={**module_adapters(), "fixture": adapter},
                       available_modules={"contacts", "fixture"})
    assert report["inspected"]["module_entities"] == 2
    issues = [issue for issue in report["issues"] if issue["code"] == "MISSING_GRAPH_NODE"]
    assert len(issues) == 1 and issues[0]["module"] == "fixture"
    assert issues[0]["entity_uid"] == "opaque/key:α"


def test_duplicate_authoritative_snapshot_fails_instead_of_hiding_data(graph):
    entity = Entity("item", "duplicate", "t", "t")
    adapter = SnapshotAdapter([entity, entity])
    saved = snapshot(graph)
    report = reconcile(graph, adapters={"fixture": adapter}, available_modules={"fixture"})
    assert report["integrity"] == "error" and "INVALID_MODULE_SNAPSHOT" in codes(report)
    assert "MISSING_AUTHORITATIVE_ENTITY" not in codes(report)
    assert snapshot(graph) == saved


@pytest.mark.parametrize("module_name", [None, "", "bad/module"])
def test_invalid_module_registration_identity_is_a_structured_error(root, module_name):
    with raw_graph(root) as db:
        db.execute("INSERT INTO graph_modules VALUES (?, 1, 'installed', 't', 't')", (module_name,))
    saved = snapshot(root)
    for operation in (check_graph, reconcile, repair):
        options = {"apply": True} if operation is repair else {}
        report = operation(root, adapters=module_adapters(), **options)
        assert report["integrity"] == "error" and "INVALID_MODULE_REGISTRATION" in codes(report)
    assert snapshot(root) == saved


def test_adapter_registration_key_mismatch_fails_before_comparison(root):
    adapter = SnapshotAdapter([Entity("item", "foreign-identity", "t", "t")])
    saved = snapshot(root)
    report = reconcile(root, adapters={"contacts": adapter}, available_modules={"contacts"})
    assert report["integrity"] == "error" and "INVALID_MODULE_SNAPSHOT" in codes(report)
    assert "MISSING_GRAPH_NODE" not in codes(report)
    assert snapshot(root) == saved


def test_binary_identity_damage_still_produces_machine_readable_diagnostics(graph):
    with raw_graph(graph) as db:
        db.execute("DROP TRIGGER graph_node_identity")
        db.execute("UPDATE graph_nodes SET entity_uid=? WHERE node_id='0'", (b"\x00\xff",))
        db.execute(IDENTITY_SQL)
    saved = snapshot(graph)
    report = check_graph(graph, available_modules={"fixture"})
    assert report["integrity"] == "error" and "INVALID_NODE_REFERENCE" in codes(report)
    assert json.loads(json.dumps(report))["integrity"] == "error"
    assert snapshot(graph) == saved


@pytest.mark.parametrize("status", ["soft_deleted", "unavailable"])
@pytest.mark.parametrize("tombstone", [b"invalid-tombstone", ""])
def test_inactive_node_tombstone_must_be_nonempty_text(graph, status, tombstone):
    with raw_graph(graph) as db:
        db.execute("UPDATE graph_nodes SET status=?, deleted_at=? WHERE node_id='0'", (status, tombstone))
    saved = snapshot(graph)
    report = check_graph(graph, available_modules={"fixture"})
    assert report["integrity"] == "error" and "INVALID_NODE_LIFECYCLE" in codes(report)
    assert snapshot(graph) == saved


@pytest.mark.parametrize("field", ["created_at", "updated_at", "deleted_at"])
@pytest.mark.parametrize("timestamp", [b"invalid-timestamp", ""])
def test_relationship_timestamps_must_be_nonempty_text(graph, field, timestamp):
    link(graph, 0, 1)
    with raw_graph(graph) as db:
        db.execute("DROP TRIGGER graph_relationship_identity")
        if field == "deleted_at":
            db.execute("UPDATE graph_relationships SET status='soft_deleted', deleted_at=?", (timestamp,))
        else:
            db.execute(f"UPDATE graph_relationships SET {field}=?", (timestamp,))
        db.execute(RELATIONSHIP_SCHEMA["graph_relationship_identity"])
    saved = snapshot(graph)
    report = check_graph(graph, available_modules={"fixture"})
    assert report["integrity"] == "error" and "INVALID_RELATIONSHIP_LIFECYCLE" in codes(report)
    assert json.loads(json.dumps(report))["integrity"] == "error"
    assert snapshot(graph) == saved


def test_duplicate_relationship_uid_across_distinct_endpoints_is_detected(graph):
    link(graph, 0, 1)
    with raw_graph(graph) as db:
        db.execute("CREATE TABLE replacement AS SELECT * FROM graph_relationships")
        db.execute("DROP TABLE graph_relationships")
        db.execute("ALTER TABLE replacement RENAME TO graph_relationships")
        db.execute("INSERT INTO graph_relationships SELECT relationship_uid, '2', '3', relation_type, "
                   "status, created_at, updated_at, deleted_at FROM graph_relationships")
    report = check_graph(graph, available_modules={"fixture"})
    assert report["integrity"] == "error" and "DUPLICATE_RELATIONSHIP_IDENTITY" in codes(report)
    assert "DUPLICATE_ACTIVE_RELATIONSHIP" not in codes(report)


def test_module_output_is_capped_without_changing_total_count(root):
    ensure_graph(root, "alpha", 1)
    ensure_graph(root, "beta", 1)
    saved = snapshot(root)
    report = diagnostic(root, limit=1)
    assert len(report["modules"]) == 1
    assert report["modules_count"] == 3 and report["modules_truncated"]
    assert snapshot(root) == saved


def test_diagnostic_output_is_bounded_but_total_is_exact(graph):
    with raw_graph(graph) as db:
        db.execute("UPDATE graph_nodes SET status='soft_deleted', deleted_at=NULL")
    report = check_graph(graph, available_modules={"fixture"}, limit=2)
    assert len(report["issues"]) == 2 and report["issues_truncated"]
    assert report["issues_found"] >= 8


@pytest.mark.parametrize("limit", [0, -1, 1001, True])
def test_diagnostic_issue_limit_is_validated(graph, limit):
    with pytest.raises(ValueError):
        check_graph(graph, limit=limit)
