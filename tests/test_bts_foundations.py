"""Linux user storage and exact-directory workspace foundations on synthetic data."""

import os

import pytest
from cli_terminal import local_terminal

from cerebro.core import profiles, workspaces
from cerebro.integrations import mcp_bindings
from cerebro.recovery_storage import RecoveryStorage


@pytest.fixture
def home(tmp_path, monkeypatch):
    path = tmp_path / "home"
    path.mkdir(mode=0o700)
    monkeypatch.setenv("HOME", str(path))
    for name in ("XDG_CONFIG_HOME", "XDG_STATE_HOME", "XDG_DATA_HOME", "HERMES_SKILLS_DIR"):
        monkeypatch.delenv(name, raising=False)
    return path


def private_tree(parent, *parts):
    """Create every synthetic ancestor privately, including under a shared umask."""
    for part in parts:
        parent = parent / part
        parent.mkdir(mode=0o700)
    return parent


def test_new_storage_paths_are_private_and_lookup_is_read_only(home):
    assert RecoveryStorage().root == home / ".cerebro/recovery"
    assert workspaces.registry_path() == home / ".cerebro/workspaces.json"
    assert mcp_bindings.config_path() == home / ".cerebro/mcp/bindings.json"
    assert not list(home.iterdir())


def test_home_with_private_application_resources_still_lists_the_catalog(home, monkeypatch):
    import json

    private = home / ".cerebro"
    application = private / "app"
    private.mkdir(mode=0o700)
    application.mkdir(mode=0o700)
    contents = {path.relative_to(home) for path in home.rglob("*")}
    monkeypatch.chdir(home)
    result = cli("modules", "list", "--json")
    assert result.exit_code == 0, result.output
    inventory = json.loads(result.stdout)["modules"]
    assert len(inventory) == 15 and all(item["status"] == "available" for item in inventory)
    assert "workspace_not_registered" in cli("notes", "list").output
    assert cli("init", "--yes").exit_code != 0
    assert {path.relative_to(home) for path in home.rglob("*")} == contents


def test_first_init_rejects_an_uncapturable_entry_before_creating_identity(home, monkeypatch):
    root = home / "workspace"
    root.mkdir(mode=0o700)
    alias = root / "reference"
    alias.symlink_to(home / "unrelated")
    monkeypatch.chdir(root)
    result = cli("init", "--yes")
    assert result.exit_code != 0 and "reference" in result.output
    assert list(root.iterdir()) == [alias]
    assert not (home / ".cerebro").exists()


def test_init_refuses_second_identity_for_a_retained_recovery_path(home, monkeypatch):
    from uuid import uuid4

    root = home / "workspace"
    root.mkdir(mode=0o700)
    identity = str(uuid4())
    storage = RecoveryStorage()
    storage.register_new(root, identity)
    before = storage.catalog()
    monkeypatch.chdir(root)
    result = cli("init", "--yes")
    assert result.exit_code != 0 and identity in result.output and str(root) in result.output
    assert storage.catalog() == before and not list(root.iterdir())


def test_new_init_does_not_follow_unrelated_historical_workspace_paths(home, monkeypatch):
    from uuid import uuid4

    historical = home / "historical"
    historical.mkdir(mode=0o700)
    identity = str(uuid4())
    storage = RecoveryStorage()
    storage.register_new(historical, identity)
    historical.rename(home / "retained")
    historical.symlink_to(home / "retained", target_is_directory=True)
    target = home / "fresh"
    target.mkdir(mode=0o700)
    monkeypatch.chdir(target)
    result = cli("init", "--yes")
    assert result.exit_code == 0, result.output
    assert {item["workspace_path"] for item in storage.catalog()} == {str(historical), str(target)}
    assert not list((home / "retained").iterdir())


