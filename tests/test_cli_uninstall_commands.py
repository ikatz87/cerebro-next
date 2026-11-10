"""User CLI confirmation and preview must not trigger unintended removal."""

from pathlib import Path
from unittest.mock import Mock

import pytest
from typer.testing import CliRunner

from cerebro.core import main_router as cli


@pytest.fixture
def removal(monkeypatch):
    plan = Mock(prefix=Path('/disposable/app'), launcher=Path('/disposable/bin/cerebro'))
    plan.actions.return_value = ('Remove /disposable/app', 'Preserve external workspace data')
    build = Mock(return_value=plan)
    execute = Mock()
    monkeypatch.setattr(cli, 'build_cli_plan', build)
    monkeypatch.setattr(cli, 'execute_cli_plan', execute)
    return build, execute, plan


def test_preview_never_executes_even_with_yes(removal):
    _, execute, _ = removal
    result = CliRunner().invoke(cli.app, ['uninstall', '--dry-run', '--yes'])
    assert result.exit_code == 0, result.output
    assert '/disposable/app' in result.output
    assert 'Preserve external workspace data' in result.output
    assert 'No changes made' in result.output
    execute.assert_not_called()


@pytest.mark.parametrize('answer', ['n\n', '\n', ''])
def test_confirmation_defaults_to_preservation(removal, answer):
    _, execute, _ = removal
    result = CliRunner().invoke(cli.app, ['uninstall'], input=answer)
    assert result.exit_code in (0, 1)
    execute.assert_not_called()
    assert 'CLI removed' not in result.output


@pytest.mark.parametrize('arguments,answer', [(['uninstall'], 'y\n'), (['uninstall', '--yes'], '')])
def test_confirmed_removal_executes_validated_plan(removal, arguments, answer):
    _, execute, plan = removal
    result = CliRunner().invoke(cli.app, arguments, input=answer)
    assert result.exit_code == 0, result.output
    execute.assert_called_once_with(plan)
    assert 'CLI removed' in result.output


@pytest.mark.parametrize('phase', ['build', 'execute'])
def test_failures_do_not_claim_success(removal, phase):
    build, execute, _ = removal
    target = build if phase == 'build' else execute
    target.side_effect = cli.CliUninstallError('Unsafe installation')
    result = CliRunner().invoke(cli.app, ['uninstall', '--yes'])
    assert result.exit_code == 1
    assert 'Unsafe installation' in result.output
    assert 'CLI removed' not in result.output
    if phase == 'build':
        execute.assert_not_called()


def test_uninstall_is_reserved_from_legacy_skill_discovery(tmp_path):
    skill = tmp_path / 'bad'
    skill.mkdir()
    marker = tmp_path / 'executed'
    (skill / 'uninstall.py').write_text(f"from pathlib import Path\nPath({str(marker)!r}).touch()\n")
    cli.discover_modules(tmp_path)
    assert not marker.exists()
    assert 'uninstall' in CliRunner().invoke(cli.app, ['--help']).output
