"""Verify root help against public CLI behavior and workspace isolation."""

import json
import re
from pathlib import Path
import sqlite3

import pytest
from typer.testing import CliRunner

from cerebro.core.main_router import app
from cerebro.core.profiles import register_profile
from cerebro.modules.registration import get_module_registrations


GLOBAL = {"workspace", "context", "modules", "uninstall", "ps", "service", "skill", "capabilities", "entity", "search"}


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    root = tmp_path / "workspace"
    root.mkdir(mode=0o700)
    monkeypatch.chdir(root)
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    return root


def invoke(*args, input=""):
    return CliRunner().invoke(app, list(args), input=input, terminal_width=100)


def success(*args, input=""):
    result = invoke(*args, input=input)
    assert result.exit_code == 0, result.output
    return result.stdout


def command_rows(output):
    return set(re.findall(r"^│\s+([a-z][a-z-]*)\s{2,}", output, re.MULTILINE))


def inventory(*args):
    return {entry["name"]: entry["status"] for entry in json.loads(
        success("modules", "list", "--json", *args)
    )["modules"]}


def test_unregistered_help_shows_global_commands_and_discovery(workspace):
    output = success("--help")
    assert command_rows(output) == GLOBAL
    for item in ("No workspace is registered", "--version", "--help", "Engine administration",
                 "cerebro skill", "cerebro capabilities", "cerebro calendar now"):
        assert item in output
    assert inventory() == dict.fromkeys(get_module_registrations(), "available")
    assert {"list", "install", "uninstall", "info"} <= command_rows(success("modules", "--help"))
    assert list(workspace.iterdir()) == []


def test_empty_registered_workspace(workspace):
    register_profile(workspace)
    output = success("--help")
    assert command_rows(output) == GLOBAL
    assert "No workspace is registered" not in output
    assert set(inventory().values()) == {"available"}


def test_visibility_tracks_install_uninstall_and_reinstall(workspace):
    success("modules", "install", "contacts", "--yes")
    assert command_rows(success("--help")) == GLOBAL | {"contacts", "graph"}
    success("contacts", "create", "--name", "Synthetic")
    contacts = json.loads(success("contacts", "list"))["contacts"]
    assert len(contacts) == 1
    success("modules", "install", "tasks")
    assert command_rows(success("--help")) == GLOBAL | {"contacts", "graph", "tasks"}
    assert json.loads(success("tasks", "list"))["status"] == "success"
    database = workspace / ".cerebro/contacts/contacts.sqlite3"
    before = database.read_bytes()
    success("modules", "uninstall", "contacts", input="DELETE\n")
    assert database.read_bytes() == before
    assert inventory()["contacts"] == "available"
    assert command_rows(success("--help")) == GLOBAL | {"graph", "tasks"}
    result = invoke("contacts", "list")
    assert result.exit_code == 1
    assert json.loads(result.stderr)["code"] == "module_not_installed"
    success("modules", "install", "contacts")
    assert command_rows(success("--help")) == GLOBAL | {"contacts", "graph", "tasks"}
    assert inventory()["contacts"] == "installed"
    assert json.loads(success("contacts", "list"))["contacts"] == contacts


def test_graph_visibility_depends_on_graph_storage(workspace):
    success("modules", "install", "bills", "--yes")
    assert command_rows(success("--help")) == GLOBAL | {"bills"}
    success("modules", "install", "projects")
    assert command_rows(success("--help")) == GLOBAL | {"bills", "graph", "projects"}
    success("modules", "uninstall", "projects", input="DELETE\n")
    assert command_rows(success("--help")) == GLOBAL | {"graph", "bills"}
    assert json.loads(success("graph", "status"))["data"]["available"] is True
    (workspace / ".cerebro/graph.sqlite3").chmod(0o644)
    output = success("--help")
    assert command_rows(output) == GLOBAL | {"bills"}
    assert "Graph availability could not be verified" in output


def test_selection_is_isolated_and_nested_directories_are_exact(workspace, tmp_path, monkeypatch):
    second = tmp_path / "second"
    second.mkdir(mode=0o700)
    success("modules", "install", "contacts", "--yes")
    success("modules", "install", "tasks")
    success("modules", "install", "assets", "-d", str(second), "--yes")
    success("modules", "install", "calendar", "-d", str(second))
    assert command_rows(success("--help")) == GLOBAL | {"contacts", "tasks", "graph"}
    assert command_rows(success("-d", str(second), "--help")) == GLOBAL | {"assets", "calendar", "graph"}
    assert inventory("-d", str(second))["calendar"] == "installed"
    nested = workspace / "nested"
    nested.mkdir(mode=0o700)
    monkeypatch.chdir(nested)
    assert command_rows(success("--help")) == GLOBAL
    assert command_rows(success("--directory", str(workspace), "--help")) == GLOBAL | {"contacts", "tasks", "graph"}
    assert command_rows(success("-d", str(nested), "--help")) == GLOBAL


def test_uninstalled_documentation_and_calendar_clock_remain_accessible(workspace):
    assert {"list", "create"} <= command_rows(success("contacts", "--help"))
    assert {"now", "create"} <= command_rows(success("calendar", "--help"))
    now = json.loads(success("calendar", "now", "--timezone", "UTC"))
    assert now["status"] == "success"
    assert now["data"]["timezone"] == "UTC"
    assert list(workspace.iterdir()) == []
    register_profile(workspace)
    error = invoke("calendar", "list")
    assert error.exit_code == 1
    assert json.loads(error.stderr)["code"] == "module_not_installed"


@pytest.mark.parametrize("invalid", ["malformed", "nested_json", "permissions", "symlink", "missing_path"])
def test_invalid_workspace_shows_no_workspace_metadata(workspace, tmp_path, invalid):
    success("modules", "install", "contacts", "--yes")
    profile = workspace / ".cerebro/profile.json"
    selected = workspace
    if invalid == "malformed":
        profile.write_text("Private sample payload", encoding="utf-8")
    elif invalid == "nested_json":
        profile.write_text("[" * 2000, encoding="utf-8")
    elif invalid == "permissions":
        profile.chmod(0o644)
    elif invalid == "symlink":
        selected = tmp_path / "link"
        selected.symlink_to(workspace, target_is_directory=True)
    else:
        selected = tmp_path / "missing"
    output = success("-d", str(selected), "--help")
    assert command_rows(output) == GLOBAL
    assert "Workspace availability could not be verified" in output
    assert "Private sample payload" not in output
    assert str(workspace) not in output


def test_help_leaves_workspace_unchanged_and_opens_only_graph(workspace, monkeypatch):
    for name in get_module_registrations():
        success("modules", "install", name, "--yes")

    def snapshot():
        return {
            path.relative_to(workspace): (path.stat().st_mode, path.stat().st_mtime_ns,
                                          path.stat().st_ctime_ns, path.read_bytes() if path.is_file() else None)
            for path in [workspace, *workspace.rglob("*")]
        }

    before = snapshot()
    original_connect = sqlite3.connect
    opened = []

    def connect(location, *args, **kwargs):
        assert Path(location.partition("?")[0]).name == "graph.sqlite3"
        assert location.endswith("?mode=ro")
        opened.append(location)
        return original_connect(location, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", connect)
    assert command_rows(success("--help")) == GLOBAL | set(get_module_registrations()) | {"graph"}
    assert len(opened) == 1
    assert snapshot() == before
