"""A1 registry, identity, consent, precedence and failure acceptance."""

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
from typer.testing import CliRunner

from cerebro.core import profiles, workspaces
from cerebro.core.cli_common import resolve_workspace
from cerebro.core.main_router import app


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    for key, leaf in (("HOME", "home"), ("XDG_STATE_HOME", "state"), ("XDG_DATA_HOME", "data")):
        path = tmp_path / leaf
        path.mkdir(mode=0o700)
        monkeypatch.setenv(key, str(path))
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def run(*args, input=""):
    result = CliRunner().invoke(app, list(args), input=input)
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


def registered(base, name):
    root = base / name
    root.mkdir(mode=0o700)
    return workspaces.register(name, root)


@pytest.mark.parametrize("state_mode", [0o755, 0o775])
def test_default_creation_with_vm_home_and_state_permissions(isolated, monkeypatch, state_mode):
    home = Path.home()
    home.chmod(0o750)
    state = home / ".local/state"
    state.mkdir(parents=True)
    state.parent.chmod(0o755)
    state.chmod(state_mode)
    monkeypatch.delenv("XDG_STATE_HOME")
    monkeypatch.delenv("XDG_DATA_HOME")
    monkeypatch.chdir(home)
    assert profiles.resolve_workspace() == home
    for name in ("personal", "business"):
        result = CliRunner().invoke(app, ["workspace", "create", name, "--yes"])
        if state_mode == 0o775:
            assert result.exit_code == 1 and "unsafe_permissions" in result.output
            assert not (state / "cerebro").exists()
            assert not (home / ".local/share/cerebro").exists()
        else:
            assert result.exit_code == 0, result.output
            entry = json.loads(result.stdout)["workspace"]
            assert Path(entry["root"]) == home / ".local/share/cerebro/workspaces" / name
            assert entry["initialization"]["ready"]
    assert state.stat().st_mode & 0o777 == state_mode
    assert home.stat().st_mode & 0o777 == 0o750
    assert not (home / "Cerebro").exists()


def test_named_workspace_administration_does_not_validate_unrelated_cwd(isolated, monkeypatch):
    unrelated = isolated / "unrelated"
    unrelated.mkdir(mode=0o700)
    unrelated.chmod(0o777)
    monkeypatch.chdir(unrelated)
    with pytest.raises(profiles.ProfileError) as rejected:
        profiles.resolve_workspace()
    assert rejected.value.code == "unsafe_permissions"
    entry = run("workspace", "create", "personal", "--yes")["workspace"]
    assert entry["initialization"]["ready"]
    assert run("workspace", "list")["workspaces"][0]["profile_id"] == entry["profile_id"]
    assert run("workspace", "activate", "personal")["workspace"]["profile_id"] == entry["profile_id"]
    assert list(unrelated.iterdir()) == []
    assert unrelated.stat().st_mode & 0o777 == 0o777


@pytest.mark.parametrize("level", ["root", "group", "command"])
@pytest.mark.parametrize("answer", ["", "n\n", "Y\n"])
def test_module_interactive_directory_replaces_selection_and_requires_consent(isolated, level, answer):
    first, second = isolated / "first", isolated / "second"
    first.mkdir(mode=0o700)
    second.mkdir(mode=0o700)
    commands = {"root": ["-d", str(first), "modules", "install", "contacts"],
                "group": ["modules", "-d", str(first), "install", "contacts"],
                "command": ["modules", "install", "contacts", "-d", str(first)]}
    result = CliRunner().invoke(app, commands[level], input=f"D\n{second}\n{answer}")
    assert list(first.iterdir()) == []
    assert result.stderr.count("This workspace is not registered.") == 2
    if not answer:
        assert result.exit_code == 1
        assert json.loads(result.stderr.splitlines()[-1])["code"] == "confirmation_required"
        assert list(second.iterdir()) == []
    elif answer == "n\n":
        assert result.exit_code == 0 and json.loads(result.stdout)["status"] == "cancelled"
        assert list(second.iterdir()) == []
    else:
        assert result.exit_code == 0, result.output
        assert json.loads(result.stdout)["status"] == "success"
        assert profiles.require_registration(second)["workspace_root"] == str(second)


