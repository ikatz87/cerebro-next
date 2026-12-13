"""Explicit registration precedes module installation and preserves existing data."""

import json
import os
import shutil
import stat

import pytest
from typer.testing import CliRunner

from cerebro.core.main_router import app
from cerebro.core.profiles import ProfileError, register_profile, require_registration
from cerebro.modules.contacts import create_contact, install_contacts, list_contacts


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    root = tmp_path / "workspace"
    root.mkdir(mode=0o700)
    monkeypatch.chdir(root)
    return root


def test_unregistered_init_requires_confirmation_without_writes(workspace):
    result = CliRunner().invoke(app, ["init"])
    assert result.exit_code == 1, result.output
    assert '"code": "confirmation_required"' in result.stderr
    assert list(workspace.iterdir()) == []


def test_module_api_cannot_implicitly_register(workspace):
    with pytest.raises(ProfileError) as failure:
        install_contacts(workspace)
    assert failure.value.code == "workspace_not_registered"
    assert list(workspace.iterdir()) == []


def test_register_creates_only_private_profile_and_is_idempotent(workspace):
    runner = CliRunner()
    result = register_profile(workspace)
    assert result["status"] == "registered"
    marker = workspace / ".cerebro/profile.json"
    original = marker.read_bytes()
    assert sorted(p.name for p in marker.parent.iterdir()) == ["profile.json"]
    assert stat.S_IMODE(marker.parent.stat().st_mode) == 0o700
    assert stat.S_IMODE(marker.stat().st_mode) == 0o600
    assert require_registration(workspace)["root"] == str(workspace)
    repeated = register_profile(workspace)
    assert repeated["status"] == "already_registered"
    assert marker.read_bytes() == original
    result = runner.invoke(app, ["init", "--yes"])
    assert result.exit_code == 0, result.output
    create_contact(workspace, "Test", "Registration", "+381600000000")
    original_database = (marker.parent / "contacts/contacts.sqlite3").read_bytes()
    assert register_profile(workspace)["status"] == "already_registered"
    assert (marker.parent / "contacts/contacts.sqlite3").read_bytes() == original_database


def test_explicit_registration_preserves_legacy_contacts(workspace):
    register_profile(workspace)
    installation = install_contacts(workspace)
    contact = create_contact(workspace, "Test", "Legacy", "+381600000000")
    marker = workspace / ".cerebro/profile.json"
    original_registration = marker.read_bytes()
    marker.unlink()  # Reproduce the previous layout, which had only Contacts metadata.
    database = workspace / ".cerebro/contacts/contacts.sqlite3"
    before = database.read_bytes()
    with pytest.raises(ProfileError):
        install_contacts(workspace)
    with pytest.raises(ProfileError) as missing_identity:
        register_profile(workspace)
    assert missing_identity.value.code == "profile_mismatch"
    assert not marker.exists()
    assert database.read_bytes() == before
    marker.write_bytes(original_registration)
    marker.chmod(0o600)
    register_profile(workspace)
    assert database.read_bytes() == before
    assert list_contacts(workspace) == [contact]
    assert install_contacts(workspace)["profile_id"] == installation["profile_id"]


@pytest.mark.parametrize("kind", ["symlink", "hardlink", "directory", "permissions", "corrupt", "foreign_uid", "schema"])
def test_unsafe_or_invalid_registration_is_never_replaced(workspace, tmp_path, kind):
    register_profile(workspace)
    marker = workspace / ".cerebro/profile.json"
    if kind in {"symlink", "hardlink"}:
        target = tmp_path / "original-profile.json"
        marker.rename(target)
        if kind == "symlink":
            marker.symlink_to(target)
        else:
            os.link(target, marker)
        before = target.read_bytes()
    elif kind == "directory":
        marker.unlink()
        marker.mkdir(mode=0o700)
    elif kind == "permissions":
        marker.chmod(0o644)
    elif kind == "corrupt":
        marker.write_bytes(b"invalid json")
    else:
        data = json.loads(marker.read_text())
        data["uid" if kind == "foreign_uid" else "schema_version"] = -1
        marker.write_text(json.dumps(data))
    for operation in (register_profile, require_registration, install_contacts):
        with pytest.raises(ProfileError):
            operation(workspace)
    assert not (workspace / ".cerebro/contacts/contacts.sqlite3").exists()
    if kind in {"symlink", "hardlink"}:
        assert target.read_bytes() == before
    if kind == "corrupt":
        assert marker.read_bytes() == b"invalid json"


def test_copied_registration_cannot_be_rebound(workspace, tmp_path):
    register_profile(workspace)
    other = tmp_path / "copied"
    shutil.copytree(workspace, other)
    marker = other / ".cerebro/profile.json"
    before = marker.read_bytes()
    for operation in (register_profile, require_registration, install_contacts):
        with pytest.raises(ProfileError):
            operation(other)
    assert marker.read_bytes() == before
    assert not (other / ".cerebro/contacts/contacts.sqlite3").exists()


def test_register_rejects_symlinked_managed_directory(workspace, tmp_path):
    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    (workspace / ".cerebro").symlink_to(other, target_is_directory=True)
    with pytest.raises(ProfileError):
        register_profile(workspace)
    assert list(other.iterdir()) == []


@pytest.mark.parametrize("arguments,code", [
    (["modules", "install"], "module_required"),
    (["modules", "install", "unknown", "--yes"], "unknown_module"),
    (["modules", "contacts", "list"], "module_not_installed"),
])
def test_registered_workspace_still_requires_a_valid_installed_module(workspace, arguments, code):
    register_profile(workspace)
    marker = workspace / ".cerebro/profile.json"
    before = marker.read_bytes()
    result = CliRunner().invoke(app, arguments)
    assert result.exit_code == 1, result.output
    assert json.loads(result.stderr)["code"] == code
    assert "run cerebro modules install" not in result.stderr.lower()
    assert marker.read_bytes() == before
    assert sorted(p.name for p in marker.parent.iterdir()) == ["profile.json"]
