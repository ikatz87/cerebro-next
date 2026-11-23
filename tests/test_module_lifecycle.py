"""Test module installation and removal using only synthetic data."""

from contextlib import contextmanager
import json
import os
from pathlib import Path

import pytest

from cerebro.core.modules import (
    build_module_plan,
    ensure_module_enabled,
    execute_module_plan,
    install_module,
)
from cerebro.core.profiles import ProfileError, register_profile
from cerebro.modules.contacts import create_contact, list_contacts


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    root = tmp_path / "workspace"
    root.mkdir(mode=0o700)
    register_profile(root)
    return root


def module_directory(root):
    return root / ".cerebro/modules/contacts"


def skill_file(root):
    return root / "skills/cerebro-contacts/SKILL.md"


def database_file(root):
    return root / ".cerebro/contacts/contacts.sqlite3"


def snapshot(root):
    return {str(path.relative_to(root)): path.read_bytes() for path in root.rglob("*") if path.is_file()}


def seed_legacy(root):
    """Model an installation receipt and Skill created by the pre-CLI-skill release."""
    from cerebro.core.modules import CATALOG

    install_module(root, "contacts")
    manifest = module_directory(root) / "module.json"
    receipt = json.loads(manifest.read_text())
    receipt.pop("skill_mode")
    manifest.write_text(json.dumps(receipt))
    path = Path(receipt["skills_dir"]) / "cerebro-contacts/SKILL.md"
    path.parent.mkdir(parents=True, mode=0o700)
    path.parent.parent.chmod(0o700)
    path.write_bytes((CATALOG / "contacts/SKILL.md").read_bytes())
    path.chmod(0o600)


def test_install_code_cli_skill_and_complete_manifest(workspace):
    result = install_module(workspace, "contacts")
    assert result["status"] == "installed"
    manifest = json.loads((module_directory(workspace) / "module.json").read_text())
    assert manifest["module_path"] == "module.py"
    assert manifest["associated_skill"] == "SKILL.md"
    assert manifest["root"] == str(workspace)
    assert manifest["skills_dir"] == str(workspace / "skills")
    assert manifest["profile_id"]
    assert (module_directory(workspace) / "module.py").is_file()
    assert not skill_file(workspace).exists()
    assert manifest["skill_mode"] == "cli"
    assert database_file(workspace).is_file()
    ensure_module_enabled(workspace, "contacts")


def test_seeding_honors_environment_without_writing_default(workspace, tmp_path, monkeypatch):
    skills = workspace / "custom-skills"
    monkeypatch.setenv("HERMES_SKILLS_DIR", str(skills))
    install_module(workspace, "contacts")
    assert not (skills / "cerebro-contacts/SKILL.md").exists()
    assert not (workspace / "skills").exists()
    manifest = json.loads((module_directory(workspace) / "module.json").read_text())
    assert manifest["skills_dir"] == str(skills)


def test_repeated_install_preserves_contacts_and_artifacts(workspace):
    install_module(workspace, "contacts")
    contact = create_contact(workspace, "Ana", "Test", "123")
    before = snapshot(workspace)
    result = install_module(workspace, "contacts")
    assert result["status"] == "already_installed"
    assert snapshot(workspace) == before
    assert list_contacts(workspace) == [contact]


def test_preexisting_foreign_skill_is_preserved_on_install(workspace):
    skill = skill_file(workspace)
    skill.parent.mkdir(parents=True, mode=0o700)
    skill.parent.parent.chmod(0o700)
    skill.write_text("Foreign skill must remain intact")
    skill.chmod(0o600)
    install_module(workspace, "contacts")
    assert skill.read_text() == "Foreign skill must remain intact"
    assert (module_directory(workspace) / "module.json").exists()


def test_plan_is_json_serializable_and_read_only(workspace):
    install_module(workspace, "contacts")
    before = snapshot(workspace)
    plan = build_module_plan(workspace, "contacts")
    assert json.loads(json.dumps(plan)) == plan
    assert plan["associated_skill"] == str(workspace / ".cerebro/contacts/skills/skill.md")
    assert plan["skill_identity"] is None
    assert snapshot(workspace) == before


