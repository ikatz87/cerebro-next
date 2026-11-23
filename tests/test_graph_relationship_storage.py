"""Typed relationships use real private workspace SQLite databases."""

import os
import sqlite3
from uuid import uuid4

import pytest

from cerebro.core.graph.migrations import BUILTIN_TYPES, MIGRATIONS, SCHEMA_VERSION, check_integrity, migrate, utc_now
from cerebro.core.graph.registry import list_entities
from cerebro.core.graph.relationships import (
    create_relationship, create_type, delete_relationship, get_relationship, list_relationships,
    list_types, restore_relationship,
)
from cerebro.core.graph.storage import database, ensure_graph, read_status, upgrade_graph
from cerebro.core.modules import build_module_plan, execute_module_plan, install_module
from cerebro.core.profiles import ProfileError, register_profile, require_registration
from cerebro.modules.contacts import change_trash_state, create_contact, deletion_preview


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    root = tmp_path / "workspace"
    root.mkdir(mode=0o700)
    register_profile(root)
    install_module(root, "contacts")
    first = create_contact(root, "First")
    second = create_contact(root, "Second")
    nodes = list_entities(root)
    return root, first, second, nodes[0]["node_uid"], nodes[1]["node_uid"]


def test_type_registry_builtins_custom_and_conflicts(workspace):
    root, *_ = workspace
    types = list_types(root)
    assert {row["name"]: row["symmetric"] for row in types} == dict(BUILTIN_TYPES)
    assert all(row["builtin"] for row in types)
    before = (root / ".cerebro/graph.sqlite3").read_bytes()
    assert create_type(root, "MENTORS")["builtin"] is True
    assert (root / ".cerebro/graph.sqlite3").read_bytes() == before
    created = create_type(root, "CUSTOM_TYPE")
    assert created["directed"] and not created["builtin"]
    assert create_type(root, "CUSTOM_TYPE") == created
    with pytest.raises(ProfileError) as error:
        create_type(root, "CUSTOM_TYPE", symmetric=True)
    assert error.value.code == "relationship_type_conflict"
    for name in ("related_to", "BAD-TYPE", "", "A" * 65, "A' OR 1=1 --"):
        with pytest.raises(ProfileError) as error:
            create_type(root, name)
        assert error.value.code == "invalid_relationship_type"
    with pytest.raises(ProfileError):
        create_type(root, "INVALID_BOOL", symmetric=1)


def test_directed_idempotent_identity_and_multiple_types(workspace):
    root, _, _, source, target = workspace
    first = create_relationship(root, source, target, "TEACHES")
    assert first["source_node_uid"] == source and first["target_node_uid"] == target
    assert first["usable"] and first["status"] == "active"
    assert first["source"]["entity_type"] == "contact"
    before = (root / ".cerebro/graph.sqlite3").read_bytes()
    assert create_relationship(root, source, target, "TEACHES") == first
    assert (root / ".cerebro/graph.sqlite3").read_bytes() == before
    reverse = create_relationship(root, target, source, "TEACHES")
    another = create_relationship(root, source, target, "MENTORS")
    assert len({row["relationship_uid"] for row in (first, reverse, another)}) == 3
    assert get_relationship(root, first["relationship_uid"]) == first
    assert len(list_relationships(root, node_uid=target)) == 3
    assert len(list_relationships(root, relation_type="TEACHES")) == 2
    assert first["relationship_uid"] != another["relationship_uid"]
    assert read_status(root)["relationships"] == 3


def test_symmetric_canonical_identity_including_reverse(workspace):
    root, _, _, source, target = workspace
    first = create_relationship(root, source, target, "KNOWS")
    assert first["source_node_uid"] <= first["target_node_uid"]
    assert create_relationship(root, target, source, "KNOWS") == first
    assert len(list_relationships(root)) == 1
    create_type(root, "CUSTOM_SYMMETRIC", symmetric=True)
    custom = create_relationship(root, target, source, "CUSTOM_SYMMETRIC")
    assert create_relationship(root, source, target, "CUSTOM_SYMMETRIC") == custom
    with database(root, install=True) as (db, *_):
        with pytest.raises(sqlite3.IntegrityError, match="canonical"):
            db.execute("INSERT INTO graph_relationships VALUES (?, ?, ?, 'RELATED_TO', 'active', ?, ?, NULL)",
                       (uuid4().hex, max(source, target), min(source, target), utc_now(), utc_now()))


