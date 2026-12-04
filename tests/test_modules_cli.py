"""CLI pregled modula koristi samo privremene profile i podatke."""

import json

import pytest
from typer.testing import CliRunner

from cerebro.core.main_router import app
from cerebro.modules.registration import get_module_registrations
from cerebro.core.profiles import register_profile
from cerebro.core.modules import MODULE_SOURCES, install_module, module_info


def test_cli_inventory_transitions_without_creating_data_during_listing(tmp_path, monkeypatch):
    workspace = tmp_path / 'workspace'
    workspace.mkdir(mode=0o700)
    monkeypatch.chdir(workspace)
    monkeypatch.delenv('HERMES_SKILLS_DIR', raising=False)
    runner = CliRunner()
    rejected = runner.invoke(app, ['modules', 'list', '--json'])
    assert rejected.exit_code == 0
    assert all(entry["status"] == "available" for entry in json.loads(rejected.stdout)["modules"])
    assert list(workspace.iterdir()) == []
    register_profile(workspace)
    available = runner.invoke(app, ['modules', 'list', '--json'])
    assert available.exit_code == 0, available.output
    assert available.stderr == ''
    assert json.loads(available.stdout)['modules'] == [
        {**module_info(name), 'status': 'available', 'initialized': False, 'enabled': False, 'available': False}
        for name in sorted(get_module_registrations())
    ]
    assert sorted(path.name for path in (workspace / '.cerebro').iterdir()) == ['profile.json']
    installed = runner.invoke(app, ['modules', 'install', 'contacts', '--yes'])
    assert installed.exit_code == 0, installed.output
    listed = runner.invoke(app, ['modules', 'list', '--json'])
    assert listed.exit_code == 0, listed.output
    assert next(entry for entry in json.loads(listed.stdout)['modules'] if entry['name'] == 'contacts')['status'] == 'installed'
    manifest = workspace / '.cerebro/modules/contacts/module.json'
    manifest.write_text('{invalid')
    invalid = runner.invoke(app, ['modules', 'list', '--json'])
    assert invalid.exit_code == 0, invalid.output
    record = next(entry for entry in json.loads(invalid.stdout)['modules'] if entry['name'] == 'contacts')
    assert record['status'] == 'invalid' and record['code'] == 'invalid_module'
    assert manifest.read_text() == '{invalid'


def test_cli_inventory_argument_errors_are_json():
    result = CliRunner().invoke(app, ['modules', 'list', '--unknown'])
    assert result.exit_code == 1
    assert result.stdout == ''
    assert json.loads(result.stderr)['code'] == 'invalid_arguments'


@pytest.mark.parametrize("module", sorted(MODULE_SOURCES))
@pytest.mark.parametrize("registered", [False, True])
def test_module_directory_without_manifest_is_incomplete(tmp_path, monkeypatch, module, registered):
    workspace = tmp_path / "workspace"
    workspace.mkdir(mode=0o700)
    if registered:
        register_profile(workspace)
    local = workspace / f".cerebro/modules/{module}"
    local.mkdir(parents=True, mode=0o700)
    for directory in (local.parent, local.parent.parent):
        directory.chmod(0o700)
    code = local / "module.py"
    code.write_text("raise RuntimeError('Inventory must never execute this file')\n")
    code.chmod(0o600)
    monkeypatch.chdir(workspace)
    before = {path.relative_to(workspace): path.read_bytes()
              for path in workspace.rglob("*") if path.is_file()}
    runner = CliRunner()
    if not registered:
        rejected = runner.invoke(app, ["modules", "list", "--json"])
        assert rejected.exit_code == 1
        assert json.loads(rejected.stderr)["code"] == "workspace_not_registered"
    # Explicit inspection retains the inventory contract for unregistered data.
    result = runner.invoke(app, ["-d", str(workspace), "modules", "list", "--json"])
    assert result.exit_code == 0, result.output
    entries = json.loads(result.stdout)["modules"]
    assert next(entry for entry in entries if entry["name"] == module)["status"] == "incomplete"
    assert all(entry["status"] != "installed" for entry in entries)
    assert before == {path.relative_to(workspace): path.read_bytes()
                      for path in workspace.rglob("*") if path.is_file()}
    assert (workspace / ".cerebro/profile.json").exists() == registered


@pytest.mark.parametrize("selection", ["cwd", "command", "group", "child"])
@pytest.mark.parametrize("registered", [False, True])
def test_inventory_never_inherits_other_workspace_installations(tmp_path, monkeypatch, selection, registered):
    installed = tmp_path / "installed"
    installed.mkdir(mode=0o700)
    register_profile(installed)
    for name in get_module_registrations():
        install_module(installed, name)
    target = (installed / "child") if selection == "child" else tmp_path / "empty"
    target.mkdir(mode=0o700)
    if registered:
        register_profile(target)
    monkeypatch.setenv("HOME", str(installed))
    monkeypatch.setenv("CEREBRO_HOME", str(installed))
    monkeypatch.setenv("HERMES_SKILLS_DIR", str(installed / "skills"))
    runner = CliRunner()
    monkeypatch.chdir(installed)
    warm = runner.invoke(app, ["modules", "list", "--json"])
    assert warm.exit_code == 0, warm.output
    assert all(entry["status"] == "installed" for entry in json.loads(warm.stdout)["modules"])
    args = ["modules", "list", "--json"]
    if selection == "command":
        args += ["--directory", str(target)]
    elif selection == "group":
        args = ["modules", "--directory", str(target), "list", "--json"]
    else:
        monkeypatch.chdir(target)
    before = {path.relative_to(tmp_path): path.read_bytes()
              for path in tmp_path.rglob("*") if path.is_file()}
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["modules"] == [
        {**module_info(name), "status": "available", "initialized": False, "enabled": False, "available": False} for name in sorted(get_module_registrations())]
    assert before == {path.relative_to(tmp_path): path.read_bytes()
                      for path in tmp_path.rglob("*") if path.is_file()}


@pytest.mark.parametrize("module", sorted(MODULE_SOURCES))
@pytest.mark.parametrize("missing", ["data", "manifest", "module", "all"])
def test_inventory_checks_physical_workspace_files_on_every_call(tmp_path, monkeypatch, module, missing):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    workspace = tmp_path / "workspace"
    workspace.mkdir(mode=0o700)
    register_profile(workspace)
    install_module(workspace, module)
    monkeypatch.chdir(workspace)
    runner = CliRunner()
    args = ["modules", "list", "--json"]
    initial = runner.invoke(app, args)
    assert initial.exit_code == 0, initial.output
    assert next(entry for entry in json.loads(initial.stdout)["modules"]
                if entry["name"] == module)["status"] == "installed"
    paths = {
        "data": workspace / f".cerebro/{module}",
        "manifest": workspace / f".cerebro/modules/{module}/module.json",
        "module": workspace / f".cerebro/modules/{module}",
        "all": workspace / ".cerebro",
    }
    paths[missing].rename(tmp_path / "saved")
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    entry = next(entry for entry in json.loads(result.stdout)["modules"] if entry["name"] == module)
    assert entry["status"] == ("incomplete" if missing in {"data", "manifest"} else "available")
    assert not paths[missing].exists()
