"""Pregled modula proverava privremene profile bez menjanja sadržaja."""

import json
import os
import shutil

import pytest

from cerebro.core import modules
from cerebro.core.profiles import ProfileError, register_profile
from cerebro.modules.contacts import get_contact, install_contacts
from cerebro.modules.registration import get_module_registrations


AVAILABLE_NAMES = ("assets", "bills", "calendar", "companies", "contacts", "learning", "links", "notes", "places", "projects", "shopping", "tasks", "timeline")


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    root = tmp_path / "workspace"
    root.mkdir(mode=0o700)
    register_profile(root)
    return root


def snapshot(root):
    return {str(path.relative_to(root)): path.read_bytes() for path in root.rglob("*") if path.is_file()}


def manifest_path(root):
    return root / ".cerebro/modules/contacts/module.json"


def contacts_entry(entries):
    return next(entry for entry in entries if entry["name"] == "contacts")


def test_empty_registered_profile_lists_catalog_without_creating_files(workspace):
    before = snapshot(workspace)
    assert modules.list_modules(workspace) == [
        {**modules.module_info(name), "status": "available", "initialized": False, "enabled": False, "available": False} for name in AVAILABLE_NAMES
    ]
    assert snapshot(workspace) == before
    assert not (workspace / ".cerebro/modules").exists()


def test_inventory_without_registration_has_no_writes(tmp_path):
    assert modules.list_modules(tmp_path) == [
        {**modules.module_info(name), "status": "available", "initialized": False, "enabled": False, "available": False} for name in AVAILABLE_NAMES
    ]
    assert not (tmp_path / ".cerebro").exists()


def test_unregistered_inventory_never_trusts_existing_receipts(workspace):
    for name in get_module_registrations():
        modules.install_module(workspace, name)
    (workspace / ".cerebro/profile.json").rename(workspace / "saved-profile.json")
    before = snapshot(workspace)
    result = modules.list_modules(workspace)
    assert all(entry["status"] == "incomplete" for entry in result)
    assert all(entry["code"] == "workspace_not_registered" for entry in result)
    assert snapshot(workspace) == before


def test_unregistered_inventory_rejects_linked_module_directory(tmp_path):
    local = tmp_path / ".cerebro/modules"
    local.mkdir(parents=True, mode=0o700)
    local.parent.chmod(0o700)
    external = tmp_path / "external"
    external.mkdir(mode=0o700)
    (external / "module.py").write_text("Never execute or modify this file")
    (local / "learning").symlink_to(external, target_is_directory=True)
    before = snapshot(tmp_path)
    entries = {entry["name"]: entry for entry in modules.list_modules(tmp_path)}
    assert entries["learning"]["status"] == "invalid"
    assert entries["contacts"]["status"] == "available"
    assert snapshot(tmp_path) == before
    assert not (tmp_path / ".cerebro/profile.json").exists()


def test_installed_module_lists_receipt_and_preserves_all_files(workspace):
    modules.install_module(workspace, "contacts")
    before = snapshot(workspace)
    result = modules.list_modules(workspace)
    assert json.loads(json.dumps(result)) == result
    assert contacts_entry(result)["status"] == "installed"
    assert contacts_entry(result)["manifest"] == str(manifest_path(workspace))
    assert contacts_entry(result)["data_present"] is True
    assert snapshot(workspace) == before


