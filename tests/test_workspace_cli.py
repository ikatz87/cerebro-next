"""Explicit registration and routing use disposable, workspace-local data only."""

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
from threading import Event

import pytest
from cli_terminal import local_terminal
from typer.testing import CliRunner

from cerebro.core import modules, profiles
from cerebro.core.main_router import app
from cerebro.modules import contacts
from cerebro.modules.registration import get_module_registrations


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
    private = home / ".cerebro"
    assert set(home.iterdir()) <= {private}
    if private.exists():
        assert private.stat().st_mode & 0o777 == 0o700
        assert set(private.iterdir()) <= {private / "recovery"}


@pytest.mark.parametrize("module", sorted(get_module_registrations()))
@pytest.mark.parametrize("selection", ["cwd", "explicit", "child"])
def test_every_builtin_refuses_individual_install_without_writes(workspace, tmp_path, monkeypatch, module, selection):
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
    assert json.loads(result.stderr)["code"] == "builtin_module"
    assert list(target.iterdir()) == []
    assert before == {path.relative_to(workspace): path.read_bytes()
                      for path in workspace.rglob("*") if path.is_file()}


@pytest.mark.parametrize("module", sorted(get_module_registrations()))
@pytest.mark.parametrize("consent", ["--yes", "-y", "manual"])
def test_every_builtin_refuses_individual_install_even_with_consent(workspace, module, consent):
    args = ["modules", "install", module]
    if consent != "manual":
        args.append(consent)
    result = CliRunner().invoke(app, args, input="yes\n" if consent == "manual" else "")
    assert result.exit_code != 0 and json.loads(result.stderr)["code"] == "builtin_module"
    assert not list(workspace.iterdir()) and not list(Path.home().iterdir())


def test_first_init_registers_exact_private_cwd_without_input(workspace):
    with local_terminal():
        result = CliRunner().invoke(app, ["init"])
    assert result.exit_code == 0, result.output
    assert not result.stderr
    record = json.loads(result.stdout)
    assert record["workspace"]["root"] == str(Path.cwd().resolve())
    assert record["status"] == "success"
    assert "cerebro user setup" not in result.stdout
    assert not (workspace / ".cerebro/user.sqlite3").exists()
    assert profiles.require_registration(workspace)["root"] == str(workspace)
    assert not (workspace / "skills/cerebro-contacts/SKILL.md").exists()
    assert contacts.list_contacts(workspace) == []


def test_optional_user_hint_is_human_only_and_init_never_starts_setup(workspace):
    from test_next_cli import success

    with local_terminal():
        output = success(workspace, "init")
    assert "cerebro user setup" in output
    structured = success(workspace, "init", "--yes", "--json")
    assert "cerebro user setup" not in structured
    assert json.loads(structured)["workspace"]["initialization"]["ready"]
    assert not (workspace / ".cerebro/user.sqlite3").exists()


@pytest.mark.parametrize("answer", ["N", "n", "no", "NO", "", "invalid"])
@pytest.mark.parametrize("module", sorted(get_module_registrations()))
def test_cancel_defaults_to_no_and_creates_nothing(workspace, answer, module):
    result = CliRunner().invoke(app, ["init"], input=answer + "\n")
    assert result.exit_code == 1 and not result.stdout
    assert json.loads(result.stderr)["code"] == "confirmation_required"
    removal = CliRunner().invoke(app, ["modules", "uninstall", module], input=answer + "\n")
    assert removal.exit_code != 0 and json.loads(removal.stderr)["code"] == "builtin_module"
    assert list(workspace.iterdir()) == []
    assert not list(Path.home().iterdir())


@pytest.mark.parametrize("answer", ["D", "d"])
def test_init_never_selects_another_directory_from_input(workspace, tmp_path, answer, monkeypatch):
    selected = tmp_path / "different directory"
    selected.mkdir(mode=0o700)
    result = CliRunner().invoke(app, ["init"], input=f"{answer}\n{selected}\nyes\n")
    assert result.exit_code == 1 and not result.stdout
    assert json.loads(result.stderr)["code"] == "confirmation_required"
    assert not list(selected.iterdir())
    monkeypatch.chdir(selected)
    with local_terminal():
        assert CliRunner().invoke(app, ["init"]).exit_code == 0
    assert list(workspace.iterdir()) == []
    assert (selected / ".cerebro/contacts/contacts.sqlite3").is_file()


