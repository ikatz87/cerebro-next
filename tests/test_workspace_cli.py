"""Explicit registration and routing use disposable, workspace-local data only."""

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
from threading import Event

import pytest
from typer.testing import CliRunner

from cerebro.core import modules, profiles
from cerebro.core.main_router import app
from cerebro.modules import contacts


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    root = tmp_path / "arbitrary workspace"
    root.mkdir(mode=0o700)
    home = tmp_path / "synthetic-home"
    home.mkdir(mode=0o700)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    monkeypatch.chdir(root)
    yield root
    assert list(home.iterdir()) == []


@pytest.mark.parametrize("module", sorted(modules.MODULE_SOURCES))
@pytest.mark.parametrize("selection", ["cwd", "explicit", "child"])
def test_every_module_requires_consent_without_writes(workspace, tmp_path, monkeypatch, module, selection):
    target = workspace
    args = ["modules", "install", module]
    if selection == "explicit":
        target = tmp_path / "selected workspace"
        target.mkdir(mode=0o700)
        args += ["--directory", str(target)]
    elif selection == "child":
        profiles.register_profile(workspace)
        target = workspace / "unregistered child"
        target.mkdir(mode=0o700)
        monkeypatch.chdir(target)
    before = {path.relative_to(workspace): path.read_bytes()
              for path in workspace.rglob("*") if path.is_file()}
    result = CliRunner().invoke(app, args, input="")
    assert result.exit_code == 1, result.output
    assert json.loads(result.stderr.splitlines()[-1])["code"] == "confirmation_required"
    assert list(target.iterdir()) == []
    assert before == {path.relative_to(workspace): path.read_bytes()
                      for path in workspace.rglob("*") if path.is_file()}


@pytest.mark.parametrize("module", sorted(modules.MODULE_SOURCES))
@pytest.mark.parametrize("consent", ["--yes", "-y", "manual"])
def test_every_module_accepts_explicit_installation_consent(workspace, module, consent):
    args = ["modules", "install", module]
    if consent != "manual":
        args.append(consent)
    result = CliRunner().invoke(app, args, input="yes\n" if consent == "manual" else "")
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["module"] == module
    assert profiles.require_registration(workspace)["workspace_root"] == str(workspace)


@pytest.mark.parametrize("answer", ["Y", "y", "yes", "YES"])
def test_first_install_confirms_and_registers_exact_cwd(workspace, answer):
    result = CliRunner().invoke(app, ["modules", "install", "contacts"], input=answer + "\n")
    assert result.exit_code == 0, result.output
    assert f"Workspace: {workspace}" in result.stderr
    record = json.loads(result.stdout)
    assert record["root"] == str(Path.cwd().resolve())
    assert record["status"] == "success"
    assert profiles.require_registration(workspace)["root"] == str(workspace)
    assert not (workspace / "skills/cerebro-contacts/SKILL.md").exists()
    assert contacts.list_contacts(workspace) == []


@pytest.mark.parametrize("answer", ["N", "n", "no", "NO", "", "invalid"])
@pytest.mark.parametrize("module", sorted(modules.MODULE_SOURCES))
def test_cancel_defaults_to_no_and_creates_nothing(workspace, answer, module):
    result = CliRunner().invoke(app, ["modules", "install", module], input=answer + "\n")
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["status"] == "cancelled"
    assert list(workspace.iterdir()) == []


@pytest.mark.parametrize("answer", ["D", "d"])
def test_select_different_directory_then_confirm(workspace, tmp_path, answer):
    selected = tmp_path / "different directory"
    selected.mkdir(mode=0o700)
    result = CliRunner().invoke(app, ["modules", "install", "contacts"], input=f"{answer}\n{selected}\nyes\n")
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["root"] == str(selected)
    assert list(workspace.iterdir()) == []
    assert (selected / ".cerebro/contacts/contacts.sqlite3").is_file()


