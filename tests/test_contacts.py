"""Profile-bound Contacts behavior uses only disposable workspaces and data."""

import json
import os
import shutil
import sqlite3
import stat
import sys
from unittest.mock import Mock

import pytest
from typer.testing import CliRunner

from cerebro.core import main_router as cli
from cerebro.core.profiles import ProfileError, register_profile
from cerebro.modules.contacts import create_contact, install_contacts, list_contacts


@pytest.fixture
def workspace(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir(mode=0o700)
    return root


def database(root):
    return root / ".cerebro" / "contacts.sqlite3"


def test_declined_installation_creates_nothing(workspace, monkeypatch):
    register_profile(workspace)
    before = (workspace / ".cerebro/profile.json").read_bytes()
    monkeypatch.chdir(workspace)
    result = CliRunner().invoke(cli.app, ["install", "contacts"], input="n\n")
    assert result.exit_code == 0, result.output
    assert "cancelled" in result.output
    assert (workspace / ".cerebro/profile.json").read_bytes() == before
    assert not database(workspace).exists()


def test_unknown_module_creates_nothing(workspace, monkeypatch):
    monkeypatch.chdir(workspace)
    result = CliRunner().invoke(cli.app, ["install", "unknown", "--yes"])
    assert result.exit_code == 1, result.output
    assert json.loads(result.stderr)["status"] == "error"
    assert list(workspace.iterdir()) == []


@pytest.mark.parametrize("args", [
    ["contacts", "list"],
    ["contacts", "create", "-n", "Marija", "-s", "Pavlovic", "--phone", "+381601234567"],
])
def test_uninstalled_workspace_rejects_operations_without_writes(workspace, monkeypatch, args):
    monkeypatch.chdir(workspace)
    result = CliRunner().invoke(cli.app, args)
    assert result.exit_code == 1, result.output
    assert json.loads(result.stderr)["status"] == "error"
    assert list(workspace.iterdir()) == []


def test_cli_create_short_options_and_readback_are_json(workspace, monkeypatch):
    register_profile(workspace)
    monkeypatch.chdir(workspace)
    runner = CliRunner()
    installed = runner.invoke(cli.app, ["install", "contacts", "--yes"])
    assert installed.exit_code == 0, installed.output
    assert json.loads(installed.stdout)["module"] == "contacts"
    created = runner.invoke(cli.app, [
        "contacts", "create", "-n", "Marija", "-s", "Pavlović", "--phone", "+381 60 123-4567",
    ])
    assert created.exit_code == 0, created.output
    contact = json.loads(created.stdout)["contact"]
    assert contact["id"]
    assert contact["name"] == "Marija"
    assert contact["surname"] == "Pavlović"
    assert contact["phone"] == "+381 60 123-4567"
    listed = runner.invoke(cli.app, ["contacts", "list"])
    assert listed.exit_code == 0, listed.output
    assert json.loads(listed.stdout)["contacts"] == [contact]


def test_install_is_idempotent_and_preserves_profile_and_contacts(workspace):
    register_profile(workspace)
    installed = install_contacts(workspace)
    contact = create_contact(workspace, "Marija", "Pavlovic", "+381601234567")
    reinstalled = install_contacts(workspace)
    assert reinstalled["profile_id"] == installed["profile_id"]
    assert reinstalled["status"] == "already_installed"
    assert list_contacts(workspace) == [contact]
    assert stat.S_IMODE((workspace / ".cerebro").stat().st_mode) == 0o700
    assert stat.S_IMODE(database(workspace).stat().st_mode) == 0o600


def test_profiles_keep_separate_databases_without_fallback(workspace, tmp_path):
    register_profile(workspace)
    other = tmp_path / "second"
    other.mkdir(mode=0o700)
    first = install_contacts(workspace)
    contact = create_contact(workspace, "Marija", "Pavlovic", "+381601234567")
    with pytest.raises(ProfileError):
        list_contacts(other)
    assert not (other / ".cerebro").exists()
    register_profile(other)
    second = install_contacts(other)
    assert first["profile_id"] != second["profile_id"]
    assert list_contacts(other) == []
    create_contact(other, "Petar", "Petrovic", "+381601111111")
    assert list_contacts(workspace) == [contact]


def test_subdirectory_does_not_inherit_parent_contacts(workspace):
    register_profile(workspace)
    install_contacts(workspace)
    create_contact(workspace, "Marija", "Pavlovic", "+381601234567")
    child = workspace / "child"
    child.mkdir(mode=0o700)
    with pytest.raises(ProfileError):
        list_contacts(child)
    assert not (child / ".cerebro").exists()


def test_copied_profile_cannot_access_original_binding(workspace, tmp_path):
    register_profile(workspace)
    install_contacts(workspace)
    original = create_contact(workspace, "Marija", "Pavlovic", "+381601234567")
    other = tmp_path / "copied-profile"
    shutil.copytree(workspace, other)
    with pytest.raises(ProfileError):
        list_contacts(other)
    with pytest.raises(ProfileError):
        install_contacts(other)
    assert list_contacts(workspace) == [original]


def test_sql_metacharacters_are_contact_data(workspace):
    register_profile(workspace)
    install_contacts(workspace)
    name = "Robert'); DROP TABLE contacts;--"
    contact = create_contact(workspace, name, "O'Connor", "+381601234567")
    assert contact["name"] == name
    assert list_contacts(workspace) == [contact]
    assert create_contact(workspace, "Marija", "Pavlovic", "+381601111111")["id"] != contact["id"]


@pytest.mark.parametrize("name,surname,phone", [
    ("", "Pavlovic", "+381601234567"),
    ("   ", "Pavlovic", "+381601234567"),
    ("Marija", "", "+381601234567"),
    ("Marija\n", "Pavlovic", "+381601234567"),
    ("M" * 10000, "Pavlovic", "+381601234567"),
    ("Marija", "Pavlovic", ""),
    ("Marija", "Pavlovic", "not-a-phone"),
    ("Marija", "Pavlovic", "+381\n601234567"),
])
def test_invalid_contact_does_not_write(workspace, name, surname, phone):
    register_profile(workspace)
    install_contacts(workspace)
    with pytest.raises(ProfileError):
        create_contact(workspace, name, surname, phone)
    assert list_contacts(workspace) == []


def test_exact_duplicate_is_rejected_without_extra_record(workspace):
    register_profile(workspace)
    install_contacts(workspace)
    contact = create_contact(workspace, "Marija", "Pavlovic", "+381601234567")
    with pytest.raises(ProfileError) as failure:
        create_contact(workspace, "Marija", "Pavlovic", "+381601234567")
    assert failure.value.code == "duplicate_contact"
    assert list_contacts(workspace) == [contact]


@pytest.mark.parametrize("operation", [install_contacts, list_contacts])
def test_corrupt_database_is_not_reinitialized(workspace, operation):
    register_profile(workspace)
    install_contacts(workspace)
    original = b"deliberately invalid sqlite database"
    database(workspace).write_bytes(original)
    with pytest.raises(ProfileError):
        operation(workspace)
    assert database(workspace).read_bytes() == original


def test_missing_contacts_schema_is_not_silently_repaired(workspace):
    register_profile(workspace)
    install_contacts(workspace)
    with sqlite3.connect(database(workspace)) as connection:
        connection.execute("DROP TABLE contacts")
    with pytest.raises(ProfileError):
        install_contacts(workspace)
    with pytest.raises(ProfileError):
        list_contacts(workspace)
    with sqlite3.connect(database(workspace)) as connection:
        assert connection.execute("SELECT name FROM sqlite_master WHERE name = 'contacts'").fetchall() == []


@pytest.mark.parametrize("link_type", ["symlink", "hardlink"])
def test_linked_database_is_rejected_without_modifying_target(workspace, tmp_path, link_type):
    register_profile(workspace)
    install_contacts(workspace)
    target = tmp_path / "original-database"
    database(workspace).rename(target)
    if link_type == "symlink":
        database(workspace).symlink_to(target)
    else:
        os.link(target, database(workspace))
    before = target.read_bytes()
    with pytest.raises(ProfileError):
        create_contact(workspace, "Marija", "Pavlovic", "+381601234567")
    with pytest.raises(ProfileError):
        install_contacts(workspace)
    assert target.read_bytes() == before


def test_symlinked_managed_directory_is_rejected(workspace, tmp_path):
    target = tmp_path / "other-data"
    target.mkdir(mode=0o700)
    (workspace / ".cerebro").symlink_to(target, target_is_directory=True)
    with pytest.raises(ProfileError):
        install_contacts(workspace)
    assert list(target.iterdir()) == []


@pytest.mark.parametrize("suffix", ["-journal", "-wal", "-shm"])
def test_linked_sqlite_sidecar_is_rejected_without_touching_target(workspace, tmp_path, suffix):
    register_profile(workspace)
    install_contacts(workspace)
    target = tmp_path / "unrelated-file"
    target.write_text("preserve")
    sidecar = database(workspace).with_name("contacts.sqlite3" + suffix)
    sidecar.symlink_to(target)
    before = database(workspace).read_bytes()
    with pytest.raises(ProfileError):
        create_contact(workspace, "Marija", "Pavlovic", "+381601234567")
    assert database(workspace).read_bytes() == before
    assert target.read_text() == "preserve"


def test_unsupported_schema_version_fails_without_repair(workspace):
    register_profile(workspace)
    install_contacts(workspace)
    with sqlite3.connect(database(workspace)) as connection:
        connection.execute("UPDATE profile SET schema_version = 999")
    with pytest.raises(ProfileError):
        install_contacts(workspace)
    with pytest.raises(ProfileError):
        list_contacts(workspace)
    with sqlite3.connect(database(workspace)) as connection:
        assert connection.execute("SELECT schema_version FROM profile").fetchone()[0] == 999


@pytest.mark.parametrize("relative", [".", ".cerebro", ".cerebro/contacts.sqlite3"])
def test_group_writable_profile_resources_are_rejected(workspace, relative):
    register_profile(workspace)
    install_contacts(workspace)
    resource = workspace / relative
    resource.chmod(stat.S_IMODE(resource.stat().st_mode) | 0o020)
    with pytest.raises(ProfileError):
        list_contacts(workspace)


def test_root_cannot_initialize_module(workspace, monkeypatch):
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    with pytest.raises(ProfileError):
        install_contacts(workspace)
    assert list(workspace.iterdir()) == []


@pytest.mark.parametrize("args", [["install", "contacts", "--help"], ["contacts", "list"]])
def test_new_commands_never_discover_legacy_skills(monkeypatch, args):
    discover = Mock()
    monkeypatch.setenv("CEREBRO_SKILLS_DIR", "/untrusted/skills")
    monkeypatch.setattr(sys, "argv", ["cerebro", *args])
    monkeypatch.setattr(cli, "discover_modules", discover)
    monkeypatch.setattr(cli, "app", Mock())
    cli.main()
    discover.assert_not_called()


def test_separator_invocation_never_executes_environment_skill(workspace, tmp_path, monkeypatch, capsys):
    register_profile(workspace)
    install_contacts(workspace)
    skill_directory = tmp_path / "skills" / "untrusted"
    skill_directory.mkdir(parents=True)
    marker = tmp_path / "skill-executed"
    (skill_directory / "payload.py").write_text(
        f"from pathlib import Path\nPath({str(marker)!r}).write_text('executed')\n",
    )
    monkeypatch.chdir(workspace)
    monkeypatch.setenv("CEREBRO_SKILLS_DIR", str(skill_directory.parent))
    monkeypatch.setattr(sys, "argv", ["cerebro", "--", "contacts", "list"])
    with pytest.raises(SystemExit) as result:
        cli.main()
    assert result.value.code == 0
    assert json.loads(capsys.readouterr().out)["contacts"] == []
    assert not marker.exists()


def test_unexpected_sqlite_prefixed_trigger_is_rejected_before_writes(workspace):
    register_profile(workspace)
    install_contacts(workspace)
    contact = create_contact(workspace, "Marija", "Pavlovic", "+381601234567")
    with sqlite3.connect(database(workspace)) as connection:
        connection.execute(
            "CREATE TRIGGER sqliteXevil AFTER INSERT ON contacts "
            "BEGIN DELETE FROM contacts; END",
        )
    before = database(workspace).read_bytes()
    with pytest.raises(ProfileError):
        create_contact(workspace, "Petar", "Petrovic", "+381601111111")
    with pytest.raises(ProfileError):
        install_contacts(workspace)
    assert database(workspace).read_bytes() == before
    with sqlite3.connect(database(workspace)) as connection:
        connection.row_factory = sqlite3.Row
        assert [dict(row) for row in connection.execute("SELECT * FROM contacts")] == [contact]
