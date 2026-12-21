"""Workspace recovery policy and explicitly authorized retention cleanup."""

from dataclasses import asdict, replace
from datetime import datetime, timezone
from hashlib import sha256
import os
from pathlib import Path
import shutil
import stat

from cerebro import workspace_recovery as backup
from cerebro.core import modules
from cerebro.mutation import recovery_internal
from cerebro.recovery_snapshots import _bound_generation, _generation_order, _generations, _snapshot_locked
from cerebro.recovery_storage import _RECORD_PUBLICATION, RecoveryStorage, RecoveryStorageError, _json, _uuid


LIMIT_FIELDS = ("keep_last", "daily_days", "weekly_weeks", "monthly_months")
UNPROTECTED_WRITES = "Automatic backup is disabled. Subsequent writes are not automatically protected."


def _authorize(yes):
    if yes is not True:
        raise RecoveryStorageError("Explicit workspace owner authorization requires --yes.", "confirmation_required")


def _effective(settings):
    return {"settings": asdict(settings), "warning": None if settings.automatic_backup else UNPROTECTED_WRITES}


def configure(workspace_id, *, yes=False, storage=None, **changes):
    """Persist selected settings; publish a live baseline before enabling backup."""
    _authorize(yes)
    storage = RecoveryStorage() if storage is None else storage
    with recovery_internal(), storage.workspace(workspace_id) as catalog:
        current = catalog.retention()
        if not changes or changes.keys() - {"automatic_backup", "automatic_cleanup", *LIMIT_FIELDS}:
            raise RecoveryStorageError("Specify at least one supported recovery setting.")
        settings = replace(current, **changes)
        if settings != current:
            if settings.automatic_backup != current.automatic_backup:
                if catalog.pending() is not None:
                    raise RecoveryStorageError("Resolve pending recovery before changing automatic backup.",
                                               "recovery_pending")
                if settings.automatic_backup:
                    workspace = Path(catalog.entry["workspace_path"])
                    storage._check_physical_layout(workspace)
                    _snapshot_locked(workspace, storage=storage, catalog=catalog, include_pending=False)
            catalog._save_retention(settings)
        return {"workspace_id": workspace_id, **_effective(settings)}


def protect_generation(workspace_id, generation_id, *, protect, yes=False, storage=None):
    _authorize(yes)
    _uuid(generation_id)
    storage = RecoveryStorage() if storage is None else storage
    with storage.workspace(workspace_id) as catalog:
        settings = catalog.retention()
        protected = set(settings.protected_generation_ids)
        if protect:
            with modules._child(catalog._fd, "generations") as parent:
                _bound_generation(parent, catalog, generation_id)
            protected.add(generation_id)
        else:
            protected.discard(generation_id)
        updated = replace(settings, protected_generation_ids=tuple(sorted(protected)))
        if updated != settings:
            catalog._save_retention(updated)
        return {"workspace_id": workspace_id, "generation_id": generation_id, "protected": protect}


def _tree_bytes(fd, mount):
    """Count logical file bytes without resolving symlinks or crossing mounts."""
    if backup._mount_id(fd) != mount:
        raise RecoveryStorageError("Recovery storage crosses a mount boundary.")
    size = 0
    for name in os.listdir(fd):
        info = os.stat(name, dir_fd=fd, follow_symlinks=False)
        if stat.S_ISDIR(info.st_mode):
            with backup._open_dir(name, dir_fd=fd) as child:
                size += _tree_bytes(child, mount)
        elif stat.S_ISREG(info.st_mode):
            size += info.st_size
    return size


