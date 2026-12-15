"""Deterministic CLI discovery using disposable workspaces and databases."""

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from cerebro.core import modules, profiles, workspaces
from cerebro.core.main_router import app
from test_next_cli import invoke


@pytest.fixture
def environment(tmp_path, monkeypatch):
    (tmp_path / "state").mkdir(mode=0o700)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    monkeypatch.chdir(tmp_path)
    roots = {}
    for name, relative in (("Global", "global"), ("AgentA", "agent-a/workspace"),
                           ("AgentB", "agent-b/workspace")):
        root = tmp_path / relative
        root.parent.mkdir(mode=0o700, exist_ok=True)
        root.mkdir(mode=0o700)
        workspaces.register(name, root)
        modules.install_new_workspace_module(root, "contacts")
        roots[name] = root
    workspaces.activate("Global")
    return roots


def run(*args):
    result = CliRunner().invoke(app, list(args))
    assert result.exit_code == 0, (result.output, result.exception)
    return json.loads(result.stdout)


@pytest.mark.parametrize("layout", ["agent", "root", "metadata"])
def test_local_layouts_read_write_and_source(environment, monkeypatch, layout):
    root = environment["AgentA"]
    cwd = {"agent": root.parent, "root": root, "metadata": root / ".cerebro"}[layout]
    before = workspaces.registry_path().read_bytes()
    monkeypatch.chdir(cwd)
    if cwd != root:
        assert workspaces.select() == cwd
        for args in (("workspace", "status"), ("contacts", "list"), ("contacts", "create", "--name", "Forbidden")):
            denied = CliRunner().invoke(app, list(args))
            assert denied.exit_code != 0 and "workspace_not_registered" in denied.output
        assert run("-w", "AgentA", "contacts", "list")["contacts"] == []
        assert workspaces.registry_path().read_bytes() == before
        return
    status = run("workspace", "status")["workspace"]
    assert (status["root"], status["name"], status["source"]) == (str(root), "AgentA", "LOCAL")
    run("contacts", "create", "--name", "Synthetic local")
    assert len(run("contacts", "list")["contacts"]) == 1
    assert run("-w", "Global", "contacts", "list")["contacts"] == []
    code, stdout, stderr = invoke(environment["Global"], "contacts", "list")
    assert code == 0, stderr
    assert stdout.startswith("Workspace: AgentA [LOCAL]\n\nContacts list\n")
    code, stdout, stderr = invoke(environment["Global"], "contacts", "list", "--json")
    assert code == 0, stderr
    assert "source" not in json.loads(stdout)
    assert "Workspace:" not in stdout
    assert workspaces.registry_path().read_bytes() == before


def test_agents_have_independent_databases(environment, monkeypatch):
    for name in ("AgentA", "AgentB"):
        monkeypatch.chdir(environment[name])
        run("contacts", "create", "--name", name)
    for name in ("AgentA", "AgentB", "Global"):
        monkeypatch.chdir(environment[name])
        contacts = run("contacts", "list")["contacts"]
        assert [item["name"] for item in contacts] == ([] if name == "Global" else [name])


@pytest.mark.parametrize("location", ["unrelated", "nested", "descendant"])
def test_no_recursive_discovery(environment, tmp_path, monkeypatch, location):
    cwd = {"unrelated": tmp_path / "elsewhere", "nested": environment["AgentA"] / "nested",
           "descendant": tmp_path / "container"}[location]
    cwd.mkdir(mode=0o700)
    if location == "descendant":
        (cwd / "nested/workspace").mkdir(parents=True)
    monkeypatch.chdir(cwd)
    assert workspaces.select() == cwd
    code, stdout, stderr = invoke(environment["AgentA"], "contacts", "list")
    assert code != 0 and not stdout and "workspace_not_registered" in stderr
    assert run("-w", "Global", "contacts", "list")["contacts"] == []


