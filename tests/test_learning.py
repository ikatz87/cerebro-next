"""Learning foundation acceptance using disposable workspaces and real SQLite."""

import importlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from uuid import UUID, uuid4

import pytest
from typer.testing import CliRunner

from cerebro.core.main_router import app
from cerebro.core.modules import build_module_plan, execute_module_plan, install_module, list_modules
from cerebro.core.profiles import ProfileError, register_profile
from cerebro.module_sdk import Graph
from cerebro.modules.contacts import create_contact, list_contacts
from cerebro.modules.learning import storage
from cerebro.modules.learning.service import learning_status


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    root = tmp_path / "workspace"
    root.mkdir(mode=0o700)
    monkeypatch.chdir(root)
    return root


def db_path(root):
    return root / ".cerebro/learning/learning.sqlite3"


def snapshot(root):
    return {str(path.relative_to(root)): path.read_bytes() for path in root.rglob("*") if path.is_file()}


def invoke(*args):
    return CliRunner().invoke(app, list(args))


def install(root):
    result = invoke("modules", "install", "learning", "--yes")
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout)


def error(result, code, *, partial=False):
    assert result.exit_code == 1, result.output
    assert result.stdout == ""
    data = json.loads(result.stderr)
    assert data["status"] == "error"
    if partial:
        assert data["code"] == "mutation_partial_commit" and data["original_code"] == code
        assert data["domain_changes_may_be_committed"] and data["recovery_published"] and data["generation_id"]
    else:
        assert data["code"] == code
    assert data["message"] == data["error"]
    return data


def test_catalog_help_and_import_are_independent_of_initialization(root):
    for component in ("cli", "service", "storage", "models", "migrations", "skill"):
        importlib.import_module(f"cerebro.modules.learning.{component}")
    for args in (("learning", "--help"), ("learning", "status", "--help"),
                 ("modules", "learning", "--help")):
        result = invoke(*args)
        assert result.exit_code == 0, result.output
    root_help = invoke("--help")
    assert root_help.exit_code == 0, root_help.output
    assert "│ learning " in root_help.stdout
    assert [entry["name"] for entry in list_modules(root)] == [
        "assets", "bills", "calendar", "companies", "contacts", "learning", "links", "notes", "places", "projects", "shopping", "tasks", "timeline",
    ]
    assert list(root.iterdir()) == []


def test_install_status_json_and_real_schema(root):
    result = install(root)
    assert result["installation"] == "installed"
    assert result["schema_upgrade"] == {"from": 0, "to": 8, "applied": True}
    before = snapshot(root)
    response = invoke("learning", "status", "--json")
    assert response.exit_code == 0 and response.stderr == "", response.output
    data = json.loads(response.stdout)
    assert set(data) == {"status", "module", "available", "initialized", "database_id", "profile_id", "database",
                         "schema_version", "supported_schema_version", "migrations_valid", "integrity"}
    assert data == {"status": "success", "module": "learning", "available": True, "initialized": True,
                    "database_id": data["database_id"], "profile_id": result["profile_id"],
                    "database": str(db_path(root)), "schema_version": 8, "supported_schema_version": 8,
                    "migrations_valid": True, "integrity": "ok"}
    assert UUID(data["database_id"]).version == 4
    assert "Schema: 8" in invoke("learning", "status").stdout
    assert json.loads(invoke("modules", "learning", "status", "--json").stdout) == data
    assert snapshot(root) == before
    assert db_path(root).stat().st_mode & 0o777 == 0o600
    with sqlite3.connect(db_path(root)) as db:
        assert {row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")} == {
            "schema_migrations", "learning_metadata", "concepts", "graph_outbox",
            "concept_verifications", "concept_create_requests", "knowledge_areas", "concept_areas",
            "concept_progress", "progress_events", "learning_sessions", "session_concepts",
            "learning_evidence", "evidence_concepts",
        }
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert db.execute("SELECT version, name FROM schema_migrations ORDER BY version").fetchall() == [
            (1, "learning_foundation"), (2, "learning_concepts"), (3, "learning_concept_quality"),
            (4, "learning_knowledge_areas"), (5, "learning_concept_areas"), (6, "learning_declared_progress"),
            (7, "learning_sessions"), (8, "learning_evidence"),
        ]
    repeated = install(root)
    assert repeated["installation"] == "already_installed"
    assert repeated["schema_upgrade"] == {"from": 8, "to": 8, "applied": False}
    assert json.loads(invoke("learning", "status", "--json").stdout) == data