@pytest.mark.parametrize("damage", ["unrecognized_directory", "malformed_record"])
def test_new_init_names_the_unreadable_recovery_entry_before_writing(home, monkeypatch, damage):
    from uuid import uuid4

    source = home / "original"
    source.mkdir(mode=0o700)
    storage = RecoveryStorage()
    identity = storage.register_new(source, str(uuid4()))
    if damage == "unrecognized_directory":
        damaged = storage.root / "unrecognized"
        damaged.mkdir(mode=0o700)
    else:
        damaged = storage.root / identity
        (damaged / "catalog.json").write_text("{")
    before = set(storage.root.iterdir())
    target = home / "selected"
    target.mkdir(mode=0o700)
    monkeypatch.chdir(target)
    result = cli("init", "--yes")
    assert result.exit_code != 0 and str(damaged) in result.output
    assert set(storage.root.iterdir()) == before and not list(target.iterdir())


@pytest.mark.parametrize("selector", ["cwd", "directory", "name"])
def test_partial_workspace_rejects_data_commands_with_any_selector(home, monkeypatch, selector):
    import json

    root = home / "workspace"
    root.mkdir(mode=0o700)
    monkeypatch.chdir(root)
    assert cli("init", "--yes").exit_code == 0
    assert cli("workspace", "register", "Example", "--yes").exit_code == 0
    marker = root / ".cerebro/initialization.json"
    state = json.loads(marker.read_bytes())
    marker.write_text(json.dumps({**state, "state": "initializing"}))
    args = {"cwd": [], "directory": ["-d", str(root)], "name": ["-w", "Example"]}[selector]
    result = cli(*args, "notes", "list")
    assert result.exit_code != 0 and "workspace_initialization_incomplete" in result.output
    assert "incomplete" in cli(*args, "workspace", "status").output
    assert cli("init", "--yes").exit_code == 0


def test_retained_recovery_and_registry_are_addressed_in_place(home):
    old = home / ".local/state/cerebro"
    old.mkdir(parents=True, mode=0o700)
    (old / "recovery").mkdir(mode=0o700)
    (old / "workspaces.json").touch(mode=0o600)
    assert RecoveryStorage().root == old / "recovery"
    assert workspaces.registry_path() == old / "workspaces.json"
    private = home / ".cerebro"
    private.mkdir(mode=0o700)
    (private / "recovery").mkdir(mode=0o700)
    with pytest.raises(profiles.ProfileError, match="recovery"):
        RecoveryStorage()
    assert (private / "recovery").is_dir() and (old / "recovery").is_dir()


@pytest.mark.parametrize("kind", ["symlink", "shared", "file", "workspace"])
def test_unsafe_private_home_identifies_directory_without_writes(home, kind):
    private = home / ".cerebro"
    if kind == "symlink":
        private.symlink_to(home.parent, target_is_directory=True)
    elif kind == "file":
        private.touch()
    else:
        private.mkdir(mode=0o700)
        if kind == "shared":
            private.chmod(0o755)
        else:
            (private / "profile.json").touch(mode=0o600)
    before = private.lstat()
    with pytest.raises(profiles.ProfileError, match=str(private)):
        RecoveryStorage()
    assert (private.lstat().st_mode, private.lstat().st_ino) == (before.st_mode, before.st_ino)
    assert not os.path.lexists(private / "recovery")


def cli(*args, answer=""):
    from typer.testing import CliRunner
    from cerebro.core.main_router import app
    return CliRunner().invoke(app, list(args), input=answer)


@pytest.mark.parametrize("answer", ["", "n\n", "yes please\n", "yes\n"])
def test_init_rejects_nonterminal_answers_and_writes_nothing(home, monkeypatch, answer):
    target = home / "Résumé 1"
    target.mkdir(mode=0o700)
    (target / "existing.txt").write_text("unrelated")
    monkeypatch.chdir(target)
    result = cli("init", answer=answer)
    assert "confirmation_required" in result.output and str(target) in result.output
    assert list(target.iterdir()) == [target / "existing.txt"]
    assert not (home / ".cerebro").exists()