@pytest.mark.parametrize("selector", ["name", "directory"])
def test_explicit_selection_overrides_invalid_local(environment, monkeypatch, selector):
    root = environment["AgentA"]
    monkeypatch.chdir(root.parent)
    (root / ".cerebro/profile.json").write_text("{")
    args = ["-w", "Global"] if selector == "name" else ["-d", str(environment["Global"])]
    assert run(*args, "workspace", "status")["workspace"]["source"] == "EXPLICIT"
    code, stdout, stderr = invoke(root, *args, "contacts", "list")
    assert code == 0, stderr
    assert stdout.startswith("Workspace: Global [EXPLICIT]\n")


@pytest.mark.parametrize("kind", ["missing_registration", "malformed", "permissions", "identity",
                                  "file", "symlink", "dangling", "initialization", "incomplete"])
def test_invalid_child_fails_closed_without_writes(environment, monkeypatch, tmp_path, kind):
    agent = tmp_path / "invalid-agent"
    agent.mkdir(mode=0o700)
    root = agent / "workspace"
    if kind == "file":
        root.write_text("not a directory")
    elif kind in {"symlink", "dangling"}:
        root.symlink_to(environment["AgentA"] if kind == "symlink" else agent / "absent")
    else:
        root.mkdir(mode=0o700)
        if kind != "missing_registration":
            profiles.register_profile(root)
            profile = root / ".cerebro/profile.json"
            if kind == "malformed":
                profile.write_text("{")
            elif kind == "permissions":
                profile.chmod(0o644)
            elif kind == "identity":
                value = json.loads(profile.read_text())
                value.update(root=str(environment["Global"]), workspace_root=str(environment["Global"]))
                profile.write_text(json.dumps(value))
            else:
                from cerebro.core.initialization import CURRENT_VERSION, DEFAULT_MODULES
                value = {"version": CURRENT_VERSION, "root": str(root), "profile_id": profiles.require_registration(root)["profile_id"],
                         "modules": list(DEFAULT_MODULES), "state": "initializing"}
                state = root / ".cerebro/initialization.json"
                state.write_text("{" if kind == "initialization" else json.dumps(value))
                state.chmod(0o600)
    before = workspaces.registry_path().read_bytes()
    monkeypatch.chdir(agent)
    snapshot = {path: path.read_bytes() for path in agent.rglob("*") if path.is_file() and not path.is_symlink()}
    for args in (("workspace", "status"), ("contacts", "list"), ("contacts", "create", "--name", "Forbidden")):
        result = CliRunner().invoke(app, list(args))
        assert result.exit_code == 1, result.output
    assert snapshot == {path: path.read_bytes() for path in agent.rglob("*") if path.is_file() and not path.is_symlink()}
    assert workspaces.registry_path().read_bytes() == before
    assert run("-w", "Global", "contacts", "list")["contacts"] == []


def test_registered_child_is_selected_only_explicitly_from_parent(environment, monkeypatch):
    parent = environment["AgentA"]
    child = parent / "workspace"
    child.mkdir(mode=0o700)
    profiles.register_profile(child)
    monkeypatch.chdir(parent)
    assert run("workspace", "status")["workspace"]["root"] == str(parent)
    status = run("-d", str(child), "workspace", "status")["workspace"]
    assert status["root"] == str(child)
    assert status["name"] is None
    assert status["source"] == "EXPLICIT"


def test_selection_never_probes_child_access(environment, monkeypatch):
    monkeypatch.chdir(environment["AgentA"].parent)
    original = Path.lstat

    def denied(path):
        if path == environment["AgentA"]:
            raise PermissionError("Synthetic denied candidate access")
        return original(path)

    monkeypatch.setattr(Path, "lstat", denied)
    assert workspaces.select() == environment["AgentA"].parent