@pytest.mark.parametrize("option", ["-d", "--directory"])
def test_explicit_directory_inspects_only_the_requested_target(workspace, tmp_path, option, monkeypatch):
    selected = tmp_path / "explicit"
    selected.mkdir(mode=0o700)
    args = [option, str(selected), "init"]
    refused = CliRunner().invoke(app, args, input="")
    assert refused.exit_code == 1
    assert '"code": "workspace_selector_conflict"' in refused.stderr
    assert list(selected.iterdir()) == []
    with monkeypatch.context() as change:
        change.chdir(selected)
        with local_terminal():
            installed = CliRunner().invoke(app, ["init"])
    assert installed.exit_code == 0, installed.output
    assert json.loads(installed.stdout)["workspace"]["root"] == str(selected)
    assert list(workspace.iterdir()) == []
    discovery = CliRunner().invoke(app, ["modules", "list", option, str(selected), "--json"])
    entry = next(entry for entry in json.loads(discovery.stdout)["modules"] if entry["name"] == "contacts")
    assert entry["status"] == "installed"
    info = CliRunner().invoke(app, ["modules", "info", "contacts", option, str(selected)])
    assert "Status: installed" in info.stdout
    preview = CliRunner().invoke(app, ["modules", "uninstall", "contacts", option, str(selected), "--dry-run"])
    assert preview.exit_code != 0 and json.loads(preview.stderr)["code"] == "builtin_module"
    # The same group-level selection applies to module-specific commands and help.
    listed = CliRunner().invoke(app, ["modules", option, str(selected), "contacts", "list"])
    assert listed.exit_code == 0, listed.output
    assert json.loads(listed.stdout)["contacts"] == []
    assert "contacts" in CliRunner().invoke(app, ["modules", option, str(selected), "--help"]).stdout


def test_registered_disable_enable_and_repeat_init_preserve_data(workspace):
    runner = CliRunner()
    assert runner.invoke(app, ["init", "-y"]).exit_code == 0
    original_profile = (workspace / ".cerebro/profile.json").read_bytes()
    contact = contacts.create_contact(workspace, "Synthetic", notes="Keep me")
    before = (workspace / ".cerebro/contacts/contacts.sqlite3").read_bytes()
    repeated = runner.invoke(app, ["init", "--yes"])
    assert repeated.exit_code == 0 and repeated.stderr == ""
    assert json.loads(repeated.stdout)["workspace"]["initialization"]["ready"]
    missing_confirmation = runner.invoke(app, ["modules", "uninstall", "contacts"], input="")
    assert missing_confirmation.exit_code == 1
    assert '"code": "builtin_module"' in missing_confirmation.stderr
    removed = runner.invoke(app, ["modules", "uninstall", "contacts"], input="DELETE\n")
    assert removed.exit_code != 0 and json.loads(removed.stderr)["code"] == "builtin_module"
    with local_terminal("yes"):
        assert runner.invoke(app, ["modules", "disable", "contacts"]).exit_code == 0
    assert (workspace / ".cerebro/contacts/contacts.sqlite3").read_bytes() == before
    assert (workspace / ".cerebro/profile.json").read_bytes() == original_profile
    assert runner.invoke(app, ["modules", "contacts", "list"]).exit_code == 1
    assert "contacts" in CliRunner().invoke(app, ["modules", "--help"]).stdout.split("Commands")[1]
    with local_terminal("yes"):
        assert runner.invoke(app, ["modules", "enable", "contacts"]).exit_code == 0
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
    assert "workspace availability" in root_help
    assert "cerebro skill" in root_help and "capabilities" in root_help
    for module in ("contacts", "learning", "bills", "graph"):
        assert (f"│ {module} " in root_help) == (module != "graph")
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
    for command in ("list", "info", "enable", "disable"):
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
    result = CliRunner().invoke(app, ["-d", str(selected), "workspace", "initialize", "-y"])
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
        result = CliRunner().invoke(app, ["init", "-y"])
    assert result.exit_code == 1, result.output
    assert list(workspace.iterdir()) == []
    assert CliRunner().invoke(app, ["init", "-y"]).exit_code == 0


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
        pytest.fail("An unidentifiable workspace must be refused before module installation")

    monkeypatch.setattr(contacts, "install_contacts", fail_install)
    result = CliRunner().invoke(app, ["init", "-y"])
    assert result.exit_code == 1
    assert '"code": "invalid_profile"' in result.stderr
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