@pytest.mark.parametrize("option", ["-d", "--directory"])
def test_explicit_directory_selects_target_but_requires_consent(workspace, tmp_path, option):
    selected = tmp_path / "explicit"
    selected.mkdir(mode=0o700)
    args = ["modules", "install", "contacts", option, str(selected)]
    refused = CliRunner().invoke(app, args, input="")
    assert refused.exit_code == 1
    assert '"code": "confirmation_required"' in refused.stderr
    assert list(selected.iterdir()) == []
    installed = CliRunner().invoke(app, args, input="y\n")
    assert installed.exit_code == 0, installed.output
    assert json.loads(installed.stdout)["root"] == str(selected)
    assert list(workspace.iterdir()) == []
    discovery = CliRunner().invoke(app, ["modules", "list", option, str(selected), "--json"])
    entry = next(entry for entry in json.loads(discovery.stdout)["modules"] if entry["name"] == "contacts")
    assert entry["status"] == "installed"
    info = CliRunner().invoke(app, ["modules", "info", "contacts", option, str(selected)])
    assert "Status: installed" in info.stdout
    preview = CliRunner().invoke(app, ["modules", "uninstall", "contacts", option, str(selected), "--dry-run"])
    assert json.loads(preview.stdout)["targets"]["root"] == str(selected)
    # The same group-level selection applies to module-specific commands and help.
    listed = CliRunner().invoke(app, ["modules", option, str(selected), "contacts", "list"])
    assert listed.exit_code == 0, listed.output
    assert json.loads(listed.stdout)["contacts"] == []
    assert "contacts" in CliRunner().invoke(app, ["modules", option, str(selected), "--help"]).stdout


def test_registered_install_uninstall_and_reinstall_preserve_data(workspace):
    runner = CliRunner()
    assert runner.invoke(app, ["modules", "install", "contacts", "-y"]).exit_code == 0
    original_profile = (workspace / ".cerebro/profile.json").read_bytes()
    contact = contacts.create_contact(workspace, "Synthetic", notes="Keep me")
    before = (workspace / ".cerebro/contacts/contacts.sqlite3").read_bytes()
    repeated = runner.invoke(app, ["modules", "install", "contacts"])
    assert repeated.exit_code == 0 and repeated.stderr == ""
    assert json.loads(repeated.stdout)["installation"] == "already_installed"
    missing_confirmation = runner.invoke(app, ["modules", "uninstall", "contacts"], input="")
    assert missing_confirmation.exit_code == 1
    assert '"code": "confirmation_required"' in missing_confirmation.stderr
    removed = runner.invoke(app, ["modules", "uninstall", "contacts"], input="DELETE\n")
    assert removed.exit_code == 0, removed.output
    assert (workspace / ".cerebro/contacts/contacts.sqlite3").read_bytes() == before
    assert (workspace / ".cerebro/profile.json").read_bytes() == original_profile
    assert runner.invoke(app, ["modules", "contacts", "list"]).exit_code == 1
    assert "contacts" in CliRunner().invoke(app, ["modules", "--help"]).stdout.split("Commands")[1]
    assert runner.invoke(app, ["modules", "install", "contacts"]).exit_code == 0
    assert contacts.list_contacts(workspace) == [contact]


def test_discovery_and_help_without_registration(workspace):
    runner = CliRunner()
    listing = runner.invoke(app, ["modules", "list"])
    assert listing.exit_code == 0, listing.output
    assert "AVAILABLE MODULES" in listing.stdout
    assert "contacts" in listing.stdout and "Manage personal and business contacts." in listing.stdout
    assert "[available]" in listing.stdout
    info = runner.invoke(app, ["modules", "info", "contacts"])
    assert info.exit_code == 0 and "SQLite" in info.stdout
    help_result = runner.invoke(app, ["--help"])
    assert help_result.exit_code == 0, help_result.output
    root_help = help_result.stdout
    assert "CLI engine for AI agents" in root_help
    assert "No workspace is registered" in root_help
    assert "cerebro skill" in root_help and "capabilities" in root_help
    for module in ("contacts", "learning", "bills", "graph"):
        assert f"│ {module} " not in root_help
        assert runner.invoke(app, [module, "--help"]).exit_code == 0
    assert runner.invoke(app, ["contacts", "create", "--help"]).exit_code == 0
    get_help = runner.invoke(app, ["contacts", "get", "--help"])
    assert get_help.exit_code == 0, get_help.output
    assert "Get a contact with current names for its Contacts relationships." in " ".join(get_help.stdout.split())
    assert runner.invoke(app, ["contacts", "groups", "create", "--help"]).exit_code == 0
    assert list(workspace.iterdir()) == []
    assert runner.invoke(app, ["contacts"]).exit_code != 0
    for command in ("register", "install"):
        assert runner.invoke(app, [command]).exit_code != 0
        assert f"│ {command} " not in root_help
    module_help = runner.invoke(app, ["modules", "--help"]).stdout
    for command in ("list", "info", "install", "uninstall"):
        assert command in module_help
    assert list(workspace.iterdir()) == []