def test_storage_has_foreign_keys_and_read_only_status_connection(root):
    install(root)
    with storage.database(root) as (db, *_):
        assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            db.execute("DELETE FROM learning_metadata")
    assert storage.read_status(root) == learning_status(root)


def test_two_workspaces_and_explicit_directory_do_not_mix(root, tmp_path, monkeypatch):
    install(root)
    first = learning_status(root)
    before = snapshot(root)
    second = tmp_path / "second"
    second.mkdir(mode=0o700)
    monkeypatch.chdir(second)
    error(invoke("learning", "status", "--json"), "workspace_not_registered")
    assert list(second.iterdir()) == []
    install(second)
    other = learning_status(second)
    assert first["database_id"] != other["database_id"]
    assert first["profile_id"] != other["profile_id"]
    assert snapshot(root) == before
    response = invoke("learning", "-d", str(root), "status", "--json")
    assert json.loads(response.stdout)["database_id"] == first["database_id"]
    response = invoke("modules", "-d", str(root), "learning", "status", "--json")
    assert json.loads(response.stdout)["database_id"] == first["database_id"]
    nested = root / "child"
    nested.mkdir(mode=0o700)
    monkeypatch.chdir(nested)
    error(invoke("learning", "status", "--json"), "workspace_not_registered")
    assert list(nested.iterdir()) == []
    assert snapshot(root) == before


def test_copied_database_rejects_foreign_identity_before_modification(root, tmp_path):
    install(root)
    second = tmp_path / "second"
    second.mkdir(mode=0o700)
    register_profile(second)
    install_module(second, "learning")
    shutil.copyfile(db_path(root), db_path(second))
    before = db_path(second).read_bytes()
    with pytest.raises(ProfileError, match="another workspace"):
        learning_status(second)
    with pytest.raises(ProfileError, match="another workspace"):
        storage.install_storage(second)
    assert db_path(second).read_bytes() == before


@pytest.mark.parametrize("args", [("learning", "missing"), ("learning", "--bad"),
                                  ("learning", "status", "--bad"), ("learning", "status", "extra")])
def test_cli_argument_errors(root, args):
    error(invoke(*args), "invalid_arguments")
    assert list(root.iterdir()) == []


def test_status_requires_explicit_install_and_never_repairs_missing_database(root):
    register_profile(root)
    error(invoke("learning", "status", "--json"), "module_not_installed")
    install(root)
    saved = db_path(root).with_suffix(".saved")
    db_path(root).rename(saved)
    before = snapshot(root)
    error(invoke("learning", "status", "--json"), "module_not_installed")
    assert snapshot(root) == before


def test_install_refuses_orphaned_database_sidecar_without_changing_activation(root):
    install(root)
    database = db_path(root)
    database.rename(database.with_suffix(".saved"))
    journal = database.with_name(database.name + "-journal")
    journal.write_bytes(b"retained journal")
    journal.chmod(0o600)
    before = snapshot(root)
    error(invoke("modules", "install", "learning"), "invalid_learning_schema")
    assert snapshot(root) == before
    assert not database.exists()


@pytest.mark.parametrize("damage,code", [("newer", "unsupported_learning_schema"),
                                        ("ledger", "invalid_learning_schema"),
                                        ("schema", "invalid_learning_schema"),
                                        ("hidden_schema", "invalid_learning_schema"),
                                        ("corrupt", "learning_database_error")])
