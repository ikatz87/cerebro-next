"""Test path priorities and safety using only temporary directories."""

from pathlib import Path

import pytest

from cerebro.core.paths import get_skills_dir, validate_skills_path
from cerebro.core.profiles import ProfileError, register_profile


@pytest.fixture(autouse=True)
def isolated_environment(monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)


def test_workspace_local_environment_override_precedes_default(tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    workspace.mkdir(mode=0o700)
    register_profile(workspace)
    override = workspace / "explicit-skills"
    monkeypatch.setenv("HERMES_SKILLS_DIR", str(override))
    assert get_skills_dir(workspace) == override
    assert not override.exists()
    assert not (workspace / "skills").exists()


def test_registered_ancestor_is_not_selected_from_nested_directory(tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    workspace.mkdir(mode=0o700)
    register_profile(workspace)
    nested = workspace / "documents" / "nested"
    nested.mkdir(parents=True, mode=0o700)
    monkeypatch.chdir(nested)
    for root in (None, nested):
        with pytest.raises(ProfileError) as error:
            get_skills_dir(root)
        assert error.value.code == "workspace_not_registered"
    assert not (nested / "skills").exists()


@pytest.mark.parametrize("layout", ["profiles-layout", "home-fallback", "system-fallback"])
def test_unregistered_paths_never_fall_back(tmp_path, monkeypatch, layout):
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    (home / ".hermes").mkdir(mode=0o700)
    monkeypatch.setattr(Path, "home", lambda: home)
    profile = tmp_path / "profiles" / "cerebro_personal"
    nested = profile / "documents"
    nested.mkdir(parents=True, mode=0o700)
    with pytest.raises(ProfileError) as error:
        get_skills_dir(nested if layout == "profiles-layout" else tmp_path)
    assert error.value.code == "workspace_not_registered"
    assert not (profile / "skills").exists()
    assert not (home / ".hermes" / "skills").exists()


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
    register_profile(tmp_path)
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
    assert error.value.code == "unsafe_path"
