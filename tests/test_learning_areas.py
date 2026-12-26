"""Knowledge Area CLI, storage integrity, and concurrent mutation acceptance."""

from concurrent.futures import ThreadPoolExecutor
import json
import sqlite3
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from cli_terminal import local_terminal
from typer.testing import CliRunner

from cerebro.core.main_router import app
from cerebro.module_sdk import ModuleError
from cerebro.modules.learning import areas, concepts, migrations, storage


def invoke(root, *args, input=None):
    command = ["learning", "-d", str(root), "areas", *args]
    if args[0] in {"move", "restore"}:
        with local_terminal("yes"):
            return CliRunner().invoke(app, command)
    return CliRunner().invoke(app, command, input=input)


def success(result, operation):
    assert result.exit_code == 0, (result.output, result.exception)
    payload = json.loads(result.stdout)
    assert set(payload) == {"status", "operation", "data"}
    assert (payload["status"], payload["operation"]) == ("success", operation)
    return payload["data"]


def error(result, code):
    assert result.exit_code == 1, (result.output, result.exception)
    assert not result.stdout
    payload = json.loads(result.stderr.splitlines()[-1])
    assert (payload["status"], payload["code"]) == ("error", code)
    assert payload["message"] == payload["error"]
    return payload


def install(root):
    result = CliRunner().invoke(app, ["modules", "install", "learning", "-d", str(root), "--yes"])
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    root = tmp_path / "learning"
    root.mkdir(mode=0o700)
    install(root)
    return root


def snapshot(root):
    return {path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()}


def create(root, name, *options):
    return success(invoke(root, "create", name, *options), "create")


