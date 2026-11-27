"""Exercise Next routing against the real catalog, domain services and native bridge."""

import io
import json
import sys

from click.testing import CliRunner
import pytest
from typer.main import get_command

from cerebro import next_cli
from cerebro.core.main_router import app
from cerebro.core.modules import install_new_workspace_module
from cerebro.native_tools import NativeToolEngine
from scripts import next_install


MODULES = {
    "contacts", "companies", "bills", "calendar", "tasks", "shopping",
    "assets", "projects", "learning", "notes", "links",
}


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    root = tmp_path / "managed"
    root.mkdir(mode=0o700)
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    return root


def invoke(workspace, *arguments, stdin=""):
    return run_command(lambda: next_cli.main(workspace, list(arguments)), stdin)


def run_command(command, stdin=""):
    runner = CliRunner()
    with runner.isolation(input=stdin) as (stdout, stderr, _):
        with pytest.raises(SystemExit) as exit_info:
            command()
        sys.stdout.flush()
        sys.stderr.flush()
        return exit_info.value.code, stdout.getvalue().decode(), stderr.getvalue().decode()


def success(workspace, *arguments, stdin=""):
    code, stdout, stderr = invoke(workspace, *arguments, stdin=stdin)
    assert code == 0, (arguments, stdout, stderr)
    return stdout


def test_next_dispatches_frozen_application_commands(workspace, monkeypatch):
    baseline = get_command(app)
    assert MODULES <= baseline.commands.keys()
    original = next_cli.get_command

    def capture(app):
        group = original(app)
        captured.append(group)
        return group

    captured = []
    monkeypatch.setattr(next_cli, "get_command", capture)
    success(workspace, "--help")
    assert captured[0].commands.keys() == (
        baseline.commands.keys() - {"service", "ps", "uninstall"} | {"workspace", "setup-notes"}
    )
    for name in MODULES | {"graph", "modules", "entity", "search"}:
        assert "Usage: cerebro-next " + name in success(workspace, name, "--help")

    unregistered = json.loads(success(workspace, "modules", "list", "--json"))
    assert {entry["name"] for entry in unregistered["modules"]} == MODULES
    assert not list(workspace.iterdir())
    code, _, stderr = invoke(workspace, "modules", "install", "contacts")
    assert code != 0 and "confirmation_required" in stderr
    assert not list(workspace.iterdir())
    for name in sorted(MODULES):
        success(workspace, "modules", "install", name, "-y")
    installed = json.loads(success(workspace, "modules", "list", "--json"))
    assert {entry["name"] for entry in installed["modules"] if entry["status"] == "installed"} == MODULES
    capabilities = json.loads(success(workspace, "capabilities"))
    assert capabilities["workspace"]["directory"] == str(workspace)
    assert json.loads(success(workspace, "graph", "check"))["status"] == "success"


def test_managed_workspace_rejects_external_selection(workspace, tmp_path, monkeypatch):
    legacy = tmp_path / "legacy"
    legacy.mkdir(mode=0o700)
    install_new_workspace_module(legacy, "notes")
    before = {path: path.read_bytes() for path in legacy.rglob("*") if path.is_file()}
    monkeypatch.chdir(legacy)

    assert success(workspace, "workspace").strip() == str(workspace)
    assert "backup" in success(workspace, "workspace", "--help")
    for args in (
        ("modules", "-d", str(legacy), "list"),
        ("modules", "install", "notes", "-d", str(legacy), "--yes"),
        ("notes", "--directory", str(legacy), "list"),
        ("graph", "-d", str(legacy), "status"),
    ):
        code, _, stderr = invoke(workspace, *args)
        assert code != 0 and "unsafe_path" in stderr
    code, _, stderr = invoke(workspace, "-d", str(legacy), "workspace")
    assert code != 0 and "Use the managed workspace" in stderr
    code, _, stderr = invoke(workspace, "modules", "install", "notes", stdin=f"D\n{legacy}\nY\n")
    assert code != 0 and "unsafe_path" in stderr
    assert not list(workspace.iterdir())

    success(workspace, "-d", str(workspace), "modules", "install", "notes", stdin="Y\n")
    assert json.loads(success(workspace, "notes", "list"))["data"]["items"] == []
    output = tmp_path / "workspace-backup"
    assert json.loads(success(workspace, "workspace", "backup", "--output", str(output), "--offline"))[
        "workspace"
    ] == str(workspace)
    restored = success(workspace, "workspace", "restore", "--backup", str(output), "--replace", "--offline")
    assert json.loads(restored)["workspace"] == str(workspace)
    assert {path: path.read_bytes() for path in legacy.rglob("*") if path.is_file()} == before


def test_native_bridge_and_cli_share_notes_and_graph(workspace, monkeypatch, capsys):
    success(workspace, "setup-notes", "--yes")
    prefix = workspace.parent / "prefix"
    monkeypatch.setattr(next_install, "_validate_prefix", lambda _: workspace)
    native = NativeToolEngine(workspace)
    names = [tool.name for tool in native.list_tools()]

    def bridge(request):
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(request)))
        next_install._launch(prefix, ["hermes-notes"])
        return json.loads(capsys.readouterr().out)

    schemas = bridge({"action": "describe", "names": names})

    def execute(operation, **arguments):
        name = "cerebro_notes_" + operation
        return bridge({
            "action": "execute", "name": name, "revision": schemas[name]["revision"],
            "effects": ["read", "write"], "arguments": arguments,
        })["data"]

    created = execute("create", title="Native note", content="native-to-CLI")
    note_id = created["id"]
    listing = json.loads(success(workspace, "notes", "list"))["data"]["items"]
    assert [item["id"] for item in listing] == [note_id]
    reference = f"notes:note:{note_id}"
    entity = json.loads(success(workspace, "entity", "get", reference))
    assert entity["data"]["reference"] == reference
    hits = json.loads(success(workspace, "search", "--query", "native-to-CLI"))
    assert hits["data"]["items"][0]["reference"] == reference
    node = json.loads(success(workspace, "graph", "nodes", "resolve", reference))["data"]["node_uid"]
    success(workspace, "notes", "update", note_id, "--content", "CLI-to-native")
    assert execute("get", note_id=note_id)["content"] == "CLI-to-native"
    second = json.loads(success(workspace, "notes", "create", "--title", "CLI note", "--content", "Second"))
    assert execute("get", note_id=second["data"]["id"])["content"] == "Second"
    success(workspace, "graph", "sync")
    assert json.loads(success(workspace, "graph", "nodes", "resolve", reference))["data"]["node_uid"] == node
    assert json.loads(success(workspace, "graph", "check"))["status"] == "success"


def test_launcher_restores_missing_managed_workspace(tmp_path, monkeypatch):
    prefix = tmp_path / "prefix"
    workspace = prefix / "workspace"
    monkeypatch.setattr(next_install, "_validate_ancestors", lambda path: None)
    next_install._init(prefix, workspace)
    success(workspace, "setup-notes", "--yes")
    output = tmp_path / "backup"
    success(workspace, "workspace", "backup", "--output", str(output), "--offline")
    workspace.rename(tmp_path / "original")
    with pytest.raises(FileNotFoundError):
        next_install._launch(prefix, ["notes", "list"])
    args = ["workspace", "restore", "--backup", str(output), "--offline"]
    code, stdout, stderr = run_command(lambda: next_install._launch(prefix, args))
    assert code == 0, stderr
    assert json.loads(stdout)["workspace"] == str(workspace)
    assert json.loads(success(workspace, "notes", "list"))["data"]["items"] == []
