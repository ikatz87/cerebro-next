"""Explicit recovery of disposable workspaces used by interruption tests."""

from pathlib import Path

from cerebro.recovery_snapshots import restore


def restore_latest(profile_id):
    result = restore(profile_id, offline=True, replace=True, yes=True)
    assert Path(result["original"]).is_dir()
    return result