def test_relationship_soft_delete_restore_and_stale_confirmation(workspace):
    root, _, _, source, target = workspace
    first = create_relationship(root, source, target, "OWNS")
    deleted = delete_relationship(root, first["relationship_uid"], expected=first)
    assert deleted["status"] == "soft_deleted" and deleted["deleted_at"] and not deleted["usable"]
    assert list_relationships(root) == []
    assert list_relationships(root, include_inactive=True) == [deleted]
    assert get_relationship(root, first["relationship_uid"], include_inactive=True) == deleted
    with pytest.raises(ProfileError) as error:
        get_relationship(root, first["relationship_uid"])
    assert error.value.code == "inactive_relationship"
    assert delete_relationship(root, first["relationship_uid"]) == deleted
    with pytest.raises(ProfileError) as error:
        create_relationship(root, source, target, "OWNS")
    assert error.value.code == "relationship_deleted"
    with pytest.raises(ProfileError) as error:
        delete_relationship(root, first["relationship_uid"], expected=first)
    assert error.value.code == "relationship_changed"
    restored = restore_relationship(root, first["relationship_uid"])
    assert restored["relationship_uid"] == first["relationship_uid"]
    assert restored["created_at"] == first["created_at"]
    assert restored["deleted_at"] is None and restored["usable"]
    assert restore_relationship(root, first["relationship_uid"]) == restored
    assert len(list_relationships(root)) == 1


def test_entity_trash_restore_hides_preserved_relationship(workspace):
    root, first_contact, _, source, target = workspace
    first = create_relationship(root, source, target, "MENTORS")
    change_trash_state(root, first_contact["id"], delete=True,
                       expected=deletion_preview(root, first_contact["id"]))
    assert list_relationships(root) == []
    history, = list_relationships(root, include_inactive=True)
    assert history["status"] == "active" and not history["usable"]
    assert "soft_deleted" in (history["source"]["status"], history["target"]["status"])
    with pytest.raises(ProfileError) as error:
        create_relationship(root, source, target, "TEACHES")
    assert error.value.code == "inactive_graph_node"
    with pytest.raises(ProfileError):
        restore_relationship(root, first["relationship_uid"])
    change_trash_state(root, first_contact["id"])
    assert list_relationships(root) == [first]


def test_uninstall_reinstall_preserves_relationships(workspace):
    root, _, _, source, target = workspace
    first = create_relationship(root, source, target, "KNOWS")
    execute_module_plan(root, "contacts", build_module_plan(root, "contacts"))
    assert list_relationships(root) == []
    history, = list_relationships(root, include_inactive=True)
    assert history["relationship_uid"] == first["relationship_uid"] and not history["usable"]
    assert history["source"]["status"] == history["target"]["status"] == "unavailable"
    with pytest.raises(ProfileError) as error:
        create_relationship(root, source, target, "TEACHES")
    assert error.value.code == "module_unavailable"
    install_module(root, "contacts")
    assert list_relationships(root) == [first]


def test_relationship_foreign_keys_immutable_identity_and_lifecycle_constraints(workspace):
    root, _, _, source, target = workspace
    first = create_relationship(root, source, target, "USES")
    with database(root, install=True) as (db, *_):
        for column in ("relationship_uid", "source_node_uid", "target_node_uid", "relation_type", "created_at"):
            with pytest.raises(sqlite3.IntegrityError, match="immutable"):
                db.execute(f"UPDATE graph_relationships SET {column}='different'")
        with pytest.raises(sqlite3.IntegrityError, match="retained"):
            db.execute("DELETE FROM graph_relationships")
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            db.execute("UPDATE graph_relationship_types SET symmetric=1 WHERE name='USES'")
        with pytest.raises(sqlite3.IntegrityError, match="retained"):
            db.execute("DELETE FROM graph_relationship_types WHERE name='TEACHES'")
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE graph_relationships SET status='soft_deleted' WHERE relationship_uid=?",
                       (first["relationship_uid"],))
        for src, tgt, kind in (("missing", target, "USES"), (source, "missing", "USES"),
                               (source, target, "UNREGISTERED")):
            with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
                db.execute("INSERT INTO graph_relationships VALUES (?, ?, ?, ?, 'active', ?, ?, NULL)",
                           (uuid4().hex, src, tgt, kind, utc_now(), utc_now()))
        check_integrity(db)


def test_filters_pagination_and_invalid_endpoints(workspace):
    root, _, _, source, target = workspace
    for kind in ("TEACHES", "MENTORS", "KNOWS", "USES"):
        create_relationship(root, source, target, kind)
    whole = list_relationships(root)
    assert list_relationships(root, limit=2) == whole[:2]
    assert list_relationships(root, limit=2, offset=2) == whole[2:]
    assert list_relationships(root, offset=100) == []
    for limit, offset in ((0, 0), (501, 0), (True, 0), (1, -1), (1, 2**63)):
        with pytest.raises(ProfileError) as error:
            list_relationships(root, limit=limit, offset=offset)
        assert error.value.code == "invalid_pagination"
    with pytest.raises(ProfileError) as error:
        create_relationship(root, "missing", target, "USES")
    assert error.value.code == "graph_node_not_found"
    with pytest.raises(ProfileError) as error:
        create_relationship(root, source, target, "UNREGISTERED")
    assert error.value.code == "relationship_type_not_found"
    with pytest.raises(ProfileError):
        get_relationship(root, "missing")
    with pytest.raises(ProfileError):
        list_relationships(root, node_uid="missing")