def test_consent_and_read_only_discovery(isolated):
    root = isolated / "new"
    for command in ("create", "register"):
        for answer in ("", "N\n", "Y \n", "yes please\n"):
            result = CliRunner().invoke(app, ["workspace", command, "Example", "-d", str(root)], input=answer)
            if not answer:
                assert result.exit_code == 1 and '"code": "confirmation_required"' in result.output
            else:
                assert result.exit_code == 0 and json.loads(result.stdout)["status"] == "cancelled"
            assert not root.exists()
            assert not workspaces.registry_path().exists()
    assert run("workspace", "list")["workspaces"] == []
    assert not workspaces.registry_path().parent.exists()
    result = CliRunner().invoke(app, ["workspace", "status"])
    assert result.exit_code == 1 and "workspace_not_registered" in result.output
    assert not workspaces.registry_path().exists()


def test_default_custom_and_preserved_legacy_identity(isolated):
    created = run("workspace", "create", "Personal", "-y")["workspace"]
    assert Path(created["root"]) == isolated / "data/cerebro/workspaces/Personal"
    assert created["initialization"]["ready"]
    assert (Path(created["root"]) / ".cerebro/profile.json").is_file()
    assert json.loads(workspaces.registry_path().read_text())["active"] is None
    custom = isolated / "custom"
    run("workspace", "create", "Office", "-d", str(custom), input="yes\n")
    profile_file = custom / ".cerebro/profile.json"
    profile = json.loads(profile_file.read_text())
    profile.pop("workspace_root")
    profile["extra_metadata"] = {"preserve": "✓"}
    profile_file.write_text(json.dumps(profile))
    before = profile_file.read_bytes()
    assert workspaces.register("Office", custom)["profile_id"] == profile["profile_id"]
    assert profile_file.read_bytes() == before
    legacy = isolated / "legacy"
    legacy.mkdir(mode=0o700)
    identity = profiles.register_profile(legacy)["profile_id"]
    assert run("workspace", "register", "Legacy", "-d", str(legacy), "-y")["workspace"]["profile_id"] == identity
    assert len(run("workspace", "list")["workspaces"]) == 3


@pytest.mark.parametrize("name", ["", " bad", "bad ", "../bad", "9start", "bad/dir", "bad\nname", "a" * 65, "a  b", "a."])
def test_invalid_names_have_no_writes(isolated, name):
    with pytest.raises(profiles.ProfileError, match="workspace name"):
        workspaces.register(name, isolated / "missing", create=True)
    assert not workspaces.registry_path().parent.exists()


def test_uniqueness_uuid_and_selector_conflicts(isolated):
    first = registered(isolated, "First")
    other = isolated / "other"
    other.mkdir(mode=0o700)
    before = workspaces.registry_path().read_bytes()
    for name, root in (("first", other), ("Other", Path(first["root"]))):
        with pytest.raises(profiles.ProfileError):
            workspaces.register(name, root)
    assert workspaces.registry_path().read_bytes() == before
    assert not (other / ".cerebro").exists()
    assert workspaces.select("FIRST") == Path(first["root"])
    assert workspaces.select(first["profile_id"]) == Path(first["root"])
    result = CliRunner().invoke(app, ["-w", "First", "notes", "-d", str(other), "list"])
    assert result.exit_code == 1 and "workspace_selector_conflict" in result.output
    for args in (("-w", "First", "-d", str(other), "workspace", "status"),
                 ("-d", str(other), "workspace", "activate", "First"),
                 ("-d", str(other), "workspace", "register", "Other", "-d", first["root"], "-y")):
        result = CliRunner().invoke(app, list(args))
        assert result.exit_code == 1 and "workspace_selector_conflict" in result.output


