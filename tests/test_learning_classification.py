"""Learning-owned classification through the CLI and retained SQLite storage."""

from concurrent.futures import ThreadPoolExecutor
import sqlite3
from threading import Barrier
from uuid import uuid4

import pytest
from cli_terminal import local_terminal
from typer.testing import CliRunner

from cerebro.core.main_router import app
from cerebro.module_sdk import Graph, ModuleError
from cerebro.modules.learning import areas, classification, concepts, migrations, storage
from test_learning_areas import error, install, snapshot, success


def run(root, group, operation, *args):
    args = ["learning", "-d", str(root), group, operation, *args]
    if operation in {"remove-area", "remove-concept"}:
        with local_terminal("yes"):
            return CliRunner().invoke(app, args)
    return CliRunner().invoke(app, args, input="")


def command(root, group, operation, *args):
    return success(run(root, group, operation, *args), operation)


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    workspace = tmp_path / "learning"
    workspace.mkdir(mode=0o700)
    install(workspace)
    return workspace


def test_upgrade_from_v4_preserves_existing_tables_and_identities(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    root = tmp_path / "legacy"
    root.mkdir(mode=0o700)
    prior = migrations.MIGRATIONS[:4]
    assert prior[-1].checksum == "73b5f0437a27fec52eac2ff5fa48ae981a701f193c419f80b2d320191404f583"
    request_id = str(uuid4())
    with monkeypatch.context() as patched:
        patched.setattr(storage, "SCHEMA_VERSION", 4)
        patched.setattr(storage, "validate_history", lambda db: migrations.validate_history(db, prior))
        patched.setattr(storage, "migrate", lambda db, **kwargs: migrations.migrate(db, migrations=prior, **kwargs))
        assert install(root)["schema_upgrade"] == {"from": 0, "to": 4, "applied": True}
        concept = concepts.create_concept(root, "Existing", source_kind="imported", request_id=request_id)
        concepts.verify_concept(root, concept["id"], expected_revision=1, verifier="Test")
        verified = concepts.show_concept(root, concept["id"])
        removed = concepts.create_concept(root, "Retained")
        concepts.change_concept(root, removed["id"], operation="delete")
        parent = areas.create_area(root, "Parent")
        area = areas.create_area(root, "Child", parent_id=parent["id"])
        with storage.transaction(root, write=True) as (db, _):
            db.execute("UPDATE knowledge_areas SET deleted_at=? WHERE id=?", (migrations.utc_now(), area["id"]))
        reference = f"learning:concept:{concept['id']}"
        node = Graph(root).resolve(reference)

    database = root / ".cerebro/learning" / storage.FILENAME
    with sqlite3.connect(database) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (4,)
        assert db.execute("SELECT sql FROM sqlite_schema WHERE name='concept_areas'").fetchone() is None
        prior_records = list(db.iterdump())
    before = snapshot(root)
    upgrade_required = error(run(root, "concepts", "areas", concept["id"]), "learning_upgrade_required")
    assert (upgrade_required["schema_version"], upgrade_required["supported_schema_version"]) == (4, 8)
    assert snapshot(root) == before
    assert install(root)["schema_upgrade"] == {"from": 4, "to": 8, "applied": True}
    assert install(root)["schema_upgrade"] == {"from": 8, "to": 8, "applied": False}
    with sqlite3.connect(database) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (8,)
        assert set(prior_records) <= set(db.iterdump())
        assert db.execute("SELECT * FROM concept_areas").fetchall() == []
        migrations.check_integrity(db)
    assert concepts.create_concept(root, "Existing", source_kind="imported", request_id=request_id) == verified
    assert Graph(root).resolve(reference) == node
    assert Graph(root).reconcile()["integrity"] == "ok"


def test_many_to_many_direct_lists_and_idempotent_mutations(root):
    concept = command(root, "concepts", "create", "MQTT")
    concept_id = concept["id"]
    second = command(root, "concepts", "create", "HTTP")
    parent = command(root, "areas", "create", "Protocols")
    child = command(root, "areas", "create", "IoT", "--parent", parent["id"])
    unrelated = command(root, "concepts", "create", "Sensors")
    assert command(root, "concepts", "areas", concept_id)["items"] == []
    assert command(root, "areas", "concepts", parent["id"])["items"] == []

    first = command(root, "concepts", "add-area", concept_id, parent["id"])
    assert first == {"concept_id": concept_id, "area_id": parent["id"], "changed": True,
                     "created_at": first["created_at"], "deleted_at": None}
    assert first["created_at"]
    before = snapshot(root)
    assert command(root, "concepts", "add-area", concept_id, parent["id"]) == {**first, "changed": False}
    assert snapshot(root) == before
    command(root, "concepts", "add-area", concept_id, child["id"])
    command(root, "concepts", "add-area", second["id"], parent["id"])
    command(root, "concepts", "add-area", unrelated["id"], child["id"])
    assert command(root, "concepts", "areas", concept_id)["items"] == [child, parent]
    assert [c["id"] for c in command(root, "areas", "concepts", parent["id"])["items"]] == [second["id"], concept_id]

    removed = command(root, "concepts", "remove-area", concept_id, parent["id"])
    assert removed == {**first, "deleted_at": removed["deleted_at"]}
    assert removed["deleted_at"]
    before = snapshot(root)
    assert command(root, "concepts", "remove-area", concept_id, parent["id"]) == {**removed, "changed": False}
    absent = command(root, "concepts", "remove-area", unrelated["id"], parent["id"])
    assert absent == {"concept_id": unrelated["id"], "area_id": parent["id"], "changed": False,
                      "created_at": None, "deleted_at": None}
    assert snapshot(root) == before
    assert command(root, "concepts", "areas", concept_id)["items"] == [child]
    assert command(root, "concepts", "add-area", concept_id, parent["id"]) == first
    assert command(root, "concepts", "show", concept_id) == concept

    with storage.transaction(root, write=True) as (db, _):
        assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert db.execute("SELECT COUNT(*) FROM concepts").fetchone()[0] == 3
        assert db.execute("SELECT COUNT(*) FROM concept_areas").fetchone()[0] == 4
        for pair, message in (
            ((concept_id, parent["id"]), "UNIQUE constraint"),
            ((str(uuid4()), parent["id"]), "FOREIGN KEY constraint"),
            ((concept_id, str(uuid4())), "FOREIGN KEY constraint"),
        ):
            with pytest.raises(sqlite3.IntegrityError, match=message):
                db.execute("INSERT INTO concept_areas VALUES (?, ?, 'time', NULL)", pair)
        with pytest.raises(sqlite3.IntegrityError, match="must be retained"):
            db.execute("DELETE FROM concept_areas")
        migrations.check_integrity(db)


def test_trash_and_restore_preserve_effective_and_explicit_memberships(root):
    concept = command(root, "concepts", "create", "MQTT")
    kept = command(root, "areas", "create", "Kept")["id"]
    removed = command(root, "areas", "create", "Removed")["id"]
    concept_id = concept["id"]
    command(root, "concepts", "add-area", concept_id, kept)
    command(root, "concepts", "add-area", concept_id, removed)

    def memberships():
        with storage.transaction(root) as (db, _):
            return [tuple(row) for row in db.execute("SELECT * FROM concept_areas ORDER BY area_id")]

    before = snapshot(root)
    error(run(root, "areas", "delete", kept, "--yes"), "area_has_active_concepts")
    assert snapshot(root) == before
    original_memberships = memberships()
    command(root, "concepts", "delete", concept_id, "--yes")
    assert memberships() == original_memberships
    assert command(root, "areas", "concepts", kept)["items"] == []
    error(run(root, "concepts", "areas", concept_id), "concept_deleted")
    error(run(root, "concepts", "add-area", concept_id, kept), "concept_deleted")
    command(root, "areas", "delete", kept, "--yes")
    command(root, "areas", "delete", removed, "--yes")
    assert memberships() == original_memberships
    assert command(root, "concepts", "remove-area", concept_id, removed)["changed"] is True

    restored = command(root, "concepts", "restore", concept_id)
    assert all(restored[field] == concept[field] for field in ("id", "entity_uid", "content_revision"))
    assert command(root, "concepts", "areas", concept_id)["items"] == []
    error(run(root, "areas", "concepts", kept), "area_deleted")
    error(run(root, "concepts", "add-area", concept_id, kept), "area_deleted")
    command(root, "areas", "restore", kept)
    command(root, "areas", "restore", removed)
    assert [area["id"] for area in command(root, "concepts", "areas", concept_id)["items"]] == [kept]
    assert [c["id"] for c in command(root, "areas", "concepts", kept)["items"]] == [concept_id]
    assert command(root, "areas", "concepts", removed)["items"] == []
    for original, after in zip(original_memberships, memberships(), strict=True):
        assert original[:3] == after[:3]
        assert (after[3] is not None) == (after[1] == removed)


def test_uuid_errors_and_exact_workspace_isolation(root, tmp_path, monkeypatch):
    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    install(other)
    monkeypatch.chdir(other)
    concept_id = command(root, "concepts", "create", "Shared")["id"]
    area_id = command(root, "areas", "create", "Shared")["id"]
    other_concept = command(other, "concepts", "create", "Shared")["id"]
    other_area = command(other, "areas", "create", "Shared")["id"]
    before = snapshot(other)
    for operation in ("add-area", "remove-area"):
        error(run(root, "concepts", operation, "bad-concept", area_id), "invalid_concept_id")
        error(run(root, "concepts", operation, concept_id, "bad-area"), "invalid_area_id")
        error(run(other, "concepts", operation, concept_id, other_area), "concept_not_found")
        error(run(other, "concepts", operation, other_concept, area_id), "area_not_found")
    error(run(root, "concepts", "areas", "bad-concept"), "invalid_concept_id")
    error(run(root, "areas", "concepts", "bad-area"), "invalid_area_id")
    error(run(other, "concepts", "areas", concept_id), "concept_not_found")
    error(run(other, "areas", "concepts", area_id), "area_not_found")
    command(root, "concepts", "add-area", concept_id, area_id)
    assert command(other, "areas", "concepts", other_area)["items"] == []
    assert snapshot(other) == before


def test_stable_order_and_bounded_pages_in_both_directions(root):
    concept = concepts.create_concept(root, "Anchor", namespace="z")
    area = areas.create_area(root, "Anchor")
    parent = areas.create_area(root, "Parent")
    other = areas.create_area(root, "Other")
    same_name = [areas.create_area(root, name, parent_id=p)
                 for name, p in (("Same", parent["id"]), ("same", other["id"]))]
    same_ids = sorted(item["id"] for item in same_name)
    concept_id, area_id = concept["id"], area["id"]
    # Bulk seed the disposable workspace to exercise the actual maximum page.
    with storage.transaction(root, write=True) as (db, _):
        now = migrations.utc_now()
        for i in reversed(range(201)):
            c_id, a_id = str(uuid4()), str(uuid4())
            name = f"Test {i:03d}"
            db.execute(
                "INSERT INTO concepts (id, entity_uid, name, name_key, namespace, description, created_at, updated_at, "
                "version) VALUES (?, ?, ?, ?, 'a', '', ?, ?, 1)", (c_id, uuid4().hex, name, name.lower(), now, now),
            )
            db.execute("INSERT INTO knowledge_areas VALUES (?, NULL, ?, ?, '', ?, ?, NULL, 1)",
                       (a_id, name, name.lower(), now, now))
            db.executemany("INSERT INTO concept_areas VALUES (?, ?, ?, NULL)",
                           ((concept_id, a_id, now), (c_id, area_id, now)))
    for item in reversed(same_name):
        classification.add_area(root, concept_id, item["id"])
    classification.add_area(root, concept_id, area_id)

    for group, operation, identifier in (("concepts", "areas", concept_id), ("areas", "concepts", area_id)):
        default = command(root, group, operation, identifier)
        assert (default["limit"], default["offset"], len(default["items"]), default["next_offset"]) == (50, 0, 50, 50)
        batch = command(root, group, operation, identifier, "--limit", "200")
        assert len(batch["items"]) == batch["next_offset"] == 200
        tail = command(root, group, operation, identifier, "--limit", "200", "--offset", "200")
        assert tail["next_offset"] is None
        ordered = batch["items"] + tail["items"]
        assert len({item["id"] for item in ordered}) == len(ordered)
        expected = [f"Test {i:03d}" for i in range(201)]
        if group == "concepts":
            assert [item["id"] for item in ordered[1:3]] == same_ids
            assert ordered[0]["name"] == "Anchor"
            assert [item["name"] for item in ordered[3:]] == expected
        else:
            assert [item["name"] for item in ordered] == [*expected, "Anchor"]
        assert command(root, group, operation, identifier, "--offset", "500")["items"] == []
        assert run(root, group, operation, identifier, "--limit", "201").exit_code != 0
        error(run(root, group, operation, identifier, "--offset", str(2**63)), "invalid_pagination")


def test_classification_never_delivers_graph_and_sync_reconcile_preserve_identities(root, monkeypatch):
    first = concepts.create_concept(root, "MQTT", source_kind="imported")
    second = concepts.create_concept(root, "TCP")
    area = areas.create_area(root, "Networking")
    concepts.verify_concept(root, first["id"], expected_revision=1, verifier="Test")
    first_ref, second_ref = (f"learning:concept:{item['id']}" for item in (first, second))
    graph = Graph(root)
    graph.relate(first_ref, second_ref, "DEPENDS_ON")
    node = graph.resolve(first_ref)
    edges = graph.relations(node=first_ref)
    before = concepts.show_concept(root, first["id"])
    graph_file = root / ".cerebro/graph.sqlite3"
    graph_bytes = graph_file.read_bytes()

    def unexpected_sync(*args, **kwargs):
        pytest.fail("Classification attempted Graph synchronization")

    with monkeypatch.context() as patched:
        patched.setattr(Graph, "sync", unexpected_sync)
        command(root, "concepts", "add-area", first["id"], area["id"])
        command(root, "concepts", "remove-area", first["id"], area["id"])
        command(root, "concepts", "add-area", first["id"], area["id"])
    assert graph_file.read_bytes() == graph_bytes
    with storage.transaction(root) as (db, _):
        assert db.execute("SELECT * FROM graph_outbox").fetchall() == []
    assert concepts.show_concept(root, first["id"]) == before
    graph.sync("learning")
    assert graph.reconcile()["integrity"] == "ok"
    assert graph.resolve(first_ref) == node
    assert graph.relations(node=first_ref) == edges
    assert [item["id"] for item in classification.list_area_concepts(root, area["id"])["items"]] == [first["id"]]


def test_concurrent_add_and_area_delete_keep_consistent_state(root):
    concept_id = concepts.create_concept(root, "Concept")["id"]
    area_id = areas.create_area(root, "Area")["id"]
    barrier = Barrier(2)

    def mutate(action, *args, **kwargs):
        barrier.wait(timeout=10)
        try:
            action(root, *args, **kwargs)
        except ModuleError as exc:
            return exc.code
        return "success"

    with ThreadPoolExecutor(max_workers=2) as pool:
        add = pool.submit(mutate, classification.add_area, concept_id, area_id)
        delete = pool.submit(mutate, areas.delete_area, area_id, expected_version=1)
        outcome = (add.result(timeout=10), delete.result(timeout=10))
    assert outcome in (("success", "area_has_active_concepts"), ("area_deleted", "success"))
    with storage.transaction(root) as (db, _):
        assert db.execute("SELECT COUNT(*) FROM concept_areas").fetchone()[0] == int(outcome[0] == "success")
        migrations.check_integrity(db)


def test_membership_mutations_roll_back_after_write_failure(root, monkeypatch):
    concept_id = concepts.create_concept(root, "Concept")["id"]
    area_id = areas.create_area(root, "Area")["id"]

    def fail(*args, **kwargs):
        raise ModuleError("Injected failure after membership write.", "test_failure")

    before = snapshot(root)
    with monkeypatch.context() as patched:
        patched.setattr(classification, "_membership_result", fail)
        error(run(root, "concepts", "add-area", concept_id, area_id), "test_failure")
    assert snapshot(root) == before

    classification.add_area(root, concept_id, area_id)
    before = snapshot(root)
    with monkeypatch.context() as patched:
        patched.setattr(classification, "_membership_result", fail)
        error(run(root, "concepts", "remove-area", concept_id, area_id), "test_failure")
    assert snapshot(root) == before
