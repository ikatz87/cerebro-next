"""Exercise independent workspace operations without a shared profile inventory."""

import json
from pathlib import Path
import sqlite3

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
        assert runner.invoke(app, ["modules", "install", "contacts", "--yes"]).exit_code == 0
        result = runner.invoke(app, ["modules", "contacts", "create", "--name", f"Synthetic{index}"])
        assert result.exit_code == 0, result.output
    return roots


def test_nested_commands_cannot_access_parent_workspace(workspaces, monkeypatch):
    first, second = workspaces
    before = [snapshot(root) for root in workspaces]
    nested = first / "documents" / "notes"
    nested.mkdir(parents=True, mode=0o700)
    monkeypatch.chdir(nested)
    result = CliRunner().invoke(app, ["modules", "contacts", "list"])
    assert result.exit_code == 1, result.output
    assert json.loads(result.stderr)["code"] == "workspace_not_registered"
    listed = CliRunner().invoke(app, ["modules", "list", "--json"])
    assert all(entry["status"] == "available" for entry in json.loads(listed.stdout)["modules"])
    assert str(second) not in listed.output
    assert [snapshot(root) for root in workspaces] == before


def test_selected_invalid_registration_never_falls_back(workspaces, monkeypatch):
    first, _ = workspaces
    nested = first / "documents"
    nested.mkdir(mode=0o700)
    local = nested / ".cerebro"
    local.mkdir(mode=0o700)
    (local / "profile.json").write_text("invalid")
    (local / "profile.json").chmod(0o600)
    monkeypatch.chdir(nested)
    before = snapshot(first)
    result = CliRunner().invoke(app, ["modules", "contacts", "list"])
    assert result.exit_code == 1
    assert json.loads(result.stderr)["code"] == "invalid_profile"
    assert snapshot(first) == before


@pytest.mark.parametrize("arguments", [["modules", "contacts", "list"], ["modules", "uninstall", "contacts", "--dry-run"]])
def test_unrelated_directory_has_no_previous_workspace_fallback(workspaces, tmp_path, monkeypatch, arguments):
    before = [snapshot(root) for root in workspaces]
    unrelated = tmp_path / "unrelated"
    unrelated.mkdir(mode=0o700)
    monkeypatch.chdir(unrelated)
    result = CliRunner().invoke(app, arguments)
    assert result.exit_code == 1, result.output
    assert json.loads(result.stderr)["code"] == "workspace_not_registered"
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
    entry = next(entry for entry in result if entry["name"] == "contacts")
    assert entry["status"] == "invalid"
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


def database_rows(root):
    database = root / ".cerebro/contacts/contacts.sqlite3"
    with sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True) as connection:
        return connection.execute("SELECT id, name FROM contacts ORDER BY id").fetchall()


@pytest.mark.parametrize("route", [["contacts"], ["modules", "contacts"]])
@pytest.mark.parametrize("location", ["parent", "sibling", "child", "unrelated"])
def test_unregistered_exact_directory_never_opens_database(workspaces, tmp_path, monkeypatch, route, location):
    first, second = workspaces
    selected = {"parent": tmp_path, "sibling": tmp_path / "third",
                "child": first / "child", "unrelated": tmp_path / "elsewhere"}[location]
    selected.mkdir(mode=0o700, exist_ok=True)
    before = snapshot(tmp_path)
    monkeypatch.chdir(selected)
    monkeypatch.setenv("HOME", str(second))
    monkeypatch.setenv("CEREBRO_HOME", str(second))
    monkeypatch.setenv("HERMES_HOME", str(second))

    def forbidden_connect(*args, **kwargs):
        pytest.fail("Unregistered selection attempted to open a database")

    with monkeypatch.context() as patch:
        patch.setattr(sqlite3, "connect", forbidden_connect)
        result = CliRunner().invoke(app, [*route, "list"])
    assert result.exit_code == 1, result.output
    error = json.loads(result.stderr)
    assert error["code"] == "workspace_not_registered"
    assert error["message"] == "Current directory is not a registered Cerebro workspace."
    assert not (selected / ".cerebro").exists()
    assert snapshot(tmp_path) == before
    assert database_rows(first) == [(1, "Synthetic0")]
    assert database_rows(second) == [(1, "Synthetic1")]