@pytest.mark.parametrize("layout", ["root_child", "metadata_child", "metadata_root"])
@pytest.mark.parametrize("valid", [False, True])
def test_nested_layouts_never_redirect_the_current_directory(environment, monkeypatch, layout, valid):
    root = environment["AgentA"]
    cwd = root if layout == "root_child" else root / ".cerebro"
    other = cwd / "workspace" if layout != "metadata_root" else cwd
    if other != cwd:
        other.mkdir(mode=0o700)
    if valid:
        profiles.register_profile(other)
    elif layout == "metadata_root":
        (cwd / ".cerebro").mkdir(mode=0o700)
    monkeypatch.chdir(cwd)
    before = workspaces.registry_path().read_bytes()
    if layout == "root_child" or layout == "metadata_root" and valid:
        assert run("workspace", "status")["workspace"]["root"] == str(cwd)
    else:
        denied = CliRunner().invoke(app, ["workspace", "status"])
        assert denied.exit_code != 0 and "workspace_not_registered" in denied.output
    if layout == "root_child":
        run("contacts", "create", "--name", "Exact root")
        assert [contact["name"] for contact in run("contacts", "list")["contacts"]] == ["Exact root"]
    else:
        denied = CliRunner().invoke(app, ["contacts", "create", "--name", "Forbidden"])
        assert denied.exit_code != 0
        assert run("-d", str(root), "contacts", "list")["contacts"] == []
    assert run("-w", "Global", "workspace", "status")["workspace"]["source"] == "EXPLICIT"
    assert run("-d", str(root), "workspace", "status")["workspace"]["root"] == str(root)
    assert run("-w", "Global", "contacts", "list")["contacts"] == []
    assert workspaces.registry_path().read_bytes() == before


def test_cwd_alias_uses_physical_root_but_explicit_symlinks_are_rejected(environment, tmp_path, monkeypatch):
    root = environment["AgentA"]
    alias = tmp_path / "alias"
    alias.symlink_to(root, target_is_directory=True)
    monkeypatch.chdir(alias)
    assert Path.cwd() == root
    status = run("workspace", "status")["workspace"]
    assert (status["root"], status["source"]) == (str(root), "LOCAL")
    for directory in (alias, root / ".." / "workspace"):
        result = CliRunner().invoke(app, ["-d", str(directory), "workspace", "status"])
        assert result.exit_code == 1
        assert json.loads(result.stderr)["code"] == "unsafe_path"


def test_symlinked_metadata_fails_without_fallback(environment, monkeypatch):
    root = environment["AgentA"]
    metadata = root / ".cerebro"
    saved = root / "saved-metadata"
    metadata.rename(saved)
    metadata.symlink_to(saved, target_is_directory=True)
    monkeypatch.chdir(root)
    before = workspaces.registry_path().read_bytes()
    with pytest.raises(profiles.ProfileError):
        workspaces.select()
    assert workspaces.registry_path().read_bytes() == before


def test_unnamed_registration_remains_usable(environment, tmp_path, monkeypatch):
    root = tmp_path / "unnamed"
    root.mkdir(mode=0o700)
    profiles.register_profile(root)
    monkeypatch.chdir(root)
    status = run("workspace", "status")["workspace"]
    assert (status["root"], status["name"], status["source"]) == (str(root), None, "LOCAL")
    assert sorted(path.name for path in (root / ".cerebro").iterdir()) == ["profile.json"]


@pytest.mark.parametrize("args", [("--help",), ("--version",), ("skill",), ("graph", "skill"),
                                  ("calendar", "now"), ("contacts", "list", "--help")])
def test_independent_commands_never_resolve_workspace(environment, monkeypatch, args):
    from cerebro import next_cli
    from cerebro.core import cli_common

    monkeypatch.chdir(environment["AgentA"].parent)
    (environment["AgentA"] / ".cerebro/profile.json").write_text("{")

    def unexpected(*args, **kwargs):
        pytest.fail("Workspace-independent commands must not resolve a workspace")

    monkeypatch.setattr(cli_common, "workspace_selectors", unexpected)
    monkeypatch.setattr(next_cli, "version", lambda _: "0.4.28")
    result = CliRunner().invoke(app, list(args))
    assert result.exit_code == 0, result.output
    assert "Workspace:" not in result.output
    for options in (args, ("--json", *args)):
        code, stdout, stderr = invoke(environment["Global"], *options)
        assert code == 0, (stdout, stderr)
        assert "Workspace:" not in stdout + stderr


