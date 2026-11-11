"""Test path priorities and safety using only temporary directories."""

from pathlib import Path

import pytest

from cerebro.core.paths import get_skills_dir, validate_skills_path
from cerebro.core.profiles import ProfileError, register_profile


@pytest.fixture(autouse=True)
def isolated_environment(monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)


def test_environment_override_precedes_active_profile(tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    workspace.mkdir(mode=0o700)
    register_profile(workspace)
    override = tmp_path / "explicit-skills"
    monkeypatch.setenv("HERMES_SKILLS_DIR", str(override))
    assert get_skills_dir(workspace) == override
    assert not override.exists()
    assert not (workspace / "skills").exists()


def test_registered_ancestor_profile_resolves_from_nested_directory(tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    workspace.mkdir(mode=0o700)
    register_profile(workspace)
    nested = workspace / "documents" / "nested"
    nested.mkdir(parents=True)
    monkeypatch.chdir(nested)
    assert get_skills_dir() == workspace / "skills"
    assert get_skills_dir(nested) == workspace / "skills"
    assert not (workspace / "skills").exists()


def test_hermes_profile_layout_resolves_without_cerebro_registration(tmp_path):
    profile = tmp_path / "profiles" / "cerebro_personal"
    nested = profile / "documents"
    nested.mkdir(parents=True, mode=0o700)
    profile.chmod(0o700)
    assert get_skills_dir(nested) == profile / "skills"
    assert not (profile / "skills").exists()


def test_home_fallback_is_deterministic_and_read_only(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    (home / ".hermes").mkdir(mode=0o700)
    monkeypatch.setattr(Path, "home", lambda: home)
    assert get_skills_dir(tmp_path) == home / ".hermes" / "skills"
    assert not (home / ".hermes" / "skills").exists()


def test_system_fallback_when_standard_hermes_home_exists(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    monkeypatch.setattr(Path, "home", lambda: home)
    original_is_dir = Path.is_dir

    def system_directory(path):
        return path == Path("/opt/data/hermes") or original_is_dir(path)

    monkeypatch.setattr(Path, "is_dir", system_directory)
    checked = []
    monkeypatch.setattr("cerebro.core.paths.validate_skills_path", lambda path: checked.append(path) or path)
    assert get_skills_dir(tmp_path) == Path("/opt/data/hermes/skills")
    assert checked == [Path("/opt/data/hermes/skills")]


@pytest.mark.parametrize("value", ["", "  ", "relative/skills", "/", "/tmp/../skills", "/tmp/bad\npath"])
def test_invalid_environment_override_is_not_silently_ignored(tmp_path, monkeypatch, value):
    workspace = tmp_path / "workspace"
    workspace.mkdir(mode=0o700)
    register_profile(workspace)
    monkeypatch.setenv("HERMES_SKILLS_DIR", value)
    with pytest.raises(ProfileError) as error:
        get_skills_dir(workspace)
    assert error.value.code == "invalid_skills_path"
    assert not (workspace / "skills").exists()


def test_symlinked_skill_path_is_rejected_without_touching_target(tmp_path, monkeypatch):
    target = tmp_path / "target"
    target.mkdir(mode=0o700)
    marker = target / "preserve"
    marker.write_text("untouched")
    link = tmp_path / "linked"
    link.symlink_to(target, target_is_directory=True)
    monkeypatch.setenv("HERMES_SKILLS_DIR", str(link / "skills"))
    with pytest.raises(ProfileError):
        get_skills_dir(tmp_path)
    assert marker.read_text() == "untouched"
    assert not (target / "skills").exists()


def test_non_directory_path_component_is_rejected(tmp_path):
    existing = tmp_path / "file"
    existing.write_text("preserve")
    with pytest.raises(ProfileError):
        validate_skills_path(existing)
    assert existing.read_text() == "preserve"


def test_group_writable_skill_directory_is_rejected(tmp_path):
    directory = tmp_path / "skills"
    directory.mkdir(mode=0o700)
    directory.chmod(0o770)
    with pytest.raises(ProfileError) as error:
        validate_skills_path(directory)
    assert error.value.code == "invalid_skills_path"


def test_invalid_profile_metadata_does_not_fall_back(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir(mode=0o700)
    register_profile(workspace)
    (workspace / ".cerebro/profile.json").write_text("not JSON")
    with pytest.raises(ProfileError) as error:
        get_skills_dir(workspace)
    assert error.value.code == "invalid_profile"


def test_embedded_null_path_is_rejected():
    with pytest.raises(ProfileError) as error:
        validate_skills_path(Path("/tmp/bad\x00path"))
    assert error.value.code == "invalid_skills_path"


def test_unknown_user_home_override_returns_profile_error(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_SKILLS_DIR", "~cerebro-user-that-does-not-exist/skills")
    with pytest.raises(ProfileError) as error:
        get_skills_dir(tmp_path)
    assert error.value.code == "invalid_skills_path"


@pytest.mark.parametrize("failure", [OSError("Unreadable profile"), RuntimeError("Path resolution failed")])
def test_profile_resolution_failure_returns_profile_error(tmp_path, monkeypatch, failure):
    original_resolve = Path.resolve

    def fail_profile_resolution(path, *args, **kwargs):
        if path == tmp_path:
            raise failure
        return original_resolve(path, *args, **kwargs)

    monkeypatch.setattr(Path, "resolve", fail_profile_resolution)
    with pytest.raises(ProfileError) as error:
        get_skills_dir(tmp_path)
    assert error.value.code == "invalid_skills_path"