@pytest.mark.parametrize("kind", ["missing", "file", "writable"])
def test_invalid_selection_never_falls_back(workspace, tmp_path, kind):
    selected = tmp_path / "invalid"
    if kind == "file":
        selected.write_text("Preserve")
    elif kind == "writable":
        selected.mkdir(mode=0o777)
        selected.chmod(0o777)
    result = CliRunner().invoke(app, ["modules", "install", "contacts", "-d", str(selected), "-y"])
    assert result.exit_code == 1
    assert list(workspace.iterdir()) == []
    assert not (selected / ".cerebro").exists()


@pytest.mark.parametrize("failure_at", range(1, 6))
def test_first_install_write_failure_rolls_back_all_new_paths(workspace, monkeypatch, failure_at):
    original = os.fsync
    calls = 0

    def fail_once(descriptor):
        nonlocal calls
        calls += 1
        if calls == failure_at:
            raise OSError("Synthetic fsync failure")
        return original(descriptor)

    with monkeypatch.context() as patch:
        patch.setattr(os, "fsync", fail_once)
        result = CliRunner().invoke(app, ["modules", "install", "contacts", "-y"])
    assert result.exit_code == 1, result.output
    assert list(workspace.iterdir()) == []
    assert CliRunner().invoke(app, ["modules", "install", "contacts", "-y"]).exit_code == 0


def test_failure_preserves_preexisting_data_and_unmanaged_files(workspace, monkeypatch):
    profiles.register_profile(workspace)
    contacts.install_contacts(workspace)
    contacts.create_contact(workspace, "Synthetic existing")
    (workspace / ".cerebro/profile.json").unlink()
    skill = workspace / "skills/cerebro-contacts/SKILL.md"
    skill.parent.mkdir(parents=True, mode=0o700)
    skill.parent.parent.chmod(0o755)  # Safe existing skill parents need not be private.
    skill.write_text("Unmanaged skill")
    skill.chmod(0o600)
    database = workspace / ".cerebro/contacts/contacts.sqlite3"
    before = database.read_bytes()
    def fail_install(root):
        raise profiles.ProfileError("Synthetic database installation failure", "database_error")

    monkeypatch.setattr(contacts, "install_contacts", fail_install)
    # Explicit recovery retains its contract; implicit discovery rejects a missing profile.
    result = CliRunner().invoke(app, ["-d", str(workspace), "modules", "install", "contacts", "-y"])
    assert result.exit_code == 1
    assert '"code": "database_error"' in result.stderr
    assert database.read_bytes() == before
    assert skill.read_text() == "Unmanaged skill"
    assert not (workspace / ".cerebro/profile.json").exists()
    assert not (workspace / ".cerebro/modules").exists()


def test_concurrent_install_cannot_publish_data_during_first_install_rollback(workspace, monkeypatch):
    entered = Event()
    second_started = Event()
    release = Event()
    original_install = contacts.install_contacts

    def fail_first(root):
        entered.set()
        assert release.wait(5)
        raise profiles.ProfileError("Synthetic database failure", "database_error")

    def second_install():
        second_started.set()
        return modules.install_module(workspace, "contacts")

    monkeypatch.setattr(contacts, "install_contacts", fail_first)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(modules.install_new_workspace_module, workspace, "contacts")
        assert entered.wait(5)
        second = pool.submit(second_install)
        assert second_started.wait(5)
        assert not second.done()
        release.set()
        with pytest.raises(profiles.ProfileError):
            first.result(timeout=5)
        with pytest.raises(profiles.ProfileError) as error:
            second.result(timeout=5)
        assert error.value.code == "workspace_not_registered"
    assert list(workspace.iterdir()) == []
    monkeypatch.setattr(contacts, "install_contacts", original_install)
    assert modules.install_new_workspace_module(workspace, "contacts")["status"] == "installed"


def test_interrupted_first_install_rolls_back_new_paths(workspace, monkeypatch):
    def interrupt(root):
        raise KeyboardInterrupt

    monkeypatch.setattr(contacts, "install_contacts", interrupt)
    with pytest.raises(KeyboardInterrupt):
        modules.install_new_workspace_module(workspace, "contacts")
    assert list(workspace.iterdir()) == []
