"""BTS-UX-004 source checks. Use only fresh workspaces in the private test lab."""

import json
import subprocess
import sys
from unittest.mock import Mock

import pytest
from typer.testing import CliRunner

from cli_terminal import ENTRY, QUESTION, local_terminal, terminal_run
from cerebro.core import cli_decisions as policy
from cerebro.core.access import invocation_scope
from cerebro.core.cli_common import confirmed_trash
from cerebro.core.main_router import app
from cerebro.core.profiles import ProfileError
from cerebro.core.workflow_cli import _plan_effect
from cerebro.mutation import _fingerprint
from test_declarative_definitions_cli import _empty_workspace, _init, _run


def test_nonempty_init_never_takes_a_flag_as_terminal_consent(tmp_path, monkeypatch):
    root = _empty_workspace(tmp_path, monkeypatch)
    marker = root / "private.txt"
    marker.write_text("PrivateMarker")
    for flag, answer in (("--yes", ""), ("-y", "y"), ("--yes", "YES"), ("-y", "EOF")):
        result, prompt = terminal_run(root, "init", flag, "--json", answer=answer)
        assert str(root) in prompt and "Recovery" in prompt and "PrivateMarker" not in prompt
        assert result.returncode == 0 and not result.stderr
        assert json.loads(result.stdout) == {"status": "cancelled", "root": str(root)}
        assert list(root.iterdir()) == [marker] and marker.read_text() == "PrivateMarker"

    # Change bytes in place, without changing the directory's list of names.
    result, prompt = terminal_run(root, "init", "--json", answer="yes",
                                  during=lambda: marker.write_text("NewMarker"))
    assert result.returncode == 1 and not result.stdout and "NewMarker" not in prompt
    assert json.loads(result.stderr)["code"] == "confirmation_required"
    assert list(root.iterdir()) == [marker] and marker.read_text() == "NewMarker"


def test_unknown_directory_cannot_be_treated_as_empty(tmp_path, monkeypatch):
    root = _empty_workspace(tmp_path, monkeypatch)
    monkeypatch.chdir(root)
    initialize = Mock(side_effect=AssertionError("Unverified directory"))
    monkeypatch.setattr("cerebro.core.initialization.initialize_directory", initialize)
    with local_terminal(), monkeypatch.context() as change:
        # Simulate a failed descriptor inspection, without changing real permissions.
        change.setattr("cerebro.workspace_recovery._open_dir", Mock(side_effect=OSError))
        result = CliRunner().invoke(app, ["init", "--yes"])
    assert result.exit_code == 1 and json.loads(result.stderr)["code"] == "unsafe_path"
    initialize.assert_not_called()
    assert not list(root.iterdir())


def test_fresh_create_and_private_trash_use_no_input(tmp_path, monkeypatch):
    root = _empty_workspace(tmp_path, monkeypatch)
    response, _ = terminal_run(root, "workspace", "create", "Example", "-d", str(root), "--json")
    assert response.returncode == 0 and json.loads(response.stdout)["workspace"]["root"] == str(root)
    created, _ = terminal_run(root, "contacts", "create", "--name", "PrivateMarker", "--json")
    identifier = str(json.loads(created.stdout)["contact"]["id"])
    before = _fingerprint(root)
    denied = _run(root, "contacts", "delete", identifier, stdin="yes\n")
    assert denied.returncode == 1 and json.loads(denied.stderr)["code"] == "confirmation_required"
    assert not denied.stdout and "PrivateMarker" not in denied.stderr and _fingerprint(root) == before
    result, _ = terminal_run(root, "modules", "contacts", "delete", identifier, "--json")
    assert result.returncode == 0 and json.loads(result.stdout)["status"] == "success"
    trash = json.loads(_run(root, "contacts", "trash", "list").stdout)["contacts"]
    assert [str(row["id"]) for row in trash] == [identifier]
    assert json.loads(_run(root, "contacts", "list").stdout)["contacts"] == []


@pytest.mark.parametrize("module", ["contacts", "notes"])
def test_module_decision_rejects_file_pipe_environment_and_transport(tmp_path, monkeypatch, module):
    root = _empty_workspace(tmp_path, monkeypatch)
    identity = _init(root)

    def inventory():
        rows = json.loads(_run(root, "modules", "list").stdout)["modules"]
        return {row["name"]: row for row in rows}

    def assert_denied(result, before):
        assert result.returncode == 1 and not result.stdout
        assert json.loads(result.stderr)["code"] == "confirmation_required"
        assert QUESTION not in result.stderr and _fingerprint(root) == before

    initial = inventory()
    assert initial[module]["status"] == "installed"
    monkeypatch.setenv("YES", "yes")
    answer = tmp_path / "answer"
    answer.write_text("yes\n")
    with invocation_scope(None, {"read", "write"}), local_terminal():
        with pytest.raises(ProfileError) as denied:
            policy.decide(root, f"Disable {module}.", automation=True)
        assert denied.value.code == "not_authorized"
    current = initial
    for action, expected in (("disable", "disabled"), ("enable", "installed")):
        args = ("modules", action, module)
        before = _fingerprint(root)
        with answer.open() as stream:
            file_call = subprocess.run([sys.executable, "-c", ENTRY, *args, "--json"], cwd=root,
                                       stdin=stream, text=True, capture_output=True, timeout=90)
        assert_denied(file_call, before)
        assert_denied(_run(root, *args, stdin="yes\n"), before)
        assert_denied(_run(root, *args), before)
        result, prompt = terminal_run(root, *args, "--json", answer="no")
        assert identity in prompt and module in prompt.lower()
        assert json.loads(result.stdout)["status"] == "cancelled" and _fingerprint(root) == before
        assert inventory() == current
        result, prompt = terminal_run(root, *args, "--json", answer="yes")
        assert result.returncode == 0 and not result.stderr and identity in prompt and module in prompt.lower()
        assert json.loads(result.stdout)["status"] == "success"
        current = inventory()
        assert current[module]["status"] == expected
        assert {**current, module: initial[module]} == initial
    assert current == initial


