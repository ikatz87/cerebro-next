"""Graph foundation acceptance with disposable workspace databases."""

import json
import os
import shutil
import sqlite3

import pytest
from typer.testing import CliRunner

from cerebro.core.graph import ensure_graph, read_status
from cerebro.core.graph.storage import database
from cerebro.core.main_router import app
from cerebro.core.modules import install_module, build_module_plan, execute_module_plan, list_modules
from cerebro.core.profiles import ProfileError, register_profile
from cerebro.modules import contacts


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    root = tmp_path / "workspace"
    root.mkdir(mode=0o700)
    register_profile(root)
    return root


def snapshot(root):
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_learning_first_shared_graph_and_idempotency(root):
    install_module(root, "learning")
    before = read_status(root)
    graph = root / ".cerebro/graph.sqlite3"
    inode = graph.stat().st_ino
    assert before["modules"][0]["module_name"] == "learning"
    install_module(root, "contacts")
    after = read_status(root)
    assert after["database_id"] == before["database_id"] and graph.stat().st_ino == inode
    assert [m["module_name"] for m in after["modules"]] == ["contacts", "learning"]
    saved = snapshot(root)
    ensure_graph(root, "contacts", contacts.SCHEMA_VERSION)
    assert snapshot(root) == saved
    assert graph.stat().st_mode & 0o777 == 0o600
    assert [m["name"] for m in list_modules(root)] == [
        "assets", "bills", "calendar", "companies", "contacts", "learning", "links", "notes", "places", "projects", "shopping", "tasks", "timeline",
    ]
    with database(root) as (db, *_):
        assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        with pytest.raises(sqlite3.OperationalError):
            db.execute("DELETE FROM graph_modules")


def test_two_workspaces_and_copied_database_rejected(root, tmp_path):
    install_module(root, "learning")
    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    register_profile(other)
    install_module(other, "contacts")
    assert read_status(root)["workspace_id"] != read_status(other)["workspace_id"]
    assert len(read_status(root)["modules"]) == len(read_status(other)["modules"]) == 1
    shutil.copyfile(root / ".cerebro/graph.sqlite3", other / ".cerebro/graph.sqlite3")
    with pytest.raises(ProfileError, match="another workspace"):
        read_status(other)


@pytest.mark.parametrize("command", ["status", "check"])
def test_cli_diagnostics_read_only_and_no_implicit_initialization(root, command):
    args = ["graph", "-d", str(root), command]
    runner = CliRunner()
    saved = snapshot(root)
    result = runner.invoke(app, args)
    assert result.exit_code == 1
    assert json.loads(result.stderr)["error"]["code"] == "graph_not_initialized"
    assert snapshot(root) == saved
    install_module(root, "learning")
    saved = snapshot(root)
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    response = json.loads(result.stdout)
    assert set(response) == {"status", "data", "error", "warnings"}
    assert response["data"]["integrity"] == "ok"
    assert response["warnings"] == []
    assert snapshot(root) == saved


@pytest.mark.parametrize("damage", ["corrupt", "schema", "ledger", "symlink", "wal"])
def test_unsafe_graph_never_reset(root, tmp_path, damage):
    install_module(root, "learning")
    path = root / ".cerebro/graph.sqlite3"
    if damage == "corrupt":
        path.write_bytes(b"invalid database")
    elif damage == "symlink":
        target = tmp_path / "target"
        path.rename(target)
        path.symlink_to(target)
    else:
        with sqlite3.connect(path) as db:
            if damage == "schema":
                db.execute("CREATE TABLE unexpected (id INTEGER)")
            elif damage == "ledger":
                db.execute("UPDATE schema_migrations SET checksum='bad'")
            else:
                db.execute("PRAGMA journal_mode=WAL")
    saved = path.read_bytes()
    for operation in (lambda: read_status(root), lambda: ensure_graph(root, "learning", 1)):
        with pytest.raises(ProfileError):
            operation()
    assert path.read_bytes() == saved


def test_uninstall_reinstall_preserves_graph(root):
    install_module(root, "learning")
    identity = read_status(root)["database_id"]
    execute_module_plan(root, "learning", build_module_plan(root, "learning"))
    assert read_status(root)["modules"][0]["status"] == "unavailable"
    install_module(root, "learning")
    status = read_status(root)
    assert status["database_id"] == identity
    assert status["modules"][0]["status"] == "installed"


def test_contacts_v6_backfill_backup_and_stable_identity(root):
    folder = root / ".cerebro/contacts"
    folder.mkdir(mode=0o700)
    path = folder / "contacts.sqlite3"
    path.touch(mode=0o600)
    with sqlite3.connect(path) as db:
        for sql in contacts.SCHEMA_V6.values():
            db.execute(sql)
        db.execute("INSERT INTO profile VALUES (1, ?, ?, ?, 6, 'contacts')",
                   (str(root), os.getuid(), '1aee0456-c171-4e25-8b4b-f646b650159b'))
        db.execute("INSERT INTO contacts(id, name) VALUES (42, 'Old')")
        timestamp = db.execute("SELECT updated_at FROM contacts").fetchone()[0]
    install_module(root, "contacts")
    def identity():
        with sqlite3.connect(path) as db:
            return db.execute("SELECT id, entity_uid, updated_at FROM contacts WHERE id=42").fetchone()
    first = identity()
    assert first[0] == 42 and len(first[1]) == 32 and first[2] == timestamp
    backups = list(folder.glob("contacts-before-v7-*.sqlite3"))
    assert len(backups) == 1
    with sqlite3.connect(backups[0]) as db:
        assert db.execute("SELECT schema_version FROM profile").fetchone()[0] == 6
        assert db.execute("SELECT id, name FROM contacts").fetchone() == (42, 'Old')
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == 'ok'
    contacts.update_contact(root, 42, name="Renamed")
    contacts.change_trash_state(root, 42, delete=True, expected=contacts.deletion_preview(root, 42))
    contacts.change_trash_state(root, 42)
    install_module(root, "contacts")
    assert identity()[:2] == first[:2]
    assert len(list(folder.glob("contacts-before-v7-*.sqlite3"))) == 1
    created = contacts.create_contact(root, "New")
    assert "entity_uid" not in created
    with sqlite3.connect(path) as db:
        uid = db.execute("SELECT entity_uid FROM contacts WHERE id=?", (created['id'],)).fetchone()[0]
        assert len(uid) == 32 and uid != first[1]
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE contacts SET entity_uid='replacement' WHERE id=42")


def test_graph_migration_rolls_back_and_rejects_future_history():
    from cerebro.core.graph.migrations import SCHEMA_VERSION, migrate, validate_history

    db = sqlite3.connect(":memory:")
    def fail(_):
        raise ProfileError("Injected failure", "test_failure")
    with pytest.raises(ProfileError, match="Injected"):
        migrate(db, validate=fail)
    assert validate_history(db) == 0
    assert db.execute("SELECT count(*) FROM sqlite_schema").fetchone()[0] == 0
    migrate(db)
    assert migrate(db) == SCHEMA_VERSION
    assert db.execute("SELECT count(*) FROM schema_migrations").fetchone()[0] == SCHEMA_VERSION
    db.execute("PRAGMA user_version=99")
    with pytest.raises(ProfileError, match="newer unsupported"):
        migrate(db)
    db.close()