def test_precedence_activation_processes_and_invalid_targets(isolated, monkeypatch):
    first, second = registered(isolated, "First"), registered(isolated, "Second")
    run("workspace", "activate", "First")
    assert workspaces.select() == Path(first["root"])
    project = Path(__file__).resolve().parents[1]
    environment = {**os.environ, "PYTHONPATH": str(project)}
    result = subprocess.run([sys.executable, "-m", "cerebro", "workspace", "status"],
                            cwd=isolated, env=environment, capture_output=True, text=True, check=True)
    assert json.loads(result.stdout)["workspace"]["profile_id"] == first["profile_id"]
    monkeypatch.chdir(second["root"])
    assert workspaces.select() == Path(second["root"])
    assert workspaces.select("First") == Path(first["root"])
    assert workspaces.select(directory=Path(first["root"])) == Path(first["root"])
    child = Path(second["root"]) / "child"
    child.mkdir(mode=0o700)
    monkeypatch.chdir(child)
    assert workspaces.select() == Path(first["root"])
    before = workspaces.registry_path().read_bytes()
    for selector in ("Unknown", "Second"):
        if selector == "Second":
            profile = Path(second["root"]) / ".cerebro/profile.json"
            value = json.loads(profile.read_text())
            value["profile_id"] = first["profile_id"]
            profile.write_text(json.dumps(value))
        with pytest.raises(profiles.ProfileError):
            workspaces.activate(selector)
        with pytest.raises(profiles.ProfileError):
            workspaces.select(selector)
        assert workspaces.registry_path().read_bytes() == before
    monkeypatch.chdir(second["root"])
    with pytest.raises(profiles.ProfileError) as mismatch:
        workspaces.select()
    assert mismatch.value.code == "profile_mismatch"
    monkeypatch.chdir(isolated)
    Path(first["root"]).rename(isolated / "moved")
    with pytest.raises(profiles.ProfileError):
        workspaces.select()
    assert workspaces.registry_path().read_bytes() == before


def test_failed_atomic_publish_preserves_active_and_registration_retry(isolated, monkeypatch):
    from cerebro.core import modules

    first, second = registered(isolated, "First"), registered(isolated, "Second")
    workspaces.activate("First")
    before = workspaces.registry_path().read_bytes()
    original = modules.os.replace
    existing = set(workspaces.registry_path().parent.iterdir())

    def failed(source, destination, *args, **kwargs):
        if destination == "workspaces.json":
            raise OSError("injected publication failure")
        return original(source, destination, *args, **kwargs)

    monkeypatch.setattr(modules.os, "replace", failed)
    with pytest.raises(OSError):
        workspaces.activate("Second")
    assert workspaces.registry_path().read_bytes() == before
    third = isolated / "third"
    third.mkdir(mode=0o700)
    with pytest.raises(OSError):
        workspaces.register("Third", third)
    identity = profiles.require_registration(third)["profile_id"]
    assert workspaces.registry_path().read_bytes() == before
    assert set(workspaces.registry_path().parent.iterdir()) == existing
    monkeypatch.setattr(modules.os, "replace", original)
    assert workspaces.register("Third", third)["profile_id"] == identity
    assert workspaces.select() == Path(first["root"])
    assert workspaces.activate("Second")["profile_id"] == second["profile_id"]


def test_concurrent_registration_and_activation(isolated):
    roots = [isolated / f"Workspace{i}" for i in range(6)]
    for root in roots:
        root.mkdir(mode=0o700)
    with ThreadPoolExecutor(max_workers=6) as pool:
        entries = list(pool.map(lambda root: workspaces.register(root.name, root), roots))
    assert len(workspaces.list_workspaces()) == 6
    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(workspaces.activate, [entry["name"] for entry in entries]))
    state = json.loads(workspaces.registry_path().read_text())
    assert state["active"] in {entry["profile_id"] for entry in entries}
    assert workspaces.select() in roots


@pytest.mark.parametrize("kind", ["symlink", "permissions", "owner", "root", "schema", "malformed", "hardlink"])
def test_invalid_registration_never_falls_back(isolated, monkeypatch, kind):
    first, second = registered(isolated, "First"), registered(isolated, "Second")
    workspaces.activate("First")
    root = Path(second["root"])
    profile = root / ".cerebro/profile.json"
    if kind == "symlink":
        target = root / "copy"
        profile.rename(target)
        profile.symlink_to(target)
    elif kind == "permissions":
        profile.chmod(0o644)
    elif kind == "hardlink":
        os.link(profile, root / "copy")
    elif kind == "malformed":
        profile.write_text("{")
    else:
        value = json.loads(profile.read_text())
        value[{"owner": "uid", "root": "root", "schema": "schema_version"}[kind]] = {"owner": -1, "root": first["root"], "schema": 99}[kind]
        profile.write_text(json.dumps(value))
    for action in (lambda: workspaces.select("Second"), lambda: workspaces.select(directory=root),
                   lambda: workspaces.activate("Second")):
        with pytest.raises(profiles.ProfileError):
            action()
    monkeypatch.chdir(root)
    with pytest.raises(profiles.ProfileError):
        workspaces.select()
    assert json.loads(workspaces.registry_path().read_text())["active"] == first["profile_id"]


