"""Service operations use injected processes, never the real system manager."""

import subprocess
from unittest.mock import Mock

import pytest

from cerebro.core.service_manager import ServiceManager


def completed(stdout="", stderr="", code=0):
    return subprocess.CompletedProcess([], code, stdout, stderr)


@pytest.mark.parametrize("error", [FileNotFoundError("missing"), subprocess.TimeoutExpired("systemctl", 30)])
def test_system_errors_return_error_without_throwing(error):
    manager = ServiceManager(runner=Mock(side_effect=error))
    assert manager.start()["status"] == "error"
    assert manager.get_status().state == "unknown"


@pytest.mark.parametrize("action", ["start", "stop", "enable", "disable"])
def test_actions_are_shell_free_and_bounded(action, monkeypatch):
    monkeypatch.setattr("cerebro.core.service_manager.os.geteuid", lambda: 1000)
    runner = Mock(return_value=completed())
    assert getattr(ServiceManager(runner=runner), action)()["status"] == "success"
    command = runner.call_args.args[0]
    assert command == ["/usr/bin/sudo", "--", "/usr/bin/systemctl", action, "cerebro.service"]
    assert runner.call_args.kwargs == dict(capture_output=True, text=True, check=False, timeout=30)


def test_root_does_not_require_sudo(monkeypatch):
    monkeypatch.setattr("cerebro.core.service_manager.os.geteuid", lambda: 0)
    runner = Mock(return_value=completed())
    ServiceManager(runner=runner).stop()
    assert runner.call_args.args[0] == ["/usr/bin/systemctl", "stop", "cerebro.service"]


@pytest.mark.parametrize("state", ["masked", "error", "unknown", ""])
def test_ambiguous_load_state_never_allows_removal(state):
    runner = Mock(return_value=completed(f"LoadState={state}\nActiveState=inactive\n"))
    assert ServiceManager(runner=runner).stop_for_removal()["status"] == "error"
    assert runner.call_count == 1


def test_missing_inactive_service_is_idempotent():
    runner = Mock(return_value=completed("LoadState=not-found\nActiveState=inactive\n"))
    assert ServiceManager(runner=runner).stop_for_removal()["status"] == "success"
    assert runner.call_count == 1


@pytest.mark.parametrize("step", ["stop", "disable"])
def test_stop_or_disable_failure_blocks_later_steps(step, monkeypatch):
    monkeypatch.setattr("cerebro.core.service_manager.os.geteuid", lambda: 0)
    responses = [completed("LoadState=loaded\nActiveState=active\n")]
    if step == "disable":
        responses.append(completed())
    responses.append(completed(stderr="permission denied", code=1))
    runner = Mock(side_effect=responses)
    result = ServiceManager(runner=runner).stop_for_removal()
    assert result == {"status": "error", "message": "permission denied"}
    assert runner.call_args.args[0][1] == step


def test_status_parses_properties_and_invalid_pid():
    runner = Mock(return_value=completed("ActiveState=active\nMainPID=invalid\nExecMainStatus=0\nActiveEnterTimestamp=now\n"))
    status = ServiceManager(runner=runner).get_status()
    assert (status.state, status.pid, status.uptime, status.main_status) == ("active", None, "now", "0")


@pytest.mark.parametrize("name", ["../other", "cerebro;touch bad", "-bad", "", "a/b"])
def test_service_name_rejects_option_and_path_injection(name):
    with pytest.raises(ValueError):
        ServiceManager(name)
