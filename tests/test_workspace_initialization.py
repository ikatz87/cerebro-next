"""A2 default lifecycle acceptance using disposable workspaces and real storage."""

import json
from pathlib import Path
from unittest.mock import patch

import pytest
from cli_terminal import local_terminal
from typer.testing import CliRunner

from cerebro.core import initialization, modules, profiles, workspaces
from cerebro.core.graph.registry import list_entities
from cerebro.core.graph.relationships import create_relationship, get_relationship
from cerebro.core.main_router import app
from cerebro.modules.notes.service import create_note


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    for key in ("HOME", "XDG_STATE_HOME", "XDG_DATA_HOME"):
        path = tmp_path / key.lower()
        path.mkdir(mode=0o700)
        monkeypatch.setenv(key, str(path))
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def invoke(*args):
    result = CliRunner().invoke(app, list(args))
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def create(name="Personal"):
    return Path(invoke("workspace", "create", name, "--yes")["workspace"]["root"])


def snapshot(root):
    return {str(path.relative_to(root)): path.read_bytes() for path in root.rglob("*") if path.is_file()}


def test_complete_default_set_cli_and_retry(isolated):
    root = create()
    identity = profiles.require_registration(root)
    entries = {entry["name"]: entry for entry in modules.list_modules(root)}
    assert {name for name, entry in entries.items() if entry["enabled"]} == set(initialization.DEFAULT_MODULES)
    assert entries["timeline"]["status"] == entries["places"]["status"] == "installed"
    assert (root / ".cerebro/graph.sqlite3").is_file()
    assert initialization.initialization_status(root)["ready"]
    for command in (
        ["assets", "list"], ["bills", "list"], ["calendar", "list"],
        ["organizations", "list"], ["companies", "list"], ["places", "list"], ["contacts", "list"], ["learning", "status", "--json"],
        ["links", "list"], ["notes", "list"], ["projects", "list"],
        ["shopping", "list"], ["tasks", "list"], ["timeline", "list"],
    ):
        invoke("-d", str(root), *command)
    note = create_note(root, title="Retained", content="Synthetic data")
    skill = root / ".cerebro/notes/skills/skill.md"
    skill.write_text("Customized instructions\n")
    before = snapshot(root)
    invoke("workspace", "create", "Personal", "--yes")
    assert invoke("-d", str(root), "user", "--json")["data"] == {"state": "unconfigured"}
    assert not (root / ".cerebro/user.sqlite3").exists()
    assert snapshot(root) == before
    assert profiles.require_registration(root) == identity
    assert invoke("-d", str(root), "notes", "get", note["id"])["data"]["id"] == note["id"]


def test_disable_enable_retains_bytes_graph_and_isolation(isolated):
    first, second = create("First"), create("Second")
    a = create_note(first, title="A", content="A")
    create_note(first, title="B", content="B")
    nodes = list_entities(first, module_key="notes")
    edge = create_relationship(first, nodes[0]["node_uid"], nodes[1]["node_uid"], "RELATED_TO")
    before, other = snapshot(first), snapshot(second)
    with local_terminal("yes"):
        invoke("-d", str(first), "modules", "disable", "notes")
    assert {key: value for key, value in snapshot(first).items() if not key.endswith("notes.inactive")} == before
    assert not get_relationship(first, edge["relationship_uid"], include_inactive=True)["usable"]
    denied = CliRunner().invoke(app, ["-d", str(first), "notes", "get", a["id"]])
    assert denied.exit_code == 1 and "module_disabled" in denied.output
    entry = next(item for item in modules.list_modules(first) if item["name"] == "notes")
    assert entry["initialized"] and not entry["available"] and entry["status"] == "disabled"
    with local_terminal("yes"):
        invoke("-d", str(first), "modules", "enable", "notes")
    with local_terminal("yes"):
        invoke("-d", str(first), "modules", "enable", "notes")
    assert snapshot(first) == before
    assert snapshot(second) == other
    assert list_entities(first, module_key="notes") == nodes
    assert get_relationship(first, edge["relationship_uid"]) == edge


@pytest.mark.parametrize("name", initialization.DEFAULT_MODULES)
def test_every_module_obeys_disable_and_reenable(isolated, name):
    root = create()
    before = snapshot(root)
    modules.set_module_enabled(root, name, False)
    with pytest.raises(profiles.ProfileError) as error:
        modules.ensure_module_enabled(root, name)
    assert error.value.code == "module_disabled"
    if name == "learning":
        from cerebro.modules.learning.storage import read_status
        with pytest.raises(profiles.ProfileError, match="disabled"):
            read_status(root)
    if name == "bills":
        from cerebro.modules.bills.storage import transaction
        with pytest.raises(profiles.ProfileError, match="disabled"), transaction(root):
            pass
    modules.set_module_enabled(root, name, True)
    assert snapshot(root) == before