def status(workspace_id, *, storage=None):
    storage = RecoveryStorage() if storage is None else storage
    with storage.workspace(workspace_id) as catalog:
        mount = backup._mount_id(catalog._fd)
        consumption = {}
        for name in ("generations", "staging"):
            with modules._child(catalog._fd, name, missing=True) as fd:
                consumption[f"{name}_bytes"] = 0 if fd is None else _tree_bytes(fd, mount)
        consumption["total_bytes"] = _tree_bytes(catalog._fd, mount)
        pending = catalog.pending()
        if pending is not None and pending.kind == _RECORD_PUBLICATION:
            pending_status = {"kind": pending.kind, "phase": pending.phase}
        else:
            pending_status = asdict(pending) if pending is not None else None
        return {**catalog.entry, **_effective(catalog.retention()), "storage": consumption,
                "pending": pending_status}


def _retained(records, settings, now):
    """Keep the newest valid record in each eligible UTC calendar bucket."""
    def buckets(timestamp):
        day = timestamp.date().toordinal()
        return day, (day - 1) // 7, timestamp.year * 12 + timestamp.month

    keep = set(settings.protected_generation_ids)
    if records:
        keep.add(records[0]["manifest"]["generation_id"])
    latest_sync = next((r for r in records if r["state"]["state"] == "synchronized"), None)
    if latest_sync is not None:
        keep.add(latest_sync["manifest"]["generation_id"])

    keep.update(record["manifest"]["generation_id"] for record in records[:settings.keep_last])
    current = buckets(now)
    limits = (settings.daily_days, settings.weekly_weeks, settings.monthly_months)
    seen = [set(), set(), set()]
    for record in records:
        timestamp, generation_id = _generation_order(record)
        if timestamp > now:
            continue
        for bucket, today, limit, selected in zip(buckets(timestamp.astimezone(timezone.utc)), current, limits, seen):
            if 0 <= today - bucket < limit and bucket not in selected:
                selected.add(bucket)
                keep.add(generation_id)
    return keep


def _plan(catalog, parent, settings):
    inventory = _generations(parent, catalog)
    records = inventory["valid"]
    retained = _retained(records, settings, datetime.now(timezone.utc))
    pending = catalog.pending()
    plan = {
        "workspace_id": catalog.entry["workspace_id"],
        "delete_generation_ids": [r["manifest"]["generation_id"] for r in records
                                  if r["manifest"]["generation_id"] not in retained],
        "retained_generation_ids": sorted(retained),
        "invalid_generations": inventory["invalid"],
        "blocked_by_pending": pending is not None,
    }
    plan["plan_id"] = sha256(_json({
        **plan, "settings": asdict(settings), "valid": records,
    })).hexdigest()
    return plan


def cleanup(workspace_id, *, plan_id=None, automatic=False, yes=False, storage=None):
    """Preview, apply a matching preview, or explicitly run the enabled policy."""
    apply = plan_id is not None or automatic
    if apply:
        _authorize(yes)
    storage = RecoveryStorage() if storage is None else storage
    with (storage.workspace(workspace_id) as catalog,
          modules._child(catalog._fd, "generations", missing=True) as parent):
        settings = catalog.retention()
        if automatic and not settings.automatic_cleanup:
            raise RecoveryStorageError("Automatic retention cleanup is disabled.")
        if apply and catalog._ordinary_pending() is not None:
            raise RecoveryStorageError("Resolve pending recovery before cleanup.", "recovery_pending")
        plan = _plan(catalog, parent, settings)
        if not apply:
            return {"status": "preview", **plan}
        if plan_id is not None and plan_id != plan["plan_id"]:
            raise RecoveryStorageError("Cleanup plan changed. Preview again before applying.", "recovery_plan_changed")
        targets = plan["delete_generation_ids"]
        if targets:
            mount = backup._mount_id(catalog._fd)
            if backup._mount_id(parent) != mount:
                raise RecoveryStorageError("Recovery generations cross a mount boundary.")
            for name in targets:
                with modules._child(parent, name) as fd:
                    backup._check_external_destination(fd, os.fstat(catalog._fd), mount)
            for name in targets:
                shutil.rmtree(name, dir_fd=parent)
                os.fsync(parent)
        return {"status": "success", **plan, "deleted_generation_ids": targets}