def test_remove_only_owned_artifacts_preserving_data_and_unrelated_skill(workspace):
    install_module(workspace, "contacts")
    contact = create_contact(workspace, "Ana", "Test", "123")
    database_before = database_file(workspace).read_bytes()
    registration = workspace / ".cerebro/profile.json"
    registration_before = registration.read_bytes()
    unrelated = workspace / "skills/unrelated"
    unrelated.mkdir(parents=True, mode=0o700)
    unrelated.parent.chmod(0o700)
    (unrelated / "SKILL.md").write_text("Unrelated skill")
    plan = build_module_plan(workspace, "contacts")
    result = execute_module_plan(workspace, "contacts", plan)
    assert result["status"] == "uninstalled"
    assert not (module_directory(workspace) / "module.py").exists()
    assert not (module_directory(workspace) / "module.json").exists()
    assert not skill_file(workspace).exists()
    assert database_file(workspace).read_bytes() == database_before
    assert registration.read_bytes() == registration_before
    assert (unrelated / "SKILL.md").read_text() == "Unrelated skill"
    assert (workspace / ".cerebro/modules/contacts.disabled").exists()
    with pytest.raises(ProfileError) as error:
        ensure_module_enabled(workspace, "contacts")
    assert error.value.code == "module_not_installed"
    install_module(workspace, "contacts")
    ensure_module_enabled(workspace, "contacts")
    assert list_contacts(workspace) == [contact]
    assert not (workspace / ".cerebro/modules/contacts.disabled").exists()


@pytest.mark.parametrize("field,value", [
    ("module_path", "../contacts.sqlite3"),
    ("module_path", "/tmp/unrelated.py"),
    ("associated_skill", "../../unrelated/SKILL.md"),
    ("skills_dir", "/tmp/unrelated-skills"),
    ("root", "/tmp/unrelated-workspace"),
    ("profile_id", "not-this-profile"),
    ("module_hash", "0" * 64),
    ("skill_mode", "unsafe"),
])
def test_tampered_manifest_never_deletes_files(workspace, field, value):
    install_module(workspace, "contacts")
    manifest_file = module_directory(workspace) / "module.json"
    manifest = json.loads(manifest_file.read_text())
    manifest[field] = value
    manifest_file.write_text(json.dumps(manifest))
    before = snapshot(workspace)
    with pytest.raises(ProfileError):
        build_module_plan(workspace, "contacts")
    assert snapshot(workspace) == before


@pytest.mark.parametrize("target", ["code", "skill", "manifest"])
def test_changed_target_after_plan_is_preserved(workspace, target):
    seed_legacy(workspace)
    plan = build_module_plan(workspace, "contacts")
    path = {
        "code": module_directory(workspace) / "module.py",
        "skill": skill_file(workspace),
        "manifest": module_directory(workspace) / "module.json",
    }[target]
    path.write_text(path.read_text() + "\nchanged after confirmation preview\n")
    before = snapshot(workspace)
    with pytest.raises(ProfileError):
        execute_module_plan(workspace, "contacts", plan)
    assert snapshot(workspace) == before


@pytest.mark.parametrize("legacy", [False, True])
def test_changed_environment_cannot_redirect_deletion(workspace, tmp_path, monkeypatch, legacy):
    if legacy:
        seed_legacy(workspace)
    else:
        install_module(workspace, "contacts")
    plan = build_module_plan(workspace, "contacts")
    other = tmp_path / "other-skills"
    other.mkdir(mode=0o700)
    foreign_skill = other / "cerebro-contacts" / "SKILL.md"
    foreign_skill.parent.mkdir(mode=0o700)
    foreign_skill.write_text("Keep")
    monkeypatch.setenv("HERMES_SKILLS_DIR", str(other))
    assert plan == build_module_plan(workspace, "contacts")
    if legacy:
        assert plan["associated_skill"] == str(skill_file(workspace))
        assert plan["skill_identity"] is not None
    execute_module_plan(workspace, "contacts", plan)
    assert not skill_file(workspace).exists()
    assert (workspace / ".cerebro/contacts/skills/skill.md").is_file()
    assert foreign_skill.read_text() == "Keep"


@pytest.mark.parametrize("name", ["contacts", "learning", "bills"])
def test_installed_module_uses_recorded_skills_path_on_retry(workspace, monkeypatch, name):
    skills = workspace / "custom-skills"
    monkeypatch.setenv("HERMES_SKILLS_DIR", str(skills))
    install_module(workspace, name)
    monkeypatch.delenv("HERMES_SKILLS_DIR")
    assert install_module(workspace, name)["skills_dir"] == str(skills)
    assert build_module_plan(workspace, name)["skill_identity"] is None