def test_invalid_databases_fail_without_reset(root, damage, code):
    install(root)
    if damage == "corrupt":
        db_path(root).write_bytes(b"not a SQLite database")
    else:
        with sqlite3.connect(db_path(root)) as db:
            if damage == "newer":
                db.execute("PRAGMA user_version=99")
            elif damage == "ledger":
                db.execute("UPDATE schema_migrations SET checksum='unknown'")
            elif damage == "hidden_schema":
                db.execute("CREATE TABLE sqliteZhidden (id INTEGER)")
            else:
                db.execute("CREATE TABLE unexpected (id INTEGER)")
    before = db_path(root).read_bytes()
    error(invoke("learning", "status", "--json"), code)
    with pytest.raises(ProfileError) as exc:
        storage.install_storage(root)
    assert exc.value.code == code
    assert db_path(root).read_bytes() == before


@pytest.mark.parametrize("kind", ["symlink", "hardlink", "public", "sidecar"])
def test_unsafe_database_files_are_rejected_without_changes(root, tmp_path, kind):
    install(root)
    if kind in {"symlink", "hardlink"}:
        outside = tmp_path / "external.sqlite3"
        db_path(root).rename(outside)
        if kind == "symlink":
            db_path(root).symlink_to(outside)
        else:
            os.link(outside, db_path(root))
    elif kind == "public":
        db_path(root).chmod(0o644)
    else:
        Path(str(db_path(root)) + "-journal").symlink_to(tmp_path / "absent")
    before = snapshot(root)
    error(invoke("learning", "status", "--json"), "unsafe_database")
    assert snapshot(root) == before


def test_skill_editing_uninstall_reinstall_preserves_learning_and_contacts(root):
    install(root)
    install_module(root, "contacts")
    create_contact(root, "Synthetic")
    contacts_before = (root / ".cerebro/contacts/contacts.sqlite3").read_bytes()
    skill = root / ".cerebro/learning/skills/skill.md"
    assert "Never write SQLite directly" in invoke("learning", "skill").stdout
    skill.write_text("# User customization\n", encoding="utf-8")
    identity = learning_status(root)["database_id"]
    plan = build_module_plan(root, "learning")
    result = execute_module_plan(root, "learning", plan)
    assert result["preserved"] == ["learning.sqlite3", "profile.json"]
    error(invoke("learning", "status", "--json"), "module_not_installed")
    assert skill.read_text() == "# User customization\n"
    install(root)
    assert learning_status(root)["database_id"] == identity
    assert invoke("learning", "skill").stdout == "# User customization\n\n"
    assert [item["name"] for item in list_contacts(root)] == ["Synthetic"]
    assert (root / ".cerebro/contacts/contacts.sqlite3").read_bytes() == contacts_before


def test_actual_backup_is_private_valid_and_does_not_modify_source(root):
    install(root)
    before = db_path(root).read_bytes()
    with storage.database(root, install=True) as (db, _, _, _, directory_fd):
        filename = storage.backup_database(db, directory_fd, "v1")
    backup = db_path(root).parent / filename
    assert backup.stat().st_mode & 0o777 == 0o600
    with sqlite3.connect(backup) as db:
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert db.execute("SELECT database_id FROM learning_metadata").fetchone()[0] == learning_status(root)["database_id"]
    assert db_path(root).read_bytes() == before


def test_failed_first_install_rolls_back_only_new_files(root, monkeypatch):
    from cerebro.modules.learning import skill

    def fail(*args):
        raise ProfileError("Synthetic seed failure", "invalid_skill")
    monkeypatch.setattr(skill, "seed_skill", fail)
    error(invoke("modules", "install", "learning", "--yes"), "invalid_skill")
    assert list(root.iterdir()) == []