def test_bound_cli_operation_and_destructive_confirmation(isolated, monkeypatch):
    import click

    first = registered(isolated, "First")
    registered(isolated, "Second")
    workspaces.activate("First")
    with click.Context(click.Command("test")):
        assert resolve_workspace() == Path(first["root"])
        workspaces.activate("Second")
        assert resolve_workspace() == Path(first["root"])
    run("-w", "First", "modules", "install", "notes", "-y")
    run("-w", "Second", "modules", "install", "notes", "-y")
    note = run("-w", "First", "notes", "create", "--title", "Private first", "--content", "Synthetic content")["data"]
    result = CliRunner().invoke(app, ["-w", "First", "notes", "delete", note["id"]], input="n\n")
    assert result.exit_code == 0, result.output
    assert first["root"] in result.stderr and first["profile_id"] in result.stderr
    assert "Private first" in json.dumps(run("-w", "First", "notes", "list"))
    assert "Private first" not in json.dumps(run("-w", "Second", "notes", "list"))


def test_legacy_uuid_spelling_and_uuid_name_rejection(isolated):
    root = isolated / "legacy"
    root.mkdir(mode=0o700)
    profiles.register_profile(root)
    path = root / ".cerebro/profile.json"
    value = json.loads(path.read_text())
    value["profile_id"] = value["profile_id"].replace("-", "").upper()
    path.write_text(json.dumps(value))
    before = path.read_bytes()
    entry = workspaces.register("Legacy", root)
    workspaces.activate(entry["profile_id"])
    assert workspaces.select(entry["profile_id"].lower()) == root
    assert path.read_bytes() == before
    with pytest.raises(profiles.ProfileError):
        workspaces.register("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", isolated / "other", create=True)


@pytest.mark.parametrize("kind", ["symlink", "hardlink", "mode", "json", "nested", "duplicate", "unknown_active", "relative_xdg"])
def test_unsafe_registry_fails_closed(isolated, monkeypatch, kind):
    registered(isolated, "First")
    path = workspaces.registry_path()
    if kind == "symlink":
        target = path.with_name("original.json")
        path.rename(target)
        path.symlink_to(target)
    elif kind == "hardlink":
        os.link(path, path.with_name("copy.json"))
    elif kind == "mode":
        path.chmod(0o644)
    elif kind in {"json", "nested"}:
        path.write_text("{" if kind == "json" else "[" * 2000)
    elif kind == "relative_xdg":
        monkeypatch.setenv("XDG_STATE_HOME", "relative")
    else:
        value = json.loads(path.read_text())
        if kind == "duplicate":
            value["workspaces"].append(value["workspaces"][0])
        else:
            value["active"] = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
        path.write_text(json.dumps(value))
    before = path.read_bytes()
    for action in (workspaces.select, workspaces.list_workspaces, lambda: workspaces.activate("First")):
        with pytest.raises(profiles.ProfileError):
            action()
    assert path.read_bytes() == before


def test_existing_integrations_keep_managed_destination(isolated, monkeypatch):
    from cerebro.integrations import hermes_notes, mcp_server, native_bridge
    from scripts import next_install

    first, second = registered(isolated, "First"), registered(isolated, "Second")
    bound = isolated / "original-managed"
    bound.mkdir(mode=0o700)
    monkeypatch.setattr(next_install, "_validate_prefix", lambda prefix, **kwargs: bound)
    calls = []
    prefixes = []
    def serve(root, args, *, install_prefix):
        prefixes.append(install_prefix)
        calls.append(("mcp", root, args))
    monkeypatch.setattr(mcp_server, "serve", serve)
    monkeypatch.setattr(native_bridge, "serve", lambda root, args: calls.append(("native-tools", root, args)))
    monkeypatch.setattr(hermes_notes, "serve", lambda root: calls.append(("hermes-notes", root, [])))
    for active, cwd in ((first, second), (second, first)):
        workspaces.activate(active["name"])
        monkeypatch.chdir(cwd["root"])
        next_install._launch(isolated / "prefix", ["mcp", "serve", "--allow-write"])
        next_install._launch(isolated / "prefix", ["native-tools", "serve"])
        next_install._launch(isolated / "prefix", ["hermes-notes"])
    assert calls == [("mcp", bound, ["serve", "--allow-write"]),
                     ("native-tools", bound, ["serve"]), ("hermes-notes", bound, [])] * 2
    assert prefixes == [isolated / "prefix"] * 2