@pytest.mark.parametrize("previous_version", [1, 2, 3])
def test_upgrade_known_graph_preserves_identity_and_is_repeat_safe(tmp_path, previous_version):
    root = tmp_path / "old"
    root.mkdir(mode=0o700)
    register_profile(root)
    registration = require_registration(root)
    graph = root / ".cerebro/graph.sqlite3"
    graph.touch(mode=0o600)
    database_id, node_uid = str(uuid4()), uuid4().hex
    relationship_uid = uuid4().hex
    original_edge = (relationship_uid, node_uid, node_uid, "LEGACY_TYPE", "soft_deleted",
                     "created", "updated", "deleted")
    with sqlite3.connect(graph) as db:
        def initialize(connection):
            connection.execute("INSERT INTO graph_meta VALUES (1, ?, ?, ?, ?, ?)",
                               (database_id, registration["profile_id"], str(root), os.getuid(), "original"))
            connection.execute("INSERT INTO graph_modules VALUES ('fixture', 1, 'installed', 'old', 'old')")
            connection.execute("INSERT INTO graph_nodes VALUES (?, 'fixture', 'item', 'stable', "
                               "'active', NULL, 'created', 'updated', NULL)", (node_uid,))
        migrate(db, migrations=MIGRATIONS[:previous_version], initialize=initialize)
        if previous_version == 3:
            db.execute("INSERT INTO graph_relationship_types VALUES ('LEGACY_TYPE', 0, 0, 'original')")
            db.execute("INSERT INTO graph_relationships VALUES (?, ?, ?, ?, ?, ?, ?, ?)", original_edge)
    upgrade_graph(root)
    assert read_status(root)["schema_version"] == SCHEMA_VERSION
    assert read_status(root)["database_id"] == database_id
    with database(root) as (db, *_):
        assert db.execute("SELECT node_id, entity_uid FROM graph_nodes").fetchone()[:] == (node_uid, "stable")
        assert [row[0] for row in db.execute("SELECT checksum FROM schema_migrations ORDER BY version")] == [
            migration.checksum for migration in MIGRATIONS
        ]
        if previous_version == 3:
            assert tuple(db.execute("SELECT * FROM graph_relationships").fetchone()) == original_edge
            assert tuple(db.execute("SELECT * FROM graph_relationship_types WHERE name='LEGACY_TYPE'").fetchone()) == (
                "LEGACY_TYPE", 0, 0, "original", None,
            )
        check_integrity(db)
    before = graph.read_bytes()
    upgrade_graph(root)
    assert graph.read_bytes() == before
    assert len(list_types(root)) == (11 if previous_version == 3 else 10)


def test_upgrade_rolls_back_all_new_objects_on_failure(tmp_path):
    root = tmp_path / "old"
    root.mkdir(mode=0o700)
    register_profile(root)
    ensure_graph(root, "fixture", 1)
    db = sqlite3.connect(":memory:")
    migrate(db, migrations=MIGRATIONS[:2])
    def fail(_):
        raise ProfileError("Injected final validation", "injected")
    with pytest.raises(ProfileError, match="Injected"):
        migrate(db, validate=fail)
    assert db.execute("PRAGMA user_version").fetchone()[0] == 2
    assert db.execute("SELECT name FROM sqlite_schema WHERE name='graph_relationships'").fetchone() is None
    db.close()


def test_cross_workspace_node_uid_is_not_an_endpoint(workspace, tmp_path):
    root, _, _, source, target = workspace
    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    register_profile(other)
    install_module(other, "contacts")
    create_contact(other, "Other")
    foreign = list_entities(other)[0]["node_uid"]
    with pytest.raises(ProfileError) as error:
        create_relationship(root, source, foreign, "RELATED_TO")
    assert error.value.code == "graph_node_not_found"
    assert list_relationships(root) == list_relationships(other) == []
    create_relationship(root, source, target, "RELATED_TO")
    assert list_relationships(other) == []


@pytest.mark.parametrize("damage", ["schema", "ledger", "corrupt"])
def test_damaged_relationship_storage_is_never_reinitialized(workspace, damage):
    root, _, _, source, target = workspace
    path = root / ".cerebro/graph.sqlite3"
    if damage == "corrupt":
        path.write_bytes(b"not a database")
    else:
        with sqlite3.connect(path) as db:
            if damage == "schema":
                db.execute("CREATE TABLE unexpected(id INTEGER)")
            else:
                db.execute("UPDATE schema_migrations SET checksum='unknown' WHERE version=3")
    before = path.read_bytes()
    for operation in (lambda: list_types(root), lambda: create_relationship(root, source, target, "USES")):
        with pytest.raises(ProfileError):
            operation()
        assert path.read_bytes() == before