def test_cli_hierarchy_subtree_move_and_content_updates(root, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    programming = create(root, "Programming")
    mathematics = create(root, "Mathematics")
    python = create(root, "Python", "--parent", programming["id"], "--description", " Language ")
    async_io = create(root, "Async IO", "--parent", python["id"])
    assert UUID(python["id"]).version == 4
    assert python["description"] == "Language" and python["record_version"] == 1
    assert set(python) == {"id", "parent_id", "name", "name_key", "description", "created_at",
                           "updated_at", "deleted_at", "record_version"}
    before = snapshot(root)
    assert success(invoke(root, "show", python["id"]), "show") == python
    assert success(invoke(root, "list"), "list")["items"] == [mathematics, programming]
    assert success(invoke(root, "list", "--parent", python["id"]), "list")["items"] == [async_io]
    assert snapshot(root) == before

    updated = success(invoke(root, "update", python["id"], "--name", "Python 3", "--description", ""), "update")
    assert (updated["name"], updated["description"], updated["record_version"]) == ("Python 3", "", 2)
    assert success(invoke(root, "update", python["id"], "--name", "Python 3"), "update") == updated
    moved = success(invoke(root, "move", python["id"], "--parent", mathematics["id"]), "move")
    assert (moved["id"], moved["parent_id"], moved["record_version"]) == (python["id"], mathematics["id"], 3)
    assert moved["created_at"] == python["created_at"]
    assert success(invoke(root, "show", async_io["id"]), "show") == async_io
    assert success(invoke(root, "list", "--parent", programming["id"]), "list")["items"] == []
    at_root = success(invoke(root, "move", python["id"], "--root"), "move")
    assert at_root["parent_id"] is None and at_root["record_version"] == 4
    assert success(invoke(root, "show", async_io["id"]), "show") == async_io


def test_active_sibling_uniqueness_including_roots_and_move_conflict(root):
    left = create(root, "Straße Ä")
    right = create(root, "Other")
    assert error(invoke(root, "create", " STRASSE   A\u0308 "), "name_conflict")["conflicting_id"] == left["id"]
    child = create(root, "Python", "--parent", left["id"])
    other_child = create(root, "python", "--parent", right["id"])
    assert error(invoke(root, "create", "PYTHON", "--parent", left["id"]), "name_conflict")["conflicting_id"] == child["id"]
    before = snapshot(root)
    error(invoke(root, "update", right["id"], "--name", "STRASSE Ä"), "name_conflict")
    assert error(invoke(root, "move", child["id"], "--parent", right["id"]),
                 "name_conflict")["conflicting_id"] == other_child["id"]
    assert snapshot(root) == before


def test_reject_cycles_deleted_or_invalid_parents_without_changes(root):
    parent = create(root, "Parent")
    child = create(root, "Child", "--parent", parent["id"])
    grandchild = create(root, "Grandchild", "--parent", child["id"])
    inactive = create(root, "Inactive")
    success(invoke(root, "delete", inactive["id"], "--yes"), "delete")
    before = snapshot(root)
    for command, code in [
        (("move", parent["id"], "--parent", parent["id"]), "area_cycle"),
        (("move", parent["id"], "--parent", grandchild["id"]), "area_cycle"),
        (("move", child["id"], "--parent", inactive["id"]), "parent_deleted"),
        (("create", "Invalid child", "--parent", inactive["id"]), "parent_deleted"),
        (("move", child["id"], "--parent", str(uuid4())), "parent_not_found"),
        (("move", child["id"], "--parent", "short"), "invalid_parent_id"),
        (("move", child["id"], "--parent", parent["id"], "--root"), "invalid_arguments"),
        (("move", child["id"]), "invalid_arguments"),
        (("show", "CC4F3F54-A98C-4FEE-9763-DC95B4D14496"), "invalid_area_id"),
        (("show", str(uuid4())), "area_not_found"),
        (("create", "   "), "invalid_area"),
        (("update", inactive["id"], "--name", "Changed"), "area_deleted"),
        (("update", child["id"]), "invalid_arguments"),
    ]:
        error(invoke(root, *command), code)
    assert snapshot(root) == before


def test_soft_delete_confirmation_and_restore_with_conflict(root):
    parent = create(root, "Root")
    child = create(root, "Leaf", "--parent", parent["id"], "--description", "Preserved")
    before = snapshot(root)
    error(invoke(root, "delete", parent["id"], "--yes"), "area_has_active_children")
    error(invoke(root, "delete", child["id"], input=""), "confirmation_required")
    declined = invoke(root, "delete", child["id"], input="n\n")
    error(declined, "confirmation_required")
    assert snapshot(root) == before

    with local_terminal():
        deleted = success(invoke(root, "delete", child["id"]), "delete")
    assert deleted["deleted_at"] and deleted["record_version"] == 2
    for field in ("id", "name", "name_key", "description", "created_at", "parent_id"):
        assert deleted[field] == child[field]
    before_repeat = snapshot(root)
    assert success(invoke(root, "delete", child["id"]), "delete") == deleted
    assert snapshot(root) == before_repeat
    assert success(invoke(root, "list", "--parent", parent["id"]), "list")["items"] == []
    assert success(invoke(root, "list", "--parent", parent["id"], "--include-deleted"), "list")["items"] == [deleted]

    replacement = create(root, "LEAF", "--parent", parent["id"])
    assert error(invoke(root, "restore", child["id"]), "name_conflict")["conflicting_id"] == replacement["id"]
    restored = success(invoke(root, "restore", child["id"], "--name", "Original Leaf"), "restore")
    assert (restored["id"], restored["name"], restored["record_version"], restored["deleted_at"]) == (
        child["id"], "Original Leaf", 3, None,
    )
    error(invoke(root, "restore", child["id"]), "already_active")


def test_restore_with_explicit_destination_preserves_inactive_descendants(root):
    parent = create(root, "Parent")
    child = create(root, "Child", "--parent", parent["id"])
    grandchild = create(root, "Grandchild", "--parent", child["id"])
    destination = create(root, "Destination")
    retained = success(invoke(root, "delete", grandchild["id"], "-y"), "delete")
    success(invoke(root, "delete", child["id"], "-y"), "delete")
    success(invoke(root, "delete", parent["id"], "-y"), "delete")
    error(invoke(root, "list", "--parent", child["id"]), "parent_deleted")
    assert success(invoke(root, "list", "--parent", child["id"], "--include-deleted"), "list")["items"] == [retained]
    error(invoke(root, "restore", child["id"]), "parent_deleted")
    error(invoke(root, "restore", child["id"], "--parent", child["id"]), "area_cycle")
    error(invoke(root, "restore", child["id"], "--parent", destination["id"], "--root"), "invalid_arguments")
    restored = success(invoke(root, "restore", child["id"], "--parent", destination["id"]), "restore")
    assert (restored["id"], restored["parent_id"], restored["deleted_at"]) == (child["id"], destination["id"], None)
    assert success(invoke(root, "show", grandchild["id"]), "show") == retained
    restored_leaf = success(invoke(root, "restore", grandchild["id"], "--root"), "restore")
    assert (restored_leaf["id"], restored_leaf["parent_id"]) == (grandchild["id"], None)


def test_pagination_and_workspace_isolation(root, tmp_path):
    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    install(other)
    zed = create(root, "Zed")
    aleph = create(root, "Aleph")
    mid = create(root, "Mid")
    other_aleph = create(other, "Aleph")
    for offset, expected, next_offset in [(0, aleph, 1), (1, mid, 2), (2, zed, None)]:
        result = success(invoke(root, "list", "--limit", "1", "--offset", str(offset)), "list")
        assert result == {"items": [expected], "limit": 1, "offset": offset, "next_offset": next_offset}
    for offset in (3, 2**63 - 1):
        assert success(invoke(root, "list", "--limit", "200", "--offset", str(offset)), "list")["items"] == []
    for options in [("--limit", "0"), ("--limit", "201"), ("--offset", "-1")]:
        error(invoke(root, "list", *options), "invalid_arguments")
    error(invoke(root, "list", "--offset", str(2**63)), "invalid_pagination")
    assert success(invoke(other, "list"), "list")["items"] == [other_aleph]
    error(invoke(other, "show", aleph["id"]), "area_not_found")
    error(invoke(other, "create", "Child", "--parent", aleph["id"]), "parent_not_found")


def test_storage_constraints_and_no_graph_delivery(root, monkeypatch):
    def unexpected_sync(*args):
        pytest.fail("Knowledge Area commands must not deliver Graph changes")

    monkeypatch.setattr("cerebro.module_sdk.Graph.sync", unexpected_sync)
    before = snapshot(root)
    parent = create(root, "Parent")
    child = create(root, "Child", "--parent", parent["id"])
    move = success(invoke(root, "move", child["id"], "--root"), "move")
    success(invoke(root, "update", child["id"], "--description", "Updated"), "update")
    success(invoke(root, "delete", child["id"], "--yes"), "delete")
    success(invoke(root, "restore", child["id"]), "restore")
    with storage.transaction(root, write=True) as (db, _):
        assert not db.execute("SELECT * FROM graph_outbox").fetchall()
        for sql, values in [
            ("UPDATE knowledge_areas SET parent_id=? WHERE id=?", (str(uuid4()), child["id"])),
            ("UPDATE knowledge_areas SET parent_id=id WHERE id=?", (child["id"],)),
            ("UPDATE knowledge_areas SET id=? WHERE id=?", (str(uuid4()), child["id"])),
            ("UPDATE knowledge_areas SET record_version=0 WHERE id=?", (child["id"],)),
            ("UPDATE knowledge_areas SET name_key=? WHERE id=?", (parent["name_key"], move["id"])),
            ("DELETE FROM knowledge_areas WHERE id=?", (child["id"],)),
        ]:
            with pytest.raises(sqlite3.IntegrityError):
                db.execute(sql, values)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    db_path = storage.FILENAME
    assert {p: content for p, content in snapshot(root).items() if p.name != db_path} == {
        p: content for p, content in before.items() if p.name != db_path
    }


@pytest.mark.parametrize("damage", ["cycle", "missing_parent", "inactive_parent"])
def test_detect_corruption_on_touched_paths_without_repair(root, damage):
    parent = create(root, "Parent")
    child = create(root, "Child", "--parent", parent["id"])
    with sqlite3.connect(root / ".cerebro/learning" / storage.FILENAME) as db:
        if damage == "cycle":
            db.execute("UPDATE knowledge_areas SET parent_id=? WHERE id=?", (child["id"], parent["id"]))
        elif damage == "missing_parent":
            db.execute("UPDATE knowledge_areas SET parent_id=? WHERE id=?", (str(uuid4()), parent["id"]))
        else:
            db.execute("UPDATE knowledge_areas SET deleted_at='injected' WHERE id=?", (parent["id"],))
    before = snapshot(root)
    error(invoke(root, "show", child["id"]), "invalid_area_hierarchy")
    error(invoke(root, "move", child["id"], "--root"), "invalid_area_hierarchy")
    error(invoke(root, "list", "--parent", parent["id"], "--include-deleted"), "invalid_area_hierarchy")
    assert snapshot(root) == before


def test_depth_and_subtree_budgets_reject_atomically(root, monkeypatch):
    monkeypatch.setattr(areas, "MAX_DEPTH", 2)
    top = create(root, "Top")
    left = create(root, "Left")
    branch = create(root, "Branch", "--parent", left["id"])
    leaf = create(root, "Leaf", "--parent", branch["id"])
    success(invoke(root, "delete", leaf["id"], "-y"), "delete")
    before = snapshot(root)
    error(invoke(root, "create", "Too deep", "--parent", leaf["id"]), "parent_deleted")
    error(invoke(root, "move", left["id"], "--parent", top["id"]), "area_hierarchy_limit")
    assert snapshot(root) == before
    success(invoke(root, "restore", leaf["id"]), "restore")
    before = snapshot(root)
    error(invoke(root, "create", "Too deep", "--parent", leaf["id"]), "area_hierarchy_limit")
    assert snapshot(root) == before

    monkeypatch.setattr(areas, "MAX_DEPTH", 3)
    monkeypatch.setattr(areas, "SUBTREE_BUDGET", 2)
    error(invoke(root, "move", left["id"], "--parent", top["id"]), "area_hierarchy_limit")
    assert snapshot(root) == before
    monkeypatch.setattr(areas, "SUBTREE_BUDGET", 3)
    success(invoke(root, "move", left["id"], "--parent", top["id"]), "move")
    assert success(invoke(root, "show", leaf["id"]), "show")["parent_id"] == branch["id"]


def test_wide_subtree_does_not_read_beyond_budget(root, monkeypatch):
    branch = create(root, "Branch")
    monkeypatch.setattr(areas, "SUBTREE_BUDGET", 10)
    with storage.transaction(root, write=True) as (db, _):
        now = migrations.utc_now()
        db.executemany(
            "INSERT INTO knowledge_areas VALUES (?, ?, ?, ?, '', ?, ?, NULL, 1)",
            ((str(uuid4()), branch["id"], str(i), str(i), now, now) for i in range(2_000)),
        )
        progress = []
        db.set_progress_handler(lambda: progress.append(None) or 0, 100)
        try:
            with pytest.raises(ModuleError) as exc:
                areas._validate_deeper_move(db, branch, available_depth=2)
            assert exc.value.code == "area_hierarchy_limit"
        finally:
            db.set_progress_handler(None, 0)
    assert len(progress) < 10


def test_concurrent_moves_revalidate_and_delete_checks_preview_version(root, monkeypatch):
    left = create(root, "Left")
    right = create(root, "Right")
    barrier = Barrier(2, timeout=5)

    def move(source, destination):
        barrier.wait()
        try:
            areas.move_area(root, source["id"], parent_id=destination["id"])
        except ModuleError as error:
            return error.code
        return "success"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [pool.submit(move, left, right), pool.submit(move, right, left)]
        assert {result.result(timeout=10) for result in results} == {"success", "area_cycle"}

    leaf = create(root, "Confirm")

    def modify_before_confirmation(*args, **kwargs):
        areas.update_area(root, leaf["id"], name="Renamed")
        return True

    monkeypatch.setattr("cerebro.modules.learning.areas_cli.decide", modify_before_confirmation)
    error(invoke(root, "delete", leaf["id"]), "area_changed")
    assert success(invoke(root, "show", leaf["id"]), "show")["deleted_at"] is None


def test_v3_migration_preserves_quality_records_and_identity(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    root = tmp_path / "prior"
    root.mkdir(mode=0o700)
    legacy = migrations.MIGRATIONS[:3]
    request_id = str(uuid4())
    with monkeypatch.context() as patched:
        patched.setattr(storage, "SCHEMA_VERSION", 3)
        patched.setattr(storage, "validate_history", lambda db: migrations.validate_history(db, legacy))
        patched.setattr(storage, "migrate", lambda db, **kwargs: migrations.migrate(db, migrations=legacy, **kwargs))
        assert install(root)["schema_upgrade"] == {"from": 0, "to": 3, "applied": True}
        concept = concepts.create_concept(root, "Existing", source_kind="imported", request_id=request_id)
        concepts.verify_concept(root, concept["id"], expected_revision=1, verifier="Test")
        previous = concepts.show_concept(root, concept["id"])

    before = snapshot(root)
    data = error(invoke(root, "list"), "learning_upgrade_required")
    assert (data["schema_version"], data["supported_schema_version"]) == (3, 8)
    assert snapshot(root) == before
    with sqlite3.connect(root / ".cerebro/learning" / storage.FILENAME) as db:
        identity = db.execute("SELECT * FROM learning_metadata").fetchone()
        old_ledger = db.execute("SELECT * FROM schema_migrations ORDER BY version").fetchall()
    assert install(root)["schema_upgrade"] == {"from": 3, "to": 8, "applied": True}
    assert install(root)["schema_upgrade"] == {"from": 8, "to": 8, "applied": False}
    assert concepts.create_concept(root, "Existing", source_kind="imported", request_id=request_id) == previous
    with sqlite3.connect(root / ".cerebro/learning" / storage.FILENAME) as db:
        assert db.execute("SELECT * FROM learning_metadata").fetchone() == identity
        assert db.execute("SELECT * FROM schema_migrations WHERE version < 4 ORDER BY version").fetchall() == old_ledger
        assert db.execute("PRAGMA user_version").fetchone() == (8,)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    assert success(invoke(root, "list"), "list")["items"] == []