@pytest.mark.parametrize("target", ["code", "skill", "manifest"])
@pytest.mark.parametrize("link", ["symlink", "hardlink"])
def test_linked_artifacts_are_rejected_and_targets_preserved(workspace, tmp_path, target, link):
    seed_legacy(workspace)
    path = {
        "code": module_directory(workspace) / "module.py",
        "skill": skill_file(workspace),
        "manifest": module_directory(workspace) / "module.json",
    }[target]
    saved = tmp_path / "saved-artifact"
    path.rename(saved)
    if link == "symlink":
        path.symlink_to(saved)
    else:
        os.link(saved, path)
    before = saved.read_bytes()
    with pytest.raises(ProfileError):
        build_module_plan(workspace, "contacts")
    assert saved.read_bytes() == before
    assert database_file(workspace).exists()


@pytest.mark.parametrize("module", ["missing", "../contacts", "/contacts", "contacts/extra"])
def test_unknown_or_unsafe_module_names_do_not_write(workspace, module):
    before = snapshot(workspace)
    for operation in (install_module, build_module_plan):
        with pytest.raises(ProfileError):
            operation(workspace, module)
    assert snapshot(workspace) == before


def test_missing_manifest_cannot_authorize_deletion(workspace):
    install_module(workspace, "contacts")
    (module_directory(workspace) / "module.json").unlink()
    before = snapshot(workspace)
    with pytest.raises(ProfileError):
        build_module_plan(workspace, "contacts")
    assert snapshot(workspace) == before


def test_reinstall_does_not_generate_skill(workspace):
    install_module(workspace, "contacts")
    install_module(workspace, "contacts")
    assert not skill_file(workspace).exists()


