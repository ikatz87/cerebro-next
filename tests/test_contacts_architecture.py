"""Public routing, exact workspace selection and safe legacy storage migration."""

import json
import os
import sqlite3

import pytest
from typer.testing import CliRunner

from cerebro.core.main_router import app
from cerebro.core.modules import install_module
from cerebro.core.profiles import ProfileError, register_profile
from cerebro.modules import contacts as c


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    root = tmp_path / "workspace"
    root.mkdir(mode=0o700)
    monkeypatch.chdir(root)
    register_profile(root)
    install_module(root, "contacts")
    return root


def invoke(*args):
    return CliRunner().invoke(app, list(args))


def test_public_and_legacy_commands_share_data(workspace):
    created = invoke("contacts", "create", "--name", "Đorđe", "--phone", "123")
    assert created.exit_code == 0, created.output
    assert invoke("contacts", "list").stdout == invoke("modules", "contacts", "list").stdout
    assert invoke("contacts", "skill").stdout == invoke("modules", "contacts", "skill").stdout
    assert "contacts" in invoke("--help").stdout
    assert "skill" in invoke("contacts", "--help").stdout


def test_independent_nested_workspace_boundary(workspace, monkeypatch):
    contact = c.create_contact(workspace, "Parent private")
    child = workspace / "child"
    child.mkdir(mode=0o700)
    leaf = child / "leaf"
    leaf.mkdir(mode=0o700)
    monkeypatch.chdir(leaf)
    denied = invoke("contacts", "get", str(contact["id"]))
    assert denied.exit_code == 1 and "workspace_not_registered" in denied.stderr
    register_profile(child)
    assert "workspace_not_registered" in invoke("contacts", "list").stderr
    monkeypatch.chdir(child)
    result = invoke("contacts", "list")
    assert result.exit_code == 1 and "module_not_installed" in result.stderr
    install_module(child, "contacts")
    assert json.loads(invoke("contacts", "list").stdout)["contacts"] == []
    assert not (leaf / ".cerebro").exists()


def test_invalid_selected_workspace_never_falls_back(workspace, monkeypatch):
    child = workspace / "child"
    child.mkdir(mode=0o700)
    (child / ".cerebro").mkdir(mode=0o700)
    monkeypatch.chdir(child)
    assert invoke("contacts", "list").exit_code == 1
    assert not (child / ".cerebro/profile.json").exists()


def test_known_uninstalled_and_unknown_guidance(workspace):
    from cerebro.core.modules import build_module_plan, execute_module_plan

    execute_module_plan(workspace, "contacts", build_module_plan(workspace, "contacts"))
    result = invoke("contacts", "list")
    assert result.exit_code == 1
    assert "module_not_installed" in result.stderr and "cerebro modules install contacts" in result.stderr
    unknown = invoke("nonexistent", "list")
    assert unknown.exit_code == 1 and "unknown_command" in unknown.stderr
    assert "install nonexistent" not in unknown.stderr


def legacy_database(root):
    current = root / ".cerebro/contacts/contacts.sqlite3"
    legacy = root / ".cerebro/contacts.sqlite3"
    current.rename(legacy)
    return current, legacy


def test_explicit_migration_preserves_ids_audit_relations_and_metadata(workspace):
    one = c.create_contact(workspace, "One", phone="123")
    two = c.create_contact(workspace, "Two", relations=[{"type": "friend", "target_id": one["id"]}])
    c.change_trash_state(workspace, one["id"], delete=True, expected=c.deletion_preview(workspace, one["id"]))
    profile = (workspace / ".cerebro/profile.json").read_bytes()
    before = c.contacts_audit(workspace)
    current, legacy = legacy_database(workspace)
    old_bytes = legacy.read_bytes()
    # The current receipt requires the current database path. This is an
    # incomplete managed install, unlike a legacy database without a receipt.
    result = invoke("contacts", "list")
    assert result.exit_code == 1
    assert json.loads(result.stderr)["code"] == "module_not_installed"
    assert legacy.read_bytes() == old_bytes and not current.exists()
    install_module(workspace, "contacts")
    assert current.exists() and not legacy.exists()
    assert c.contacts_audit(workspace) == before
    assert (workspace / ".cerebro/profile.json").read_bytes() == profile
    c.change_trash_state(workspace, one["id"])
    assert c.get_contact(workspace, two["id"])["resolved_relations"][0]["target_id"] == one["id"]
    install_module(workspace, "contacts")
    with sqlite3.connect(current) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