@pytest.mark.parametrize("failed_module", ["assets", "learning", "tasks"])
def test_interrupted_initialization_safe_retry(isolated, failed_module):
    real = initialization.install_module

    def fail(root, name, **kwargs):
        if name == failed_module:
            raise OSError("Injected interruption")
        return real(root, name, **kwargs)

    with patch.object(initialization, "install_module", side_effect=fail):
        result = CliRunner().invoke(app, ["workspace", "create", "Interrupted", "--yes"])
    assert result.exit_code == 1
    root = workspaces.default_directory("Interrupted")
    identity = profiles.require_registration(root)
    assert not initialization.initialization_status(root)["ready"]
    assert not invoke("-d", str(root), "workspace", "status")["workspace"]["initialization"]["ready"]
    invoke("-d", str(root), "workspace", "initialize", "--yes")
    assert initialization.initialization_status(root)["ready"]
    assert profiles.require_registration(root) == identity
    before = snapshot(root)
    invoke("-d", str(root), "workspace", "initialize", "--yes")
    assert snapshot(root) == before


def test_existing_workspace_reads_registration_and_upgrade_do_not_initialize(isolated):
    root = isolated / "Legacy"
    root.mkdir(mode=0o700)
    profiles.register_profile(root)
    modules.install_module(root, "notes")
    create_note(root, title="Old", content="Preserved")
    before = snapshot(root)
    invoke("workspace", "register", "Legacy", "-d", str(root), "--yes")
    invoke("-d", str(root), "workspace", "status")
    invoke("-d", str(root), "modules", "list", "--json")
    invoke("-d", str(root), "notes", "list")
    assert snapshot(root) == before
    assert initialization.initialization_status(root)["state"] == "not_requested"
    modules.install_module(root, "notes")
    assert not (root / ".cerebro/initialization.json").exists()
    assert not (root / ".cerebro/tasks").exists()


def test_initialization_consent_and_marker_validation(isolated):
    root = isolated / "existing"
    root.mkdir(mode=0o700)
    profiles.register_profile(root)
    before = snapshot(root)
    result = CliRunner().invoke(app, ["-d", str(root), "workspace", "initialize"], input="")
    assert result.exit_code == 1 and "confirmation_required" in result.output
    assert snapshot(root) == before
    invoke("-d", str(root), "workspace", "initialize", "--yes")
    marker = root / ".cerebro/initialization.json"
    state = json.loads(marker.read_text())
    state["profile_id"] = "unrelated"
    marker.write_text(json.dumps(state))
    before = snapshot(root)
    with pytest.raises(profiles.ProfileError) as error:
        initialization.initialize_workspace(root)
    assert error.value.code == "invalid_initialization"
    assert snapshot(root) == before


def test_enable_does_not_install_uninstalled_modules(isolated):
    root = create()
    plan = modules.build_module_plan(root, "notes")
    modules.execute_module_plan(root, "notes", plan)
    before = snapshot(root)
    with pytest.raises(profiles.ProfileError) as error:
        modules.set_module_enabled(root, "notes", True)
    assert error.value.code == "module_not_installed"
    assert "cerebro modules install" not in str(error.value)
    assert snapshot(root) == before


def test_graph_sync_while_disabled_retains_entity_state(isolated):
    from cerebro.modules.graph_adapters import sync_workspace
    root = create()
    create_note(root, title="A", content="Retained")
    nodes = list_entities(root, module_key="notes")
    graph = root / ".cerebro/graph.sqlite3"
    before = graph.read_bytes()
    modules.set_module_enabled(root, "notes", False)
    sync_workspace(root)
    assert graph.read_bytes() == before
    modules.set_module_enabled(root, "notes", True)
    assert list_entities(root, module_key="notes") == nodes


def test_retry_after_storage_commit_and_skill_failure(isolated):
    from dataclasses import replace
    original = modules._registration
    broken = original("notes")

    def interrupted(root, skills):
        broken.seed_skill(root, skills)
        raise OSError("Injected interruption after database and skill commit")

    def registration(name):
        return replace(broken, seed_skill=interrupted) if name == "notes" else original(name)

    with patch.object(modules, "_registration", side_effect=registration):
        result = CliRunner().invoke(app, ["workspace", "create", "Interrupted", "--yes"])
    assert result.exit_code == 1
    root = workspaces.default_directory("Interrupted")
    assert not initialization.initialization_status(root)["ready"]
    identity = profiles.require_registration(root)
    database = root / ".cerebro/notes/notes.sqlite3"
    before = database.read_bytes()
    invoke("workspace", "create", "Interrupted", "--yes")
    assert database.read_bytes() == before
    assert profiles.require_registration(root) == identity
    assert initialization.initialization_status(root)["ready"]