def test_failed_install_in_existing_profile_preserves_contacts(root, monkeypatch):
    from cerebro.modules.learning import skill

    register_profile(root)
    install_module(root, "contacts")
    assert "schema_upgrade" not in install_module(root, "contacts")
    create_contact(root, "Synthetic")
    before = (root / ".cerebro/contacts/contacts.sqlite3").read_bytes()
    monkeypatch.setattr(skill, "seed_skill", lambda *args: (_ for _ in ()).throw(ProfileError("Failure")))
    error(invoke("modules", "install", "learning"), "profile_error", partial=True)
    assert (root / ".cerebro/contacts/contacts.sqlite3").read_bytes() == before
    assert [entry for entry in list_modules(root) if entry["name"] == "learning"][0]["status"] == "incomplete"


def test_failed_fresh_migration_in_registered_workspace_can_be_retried(root, monkeypatch):
    register_profile(root)

    def fail(_connection, **_kwargs):
        raise ProfileError("Injected migration failure.", "learning_migration_failed")

    with monkeypatch.context() as patched:
        patched.setattr(storage, "migrate", fail)
        error(invoke("modules", "install", "learning"), "learning_migration_failed", partial=True)
    error(invoke("learning", "status", "--json"), "module_not_installed")
    assert list(db_path(root).parent.iterdir()) == []
    assert install(root)["schema_upgrade"] == {"from": 0, "to": 8, "applied": True}
    assert learning_status(root)["schema_version"] == 8


