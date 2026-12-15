"""Independent REC-3 adversarial checks over disposable workspace data."""

import errno

import pytest
from typer.testing import CliRunner

from cerebro.core import modules, profiles
from cerebro.core.main_router import app
from cerebro.mutation import recovery_internal
from cerebro.recovery_snapshots import generations
from cerebro.recovery_storage import RecoveryStorage, WorkspaceRecovery


def test_removal_existing_disabled_marker_prepares_before_deletion(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    root = tmp_path / "workspace"
    root.mkdir(mode=0o700)
    profiles.register_profile(root)
    modules.install_module(root, "bills")
    # A prior interrupted lifecycle can leave a valid marker and retained files.
    with recovery_internal(), profiles._workspace_directory(root) as (canonical, fd):
        profile = profiles._read_registration(fd, canonical)
        with modules._child(fd, "modules") as modules_fd:
            modules._marker(modules_fd, "bills", canonical, profile, create=True)
    plan = modules.build_module_plan(root, "bills")
    before = {path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()}

    def disk_full(*args):
        raise OSError(errno.ENOSPC, "Synthetic pending publication disk full")

    monkeypatch.setattr(WorkspaceRecovery, "begin", disk_full)
    with pytest.raises((OSError, profiles.ProfileError)):
        modules.execute_module_plan(root, "bills", plan)
    after = {path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()}
    assert after == before


def test_cli_create_groups_registration_and_initialization(tmp_path, monkeypatch):
    for key in ("XDG_STATE_HOME", "XDG_DATA_HOME", "XDG_CONFIG_HOME"):
        monkeypatch.setenv(key, str(tmp_path / key.lower()))
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    root = tmp_path / "workspace"
    result = CliRunner().invoke(app, ["workspace", "create", "Protected", "--directory", str(root), "--yes"])
    assert result.exit_code == 0, result.output
    identity = profiles.require_registration(root)["profile_id"]
    report = generations(identity, storage=RecoveryStorage())
    assert not report["invalid"]
    assert len(report["valid"]) == 1
    assert report["valid"][0]["state"]["state"] == "synchronized"
    from cerebro.core.initialization import DEFAULT_MODULES
    assert set(report["valid"][0]["state"]["databases"]) == {*DEFAULT_MODULES, "graph"}


def test_malformed_completion_without_intent_rejects_before_domain_write(tmp_path):
    from cerebro.mutation import before_change, mutation_scope

    root = tmp_path / "legacy-workspace"
    root.mkdir(mode=0o700)
    with recovery_internal():
        profiles.register_profile(root)
    storage = RecoveryStorage()
    identity = storage.register(root)
    completion = storage.root / identity / "completion.json"
    completion.write_text('{"unexpected": "damaged completion"}')
    completion.chmod(0o600)
    before = {path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()}
    with pytest.raises((ValueError, profiles.ProfileError)):
        with mutation_scope(root, storage=storage):
            before_change()
            (root / "must-not-exist.txt").write_text("not authorized to commit")
    assert not (root / "must-not-exist.txt").exists()
    assert {path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()} == before
    assert completion.read_text() == '{"unexpected": "damaged completion"}'
    assert not (storage.root / identity / "pending.json").exists()


def test_registration_intent_failure_does_not_index_workspace(tmp_path, monkeypatch):
    from cerebro.core import workspaces

    root = tmp_path / "new-workspace"

    def fail(*args):
        raise OSError(errno.ENOSPC, "Synthetic initial intent publication failure")

    monkeypatch.setattr(WorkspaceRecovery, "begin", fail)
    with pytest.raises((OSError, profiles.ProfileError)):
        workspaces.register("Failed", root, create=True, initialize=True)
    assert not (root / ".cerebro/profile.json").exists()
    assert list(root.iterdir()) == []
    assert workspaces.list_workspaces() == []


def test_partial_initialization_preserves_registered_identity_and_index(tmp_path, monkeypatch):
    from cerebro.core import initialization, workspaces

    root = tmp_path / "partial-workspace"

    def fail(*args):
        raise profiles.ProfileError("Synthetic initialization stopped", "injected_initialization")

    monkeypatch.setattr(initialization, "initialize_workspace", fail)
    with pytest.raises(profiles.ProfileError) as failure:
        workspaces.register("Partial", root, create=True, initialize=True)
    assert failure.value.code == "mutation_partial_commit"
    assert failure.value.details["recovery_published"] is True
    identity = profiles.require_registration(root)["profile_id"]
    entries = workspaces.list_workspaces()
    assert len(entries) == 1
    assert entries[0]["profile_id"] == identity
    assert entries[0]["root"] == str(root)
    assert len(generations(identity)["valid"]) == 1


def test_managed_connection_rejects_journal_before_sqlite_open(tmp_path, monkeypatch):
    import os
    import sqlite3

    from cerebro.core.profiles import ProfileError
    from cerebro.mutation_sqlite import connect

    journal = tmp_path / "notes.sqlite3-journal"
    journal.write_bytes(b"retained journal")
    fd = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        def unexpected_open(*args, **kwargs):
            pytest.fail("SQLite opened before the sidecar check")

        monkeypatch.setattr(sqlite3, "connect", unexpected_open)
        with pytest.raises(ProfileError, match="sidecar"):
            connect(f"file:/proc/self/fd/{fd}/notes.sqlite3?mode=rw", uri=True)
    finally:
        os.close(fd)
    assert journal.read_bytes() == b"retained journal"