def test_init_preserves_unidentified_partial_storage(home, monkeypatch):
    target = home / "partial"
    private = target / ".cerebro"
    target.mkdir(mode=0o700)
    private.mkdir(mode=0o700)
    retained = private / "fragment"
    retained.write_bytes(b"retained")
    monkeypatch.chdir(target)
    result = cli("init", "--yes")
    assert result.exit_code and "invalid_profile" in result.output
    assert list(private.iterdir()) == [retained] and retained.read_bytes() == b"retained"
    assert not (home / ".cerebro").exists()


@pytest.mark.parametrize("kind", ["file", "symlink"])
def test_init_identifies_unsafe_workspace_metadata(home, monkeypatch, kind):
    root = home / "workspace"
    root.mkdir(mode=0o700)
    marker = root / ".cerebro"
    if kind == "symlink":
        marker.symlink_to(home, target_is_directory=True)
    else:
        marker.write_text("unrelated")
    before = marker.lstat()
    monkeypatch.chdir(root)
    result = cli("init", "--yes")
    assert result.exit_code != 0 and str(marker) in result.output
    assert marker.lstat().st_ino == before.st_ino and not (home / ".cerebro").exists()


def test_init_selects_exact_cwd_and_never_redirects(home, monkeypatch):
    target = home / "Résumé 1"
    target.mkdir(mode=0o700)
    (target / "unrelated.txt").write_bytes(b"original")
    monkeypatch.chdir(target)
    with local_terminal("yes") as question:
        result = cli("init")
    assert question.call_count == 1 and str(target) in question.call_args.args[1]
    assert result.exit_code == 0, result.output
    profile = profiles.require_registration(target)
    assert profile["root"] == str(target)
    assert (target / "unrelated.txt").read_bytes() == b"original"
    assert (target / ".cerebro/graph.sqlite3").is_file()
    assert RecoveryStorage().catalog()[0]["workspace_id"] == profile["profile_id"]
    workspaces.register("Existing", target)
    workspaces.activate("Existing")
    child = target / "child"
    child.mkdir(mode=0o700)
    monkeypatch.chdir(child)
    assert cli("notes", "list").exit_code != 0
    assert not list(child.iterdir())
    assert cli("--workspace", "Existing", "init", "--yes").exit_code != 0
    assert not list(child.iterdir())


def test_all_builtin_modules_and_repeat_init_preserve_disabled_data(home, monkeypatch):
    import json
    from cerebro.core.initialization import initialization_status
    from cerebro.modules.notes.service import create_note

    root = home / "data"
    root.mkdir(mode=0o700)
    monkeypatch.chdir(root)
    result = cli("init", "--yes")
    assert result.exit_code == 0, result.output
    expected = {"assets", "bills", "calendar", "companies", "contacts", "forge", "learning", "links",
                "notes", "places", "projects", "shopping", "tasks", "timeline", "workflows"}
    entries = json.loads(cli("modules", "list", "--json").stdout)["modules"]
    assert {entry["name"] for entry in entries if entry["initialized"]} == expected
    create_note(root, title="Local record", content="Synthetic data")
    for name in ("learning", "notes", "timeline"):
        with local_terminal("yes"):
            response = cli("modules", "disable", name)
        assert response.exit_code == 0, response.output
    before = {p: p.read_bytes() for p in (root / ".cerebro").rglob("*") if p.is_file()}
    assert cli("init", "--yes").exit_code == 0
    assert before == {p: p.read_bytes() for p in (root / ".cerebro").rglob("*") if p.is_file()}
    assert initialization_status(root)["ready"]
    entries = json.loads(cli("modules", "list", "--json").stdout)["modules"]
    assert {e["name"] for e in entries if not e["enabled"]} == {"learning", "notes", "timeline"}