def test_legacy_database_is_available_not_claimed_manifest_installed(workspace):
    install_contacts(workspace)
    before = snapshot(workspace)
    assert modules.list_modules(workspace) == [
        {**modules.module_info("assets"), "status": "available", "initialized": False, "enabled": False, "available": False},
        {**modules.module_info("bills"), "status": "available", "initialized": False, "enabled": False, "available": False},
        {**modules.module_info("calendar"), "status": "available", "initialized": False, "enabled": False, "available": False},
        {**modules.module_info("companies"), "status": "available", "initialized": False, "enabled": False, "available": False},
        {**modules.module_info("contacts"), "status": "available", "data_present": True, "legacy_database": True, "initialized": False, "enabled": False, "available": True},
        {**modules.module_info("learning"), "status": "available", "initialized": False, "enabled": False, "available": False},
        {**modules.module_info("links"), "status": "available", "initialized": False, "enabled": False, "available": False},
        {**modules.module_info("notes"), "status": "available", "initialized": False, "enabled": False, "available": False},
        {**modules.module_info("places"), "status": "available", "initialized": False, "enabled": False, "available": False},
        {**modules.module_info("projects"), "status": "available", "initialized": False, "enabled": False, "available": False},
        {**modules.module_info("shopping"), "status": "available", "initialized": False, "enabled": False, "available": False},
        {**modules.module_info("tasks"), "status": "available", "initialized": False, "enabled": False, "available": False},
        {**modules.module_info("timeline"), "status": "available", "initialized": False, "enabled": False, "available": False},
    ]
    assert snapshot(workspace) == before


def test_missing_database_is_incomplete_without_recreating_data(workspace):
    modules.install_module(workspace, "contacts")
    database = workspace / ".cerebro/contacts/contacts.sqlite3"
    database.rename(database.with_suffix(".sqlite3.saved"))
    before = snapshot(workspace)
    result = contacts_entry(modules.list_modules(workspace))
    assert result["status"] == "incomplete"
    assert result["missing"] == ["database"]
    assert "data_present" not in result
    with pytest.raises(ProfileError) as error:
        get_contact(workspace, 1)
    assert error.value.code == "module_not_installed"
    assert snapshot(workspace) == before


@pytest.mark.parametrize("keep_directory", [False, True])
def test_legacy_database_cannot_replace_missing_local_module_storage(workspace, tmp_path, keep_directory):
    modules.install_module(workspace, "contacts")
    data = workspace / ".cerebro/contacts"
    (data / "contacts.sqlite3").rename(workspace / ".cerebro/contacts.sqlite3")
    if not keep_directory:
        data.rename(tmp_path / "saved-contacts")
    before = snapshot(workspace)
    result = contacts_entry(modules.list_modules(workspace))
    assert result["status"] == "incomplete"
    assert result["missing"] == ["database"]
    assert snapshot(workspace) == before


def test_changed_environment_does_not_hide_valid_installed_module(workspace, tmp_path, monkeypatch):
    modules.install_module(workspace, "contacts")
    monkeypatch.setenv("HERMES_SKILLS_DIR", str(tmp_path / "new-skills"))
    result = modules.list_modules(workspace)
    assert contacts_entry(result)["status"] == "installed"
    assert contacts_entry(result)["associated_skill"] == str(workspace / ".cerebro/contacts/skills/skill.md")
    assert not (tmp_path / "new-skills").exists()


def test_inventory_uses_original_environment_seed_location(workspace, tmp_path, monkeypatch):
    original = workspace / "original-skills"
    monkeypatch.setenv("HERMES_SKILLS_DIR", str(original))
    modules.install_module(workspace, "contacts")
    monkeypatch.delenv("HERMES_SKILLS_DIR")
    assert contacts_entry(modules.list_modules(workspace))["associated_skill"] == str(workspace / ".cerebro/contacts/skills/skill.md")


@pytest.mark.parametrize("target", ["module.py", "module.json", "skill"])
def test_missing_managed_file_is_incomplete_without_repair(workspace, target):
    modules.install_module(workspace, "contacts")
    path = (workspace / "skills/cerebro-contacts/SKILL.md" if target == "skill"
            else manifest_path(workspace).parent / target)
    if target == "skill":
        # CLI discovery no longer depends on a generated Skill file.
        assert not path.exists()
        assert contacts_entry(modules.list_modules(workspace))["status"] == "installed"
        return
    path.unlink()
    before = snapshot(workspace)
    result = contacts_entry(modules.list_modules(workspace))
    assert result["status"] == "incomplete"
    assert snapshot(workspace) == before


