"""Notes availability in the A3 check, without a launcher, server or real grants."""

import asyncio
from contextlib import nullcontext
import json
import os
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, call

import pytest

from cerebro import mutation
from cerebro.core import modules, profiles
from scripts import check_mcp_bindings as check


def _tools(*extra):
    common = ("cerebro_capabilities", "cerebro_search", "cerebro_entity_get", "cerebro_graph_context")
    return SimpleNamespace(tools=[SimpleNamespace(name=name) for name in (*common, *extra)])


def _response(**payload):
    return SimpleNamespace(content=[SimpleNamespace(text=json.dumps(payload))], structured_content=payload)


def _client():
    enabled = _tools("cerebro_notes_get", "cerebro_notes_create")
    denied = _response(status="rejected", error={"code": "module_not_authorized"})
    client = Mock()
    client.list_tools = AsyncMock(side_effect=[enabled, _tools(), enabled])
    client.call_tool = AsyncMock(side_effect=[denied, _response(status="ok", data={"id": "first-note"}), denied])
    return client


def test_notes_check_requires_live_discovery_rejection_and_original_access():
    client = _client()
    asyncio.run(check._check_notes_availability(client, "first-note", client.prepare))
    assert client.mock_calls == [
        call.list_tools(), call.prepare(False), call.list_tools(),
        call.call_tool("cerebro_notes_get", {"note_id": "first-note"}),
        call.prepare(True), call.list_tools(),
        call.call_tool("cerebro_notes_get", {"note_id": "first-note"}),
        call.call_tool("cerebro_tasks_search"),
    ]


@pytest.mark.parametrize("failure", ["prepare", "visible", "accepted", "lost", "wrong_note", "expanded"])
def test_incomplete_notes_check_cannot_report_success(failure):
    client = _client()
    enabled = _tools("cerebro_notes_get", "cerebro_notes_create")
    allowed = _response(status="ok", data={"id": "first-note"})
    denied = _response(status="rejected", error={"code": "module_not_authorized"})
    if failure == "prepare":
        client.prepare.side_effect = RuntimeError("Fixture unavailable")
    elif failure == "visible":
        client.list_tools.side_effect = [enabled, enabled, enabled]
    elif failure == "accepted":
        client.call_tool.side_effect = [allowed, allowed, denied]
    elif failure == "lost":
        client.list_tools.side_effect = [enabled, _tools(), _tools()]
    elif failure == "wrong_note":
        client.call_tool.side_effect = [denied, _response(status="ok", data={"id": "other"}), denied]
    else:
        client.call_tool.side_effect = [denied, allowed, allowed]
    with pytest.raises(RuntimeError):
        asyncio.run(check._check_notes_availability(client, "first-note", client.prepare))


def test_fixture_uses_only_fresh_first_notes_and_private_state(tmp_path, monkeypatch):
    first = tmp_path / "First"
    first.mkdir(mode=0o700)
    binding = {"workspace_path": str(first), "workspace_uuid": "created"}
    original = dict(os.environ)
    env = {key: str(tmp_path / key.lower()) for key in ("HOME", "XDG_CONFIG_HOME", "XDG_STATE_HOME", "XDG_DATA_HOME")}
    registration = Mock(return_value={"profile_id": "created"})
    scope = SimpleNamespace(identity="created")
    monkeypatch.setattr(profiles, "require_registration", registration)
    monkeypatch.setattr(mutation, "mutation_scope", lambda root: nullcontext(scope))
    disabled = set()
    monkeypatch.setattr(modules, "module_is_disabled", lambda root, name: (root, name) in disabled)

    def change(root, name, enabled):
        assert dict(os.environ) == env
        assert (root, name) == (first, "notes")
        if enabled:
            disabled.remove((root, name))
        else:
            disabled.add((root, name))

    executor = Mock(side_effect=change)
    monkeypatch.setattr(modules, "set_module_enabled", executor)
    monkeypatch.setattr(check.subprocess, "run", Mock(side_effect=AssertionError("Unexpected launcher")))

    def prepare(enabled, target=binding):
        check._set_fixture_notes(tmp_path, env, "created", target, enabled)

    for wrong in ({"workspace_path": str(tmp_path / "Second")}, {"workspace_uuid": "different"}):
        with pytest.raises(RuntimeError, match="does not match"):
            prepare(False, {**binding, **wrong})
    registration.return_value = {"profile_id": "replaced"}
    with pytest.raises(RuntimeError, match="registration changed"):
        prepare(False)
    registration.return_value = {"profile_id": "created"}
    scope.identity = "changed-under-lock"
    with pytest.raises(RuntimeError, match="identity changed"):
        prepare(False)
    executor.assert_not_called()
    assert dict(os.environ) == original
    scope.identity = "created"
    prepare(False)
    assert disabled == {(first, "notes")}
    with pytest.raises(RuntimeError, match="initial Notes availability"):
        prepare(False)
    prepare(True)
    assert not disabled and dict(os.environ) == original
    assert executor.call_args_list == [call(first, "notes", False), call(first, "notes", True)]
    executor.side_effect = None
    with pytest.raises(RuntimeError, match="did not change"):
        prepare(False)
    assert not disabled and dict(os.environ) == original
