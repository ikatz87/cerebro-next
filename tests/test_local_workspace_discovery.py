"""Deterministic CLI discovery using disposable workspaces and databases."""

import json

import pytest
from typer.testing import CliRunner

from cerebro.core import modules, profiles, workspaces
from cerebro.core.main_router import app
from test_next_cli import invoke


@pytest.fixture
def environment(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    monkeypatch.chdir(tmp_path)
    roots = {}
    for name, relative in (("Global", "global"), ("AgentA", "agent-a/workspace"),
                           ("AgentB", "agent-b/workspace")):
        root = tmp_path / relative
        root.mkdir(parents=True, mode=0o700)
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
        monkeypatch.chdir(environment[name].parent)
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
    status = run("workspace", "status")["workspace"]
    assert status["source"] == "GLOBAL"
    assert status["root"] == str(environment["Global"])
    code, stdout, stderr = invoke(environment["AgentA"], "contacts", "list")
    assert code == 0, stderr
    assert stdout.startswith("Workspace: Global [GLOBAL]\n")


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
                from cerebro.core.initialization import DEFAULT_MODULES
                value = {"version": 1, "root": str(root), "profile_id": profiles.require_registration(root)["profile_id"],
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


def test_child_name_has_priority_and_registration_need_not_be_indexed(environment, monkeypatch):
    parent = environment["AgentA"]
    child = parent / "workspace"
    child.mkdir(mode=0o700)
    profiles.register_profile(child)
    monkeypatch.chdir(parent)
    status = run("workspace", "status")["workspace"]
    assert status["root"] == str(child)
    assert status["name"] is None
    assert status["source"] == "LOCAL"


def test_discovery_access_failure_never_falls_back(environment, monkeypatch):
    from pathlib import Path

    monkeypatch.chdir(environment["AgentA"].parent)
    original = Path.lstat

    def denied(path):
        if path == environment["AgentA"]:
            raise PermissionError("Synthetic denied candidate access")
        return original(path)

    monkeypatch.setattr(Path, "lstat", denied)
    with pytest.raises(profiles.ProfileError) as rejected:
        workspaces.select()
    assert rejected.value.code == "unsafe_path"