@pytest.mark.parametrize("change", ["corrupt", "foreign_profile", "unsafe_path", "malformed_state", "code", "skill"])
def test_invalid_module_is_reported_per_record_without_writes(workspace, change):
    modules.install_module(workspace, "contacts")
    path = manifest_path(workspace)
    if change == "corrupt":
        path.write_text("{invalid json")
    elif change == "code":
        (path.parent / "module.py").write_text("unexpected code")
    elif change == "skill":
        legacy = workspace / "skills/cerebro-contacts/SKILL.md"
        legacy.parent.mkdir(parents=True, mode=0o700)
        legacy.parent.parent.chmod(0o700)
        legacy.write_text("User-modified legacy guidance")
    else:
        record = json.loads(path.read_text())
        record[{"foreign_profile": "profile_id", "unsafe_path": "skills_dir", "malformed_state": "state"}[change]] = {
            "foreign_profile": "foreign", "unsafe_path": "../../unsafe", "malformed_state": [],
        }[change]
        path.write_text(json.dumps(record))
    before = snapshot(workspace)
    result = contacts_entry(modules.list_modules(workspace))
    if change == "skill":
        assert result["status"] == "installed"
        assert legacy.read_text() == "User-modified legacy guidance"
    else:
        assert result["status"] == "invalid"
        assert result["error"] and result["code"]
    assert snapshot(workspace) == before


def test_installing_receipt_is_incomplete(workspace):
    modules.install_module(workspace, "contacts")
    path = manifest_path(workspace)
    record = json.loads(path.read_text())
    record["state"] = "installing"
    path.write_text(json.dumps(record))
    assert contacts_entry(modules.list_modules(workspace))["status"] == "incomplete"


def test_uninstalled_module_becomes_available_with_preserved_data(workspace):
    modules.install_module(workspace, "contacts")
    modules.execute_module_plan(workspace, "contacts", modules.build_module_plan(workspace, "contacts"))
    before = snapshot(workspace)
    result = contacts_entry(modules.list_modules(workspace))
    assert result["status"] == "available"
    assert result["disabled"] is True
    assert result["data_present"] is True
    assert snapshot(workspace) == before


def test_unknown_local_module_cannot_execute_and_does_not_hide_catalog(workspace):
    unknown = workspace / ".cerebro/modules/untrusted"
    unknown.mkdir(mode=0o700, parents=True)
    unknown.parent.chmod(0o700)
    marker = workspace / "executed"
    (unknown / "module.py").write_text(f"from pathlib import Path\nPath({str(marker)!r}).touch()\n")
    result = modules.list_modules(workspace)
    assert result == [{**modules.module_info(name), "status": "available", "initialized": False, "enabled": False, "available": False} for name in AVAILABLE_NAMES]
    assert not marker.exists()


@pytest.mark.parametrize("kind", ["symlink", "hardlink"])
def test_linked_module_files_are_invalid_and_targets_remain_untouched(workspace, tmp_path, kind):
    modules.install_module(workspace, "contacts")
    path = manifest_path(workspace).parent / "module.py"
    original = tmp_path / "external-code"
    path.rename(original)
    if kind == "symlink":
        path.symlink_to(original)
    else:
        os.link(original, path)
    before = original.read_bytes()
    assert contacts_entry(modules.list_modules(workspace))["status"] == "invalid"
    assert original.read_bytes() == before


def test_invalid_catalog_is_reported_without_hiding_other_local_entries(workspace, tmp_path, monkeypatch):
    catalog = tmp_path / "catalog"
    shutil.copytree(modules.CATALOG, catalog)
    (catalog / "contacts/module.json").write_text("not json")
    monkeypatch.setattr(modules, "CATALOG", catalog)
    result = modules.list_modules(workspace)
    assert contacts_entry(result)["status"] == "invalid"
    assert contacts_entry(result)["code"] == "invalid_module"
    assert not (workspace / ".cerebro/modules").exists()
