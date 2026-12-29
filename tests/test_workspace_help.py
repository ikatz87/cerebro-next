"""Verify root help against public CLI behavior and workspace isolation."""

import json
import re
import sqlite3

import pytest
from cli_terminal import local_terminal
from test_next_cli import success as next_success
from typer.testing import CliRunner

from cerebro.core.main_router import app
from cerebro.core.profiles import register_profile
from cerebro.modules.registration import get_module_registrations


GLOBAL = {"init", "workspace", "user", "context", "modules", "definitions", "recovery", "uninstall", "ps", "service", "skill",
          "capabilities", "entity", "search", "inbox", "organizations"} | (set(get_module_registrations()) - {"companies"})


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
    assert "--version" in output and "--help" in output
    prose = " ".join(output.split())
    for item in ("workspace availability", "Engine administration",
                 "cerebro skill", "cerebro capabilities", "cerebro calendar now"):
        assert item in prose
    assert inventory() == dict.fromkeys(get_module_registrations(), "available")
    commands = command_rows(success("modules", "--help"))
    assert commands == {"list", "enable", "disable", "info"}
    assert command_rows(success("user", "--help")) == {"setup"}
    assert "yes" in success("user", "setup", "--help")
    assert list(workspace.iterdir()) == []


def test_next_presentation_options_preserve_root_inventory(workspace, monkeypatch):
    monkeypatch.setenv("COLUMNS", "120")
    expected = GLOBAL - {"service", "uninstall", "ps"} | {"mcp"}
    for flags in ((), ("--details",), ("--details", "--json")):
        output = next_success(workspace, *flags, "--help")
        assert command_rows(output) == expected
        assert "--details" in output and "--json" in output
    for path in (("user",), ("user", "setup"), ("contacts",), ("projects", "records"), ("projects", "records", "list")):
        help_text = next_success(workspace, *path, "--help")
        assert "--details" in help_text and "--json" in help_text
    assert not list(workspace.iterdir())


def test_empty_registered_workspace(workspace):
    register_profile(workspace)
    output = success("--help")
    assert command_rows(output) == GLOBAL
    assert "No workspace is registered" not in output
    assert set(inventory().values()) == {"available"}


def test_help_is_stable_while_inventory_tracks_module_availability(workspace):
    success("init", "--yes")
    assert command_rows(success("--help")) == GLOBAL
    success("contacts", "create", "--name", "Synthetic")
    contacts = json.loads(success("contacts", "list"))["contacts"]
    assert len(contacts) == 1
    with local_terminal():
        success("modules", "enable", "tasks")
    assert command_rows(success("--help")) == GLOBAL
    assert json.loads(success("tasks", "list"))["status"] == "success"
    database = workspace / ".cerebro/contacts/contacts.sqlite3"
    before = database.read_bytes()
    with local_terminal("yes"):
        success("modules", "disable", "contacts")
    assert database.read_bytes() == before
    assert inventory()["contacts"] == "disabled"
    assert command_rows(success("--help")) == GLOBAL
    result = invoke("contacts", "list")
    assert result.exit_code == 1
    assert json.loads(result.stderr)["code"] == "module_disabled"
    with local_terminal("yes"):
        success("modules", "enable", "contacts")
    assert command_rows(success("--help")) == GLOBAL
    assert inventory()["contacts"] == "installed"
    assert json.loads(success("contacts", "list"))["contacts"] == contacts


def test_help_is_independent_of_graph_storage(workspace):
    success("init", "--yes")
    assert command_rows(success("--help")) == GLOBAL
    with local_terminal():
        success("modules", "enable", "projects")
    assert command_rows(success("--help")) == GLOBAL
    with local_terminal("yes"):
        success("modules", "disable", "projects")
    assert command_rows(success("--help")) == GLOBAL
    assert json.loads(success("graph", "status"))["data"]["available"] is True
    (workspace / ".cerebro/graph.sqlite3").chmod(0o644)
    output = success("--help")
    assert command_rows(output) == GLOBAL
    assert "Graph availability could not be verified" not in output


def test_selection_is_isolated_and_nested_directories_are_exact(workspace, tmp_path, monkeypatch):
    second = tmp_path / "second"
    second.mkdir(mode=0o700)
    success("init", "--yes")
    with monkeypatch.context() as change:
        change.chdir(second)
        success("init", "--yes")
    with local_terminal("yes"):
        success("modules", "disable", "calendar")
    assert command_rows(success("--help")) == GLOBAL
    assert command_rows(success("-d", str(second), "--help")) == GLOBAL
    assert inventory("-d", str(second))["calendar"] == "installed"
    nested = workspace / "nested"
    nested.mkdir(mode=0o700)
    monkeypatch.chdir(nested)
    assert command_rows(success("--help")) == GLOBAL
    assert command_rows(success("--directory", str(workspace), "--help")) == GLOBAL
    assert command_rows(success("-d", str(nested), "--help")) == GLOBAL


def test_uninstalled_documentation_and_calendar_clock_remain_accessible(workspace):
    assert {"list", "create", "relations"} <= command_rows(success("contacts", "--help"))
    assert {"types", "list", "replace", "history"} <= command_rows(success("contacts", "relations", "--help"))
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
    success("init", "--yes")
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
    assert "workspace availability" in output
    assert "Private sample payload" not in output
    assert str(workspace) not in output


def test_help_leaves_workspace_unchanged_and_opens_no_database(workspace, monkeypatch):
    success("init", "--yes")

    def snapshot():
        return {
            path.relative_to(workspace): (path.stat().st_mode, path.stat().st_mtime_ns,
                                          path.stat().st_ctime_ns, path.read_bytes() if path.is_file() else None)
            for path in [workspace, *workspace.rglob("*")]
        }

    before = snapshot()
    def unexpected_connect(*args, **kwargs):
        pytest.fail("Root help must not open any database")

    monkeypatch.setattr(sqlite3, "connect", unexpected_connect)
    assert command_rows(success("--help")) == GLOBAL
    assert command_rows(success("user", "--help")) == {"setup"}
    success("user", "setup", "--help")
    assert snapshot() == before
