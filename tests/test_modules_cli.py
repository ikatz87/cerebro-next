"""CLI pregled modula koristi samo privremene profile i podatke."""

import json

from typer.testing import CliRunner

from cerebro.core.main_router import app
from cerebro.core.profiles import register_profile
from cerebro.core.modules import module_info


def test_cli_inventory_transitions_without_creating_data_during_listing(tmp_path, monkeypatch):
    workspace = tmp_path / 'workspace'
    workspace.mkdir(mode=0o700)
    monkeypatch.chdir(workspace)
    monkeypatch.delenv('HERMES_SKILLS_DIR', raising=False)
    runner = CliRunner()
    rejected = runner.invoke(app, ['modules', 'list', '--json'])
    assert rejected.exit_code == 0
    assert json.loads(rejected.stdout)["modules"][0]["status"] == "available"
    assert list(workspace.iterdir()) == []
    register_profile(workspace)
    available = runner.invoke(app, ['modules', 'list', '--json'])
    assert available.exit_code == 0, available.output
    assert available.stderr == ''
    assert json.loads(available.stdout)['modules'] == [{**module_info(name), 'status': 'available'} for name in ('contacts', 'learning')]
    assert sorted(path.name for path in (workspace / '.cerebro').iterdir()) == ['profile.json']
    installed = runner.invoke(app, ['modules', 'install', 'contacts', '--yes'])
    assert installed.exit_code == 0, installed.output
    listed = runner.invoke(app, ['modules', 'list', '--json'])
    assert listed.exit_code == 0, listed.output
    assert json.loads(listed.stdout)['modules'][0]['status'] == 'installed'
    manifest = workspace / '.cerebro/modules/contacts/module.json'
    manifest.write_text('{invalid')
    invalid = runner.invoke(app, ['modules', 'list', '--json'])
    assert invalid.exit_code == 0, invalid.output
    record = json.loads(invalid.stdout)['modules'][0]
    assert record['status'] == 'invalid' and record['code'] == 'invalid_module'
    assert manifest.read_text() == '{invalid'


def test_cli_inventory_argument_errors_are_json():
    result = CliRunner().invoke(app, ['modules', 'list', '--unknown'])
    assert result.exit_code == 1
    assert result.stdout == ''
    assert json.loads(result.stderr)['code'] == 'invalid_arguments'