def test_explicit_migration_required_without_data_changes(isolated):
    import os
    import sqlite3
    from uuid import uuid4
    from cerebro.modules.learning.migrations import MIGRATIONS, migrate, utc_now

    root = isolated / "older"
    root.mkdir(mode=0o700)
    profile = profiles.register_profile(root)
    folder = root / ".cerebro/learning"
    folder.mkdir(mode=0o700)
    path = folder / "learning.sqlite3"
    with sqlite3.connect(path) as db:
        migrate(db, migrations=MIGRATIONS[:1], initialize=lambda db: db.execute(
            "INSERT INTO learning_metadata VALUES (1, ?, ?, ?, ?, ?)",
            (str(uuid4()), profile["profile_id"], str(root), os.getuid(), utc_now())))
    path.chmod(0o600)
    before = path.read_bytes()
    with pytest.raises(profiles.ProfileError) as error:
        initialization.initialize_workspace(root)
    assert error.value.code == "migration_required"
    assert path.read_bytes() == before
    assert not initialization.initialization_status(root)["ready"]
    # Model a separately authorized legacy schema migration, then retry init.
    modules.install_module(root, "learning")
    initialization.initialize_workspace(root)
    assert initialization.initialization_status(root)["ready"]
    # A valid installation receipt must not hide an older retained schema.
    path.write_bytes(before)
    assert not initialization.initialization_status(root)["ready"]
    with pytest.raises(profiles.ProfileError) as error:
        initialization.initialize_workspace(root)
    assert error.value.code == "migration_required"
    assert path.read_bytes() == before
    modules.install_module(root, "learning")
    initialization.initialize_workspace(root)
    assert initialization.initialization_status(root)["ready"]


@pytest.mark.parametrize(("storage", "code"), [
    ("current", "workspace_initialization_incomplete"),
    ("foreign", "learning_profile_mismatch"),
    ("corrupt", "learning_database_error"),
])
def test_unconfirmed_learning_storage_stays_inactive(isolated, storage, code):
    import os
    import sqlite3
    from uuid import uuid4

    from cerebro.modules.learning.migrations import MIGRATIONS, migrate, utc_now

    root = isolated / "retained"
    root.mkdir(mode=0o700)
    profile = profiles.register_profile(root)
    folder = root / ".cerebro/learning"
    folder.mkdir(mode=0o700)
    path = folder / "learning.sqlite3"
    if storage == "corrupt":
        path.write_bytes(b"not a SQLite database")
    else:
        profile_id = str(uuid4()) if storage == "foreign" else profile["profile_id"]
        migrations = MIGRATIONS[:1] if storage == "foreign" else MIGRATIONS
        with sqlite3.connect(path) as db:
            migrate(db, migrations=migrations, initialize=lambda db: db.execute(
                "INSERT INTO learning_metadata VALUES (1, ?, ?, ?, ?, ?)",
                (str(uuid4()), profile_id, str(root), os.getuid(), utc_now())))
    before = snapshot(root)
    with pytest.raises(profiles.ProfileError) as error:
        initialization.initialize_workspace(root)
    assert error.value.code == code
    assert snapshot(root) == before
    assert "learning" not in modules.available_module_keys(root)


def test_availability_never_grants_integration_authorization(isolated):
    from cerebro.native_tools import Effect, NativeToolEngine
    root = create()
    note = create_note(root, title="Private", content="Retained")
    denied = NativeToolEngine(root)
    reader = NativeToolEngine(root, allowed_effects=(Effect.READ,))
    arguments = {"title": "Unauthorized", "content": "Must not commit"}
    for enabled in (False, True, True):
        modules.set_module_enabled(root, "notes", enabled)
        before = snapshot(root)
        result = denied.execute("cerebro_notes_get", {"note_id": note["id"]})
        assert result["error"]["code"] == "not_authorized"
        result = reader.execute("cerebro_notes_create", arguments)
        assert result["error"]["code"] == "not_authorized"
        result = reader.execute("cerebro_notes_get", {"note_id": note["id"]})
        assert result["status"] == ("ok" if enabled else "rejected")
        if not enabled:
            assert result["error"]["code"] == "module_disabled"
        assert snapshot(root) == before


def test_foreign_availability_marker_fails_closed(isolated):
    root = create()
    modules.set_module_enabled(root, "notes", False)
    path = root / ".cerebro/modules/notes.inactive"
    state = json.loads(path.read_text())
    state["profile_id"] = "foreign-workspace"
    path.write_text(json.dumps(state))
    before = snapshot(root)
    with pytest.raises(profiles.ProfileError) as error:
        modules.set_module_enabled(root, "notes", True)
    assert error.value.code == "unsafe_module"
    assert snapshot(root) == before