@pytest.mark.parametrize("route", [["contacts"], ["modules", "contacts"]])
@pytest.mark.parametrize("explicit", [False, True])
def test_same_contact_id_uses_only_selected_database(workspaces, monkeypatch, route, explicit):
    first, second = workspaces
    before = [snapshot(root) for root in workspaces]
    selected = second if explicit else first
    monkeypatch.chdir(first)
    original = sqlite3.connect
    opened = []

    def local_connect(database, *args, **kwargs):
        # Production opens SQLite through a pinned /proc directory descriptor.
        path = str(database).removeprefix("file:").split("?", 1)[0]
        opened.append(Path(path).resolve())
        return original(database, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(sqlite3, "connect", local_connect)
        options = ["-d", str(selected)] if explicit else []
        result = CliRunner().invoke(app, [*route, *options, "get", "1"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["contact"]["name"] == ("Synthetic1" if explicit else "Synthetic0")
    assert opened and set(opened) == {selected / ".cerebro/contacts/contacts.sqlite3"}
    assert [snapshot(root) for root in workspaces] == before
    assert database_rows(first) == [(1, "Synthetic0")]
    assert database_rows(second) == [(1, "Synthetic1")]


@pytest.mark.parametrize("kind", ["missing", "invalid", "moved", "conflicting_root", "missing_database"])
def test_explicit_invalid_workspace_never_falls_back_or_creates_database(workspaces, monkeypatch, kind):
    first, second = workspaces
    marker = second / ".cerebro/profile.json"
    if kind == "missing":
        marker.unlink()
    elif kind == "invalid":
        marker.write_text("invalid")
    elif kind in {"moved", "conflicting_root"}:
        record = json.loads(marker.read_text())
        record["workspace_root"] = str(first)
        if kind == "moved":
            record["root"] = str(first)
        marker.write_text(json.dumps(record))
    else:
        (second / ".cerebro/contacts/contacts.sqlite3").rename(second / "preserved.sqlite3")
    before = [snapshot(root) for root in workspaces]
    monkeypatch.chdir(first)

    def forbidden_connect(*args, **kwargs):
        pytest.fail("Invalid selection attempted to open a database")

    with monkeypatch.context() as patch:
        patch.setattr(sqlite3, "connect", forbidden_connect)
        result = CliRunner().invoke(app, ["contacts", "-d", str(second), "list"])
    assert result.exit_code == 1, result.output
    assert [snapshot(root) for root in workspaces] == before
    assert database_rows(first) == [(1, "Synthetic0")]


def test_nested_install_registers_independent_workspace_after_consent(workspaces, monkeypatch):
    first, second = workspaces
    child = first / "child"
    child.mkdir(mode=0o700)
    before = [snapshot(root) for root in workspaces]
    monkeypatch.chdir(child)
    runner = CliRunner()
    refused = runner.invoke(app, ["modules", "install", "contacts"], input="n\n")
    assert json.loads(refused.stdout)["status"] == "cancelled"
    assert [snapshot(root) for root in workspaces] == before
    accepted = runner.invoke(app, ["modules", "install", "contacts"], input="y\n")
    assert accepted.exit_code == 0, accepted.output
    registration = profiles.require_registration(child)
    assert registration["workspace_root"] == str(child.resolve())
    assert registration["profile_id"] != profiles.require_registration(first)["profile_id"]
    assert database_rows(child) == []
    assert database_rows(first) == [(1, "Synthetic0")]
    assert database_rows(second) == [(1, "Synthetic1")]
    assert snapshot(second) == before[1]
    assert {key: value for key, value in snapshot(first).items() if not key.startswith("child/")} == before[0]


@pytest.mark.parametrize("layout", ["legacy", "current", "workspace_root_only"])
def test_reinstall_preserves_registration_metadata_identity_and_database(workspaces, monkeypatch, layout):
    first, second = workspaces
    marker = first / ".cerebro/profile.json"
    record = json.loads(marker.read_text())
    if layout == "legacy":
        del record["workspace_root"]
    elif layout == "workspace_root_only":
        del record["root"]
    record["custom_metadata"] = {"label": "Preserve Unicode Đ"}
    marker.write_text(json.dumps(record))
    before = [snapshot(root) for root in workspaces]
    monkeypatch.chdir(first)
    assert profiles.require_registration(first) == record
    result = CliRunner().invoke(app, ["modules", "install", "contacts"])
    assert result.exit_code == 0, result.output
    assert [snapshot(root) for root in workspaces] == before
    assert database_rows(first) == [(1, "Synthetic0")]
    assert database_rows(second) == [(1, "Synthetic1")]