def test_new_workspace_creation_failure_can_be_retried_without_new_uuid(isolated, monkeypatch):
    from cerebro.core import modules

    root = isolated / "custom"
    original = modules._publish_file
    monkeypatch.setattr(modules, "_publish_file", lambda *args, **kwargs: (_ for _ in ()).throw(OSError("injected")))
    with pytest.raises(OSError):
        workspaces.register("Custom", root, create=True)
    identity = profiles.require_registration(root)["profile_id"]
    monkeypatch.setattr(modules, "_publish_file", original)
    assert workspaces.register("Custom", root)["profile_id"] == identity


def test_orphaned_workspace_data_is_not_given_a_new_identity(isolated):
    root = isolated / "orphan"
    root.mkdir(mode=0o700)
    profiles.register_profile(root)
    path = root / ".cerebro/profile.json"
    path.unlink()
    data = root / ".cerebro/preserved-data"
    data.write_text("Existing data requiring recovery")
    with pytest.raises(profiles.ProfileError) as failure:
        workspaces.register("Orphan", root)
    assert failure.value.code == "invalid_profile"
    assert not path.exists()
    assert data.read_text() == "Existing data requiring recovery"
    assert not workspaces.registry_path().exists()


def test_directory_fsync_failure_restores_previous_activation(isolated, monkeypatch):
    import stat

    registered(isolated, "First")
    registered(isolated, "Second")
    workspaces.activate("First")
    before = workspaces.registry_path().read_bytes()
    original = os.fsync
    failed = False

    def fail_once(fd):
        nonlocal failed
        if stat.S_ISDIR(os.fstat(fd).st_mode) and not failed:
            failed = True
            raise OSError("injected directory fsync failure after replace")
        return original(fd)

    monkeypatch.setattr(os, "fsync", fail_once)
    with pytest.raises(OSError):
        workspaces.activate("Second")
    assert failed
    assert workspaces.registry_path().read_bytes() == before
    assert workspaces.select() == isolated / "First"


def test_registry_contention_is_bounded_and_preserves_state(isolated, monkeypatch):
    import fcntl

    registered(isolated, "First")
    before = workspaces.registry_path().read_bytes()
    monkeypatch.setattr(profiles, "_WORKSPACE_LOCK_TIMEOUT", 0.01)
    fd = os.open(workspaces.registry_path().parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(profiles.ProfileError) as busy:
            workspaces.activate("First")
        assert busy.value.code == "workspace_busy"
        assert workspaces.registry_path().read_bytes() == before
    finally:
        os.close(fd)
    workspaces.activate("First")


def test_selected_status_does_not_open_other_workspace(isolated, monkeypatch):
    first = registered(isolated, "First")
    registered(isolated, "Second")
    original = profiles._workspace_directory

    def only_selected(root, **kwargs):
        assert Path(root) == Path(first["root"]), "Unexpected access to unrelated workspace"
        return original(root, **kwargs)

    monkeypatch.setattr(profiles, "_workspace_directory", only_selected)
    assert run("-w", "First", "workspace", "status")["workspace"]["name"] == "First"


def test_registry_permission_diagnostics_identify_ancestor(isolated, monkeypatch):
    state = isolated / "unsafe-state"
    state.mkdir(mode=0o700)
    state.chmod(0o775)
    monkeypatch.setenv("XDG_STATE_HOME", str(state))
    with pytest.raises(profiles.ProfileError) as caught:
        workspaces._mkdir(workspaces.registry_path().parent, registry=True)
    assert caught.value.code == "unsafe_permissions"
    text = str(caught.value)
    assert str(state) in text and "0775" in text and "XDG_STATE_HOME" in text and "uid" in text
    assert state.stat().st_mode & 0o777 == 0o775
    assert not (state / "cerebro").exists()