def test_ready_needs_timeline_and_respects_retained_alpha4_grants(home, monkeypatch):
    import json
    from cerebro.core import initialization, modules
    from cerebro.core.profiles import registration_scope, register_profile

    root = home / "alpha4"
    root.mkdir(mode=0o700)
    monkeypatch.chdir(root)
    # Reproduce Alpha 4's signed-off set and exact initialization marker.
    old = ["assets", "bills", "calendar", "companies", "contacts", "learning", "links",
           "notes", "projects", "shopping", "tasks"]
    with registration_scope(root):
        profile = register_profile(root)
        for name in old:
            modules.install_module(root, name)
    marker = root / ".cerebro/initialization.json"
    marker.touch(mode=0o600)
    marker.write_text(json.dumps({"version": 1, "root": str(root), "profile_id": profile["profile_id"],
                                  "modules": old, "state": "ready"}))
    prefix = home / "old-app"
    prefix.mkdir(mode=0o700)
    receipt = prefix / "next-installation.json"
    receipt.touch(mode=0o600)
    receipt.write_text(json.dumps({"prefix": str(prefix)}))
    grant = mcp_bindings.authorize(prefix, root, "old-client", ["all"])
    before = mcp_bindings.config_path().read_bytes()
    state = initialization.initialization_status(root)
    assert not state["ready"] and state["pending_modules"] == ["timeline", "places", "forge", "workflows"]
    assert cli("notes", "list").exit_code == 0
    assert cli("init", "--yes").exit_code == 0
    assert initialization.initialization_status(root)["ready"]
    assert mcp_bindings.config_path().read_bytes() == before
    assert {"timeline", "places", "forge", "workflows"}.isdisjoint(grant["modules"])


@pytest.mark.parametrize("arguments", [
    ["modules", "install", "notes", "--yes"], ["modules", "uninstall", "notes", "--dry-run"],
    ["setup-notes", "--yes"], ["mcp", "call", "cerebro_notes_get"],
])
def test_managed_entry_rejects_removed_routes(home, monkeypatch, capsys, arguments):
    from cerebro.next_cli import main
    target = home / "fresh"
    target.mkdir(mode=0o700)
    monkeypatch.chdir(target)
    with pytest.raises(SystemExit) as stopped:
        main(target, arguments, install_prefix=home / "app")
    assert stopped.value.code != 0
    output = capsys.readouterr()
    assert any(word in (output.out + output.err).lower() for word in ("builtin_module", "unknown", "no such", "invalid choice"))
    assert not list(target.iterdir())


@pytest.mark.parametrize("legacy", [False, True])
def test_init_preserves_nonempty_recovery_without_its_format(home, monkeypatch, legacy):
    base = private_tree(home, ".local", "state", "cerebro") if legacy else private_tree(home, ".cerebro")
    retained = base / "recovery"
    retained.mkdir(mode=0o700)
    evidence = retained / "prior-history"
    evidence.write_bytes(b"retained history")
    target = home / "fresh"
    target.mkdir(mode=0o700)
    monkeypatch.chdir(target)
    result = cli("init", "--yes")
    assert result.exit_code != 0 and str(retained) in result.output
    assert not list(target.iterdir())
    assert list(retained.iterdir()) == [evidence] and evidence.read_bytes() == b"retained history"


def test_init_names_invalid_recovery_format_and_leaves_it_untouched(home, monkeypatch):
    retained = home / ".cerebro/recovery"
    retained.parent.mkdir(mode=0o700)
    retained.mkdir(mode=0o700)
    marker = retained / "format.json"
    marker.touch(mode=0o600)
    marker.write_bytes(b"invalid")
    target = home / "new"
    target.mkdir(mode=0o700)
    monkeypatch.chdir(target)
    result = cli("init", "--yes")
    assert result.exit_code != 0 and str(marker) in result.output
    assert not list(target.iterdir()) and marker.read_bytes() == b"invalid"


