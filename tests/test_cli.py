"""CLI safety checks use simulated plans and never invoke real systemctl."""

from pathlib import Path
import sys
from unittest.mock import Mock

import pytest
from typer.testing import CliRunner

from cerebro.core import main_router as cli
from cerebro.core.uninstall import UninstallError, UninstallPlan


@pytest.fixture
def lifecycle(monkeypatch):
    plan = UninstallPlan(Path("/opt/cerebro"), Path("/etc/systemd/system/cerebro.service"), Path("/usr/local/bin/cerebro"), None, ())
    build = Mock(return_value=plan)
    execute = Mock()
    monkeypatch.setattr(cli, "build_plan", build)
    monkeypatch.setattr(cli, "execute_plan", execute)
    return build, execute


def test_dry_run_displays_removal_scope_without_confirmation_or_execution(lifecycle):
    build, execute = lifecycle
    result = CliRunner().invoke(cli.app, ["service", "uninstall", "--dry-run"])
    assert result.exit_code == 0, result.output
    assert "everything stored inside: /opt/cerebro" in result.output
    assert "Preserve user data outside" in result.output
    assert "No changes made" in result.output
    build.assert_called_once_with(purge=False, data_dirs=())
    execute.assert_not_called()


def test_declined_confirmation_never_executes(lifecycle):
    _, execute = lifecycle
    result = CliRunner().invoke(cli.app, ["service", "uninstall"], input="n\n")
    assert result.exit_code == 0, result.output
    assert "cancelled" in result.output
    execute.assert_not_called()


def test_invalid_plan_never_executes_even_with_yes(lifecycle):
    build, execute = lifecycle
    build.side_effect = UninstallError("Unsafe target")
    result = CliRunner().invoke(cli.app, ["service", "uninstall", "--yes"])
    assert result.exit_code == 1
    assert "Unsafe target" in result.output
    execute.assert_not_called()


def test_execution_failure_never_reports_success(lifecycle):
    _, execute = lifecycle
    execute.side_effect = UninstallError("Service stop failed")
    result = CliRunner().invoke(cli.app, ["service", "uninstall", "--yes"])
    assert result.exit_code == 1
    assert "Service stop failed" in result.output
    assert "installation tree removed" not in result.output


@pytest.mark.parametrize("uid,args", [(0, ["--help"]), (1000, ["service", "uninstall", "--dry-run"]), (1000, ["service", "--help"])])
def test_root_and_service_invocations_never_discover_skills(monkeypatch, uid, args):
    discover = Mock()
    monkeypatch.setattr(cli, "discover_modules", discover)
    monkeypatch.setattr(cli.os, "geteuid", lambda: uid)
    monkeypatch.setenv("CEREBRO_SKILLS_DIR", "/untrusted/skills")
    monkeypatch.setattr(sys, "argv", ["cerebro", *args])
    monkeypatch.setattr(cli, "app", Mock())
    cli.main()
    discover.assert_not_called()
