"""Exercise policy selection, authorized administration and serialized cleanup."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
import json
import os
import sqlite3
import subprocess
import sys
from threading import Event
from uuid import uuid4

import pytest

from cerebro import recovery_retention as retention, recovery_snapshots as snapshots
from cerebro.core import modules, profiles
from cerebro.modules.notes import service as notes
from cerebro.mutation import reestablish_protection
from cerebro.recovery_storage import PendingOperation, RecoveryStorage, RecoveryStorageError, RetentionSettings
from scripts import next_install
from tests.test_next_cli import invoke, run_command


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    root = tmp_path / "workspace"
    root.mkdir(mode=0o700)
    identity = profiles.register_profile(root)["profile_id"]
    return root, identity


def test_retention_union_uses_utc_and_selects_latest_synchronized():
    now = datetime(2026, 12, 14, 12, tzinfo=timezone.utc)
    ages = {
        "latest": 0, "today": 1, "sunday": 20, "sunday_older": 22, "previous_week": 24 * 8,
        "monthly": 24 * 35, "old": 24 * 400, "manual": 24 * 401, "sync": 24 * 402,
    }
    records = [
        {"manifest": {"generation_id": name},
         "state": {"created_at": (now - timedelta(hours=hours)).astimezone(
             timezone(timedelta(hours=5))).isoformat(),
                   "state": "synchronized" if name == "sync" else "recoverable_pending"}}
        for name, hours in ages.items()
    ]
    settings = RetentionSettings(keep_last=2, daily_days=2, weekly_weeks=3, monthly_months=2,
                                 protected_generation_ids=(str(uuid4()),))
    assert retention._retained(records, settings, now) == {
        "latest", "today", "sunday", "previous_week", "monthly", "sync", *settings.protected_generation_ids,
    }
    assert retention._retained(records, RetentionSettings(keep_last=0, daily_days=0, weekly_weeks=0,
                                                          monthly_months=0), now) == {"latest", "sync"}


def minimal_policy(identity, **changes):
    return retention.configure(identity, yes=True, keep_last=0, daily_days=0,
                               weekly_weeks=0, monthly_months=0, **changes)


def test_cleanup_preview_authorization_protection_and_diagnostics(workspace):
    root, identity = workspace
    first = snapshots.generations(identity)["valid"][0]["manifest"]["generation_id"]
    middle = snapshots.snapshot(root)
    latest = snapshots.snapshot(root)
    invalid = snapshots.snapshot(root)
    Path(invalid["path"], "workspace.tar").write_bytes(b"invalid")
    stage = Path(invalid["path"]).parent.parent / "staging" / str(uuid4())
    stage.mkdir(mode=0o700)
    (stage / "diagnostic").write_bytes(b"evidence")
    minimal_policy(identity)
    with pytest.raises(RecoveryStorageError, match="disabled"):
        retention.cleanup(identity, automatic=True, yes=True)
    preview = retention.cleanup(identity)
    assert preview["delete_generation_ids"] == [middle["generation_id"], first]
    with pytest.raises(RecoveryStorageError, match="authorization"):
        retention.cleanup(identity, plan_id=preview["plan_id"])
    retention.protect_generation(identity, first, protect=True, yes=True)
    with pytest.raises(RecoveryStorageError, match="Unprotect"):
        snapshots.delete_history(identity, yes=True)
    with pytest.raises(RecoveryStorageError, match="plan changed"):
        retention.cleanup(identity, plan_id=preview["plan_id"], yes=True)
    preview = retention.cleanup(identity)
    result = retention.cleanup(identity, plan_id=preview["plan_id"], yes=True)
    assert result["deleted_generation_ids"] == [middle["generation_id"]]
    assert result["invalid_generations"][0]["generation_id"] == invalid["generation_id"]
    assert Path(latest["path"]).is_dir() and Path(invalid["path"]).is_dir() and stage.is_dir()
    consumption = retention.status(identity)["storage"]
    assert consumption["staging_bytes"] == len(b"evidence")
    assert consumption["generations_bytes"] >= latest["archive_size"]
    assert consumption["total_bytes"] > consumption["generations_bytes"] + consumption["staging_bytes"]
    retention.protect_generation(identity, first, protect=False, yes=True)
    retention.configure(identity, automatic_cleanup=True, yes=True)
    assert retention.cleanup(identity, automatic=True, yes=True)["deleted_generation_ids"] == [first]


def test_cleanup_revalidates_after_waiting_for_uuid_lock(workspace):
    root, identity = workspace
    snapshots.snapshot(root)
    minimal_policy(identity)
    preview = retention.cleanup(identity)
    began = Event()
    storage = RecoveryStorage()

    def competing_cleanup():
        began.set()
        return retention.cleanup(identity, plan_id=preview["plan_id"], yes=True)

    with ThreadPoolExecutor(max_workers=1) as executor:
        with storage.workspace(identity) as catalog:
            future = executor.submit(competing_cleanup)
            assert began.wait(timeout=3)
            pending = PendingOperation(identity, str(uuid4()), str(uuid4()), "mutation")
            catalog.begin(pending)
            assert not future.done()
        with pytest.raises(RecoveryStorageError, match="pending"):
            future.result(timeout=5)
    assert retention.cleanup(identity)["blocked_by_pending"]
    with pytest.raises(RecoveryStorageError, match="pending"):
        retention.configure(identity, yes=True, automatic_backup=False)
    assert retention.status(identity)["pending"]["operation_id"] == pending.operation_id
    reestablish_protection(root)
    with pytest.raises(RecoveryStorageError, match="plan changed"):
        retention.cleanup(identity, plan_id=preview["plan_id"], yes=True)


def test_settings_persist_and_manual_and_automatic_backup(workspace, tmp_path):
    root, identity = workspace
    modules.install_module(root, "notes")
    assert retention.status(identity)["settings"]["automatic_backup"]
    second = tmp_path / "second"
    second.mkdir(mode=0o700)
    second_id = profiles.register_profile(second)["profile_id"]
    with pytest.raises(RecoveryStorageError, match="authorization"):
        retention.configure(identity, automatic_backup=False)
    previous = snapshots.generations(identity)["valid"]
    disabled = retention.configure(identity, automatic_backup=False, automatic_cleanup=True, yes=True)
    assert "Subsequent writes" in disabled["warning"]
    assert retention.status(second_id)["settings"]["automatic_cleanup"] is False
    notes.create_note(root, title="Manual", content="Created with automatic backup disabled.")
    assert snapshots.generations(identity)["valid"] == previous
    manual = snapshots.snapshot(root)
    moved = root.rename(tmp_path / "moved")
    with pytest.raises((OSError, profiles.ProfileError)):
        retention.configure(identity, automatic_backup=True, yes=True)
    assert retention.status(identity, storage=RecoveryStorage())["settings"]["automatic_backup"] is False
    assert snapshots.restore(identity, generation_id=manual["generation_id"], offline=True, yes=True)
    assert moved.is_dir()
    notes.create_note(root, title="Baseline", content="Created before re-enabling.")
    retention.configure(identity, automatic_backup=True, yes=True)
    current = snapshots.generations(identity)["valid"]
    assert len(current) == len(previous) + 2
    baseline = current[0]["manifest"]["generation_id"]
    notes.create_note(root, title="Automatic", content="Protected by automatic backup.")
    assert len(snapshots.generations(identity)["valid"]) == len(previous) + 3
    snapshots.restore(identity, generation_id=baseline, offline=True, replace=True, yes=True)
    with sqlite3.connect(root / ".cerebro/notes/notes.sqlite3") as database:
        assert set(database.execute("SELECT title FROM notes")) == {("Manual",), ("Baseline",)}
    assert retention.status(identity)["settings"]["automatic_cleanup"] is True


def test_public_recovery_cli_with_missing_source(workspace, tmp_path):
    root, identity = workspace

    def cli(*args, expected=0):
        code, stdout, stderr = invoke(root, "recovery", *args, "--json")
        assert code == expected, (stdout, stderr)
        return json.loads(stdout if not code else stderr)

    help_text = invoke(root, "recovery", "--help")[1]
    assert all(word in help_text for word in ("snapshot", "restore", "reprotect", "cleanup", "run-policy"))
    scope = ("--workspace-id", identity)
    manual = cli("snapshot", "--workspace", str(root))["generation_id"]
    assert cli("configure", *scope, "--no-automatic-backup", expected=1)["code"] == "confirmation_required"
    assert cli("configure", *scope, "--no-automatic-backup", "--yes")["warning"]
    root.rename(tmp_path / "absent")
    assert cli("catalog")["items"][0]["workspace_id"] == identity
    assert cli("status", *scope)["settings"]["automatic_backup"] is False
    assert cli("list", *scope)["valid"][0]["manifest"]["generation_id"] == manual
    assert cli("cleanup", *scope)["status"] == "preview"
    result = subprocess.run(
        [sys.executable, "-m", "cerebro", "recovery", "restore", *scope,
         "--generation-id", manual, "--offline", "--yes", "--json"],
        capture_output=True, text=True, env=os.environ, check=True,
    )
    assert json.loads(result.stdout)["generation_id"] == manual
    assert cli("reprotect", "--workspace", str(root))["workspace_id"] == identity


def test_managed_launcher_can_restore_missing_workspace(tmp_path, monkeypatch):
    prefix = tmp_path / "installation"
    root = prefix / "workspace"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    next_install._init(prefix, root)
    identity = profiles.register_profile(root)["profile_id"]
    root.rename(tmp_path / "missing")
    arguments = ["--json", "recovery", "restore", "--workspace-id", identity, "--offline", "--yes"]
    code, stdout, stderr = run_command(lambda: next_install._launch(prefix, arguments))
    assert code == 0, stderr
    assert json.loads(stdout)["workspace_id"] == identity
    assert root.is_dir()