def test_missing_required_database_is_not_replaced_with_empty_data(home, monkeypatch):
    from cerebro.core.initialization import initialization_status
    root = home / "partial"
    root.mkdir(mode=0o700)
    monkeypatch.chdir(root)
    assert cli("init", "--yes").exit_code == 0
    database = root / ".cerebro/notes/notes.sqlite3"
    database.rename(home / "retained.sqlite3")
    state = initialization_status(root)
    assert not state["ready"] and "notes" in state["pending_modules"]
    result = cli("init", "--yes")
    assert result.exit_code != 0 and not database.exists()


def test_damaged_catalog_never_reports_ready(home, monkeypatch):
    from cerebro.core import initialization
    root = home / "catalog"
    root.mkdir(mode=0o700)
    monkeypatch.chdir(root)
    assert cli("init", "--yes").exit_code == 0
    inventory = initialization.list_modules
    monkeypatch.setattr(initialization, "list_modules",
                        lambda root: [entry for entry in inventory(root) if entry["name"] != "tasks"])
    state = initialization.initialization_status(root)
    assert not state["ready"] and "tasks" in state["pending_modules"]
    result = cli("init", "--yes")
    assert result.exit_code != 0 and "tasks" in result.output


def test_retired_agent_setup_leaves_workspace_and_project_untouched(home, monkeypatch, capsys):
    import json
    from cerebro.next_cli import main
    root = home / "workspace"
    root.mkdir(mode=0o700)
    project = home / "agent"
    project.mkdir(mode=0o700)
    before = set(home.rglob("*"))
    monkeypatch.chdir(root)
    with pytest.raises(SystemExit) as stopped:
        main(root, ["tools", "install", "hermes", "--directory", str(project), "--groups", "notes", "--yes"],
             install_prefix=home / "app")
    assert stopped.value.code != 0
    captured = capsys.readouterr()
    assert captured.out == ""
    error = json.loads(captured.err)
    assert error["status"] == "error" and error["code"] == "native_tools_retired"
    assert "cerebro mcp --help" in error["message"]
    assert error["recovery"]["command"] == ["mcp", "--help"]
    assert set(home.rglob("*")) == before


def test_retired_tools_list_is_rejected_without_workspace(home, monkeypatch, capsys):
    import json
    from cerebro.next_cli import main

    monkeypatch.chdir(home)
    with pytest.raises(SystemExit) as stopped:
        main(None, ["tools", "list", "--json"], install_prefix=home / ".cerebro/app")
    assert stopped.value.code != 0
    captured = capsys.readouterr()
    assert captured.out == ""
    error = json.loads(captured.err)
    assert error["status"] == "error" and error["code"] == "native_tools_retired"
    assert "cerebro mcp --help" in error["message"]
    assert error["recovery"]["command"] == ["mcp", "--help"]
    assert not list(home.iterdir())


def test_init_refuses_a_missing_disabled_database_after_interruption(home, monkeypatch):
    import json
    root = home / "damaged"
    root.mkdir(mode=0o700)
    monkeypatch.chdir(root)
    assert cli("init", "--yes").exit_code == 0
    with local_terminal("yes"):
        assert cli("modules", "disable", "notes").exit_code == 0
    private = root / ".cerebro"
    marker = private / "initialization.json"
    state = json.loads(marker.read_text())
    state["state"] = "initializing"
    marker.write_text(json.dumps(state))
    db = private / "notes/notes.sqlite3"
    db.rename(home / "retained-notes.sqlite3")
    original = marker.read_bytes()
    refused = cli("init", "--yes")
    assert refused.exit_code != 0 and not db.exists()
    assert (private / "modules/notes.inactive").is_file()
    assert marker.read_bytes() == original