def test_interrupted_fresh_migration_does_not_publish_database(root):
    register_profile(root)
    script = """
import os
import sys
from cerebro.core.main_router import app
from cerebro.modules.learning import storage

def interrupt(connection, **kwargs):
    connection.execute("BEGIN IMMEDIATE")
    connection.execute("CREATE TABLE uncommitted (x INTEGER)")
    os._exit(73)

storage.migrate = interrupt
app(["modules", "install", "learning", "-d", sys.argv[1]])
"""
    project = Path(__file__).resolve().parents[1]
    result = subprocess.run([sys.executable, "-c", script, str(root)], cwd=project,
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 73, result.stdout + result.stderr
    assert not db_path(root).exists()
    error(invoke("learning", "status", "--json"), "module_not_installed")
    from cerebro.mutation import reestablish_protection
    reestablish_protection(root)
    assert install(root)["schema_upgrade"] == {"from": 0, "to": 8, "applied": True}
    assert learning_status(root)["integrity"] == "ok"


def test_externally_locked_database_fails_without_writing_and_recovers(root):
    install(root)
    before = snapshot(root)
    connection = sqlite3.connect(db_path(root))
    try:
        connection.execute("BEGIN IMMEDIATE")
        error(invoke("learning", "concepts", "create", "MQTT"), "learning_database_error")
    finally:
        connection.close()
    assert snapshot(root) == before
    assert invoke("learning", "concepts", "create", "MQTT").exit_code == 0


def test_legacy_standalone_service_help_outside_checkout(tmp_path):
    router = Path(__file__).resolve().parents[1] / "cerebro/core/main_router.py"
    result = subprocess.run([sys.executable, str(router), "service", "--help"], cwd=tmp_path,
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert "status" in result.stdout


def test_unsupported_wal_database_is_rejected_without_creating_sidecars(root):
    install(root)
    with sqlite3.connect(db_path(root)) as db:
        assert db.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
    db.close()
    assert not Path(str(db_path(root)) + "-wal").exists()
    before = snapshot(root)
    error(invoke("learning", "status", "--json"), "invalid_learning_schema")
    with pytest.raises(ProfileError) as exc:
        storage.install_storage(root)
    assert exc.value.code == "invalid_learning_schema"
    assert snapshot(root) == before


def test_service_upgrade_from_real_prior_database_and_old_binary_rejection(root, monkeypatch):
    from cerebro.modules.learning import migrations

    register_profile(root)
    legacy = migrations.MIGRATIONS[:1]
    with monkeypatch.context() as patched:
        patched.setattr(storage, "SCHEMA_VERSION", 1)
        patched.setattr(storage, "validate_history", lambda db: migrations.validate_history(db, legacy))
        patched.setattr(storage, "migrate", lambda db, **kwargs: migrations.migrate(db, migrations=legacy, **kwargs))
        storage.install_storage(root)
        original = storage.read_status(root)
    before = db_path(root).read_bytes()
    with pytest.raises(ProfileError) as exc:
        storage.read_status(root)
    assert exc.value.code == "learning_upgrade_required"
    assert db_path(root).read_bytes() == before
    install_module(root, "learning")
    upgraded = learning_status(root)
    assert upgraded["schema_version"] == 8
    assert upgraded["database_id"] == original["database_id"]
    assert upgraded["profile_id"] == original["profile_id"]
    assert json.loads(invoke("learning", "concepts", "list").stdout)["data"]["items"] == []
    before = db_path(root).read_bytes()
    monkeypatch.setattr(storage, "validate_history", lambda db: migrations.validate_history(db, legacy))
    with pytest.raises(ProfileError) as exc:
        learning_status(root)
    assert exc.value.code == "unsupported_learning_schema"
    assert db_path(root).read_bytes() == before


@pytest.fixture
def learning_v2(root, monkeypatch):
    from cerebro.modules.learning import migrations

    legacy = migrations.MIGRATIONS[:2]
    concept_id = "cc4f3f54-a98c-4fee-9763-dc95b4d14496"
    reference = f"learning:concept:{concept_id}"
    graph = Graph(root)
    with monkeypatch.context() as patched:
        patched.setattr(storage, "SCHEMA_VERSION", 2)
        patched.setattr(storage, "validate_history", lambda db: migrations.validate_history(db, legacy))
        patched.setattr(storage, "migrate", lambda db, **kwargs: migrations.migrate(db, migrations=legacy, **kwargs))
        assert install(root)["schema_upgrade"] == {"from": 0, "to": 2, "applied": True}
        status = learning_status(root)
        with storage.transaction(root, write=True) as (db, _):
            now = migrations.utc_now()
            db.execute("INSERT INTO concepts VALUES (?, ?, 'MQTT', 'mqtt', 'default', '', ?, ?, NULL, 1)",
                       (concept_id, "8950225e61534b628095f706b8dfdbc9", now, now))
        graph.sync("learning")
        node = graph.resolve(reference)
    return status, reference, node


@pytest.mark.parametrize("interrupt", [False, True])
def test_learning_upgrade_result_and_recovery(root, learning_v2, monkeypatch, interrupt):
    from cerebro.core.graph import registry

    original, reference, node = learning_v2
    before = snapshot(root)
    assert next(entry for entry in list_modules(root) if entry["name"] == "learning")["status"] == "installed"
    for args in [("learning", "status", "--json"), ("learning", "concepts", "list")]:
        result = error(invoke(*args), "learning_upgrade_required")
        assert (result["schema_version"], result["supported_schema_version"]) == (2, 8)
    assert snapshot(root) == before
    if interrupt:
        def fail(*_):
            raise ProfileError("Interrupted Graph delivery", "graph_upgrade_required")

        with monkeypatch.context() as patched:
            patched.setattr(registry, "synchronize", fail)
            error(invoke("modules", "install", "learning"), "graph_upgrade_required", partial=True)
        assert next(entry for entry in list_modules(root) if entry["name"] == "learning")["status"] == "incomplete"
        assert storage.read_status(root)["schema_version"] == 8
    result = invoke("modules", "install", "learning")
    assert result.exit_code == 0, result.output
    data = json.loads(result.stdout)
    assert data["installation"] == "already_installed"
    assert data["schema_upgrade"] == {"from": 8 if interrupt else 2, "to": 8, "applied": not interrupt}
    upgraded = learning_status(root)
    assert upgraded["schema_version"] == 8
    assert upgraded["database_id"] == original["database_id"]
    graph = Graph(root)
    assert graph.resolve(reference) == node
    assert graph.reconcile()["integrity"] == "ok"
    db_before = db_path(root).read_bytes()
    assert install(root)["schema_upgrade"] == {"from": 8, "to": 8, "applied": False}
    assert db_path(root).read_bytes() == db_before


@pytest.mark.parametrize("disabled", [False, True])
def test_unsupported_schema_leaves_installation_state_and_graph_unchanged(root, monkeypatch, disabled):
    from cerebro.modules.learning import migrations

    install(root)
    if disabled:
        execute_module_plan(root, "learning", build_module_plan(root, "learning"))
    inventory = list_modules(root)
    before = snapshot(root)
    legacy = migrations.MIGRATIONS[:2]
    with monkeypatch.context() as patched:
        patched.setattr(storage, "validate_history", lambda db: migrations.validate_history(db, legacy))
        result = error(invoke("modules", "install", "learning"), "unsupported_learning_schema")
        assert (result["schema_version"], result["supported_schema_version"]) == (8, 2)
        if not disabled:
            error(invoke("learning", "status", "--json"), "unsupported_learning_schema")
    assert list_modules(root) == inventory
    assert snapshot(root) == before


@pytest.mark.parametrize(("future", "disabled"), [(False, False), (True, False), (True, True)])
def test_hot_journal_requires_explicit_recovery_before_activation(root, future, disabled):
    from cerebro.modules.learning.migrations import utc_now

    install(root)
    file = db_path(root)
    now = utc_now()
    with storage.transaction(root, write=True) as (db, _):
        db.executemany(
            "INSERT INTO concepts (id, entity_uid, name, name_key, namespace, description, created_at, updated_at, version) "
            "VALUES (?, ?, ?, ?, 'default', ?, ?, ?, 1)",
            [(str(uuid4()), uuid4().hex, f"Test {i}", f"test {i}", "a" * 2500, now, now) for i in range(50)],
        )
    graph = Graph(root)
    graph.sync("learning")
    if disabled:
        execute_module_plan(root, "learning", build_module_plan(root, "learning"))
    if future:
        with sqlite3.connect(file) as db:
            db.execute("PRAGMA user_version=99")
    paths = set(root.rglob("*"))
    inventory = list_modules(root)
    child = """
import os
import sqlite3
import sys

db = sqlite3.connect(sys.argv[1])
db.execute('PRAGMA cache_size=3')
db.execute('BEGIN IMMEDIATE')
db.execute("UPDATE concepts SET description=replace(description, 'a', 'b')")
os._exit(0)
"""
    subprocess.run([sys.executable, "-I", "-c", child, str(file)], check=True, timeout=10)
    journal = file.with_name(file.name + "-journal")
    assert journal.is_file()
    with pytest.raises(sqlite3.OperationalError) as exc:
        with sqlite3.connect(file.as_uri() + "?mode=ro", uri=True) as db:
            db.execute("PRAGMA user_version").fetchone()
    assert exc.value.sqlite_errorcode == sqlite3.SQLITE_READONLY_ROLLBACK

    dirty = snapshot(root)
    error(invoke("modules", "install", "learning"), "learning_database_error")
    assert snapshot(root) == dirty and set(root.rglob("*")) == paths | {journal}

    from cerebro.core.profiles import require_registration
    from recovery_support import restore_latest
    recovered = restore_latest(require_registration(root)["profile_id"])
    assert (Path(recovered["original"]) / journal.relative_to(root)).is_file()
    if not disabled:
        assert graph.reconcile()["integrity"] == "ok"
    assert not journal.exists()
    assert list_modules(root) == inventory
    with sqlite3.connect(file) as db:
        assert db.execute("SELECT DISTINCT description FROM concepts").fetchall() == [("a" * 2500,)]