def test_group_effect_is_rechecked_before_calling_executor(tmp_path, monkeypatch):
    root = _empty_workspace(tmp_path, monkeypatch)
    _init(root)
    monkeypatch.chdir(root)
    record = {"id": "p1", "deleted_at": None, "updated_at": "v1"}
    get = Mock(return_value=record)
    apply = Mock(return_value="applied")
    describe = Mock(return_value="Hide 2 records of p1.")

    def request():
        return confirmed_trash(root, "p1", True, get, apply, dependents=describe)

    with local_terminal("no") as question:
        assert request() is None
    assert "Hide 2 records" in question.call_args.args[1]
    apply.assert_not_called()
    with local_terminal("yes") as question:
        def change_count(*_):
            describe.return_value = "Hide 3 records of p1."
            return True

        question.side_effect = change_count
        with pytest.raises(ProfileError) as changed:
            request()
    assert changed.value.code == "confirmation_required"
    apply.assert_not_called()
    with local_terminal("yes") as question:
        assert request() == "applied"
    assert question.call_count == 1 and "Hide 3 records" in question.call_args.args[1]
    apply.assert_called_once_with(root, "p1", expected_updated_at="v1")


def test_irreversible_group_delete_only_dispatches_one_checked_preview(tmp_path, monkeypatch):
    root = _empty_workspace(tmp_path, monkeypatch)
    _init(root)
    monkeypatch.chdir(root)
    preview = {"group": {"name": "Team"}, "affected_contacts": 2, "contacts": [{"id": 1}, {"id": 2}]}
    monkeypatch.setattr("cerebro.modules.contacts_groups.group_deletion_preview", Mock(return_value=preview))
    delete = Mock(return_value={"deleted_group": "Team", "affected_contacts": 2})
    monkeypatch.setattr("cerebro.modules.contacts_groups.delete_group", delete)
    args = ["contacts", "groups", "delete", "Team"]
    for answer in ("", "y", "YES", "no"):
        with local_terminal(answer) as question:
            result = CliRunner().invoke(app, args)
        assert result.exit_code == 0 and json.loads(result.stdout)["status"] == "cancelled"
        message = question.call_args.args[1]
        assert "Team" in message and "2 memberships" in message and "Trash" in message
        delete.assert_not_called()
    with local_terminal("yes") as question:
        result = CliRunner().invoke(app, ["modules", *args])
    assert result.exit_code == 0 and question.call_count == 1
    delete.assert_called_once_with(root, "Team", expected=preview)


def test_forge_requires_exact_live_tool_and_never_prints_source(tmp_path, monkeypatch):
    root = _empty_workspace(tmp_path, monkeypatch)
    _init(root)
    monkeypatch.chdir(root)
    tool = {"name": "Double", "id": "tool-1", "version": 1, "fingerprint": "a" * 64, "source": "PrivateCode"}
    saved = {"status": "ok", "data": tool}
    changed = {"status": "ok", "data": {**tool, "id": "tool-2"}}
    request = {"target": "Double", "version": 1, "fingerprint": tool["fingerprint"]}
    args = ["forge", "approve", "--request", json.dumps(request)]
    execute = Mock(side_effect=[saved, changed])
    monkeypatch.setattr("cerebro.core.execution_cli.execute", execute)
    with local_terminal("yes") as question:
        result = CliRunner().invoke(app, args)
    assert result.exit_code == 1 and json.loads(result.stderr)["code"] == "definition_changed"
    assert [call.args[1].name for call in execute.call_args_list] == ["forge_show", "forge_show"]
    assert "tool-1" in question.call_args.args[1] and "PrivateCode" not in question.call_args.args[1]
    execute.reset_mock()
    execute.side_effect = [saved, saved, {"status": "ok", "data": {"approved": True}}]
    with local_terminal("yes") as question:
        result = CliRunner().invoke(app, args)
    assert result.exit_code == 0 and question.call_count == 1
    assert [call.args[1].name for call in execute.call_args_list] == ["forge_show", "forge_show", "forge_approve"]
    assert execute.call_args.args[2] == {**request, "target": "tool-1"}


def test_plan_policy_uses_resolved_effects_and_rejects_unknown_cards():
    read = {"operation": "record.list", "operation_version": 1, "module": {"id": "builtin.contacts"},
            "effect": "read"}
    count = {"operation": "count", "operation_version": 1, "effect": None}
    view = {"saved": True, "active": True, "structurally_valid": True, "trigger": {"kind": "manual"},
            "cards": [read, count]}
    assert _plan_effect(view) is None
    for mutation in ({"effect": "write"}, {"operation": "unknown"}, {"operation_version": 2}, {"tool": {}}):
        with pytest.raises(ProfileError, match="effect changed"):
            _plan_effect({**view, "cards": [{**read, **mutation}, count]})
    code = {"operation": "forge.run", "operation_version": 1, "effect": "write",
            "tool": {"id": "tool-1", "version": 3}}
    write = {"operation": "record.create", "operation_version": 1, "effect": "write", "proposal_only": True,
             "module": {"id": "user.target"}}
    consequence = _plan_effect({**view, "cards": [read, code, write]})
    assert "Forge code tool-1 v3" in consequence and "user.target" in consequence
    assert "separate confirmation" in consequence