def test_partial_removal_keeps_manifest_and_disables_module_until_retry(workspace, monkeypatch):
    from cerebro.core import modules

    seed_legacy(workspace)
    database_before = database_file(workspace).read_bytes()
    plan = build_module_plan(workspace, "contacts")
    original_unlink = os.unlink

    def fail_skill_unlink(path, *args, **kwargs):
        if path == "SKILL.md":
            raise OSError("Simulated skill deletion failure")
        return original_unlink(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(modules.os, "unlink", fail_skill_unlink)
        with pytest.raises(ProfileError) as error:
            execute_module_plan(workspace, "contacts", plan)
        assert error.value.code in {"module_uninstall_failed", "unsafe_path"}
    assert not (module_directory(workspace) / "module.py").exists()
    assert (module_directory(workspace) / "module.json").exists()
    assert skill_file(workspace).exists()
    assert database_file(workspace).read_bytes() == database_before
    with pytest.raises(ProfileError):
        ensure_module_enabled(workspace, "contacts")
    retry = build_module_plan(workspace, "contacts")
    assert execute_module_plan(workspace, "contacts", retry)["status"] == "uninstalled"
    assert not skill_file(workspace).exists()
    assert database_file(workspace).read_bytes() == database_before


def test_unrelated_file_in_module_directory_is_not_deleted(workspace):
    install_module(workspace, "contacts")
    unrelated = module_directory(workspace) / "user-document.txt"
    unrelated.write_text("Keep this document")
    execute_module_plan(workspace, "contacts", build_module_plan(workspace, "contacts"))
    assert unrelated.read_text() == "Keep this document"


@pytest.mark.parametrize("content", [None, "not JSON", '{"module_path":"../outside","associated_skill":"SKILL.md"}'])
def test_missing_or_invalid_bundled_manifest_fails_without_writes(workspace, tmp_path, monkeypatch, content):
    from cerebro.core import modules

    catalog = tmp_path / "catalog"
    folder = catalog / "contacts"
    folder.mkdir(parents=True, mode=0o700)
    if content is not None:
        (folder / "module.json").write_text(content)
    monkeypatch.setattr(modules, "CATALOG", catalog)
    before = snapshot(workspace)
    with pytest.raises(ProfileError) as error:
        install_module(workspace, "contacts")
    assert error.value.code == "invalid_module"
    assert snapshot(workspace) == before


def test_second_profile_cannot_adopt_shared_seeded_skill(workspace, tmp_path, monkeypatch):
    shared_skills = workspace / "shared-skills"
    monkeypatch.setenv("HERMES_SKILLS_DIR", str(shared_skills))
    install_module(workspace, "contacts")
    legacy = shared_skills / "cerebro-contacts/SKILL.md"
    legacy.parent.mkdir(parents=True, mode=0o700)
    shared_skills.chmod(0o700)
    legacy.write_text("Preserved user guidance")
    original_skill = legacy.read_bytes()
    other = tmp_path / "other-workspace"
    other.mkdir(mode=0o700)
    register_profile(other)
    with pytest.raises(ProfileError) as error:
        install_module(other, "contacts")
    assert error.value.code == "invalid_skills_path"
    assert (shared_skills / "cerebro-contacts/SKILL.md").read_bytes() == original_skill
    assert not database_file(other).exists()
    assert build_module_plan(workspace, "contacts")["module"] == "contacts"


def test_install_failure_leaves_disabled_receipt_and_retry_completes(workspace, monkeypatch):
    from cerebro.modules import contacts

    def fail_database_install(root):
        raise ProfileError("Simulated database failure", "database_error")

    with monkeypatch.context() as patch:
        patch.setattr(contacts, "install_contacts", fail_database_install)
        with pytest.raises(ProfileError):
            install_module(workspace, "contacts")
    manifest_file = module_directory(workspace) / "module.json"
    assert json.loads(manifest_file.read_text())["state"] == "installing"
    assert (workspace / ".cerebro/modules/contacts.disabled").exists()
    with pytest.raises(ProfileError):
        ensure_module_enabled(workspace, "contacts")
    install_module(workspace, "contacts")
    assert json.loads(manifest_file.read_text())["state"] == "installed"
    ensure_module_enabled(workspace, "contacts")
    assert database_file(workspace).exists()
    assert not (workspace / ".cerebro/modules/contacts.disabled").exists()


def test_modified_activation_marker_is_not_silently_replaced(workspace):
    install_module(workspace, "contacts")
    execute_module_plan(workspace, "contacts", build_module_plan(workspace, "contacts"))
    marker = workspace / ".cerebro/modules/contacts.disabled"
    marker.write_text('{"root":"/another/profile"}')
    before = snapshot(workspace)
    for operation in (install_module, ensure_module_enabled):
        with pytest.raises(ProfileError):
            operation(workspace, "contacts")
    assert snapshot(workspace) == before


def test_skill_directory_swap_before_final_open_preserves_both_skills(workspace, tmp_path, monkeypatch):
    from cerebro.core import modules

    shared = workspace / "shared-parent"
    shared.mkdir(mode=0o700)
    shared.chmod(0o777)
    selected = shared / "selected"
    selected.mkdir(mode=0o700)
    victim = shared / "victim"
    victim_skill = victim / "cerebro-contacts" / "SKILL.md"
    victim_skill.parent.mkdir(parents=True, mode=0o700)
    victim.chmod(0o700)
    victim_skill.write_text("Unrelated victim document")
    victim_skill.chmod(0o600)
    monkeypatch.setenv("HERMES_SKILLS_DIR", str(selected))
    seed_legacy(workspace)
    managed_skill = selected / "cerebro-contacts" / "SKILL.md"
    original_skill = managed_skill.read_bytes()
    original_code = (module_directory(workspace) / "module.py").read_bytes()
    original_manifest = (module_directory(workspace) / "module.json").read_bytes()
    original_database = database_file(workspace).read_bytes()
    plan = build_module_plan(workspace, "contacts")
    open_skills = modules._skills
    openings = 0
    saved = shared / "original-selected"

    @contextmanager
    def swapping_skills(path, name, **kwargs):
        nonlocal openings
        openings += 1
        if openings == 2:
            selected.rename(saved)
            victim.rename(selected)
        with open_skills(path, name, **kwargs) as descriptor:
            yield descriptor

    monkeypatch.setattr(modules, "_skills", swapping_skills)
    with pytest.raises(ProfileError) as error:
        execute_module_plan(workspace, "contacts", plan)
    assert error.value.code == "module_changed"
    assert openings == 2
    assert (saved / "cerebro-contacts" / "SKILL.md").read_bytes() == original_skill
    assert (selected / "cerebro-contacts" / "SKILL.md").read_text() == "Unrelated victim document"
    assert (module_directory(workspace) / "module.py").read_bytes() == original_code
    assert (module_directory(workspace) / "module.json").read_bytes() == original_manifest
    assert database_file(workspace).read_bytes() == original_database
