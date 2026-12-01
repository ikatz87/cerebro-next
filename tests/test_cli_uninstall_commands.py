"""Verify exact confirmation and JSON output without removing the real application."""

import json
from pathlib import Path
from unittest.mock import Mock

import pytest
from typer.testing import CliRunner

from cerebro.core import main_router as cli


@pytest.fixture
def removal(monkeypatch):
    plan = Mock(prefix=Path('/disposable/app'), launcher=Path('/disposable/bin/cerebro'), path_updates=(), auxiliary=None)
    build = Mock(return_value=plan)
    execute = Mock()
    monkeypatch.setattr(cli, 'build_cli_plan', build)
    monkeypatch.setattr(cli, 'execute_cli_plan', execute)
    return build, execute, plan


def test_preview_is_json_and_never_prompts_or_executes(removal):
    _, execute, _ = removal
    result = CliRunner().invoke(cli.app, ['uninstall', '--dry-run'])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)['status'] == 'preview'
    assert result.stderr == ''
    execute.assert_not_called()


@pytest.mark.parametrize('answer', ['n\n', 'y\n', 'delete\n', 'DELETE \n', ' DELETE\n', '\n', ''])
def test_only_exact_confirmation_allows_deletion(removal, answer):
    _, execute, _ = removal
    result = CliRunner().invoke(cli.app, ['uninstall'], input=answer)
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)['status'] == 'cancelled'
    assert json.loads(result.stderr)['message'] == cli.DELETE_PROMPT
    execute.assert_not_called()


def test_exact_delete_executes_validated_plan(removal):
    _, execute, plan = removal
    result = CliRunner().invoke(cli.app, ['uninstall'], input='DELETE\n')
    assert result.exit_code == 0, result.output
    execute.assert_called_once_with(plan)
    assert json.loads(result.stdout)['status'] == 'success'


def test_yes_flag_cannot_bypass_confirmation(removal):
    build, execute, _ = removal
    result = CliRunner().invoke(cli.app, ['uninstall', '--yes'])
    assert result.exit_code == 1
    assert json.loads(result.stderr)['code'] == 'invalid_arguments'
    build.assert_not_called()
    execute.assert_not_called()


@pytest.mark.parametrize('phase', ['build', 'execute'])
def test_failures_do_not_claim_success(removal, phase):
    build, execute, _ = removal
    target = build if phase == 'build' else execute
    target.side_effect = cli.CliUninstallError('Unsafe installation')
    result = CliRunner().invoke(cli.app, ['uninstall'], input='DELETE\n')
    assert result.exit_code == 1
    assert result.stdout == ''
    errors = [json.loads(line) for line in result.stderr.splitlines()]
    assert errors[-1]['status'] == 'error'
    if phase == 'build':
        execute.assert_not_called()


def test_module_uninstall_confirmation_and_json_plan(monkeypatch, removal):
    workspace = Path('/disposable/workspace')
    plan = {'module_path': '/disposable/module.py', 'associated_skill': '/disposable/SKILL.md'}
    build = Mock(return_value=plan)
    execute = Mock()
    monkeypatch.setattr(cli, 'build_module_plan', build)
    monkeypatch.setattr(cli, 'execute_module_plan', execute)
    monkeypatch.setattr(cli, 'resolve_workspace', Mock(return_value=workspace))
    monkeypatch.setattr(cli, 'require_registration', Mock(return_value={'profile_id': 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'}))
    runner = CliRunner()
    cancelled = runner.invoke(cli.app, ['modules', 'uninstall', 'contacts'], input='y\n')
    assert json.loads(cancelled.stdout)['status'] == 'cancelled'
    assert json.loads(cancelled.stderr)['workspace'] == {
        'root': str(workspace), 'profile_id': 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'}
    execute.assert_not_called()
    result = runner.invoke(cli.app, ['modules', 'uninstall', 'contacts'], input='DELETE\n')
    assert result.exit_code == 0, result.output
    execute.assert_called_once_with(workspace, 'contacts', plan)
    assert json.loads(result.stdout)['data_preserved'] is True
    removal[0].assert_not_called()


def test_uninstall_is_reserved_from_legacy_skill_discovery(tmp_path):
    skill = tmp_path / 'bad'
    skill.mkdir()
    marker = tmp_path / 'executed'
    (skill / 'uninstall.py').write_text(f"from pathlib import Path\nPath({str(marker)!r}).touch()\n")
    cli.discover_modules(tmp_path)
    assert not marker.exists()
    assert 'uninstall' in CliRunner().invoke(cli.app, ['--help']).output