@pytest.mark.parametrize("json_position", ["root", "group", "command"])
def test_machine_outputs_have_no_workspace_header(environment, monkeypatch, json_position):
    root = environment["AgentA"]
    monkeypatch.chdir(root)
    args = {"root": ("--json", "contacts", "list"), "group": ("contacts", "--json", "list"),
            "command": ("contacts", "list", "--json")}[json_position]
    code, stdout, stderr = invoke(environment["Global"], *args)
    assert code == 0, stderr
    assert json.loads(stdout) == run("contacts", "list")
    assert "Workspace:" not in stdout + stderr
    code, stdout, stderr = invoke(environment["Global"], "workspace")
    assert code == 0 and stdout.strip() == str(root), stderr
    code, stdout, stderr = invoke(environment["Global"], "contacts", "skill")
    assert code == 0 and "Workspace:" not in stdout, stderr


@pytest.mark.parametrize("location,expected", [("agent", "Global"), ("root", "AgentA")])
def test_administrative_activation_retains_exact_cwd_semantics(environment, monkeypatch, location, expected):
    root = environment["AgentA"]
    if location == "root":
        # A child workspace cannot redirect administrative activation.
        (root / "workspace").mkdir(mode=0o700)
    monkeypatch.chdir(root.parent if location == "agent" else root)
    assert run("workspace", "activate")["workspace"]["name"] == expected
    assert run("workspace", "activate", "AgentB")["workspace"]["name"] == "AgentB"
    assert run("workspace", "activate", "-d", str(root))["workspace"]["name"] == "AgentA"


def test_administration_is_independent_of_invalid_local_candidate(environment, tmp_path, monkeypatch):
    monkeypatch.chdir(environment["AgentA"].parent)
    (environment["AgentA"] / ".cerebro/profile.json").write_text("{")
    assert len(run("workspace", "list")["workspaces"]) == 3
    created = run("workspace", "create", "Created", "-d", str(tmp_path / "new"), "-y")["workspace"]
    assert created["initialization"]["ready"]
    registered = tmp_path / "registered"
    registered.mkdir(mode=0o700)
    assert run("workspace", "register", "Registered", "-d", str(registered), "-y")["workspace"]["root"] == str(registered)
    assert run("workspace", "activate", "Global")["workspace"]["name"] == "Global"


def test_explicit_initialization_retry_remains_available(environment, monkeypatch):
    from cerebro.core.initialization import CURRENT_VERSION, DEFAULT_MODULES

    root = environment["AgentA"]
    state = root / ".cerebro/initialization.json"
    state.write_text(json.dumps({"version": CURRENT_VERSION, "root": str(root),
                                 "profile_id": profiles.require_registration(root)["profile_id"],
                                 "modules": list(DEFAULT_MODULES), "state": "initializing"}))
    state.chmod(0o600)
    monkeypatch.chdir(root)
    assert not run("workspace", "status")["workspace"]["initialization"]["ready"]
    rejected = CliRunner().invoke(app, ["contacts", "list"])
    assert rejected.exit_code == 1 and "workspace_initialization_incomplete" in rejected.stderr
    before = workspaces.registry_path().read_bytes()
    confirmation = CliRunner().invoke(app, ["workspace", "initialize"], input="")
    assert confirmation.exit_code == 1 and "confirmation_required" in confirmation.stderr
    assert json.loads(state.read_text())["state"] == "initializing"
    assert run("workspace", "initialize", "-y")["initialization"]["ready"]
    assert workspaces.registry_path().read_bytes() == before
    assert run("workspace", "status")["workspace"]["initialization"]["ready"]
