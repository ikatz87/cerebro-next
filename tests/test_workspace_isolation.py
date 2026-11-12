"""Exercise independent workspace operations without a shared profile inventory."""

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from cerebro.core import modules, profiles
from cerebro.core.main_router import app
from cerebro.core.paths import get_skills_dir


def snapshot(root):
    return {str(path.relative_to(root)): path.read_bytes() for path in root.rglob("*") if path.is_file()}


@pytest.fixture
def workspaces(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    roots = [tmp_path / "first", tmp_path / "second"]
    runner = CliRunner()
    for index, root in enumerate(roots):
        root.mkdir(mode=0o700)
        monkeypatch.chdir(root)
        assert runner.invoke(app, ["register"]).exit_code == 0
        assert runner.invoke(app, ["install", "contacts", "--yes"]).exit_code == 0
        result = runner.invoke(app, ["contacts", "create", "--name", f"Synthetic{index}"])
        assert result.exit_code == 0, result.output
    return roots


def test_nested_commands_use_only_nearest_workspace(workspaces, monkeypatch):
    first, second = workspaces
    before = snapshot(second)
    nested = first / "documents" / "notes"
    nested.mkdir(parents=True, mode=0o700)
    monkeypatch.chdir(nested)
    runner = CliRunner()
    result = runner.invoke(app, ["contacts", "list"])
    assert result.exit_code == 0, result.output
    assert [contact["name"] for contact in json.loads(result.stdout)["contacts"]] == ["Synthetic0"]
    assert str(second) not in result.output
    result = runner.invoke(app, ["modules", "list"])
    assert result.exit_code == 0, result.output
    assert str(second) not in result.output
    result = runner.invoke(app, ["uninstall", "contacts", "--dry-run"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["targets"]["root"] == str(first)
    assert snapshot(second) == before
    result = runner.invoke(app, ["uninstall", "contacts"], input="DELETE\n")
    assert result.exit_code == 0, result.output
    assert (first / ".cerebro/contacts.sqlite3").is_file()
    assert snapshot(second) == before


def test_nearest_invalid_registration_never_falls_back(workspaces, monkeypatch):
    first, _ = workspaces
    nested = first / "documents"
    nested.mkdir(mode=0o700)
    local = nested / ".cerebro"
    local.mkdir(mode=0o700)
    (local / "profile.json").write_text("invalid")
    (local / "profile.json").chmod(0o600)
    monkeypatch.chdir(nested)
    before = snapshot(first)
    result = CliRunner().invoke(app, ["contacts", "list"])
    assert result.exit_code == 1
    assert json.loads(result.stderr)["code"] == "invalid_profile"
    assert snapshot(first) == before


@pytest.mark.parametrize("arguments", [["install", "contacts", "--yes"], ["modules", "list"],
                                       ["contacts", "list"], ["uninstall", "contacts", "--dry-run"]])
def test_unrelated_directory_has_no_previous_workspace_fallback(workspaces, tmp_path, monkeypatch, arguments):
    before = [snapshot(root) for root in workspaces]
    unrelated = tmp_path / "unrelated"
    unrelated.mkdir(mode=0o700)
    monkeypatch.chdir(unrelated)
    result = CliRunner().invoke(app, arguments)
    assert result.exit_code == 1, result.output
    assert json.loads(result.stderr)["code"] == "profile_not_registered"
    assert list(unrelated.iterdir()) == []
    assert [snapshot(root) for root in workspaces] == before
    assert all(str(root) not in result.output for root in workspaces)


def test_external_skills_override_is_rejected_before_target_access(workspaces, monkeypatch):
    first, second = workspaces
    monkeypatch.setenv("HERMES_SKILLS_DIR", str(second / "skills"))
    original_lstat = Path.lstat

    def local_only(path, *args, **kwargs):
        assert not path.is_relative_to(second), "Accessed another workspace"
        return original_lstat(path, *args, **kwargs)

    monkeypatch.setattr(Path, "lstat", local_only)
    with pytest.raises(profiles.ProfileError) as error:
        get_skills_dir(first)
    assert error.value.code == "invalid_skills_path"


def test_inventory_rejects_external_receipt_before_target_access(workspaces, monkeypatch):
    first, second = workspaces
    manifest = first / ".cerebro/modules/contacts/module.json"
    record = json.loads(manifest.read_text())
    record["skills_dir"] = str(second / "skills")
    manifest.write_text(json.dumps(record))
    original_lstat = Path.lstat

    def local_only(path, *args, **kwargs):
        assert not path.is_relative_to(second), "Accessed another workspace"
        return original_lstat(path, *args, **kwargs)

    monkeypatch.setattr(Path, "lstat", local_only)
    result = modules.list_modules(first)
    assert result[0]["status"] == "invalid"
    assert str(second) not in json.dumps(result)


def test_no_global_inventory_or_profile_management_commands(workspaces, tmp_path, monkeypatch):
    first, second = workspaces
    assert sorted(path.name for path in tmp_path.iterdir()) == ["first", "second"]
    profile_ids = [profiles.require_registration(root)["profile_id"] for root in workspaces]
    assert profile_ids[0] != profile_ids[1]
    monkeypatch.chdir(first)
    runner = CliRunner()
    for arguments in (["profile", "list"], ["workspaces", "list"]):
        result = runner.invoke(app, arguments)
        assert result.exit_code != 0
        assert str(second) not in result.output
    for path in first.rglob("*"):
        if path.is_file():
            assert str(second).encode() not in path.read_bytes()


def test_registration_cannot_create_data_inside_running_engine(tmp_path, monkeypatch):
    prefix = tmp_path / "engine"
    prefix.mkdir(mode=0o700)
    (prefix / "cerebro-install.json").write_text('{"application":"cerebro-engine"}')
    child = prefix / "nested"
    child.mkdir(mode=0o700)
    monkeypatch.setattr(profiles.sys, "prefix", str(prefix))
    for root in (prefix, child):
        with pytest.raises(profiles.ProfileError) as error:
            profiles.register_profile(root)
        assert error.value.code == "unsafe_path"
        assert not (root / ".cerebro").exists()


def test_skills_symlink_is_rejected_without_entering_other_workspace(workspaces, monkeypatch):
    first, second = workspaces
    linked = first / "linked"
    linked.symlink_to(second, target_is_directory=True)
    monkeypatch.setenv("HERMES_SKILLS_DIR", str(linked / "skills"))
    original_lstat = Path.lstat

    def local_only(path, *args, **kwargs):
        assert not path.is_relative_to(second), "Accessed another workspace"
        assert not path.is_relative_to(linked) or path == linked, "Traversed another workspace through a link"
        return original_lstat(path, *args, **kwargs)

    monkeypatch.setattr(Path, "lstat", local_only)
    with pytest.raises(profiles.ProfileError) as error:
        get_skills_dir(first)
    assert error.value.code == "invalid_skills_path"