@pytest.mark.parametrize("resource", ["recovery", "mcp"])
def test_init_refuses_redirected_internal_resource_before_registration(home, monkeypatch, resource):
    root = home / "data"
    root.mkdir(mode=0o700)
    private = home / ".cerebro"
    private.mkdir(mode=0o700)
    (private / resource).symlink_to(root, target_is_directory=True)
    monkeypatch.chdir(root)
    result = cli("init", "--yes")
    assert result.exit_code and str(private / resource) in result.output
    assert not list(root.iterdir()) and list(private.iterdir()) == [private / resource]


def test_init_refuses_managed_application_subdirectory(home, monkeypatch, capsys):
    from cerebro.next_cli import main
    prefix = home / "custom-prefix"
    target = prefix / "bin"
    prefix.mkdir(mode=0o700)
    target.mkdir(mode=0o700)
    monkeypatch.chdir(target)
    with pytest.raises(SystemExit) as stopped:
        main(None, ["init", "--yes"], install_prefix=prefix)
    assert stopped.value.code != 0 and "unsafe_path" in capsys.readouterr().err
    assert not list(target.iterdir()) and not (home / ".cerebro").exists()


def test_concurrent_init_keeps_one_recovery_identity(home):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from cerebro.core.initialization import initialize_directory

    root = home / "concurrent"
    root.mkdir(mode=0o700)
    start = Barrier(2)

    def initialize():
        start.wait(timeout=5)
        return initialize_directory(root)["profile_id"]

    with ThreadPoolExecutor(2) as pool:
        ids = [future.result(timeout=30) for future in [pool.submit(initialize), pool.submit(initialize)]]
    assert ids[0] == ids[1]
    assert [row["workspace_id"] for row in RecoveryStorage().catalog()] == ids[:1]


def test_retained_managed_workspace_can_finish_init_at_its_recorded_path(home, monkeypatch, capsys):
    from cerebro.core.modules import install_new_workspace_module
    from cerebro.next_cli import main

    root = private_tree(home, "old-install", "workspace")
    install_new_workspace_module(root, "notes")
    identity = profiles.require_registration(root)["profile_id"]
    monkeypatch.chdir(root)
    with pytest.raises(SystemExit) as result:
        main(root, ["--json", "init", "--yes"], install_prefix=root.parent)
    assert result.value.code == 0, capsys.readouterr()
    assert profiles.require_registration(root)["profile_id"] == identity


def test_history_remains_at_legacy_xdg_path_across_init(home, monkeypatch):
    from pathlib import Path
    from cerebro import recovery_snapshots
    from cerebro.core.modules import install_new_workspace_module

    old = private_tree(home, ".local", "state", "cerebro", "recovery")
    assert RecoveryStorage().root == old
    root = home / "existing"
    root.mkdir(mode=0o700)
    install_new_workspace_module(root, "notes")
    snapshot = recovery_snapshots.snapshot(root)
    archive = Path(snapshot["path"]) / "workspace.tar"
    original = archive.read_bytes()
    monkeypatch.chdir(root)
    result = cli("init", "--yes")
    assert result.exit_code == 0, result.output
    assert archive.read_bytes() == original
    history = recovery_snapshots.generations(snapshot["workspace_id"])["valid"]
    assert snapshot["generation_id"] in {record["manifest"]["generation_id"] for record in history}
    assert not (home / ".cerebro/recovery").exists()


def test_existing_workspace_at_home_remains_readable_without_adopting_its_metadata(home, monkeypatch):
    from cerebro.core.modules import install_new_workspace_module
    root = home.parent / "old-home"
    root.mkdir(mode=0o700)
    install_new_workspace_module(root, "notes")
    identity = profiles.require_registration(root)["profile_id"]
    monkeypatch.setenv("XDG_STATE_HOME", str(home / "old-state"))
    monkeypatch.setenv("HOME", str(root))
    monkeypatch.chdir(root)
    result = cli("notes", "list")
    assert result.exit_code == 0, result.output
    assert profiles.require_registration(root)["profile_id"] == identity
    assert not (root / ".cerebro/recovery").exists()
    assert not (root / ".cerebro/workspaces.json").exists()