def test_migration_conflict_does_not_choose_or_overwrite(workspace):
    current = workspace / ".cerebro/contacts/contacts.sqlite3"
    legacy = workspace / ".cerebro/contacts.sqlite3"
    legacy.write_bytes(current.read_bytes())
    legacy.chmod(0o600)
    before = (current.read_bytes(), legacy.read_bytes())
    with pytest.raises(ProfileError, match="Both legacy"):
        install_module(workspace, "contacts")
    assert (current.read_bytes(), legacy.read_bytes()) == before


@pytest.mark.parametrize("kind", ["symlink", "hardlink", "corrupt"])
def test_unsafe_legacy_migration_preserves_source(workspace, tmp_path, kind):
    current, legacy = legacy_database(workspace)
    outside = tmp_path / "outside"
    outside.write_bytes(legacy.read_bytes())
    outside.chmod(0o600)
    if kind == "symlink":
        legacy.unlink()
        legacy.symlink_to(outside)
    elif kind == "hardlink":
        legacy.unlink()
        os.link(outside, legacy)
    else:
        legacy.write_bytes(b"Not SQLite")
    before = legacy.read_bytes()
    with pytest.raises(ProfileError):
        install_module(workspace, "contacts")
    assert not current.exists() and legacy.read_bytes() == before


def test_install_requires_original_registration_for_retained_user_database(workspace):
    from cerebro.core.modules import install_new_workspace_module

    contact = c.create_contact(workspace, "Valuable existing data")
    current, legacy = legacy_database(workspace)
    profile = workspace / ".cerebro/profile.json"
    original_profile = profile.read_bytes()
    profile.unlink()
    # Model a pre-Graph, database-only workspace with lost registration.
    (workspace / ".cerebro/graph.sqlite3").rename(workspace.parent / "saved-graph.sqlite3")
    receipt = workspace / ".cerebro/modules/contacts/module.json"
    receipt.unlink()
    (receipt.parent / "module.py").unlink()
    (workspace / ".cerebro/contacts/skills/skill.md").unlink()
    old_skill = workspace / "skills/cerebro-contacts/SKILL.md"
    old_skill.parent.mkdir(parents=True, mode=0o700)
    old_skill.parent.parent.chmod(0o700)
    old_skill.write_bytes(b"\xff")
    old_skill.chmod(0o600)
    before = legacy.read_bytes()
    with pytest.raises(ProfileError, match="original workspace identity"):
        install_new_workspace_module(workspace, "contacts")
    assert not current.exists() and legacy.read_bytes() == before
    assert old_skill.read_bytes() == b"\xff"
    profile.write_bytes(original_profile)
    profile.chmod(0o600)
    old_skill.write_text("Recovered legacy instructions")
    install_module(workspace, "contacts")
    assert c.get_contact(workspace, contact["id"])["name"] == contact["name"]


def test_public_explicit_directory_selection_before_availability_check(workspace, tmp_path, monkeypatch):
    elsewhere = tmp_path / "unregistered"
    elsewhere.mkdir(mode=0o700)
    monkeypatch.chdir(elsewhere)
    result = invoke("contacts", "-d", str(workspace), "list")
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["contacts"] == []
    monkeypatch.chdir(workspace)
    result = invoke("contacts", "-d", str(elsewhere), "list")
    assert result.exit_code == 1 and "workspace_not_registered" in result.stderr
    assert not (elsewhere / ".cerebro").exists()


def test_reinstall_preserves_validated_legacy_snapshot(workspace):
    import hashlib

    folder = workspace / ".cerebro/modules/contacts"
    snapshot = folder / "module.py"
    receipt = folder / "module.json"
    old_code = b"# Historical inert snapshot, never imported\nraise RuntimeError('must never execute')\n"
    snapshot.write_bytes(old_code)
    manifest = json.loads(receipt.read_text())
    manifest["module_hash"] = hashlib.sha256(old_code).hexdigest()
    receipt.write_text(json.dumps(manifest))
    install_module(workspace, "contacts")
    assert snapshot.read_bytes() == old_code
    assert json.loads(receipt.read_text())["module_hash"] == manifest["module_hash"]
    assert invoke("contacts", "list").exit_code == 0


def test_inventory_rejects_symlinked_module_data_directory(workspace, tmp_path):
    from cerebro.core.modules import list_modules

    folder = workspace / ".cerebro/contacts"
    saved = tmp_path / "saved"
    folder.rename(saved)
    folder.symlink_to(saved, target_is_directory=True)
    before = (saved / "contacts.sqlite3").read_bytes()
    result = next(entry for entry in list_modules(workspace) if entry["name"] == "contacts")
    assert result["status"] == "invalid"
    assert (saved / "contacts.sqlite3").read_bytes() == before