@pytest.mark.parametrize("resource", ["registry", "mcp"])
def test_retained_private_file_rejects_an_unsafe_ancestor_before_writing(home, resource):
    import json

    base = home / "historical"
    base.mkdir(mode=0o700)
    if resource == "registry":
        path = base / "cerebro/workspaces.json"
        initial = {"schema_version": 1, "workspaces": [], "active": None}
        store = workspaces._registry
    else:
        path = base / "cerebro/mcp/bindings.json"
        initial = {"schema_version": 1, "bindings": []}
        store = mcp_bindings.store
    path.parent.mkdir(mode=0o700, parents=True)
    path.touch(mode=0o600)
    original = json.dumps(initial).encode()
    path.write_bytes(original)
    base.chmod(0o775)
    from unittest.mock import patch
    with patch.dict(os.environ, {"XDG_STATE_HOME": str(base), "XDG_CONFIG_HOME": str(base)}):
        with pytest.raises(profiles.ProfileError, match=str(base)):
            with store(write=True):
                pytest.fail("Unsafe ancestor accepted for writing")
    assert path.read_bytes() == original and base.stat().st_mode & 0o777 == 0o775


@pytest.mark.parametrize("operation", ["register", "create"])
def test_named_commands_cannot_turn_private_resources_into_workspaces(home, operation):
    private = home / ".cerebro"
    private.mkdir(mode=0o700)
    target = private / "mcp"
    if operation == "register":
        target.mkdir(mode=0o700)
    before = list(private.iterdir())
    result = cli("workspace", operation, "Internal", "-d", str(target), "--yes")
    assert result.exit_code and "unsafe_path" in result.output
    assert list(private.iterdir()) == before
    assert not (target / ".cerebro").exists()


def test_init_refuses_to_replace_lost_graph_in_pre_marker_workspace(home, monkeypatch):
    from cerebro.core.modules import install_new_workspace_module
    root = home / "old"
    root.mkdir(mode=0o700)
    install_new_workspace_module(root, "notes")
    graph = root / ".cerebro/graph.sqlite3"
    graph.rename(home / "retained-graph")
    marker = root / ".cerebro/initialization.json"
    assert not marker.exists()
    before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    monkeypatch.chdir(root)
    result = cli("init", "--yes")
    assert result.exit_code != 0 and "graph_not_initialized" in result.output
    assert {p: p.read_bytes() for p in root.rglob("*") if p.is_file()} == before


def test_missing_distribution_module_is_reported_before_first_registration(home, monkeypatch):
    from cerebro.modules import registration
    catalog = registration.get_module_registrations().copy()
    del catalog["timeline"]
    monkeypatch.setattr(registration, "get_module_registrations", lambda: catalog)
    root = home / "fresh"
    root.mkdir(mode=0o700)
    monkeypatch.chdir(root)
    result = cli("init", "--yes")
    assert result.exit_code and "timeline" in result.output
    assert not list(root.iterdir()) and not (home / ".cerebro").exists()


def test_final_storage_validation_precedes_ready_marker(home, monkeypatch):
    import json
    from cerebro.core import initialization
    root = home / "interrupted"
    root.mkdir(mode=0o700)
    monkeypatch.chdir(root)
    check = initialization._module_current

    def unavailable(root, name):
        if name == "timeline":
            raise profiles.ProfileError("Injected storage validation failure", "invalid_timeline_schema")
        check(root, name)

    with monkeypatch.context() as patch:
        patch.setattr(initialization, "_module_current", unavailable)
        result = cli("init", "--yes")
        assert result.exit_code != 0
        state = json.loads((root / ".cerebro/initialization.json").read_bytes())
        assert state["state"] == "initializing"
    assert cli("init", "--yes").exit_code == 0
    assert initialization.initialization_status(root)["ready"]
