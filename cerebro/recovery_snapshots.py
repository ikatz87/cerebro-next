"""Capture, inspect, restore or explicitly delete workspace recovery generations."""

from contextlib import closing, contextmanager
import argparse
from dataclasses import asdict
from datetime import datetime, timezone
from hashlib import file_digest, sha256
from itertools import zip_longest
import os
from pathlib import Path
import shutil
import sqlite3
import tarfile
import tempfile
import time
import sys
from uuid import UUID, uuid4

from cerebro.core import modules, profiles
from cerebro.recovery_storage import (
    GenerationManifest, RecoveryStorage, RecoveryStorageError, _json, _read, _RecordPendingOperation, _uuid,
)
from cerebro import workspace_recovery as backup


MANIFEST = "manifest.json"
STATE = "state.json"
METADATA_SUMS = "metadata.sha256"
BACKUP_BUSY_TIMEOUT = 5.0


@contextmanager
def _locked_workspace(workspace):
    with profiles._workspace_directory(workspace) as opened:
        try:
            yield opened
        except OSError as exc:
            # Preserve actionable capture/ENOSPC diagnostics instead of the
            # profile context's generic OSError-to-unsafe_path translation.
            raise RecoveryStorageError(f"Snapshot capture failed: {exc}") from exc


def _copy_database(source, destination):
    """Backup a pinned clean DELETE-mode database without opening it writable."""
    source.seek(0)
    header = source.read(100)
    if not header.startswith(b"SQLite format 3\x00") or header[18:20] != b"\x01\x01":
        raise RecoveryStorageError("Recovery requires supported clean DELETE-journal databases.")
    # The workspace lock excludes all cooperating writers. immutable=1 prevents
    # SQLite from creating source sidecars or attempting hot-journal recovery.
    uri = f"file:/proc/self/fd/{source.fileno()}?mode=ro&immutable=1"
    descriptor = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    os.close(descriptor)
    busy_since = None

    def progress(status, remaining, total):
        nonlocal busy_since
        if status in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            now = time.monotonic()
            if busy_since is None:
                busy_since = now
            if now - busy_since >= BACKUP_BUSY_TIMEOUT:
                raise RecoveryStorageError("SQLite backup remained busy for five seconds.")
        else:
            busy_since = None

    with closing(sqlite3.connect(uri, uri=True)) as incoming, closing(sqlite3.connect(destination)) as outgoing:
        incoming.execute("PRAGMA trusted_schema=OFF")
        incoming.backup(outgoing, pages=256, progress=progress, sleep=0.01)
    with destination.open("rb") as stream:
        os.fsync(stream.fileno())


def _write(fd, name, record):
    modules._publish_file(fd, name, _json(record))


def _metadata(fd, manifest, state):
    _write(fd, MANIFEST, asdict(manifest))
    _write(fd, STATE, state)
    sums = {name: sha256(modules._read_file(fd, name)[0]).hexdigest() for name in (MANIFEST, STATE)}
    _write(fd, METADATA_SUMS, sums)


def _check_sidecars(root, databases):
    for path in databases.values():
        for suffix in ("-journal", "-wal", "-shm"):
            if os.path.lexists(path.with_name(path.name + suffix)):
                raise RecoveryStorageError(f"Managed SQLite sidecar requires investigation: {path.relative_to(root)}{suffix}")


def _verify_builtin_contents(staged, workspace):
    """Compare the actual databases, not only their schema and outbox counts."""
    from cerebro.recovery_validation import _connect, database_paths

    live = database_paths(workspace)
    copies = database_paths(staged)
    _check_sidecars(workspace, live)
    for key, path in live.items():
        copy = copies[key]
        if os.path.lexists(path) != os.path.lexists(copy) or path.relative_to(workspace) != copy.relative_to(staged):
            raise RecoveryStorageError("Shared Recovery database membership changed.")
        if not os.path.lexists(path):
            continue
        # sqlite3_backup changes the destination header. Compare complete SQL
        # contents, including Graph links, delivery evidence and request rows.
        with closing(_connect(backup._absolute(path))) as source, closing(_connect(backup._absolute(copy))) as target:
            if (source.execute("PRAGMA user_version").fetchone() != target.execute("PRAGMA user_version").fetchone()
                    or any(a != b for a, b in zip_longest(source.iterdump(), target.iterdump()))):
                raise RecoveryStorageError("Shared Recovery database contents differ from the protected generation. "
                                           "Preserve both copies for inspection. Do not repeat a write.")


def snapshot(workspace, *, storage=None, generation_id=None):
    """Publish a new immutable full generation, retaining failures in staging.

    Successful return means the generation's rename and directory fsync completed.
    The latest pointer is advisory and may fail independently after publication.
    """
    from cerebro.mutation import recovery_internal

    with recovery_internal():
        started = time.monotonic()
        storage = RecoveryStorage() if storage is None else storage
        workspace = Path(workspace)
        identity = storage.register(workspace)
        with storage.workspace(identity) as catalog:
            return _snapshot_locked(workspace, storage=storage, catalog=catalog,
                                    generation_id=generation_id, started=started)


def _snapshot_locked(workspace, *, storage, catalog, generation_id=None, started=None,
                     include_pending=True, _record_capture=None):
    """Publish using the caller's existing UUID lock; workspace lock is nestable.

    Mutation callers retain their outer workspace lock through validation and
    durable publication. Public explicit snapshots preserve REC-2 lock duration.
    """
    from cerebro.application.definitions.record_inventory import _database_pins
    from cerebro.recovery_validation import _validate_record_snapshot, database_paths, validate_snapshot

    started = time.monotonic() if started is None else started
    identity = catalog.entry["workspace_id"]
    generation = str(uuid4()) if generation_id is None else _uuid(generation_id)
    if _record_capture is None:
        if catalog._shared():
            from cerebro.application.definitions.record_recovery import _protect_workspace

            if str(workspace) != catalog.entry["workspace_path"]:
                raise RecoveryStorageError("Snapshot workspace does not match its Recovery catalog.")
            return _protect_workspace(storage, catalog, generation_id=generation)
        observed_pending = catalog._ordinary_pending()
        stage_name = generation
    else:
        observed_pending, inventory, expected_registration, seal = _record_capture
        if (not isinstance(observed_pending, _RecordPendingOperation) or include_pending
                or catalog.pending() != observed_pending or observed_pending.generation_id != generation
                or not profiles._ACTIVE_WORKSPACE_LOCKS.get()):
            raise RecoveryStorageError("Declarative capture requires the exact locked pending intent.")
        stage_name = str(uuid4())
    central_pending = observed_pending if include_pending else None
    uuid_fd = catalog._fd
    uuid_path = storage.root / identity
    with modules._child(uuid_fd, "staging", create=True) as staging_fd, \
            modules._child(uuid_fd, "generations", create=True) as generations_fd:
        os.fsync(uuid_fd)
        try:
            os.stat(generation, dir_fd=generations_fd, follow_symlinks=False)
        except FileNotFoundError:
            pass
        else:
            raise FileExistsError("Recovery generation already exists.")
        os.mkdir(stage_name, mode=0o700, dir_fd=staging_fd)
        os.fsync(staging_fd)
        # Paths under pinned descriptors cannot be redirected by ancestor moves.
        stage = Path(f"/proc/self/fd/{staging_fd}") / stage_name
        package = stage / "package"
        package.mkdir(mode=0o700)
        work = stage / "work"
        work.mkdir(mode=0o700)
        lock_started = time.monotonic()
        with _locked_workspace(workspace) as (canonical, private_fd):
            lock_acquired = time.monotonic()
            # _workspace_directory yields the .cerebro fd; the root inode
            # is already locked until this context exits.
            registration = profiles._read_registration(private_fd, canonical)
            if str(UUID(registration["profile_id"])) != identity:
                raise RecoveryStorageError("Workspace identity changed before snapshot capture.")
            if _record_capture is None:
                backup._reject_unbound_record_storage(private_fd)
            elif registration != expected_registration or canonical != inventory.workspace:
                raise RecoveryStorageError("Declarative capture workspace binding changed.")
            with backup._open_dir(canonical, noatime=True) as source_fd:
                info = os.fstat(source_fd)
                if (info.st_dev, info.st_ino) not in profiles._ACTIVE_WORKSPACE_LOCKS.get():
                    raise RecoveryStorageError("Workspace directory changed after acquiring its lock.")
                databases = database_paths(canonical)
                _check_sidecars(canonical, databases)
                present_databases = {name for name, path in databases.items() if path.exists()}
                archive_names = {"workspace/" + path.relative_to(canonical).as_posix()
                                 for path in databases.values()}

                def capture(archive, item, source):
                    if (_record_capture is not None and inventory.graph_digest is not None
                            and item.name == "workspace/.cerebro/graph.sqlite3"):
                        # This image is already a committed, guarded Graph
                        # transaction. Preserve the exact bytes the intent pins.
                        archive.addfile(item, source)
                        return
                    if item.name not in archive_names:
                        archive.addfile(item, source)
                        return
                    copied = work / "database.sqlite3"
                    _copy_database(source, copied)
                    with copied.open("rb") as stream:
                        item.size = os.fstat(stream.fileno()).st_size
                        item.mode = 0o600
                        archive.addfile(item, stream)
                    copied.unlink()

                with (package / backup.ARCHIVE).open("xb") as stream:
                    os.fchmod(stream.fileno(), 0o600)
                    with tarfile.open(fileobj=stream, mode="w:") as archive:
                        backup._capture(archive, source_fd, backup.ARCHIVE_ROOT,
                                        backup._mount_id(source_fd), transform=capture)
                    stream.flush()
                    os.fsync(stream.fileno())
                backup._check_locked_path(canonical, source_fd)
        lock_seconds = time.monotonic() - lock_acquired
        lock_wait_seconds = lock_acquired - lock_started
        with (package / backup.ARCHIVE).open("rb") as stream:
            digest = file_digest(stream, "sha256").hexdigest()
        with backup._open_dir(package) as package_fd:
            modules._publish_file(package_fd, backup.CHECKSUM, f"{digest}  {backup.ARCHIVE}\n".encode("ascii"))
            staged_workspace, checked_digest = backup._stage_backup(package, work)
            if checked_digest != digest:
                raise RecoveryStorageError("Snapshot changed during staging.")
            staging_bytes = sum(path.stat().st_size for path in stage.rglob("*") if path.is_file())
            if _record_capture is None:
                state = validate_snapshot(staged_workspace, canonical)
            else:
                state = _validate_record_snapshot(staged_workspace.resolve(strict=True), canonical,
                                                  inventory, expected_registration)
                if set(state["databases"]) != present_databases:
                    raise RecoveryStorageError("Declarative capture omitted a built-in database.")
                _verify_builtin_contents(staged_workspace.resolve(strict=True), canonical)
            if _record_capture is not None:
                state["record_inventory"] = _database_pins(inventory)
            state["central_pending"] = None if central_pending is None else asdict(central_pending)
            state["covered_intent"] = (asdict(observed_pending)
                                       if observed_pending is not None and not include_pending else None)
            if central_pending is not None and state["state"] == "synchronized":
                state["state"] = "recoverable_pending"
            state.update(created_at=datetime.now(timezone.utc).isoformat(),
                         lock_seconds=lock_seconds, lock_wait_seconds=lock_wait_seconds,
                         capture_seconds=time.monotonic() - started)
            parent = None
            if _record_capture is not None:
                _, completed = catalog._operation_records()
                if isinstance(completed, _RecordPendingOperation):
                    parent = completed.generation_id
            manifest = GenerationManifest(identity, generation, str(canonical), digest,
                                          (package / backup.ARCHIVE).stat().st_size, parent_generation=parent)
            _metadata(package_fd, manifest, state)
            os.fsync(package_fd)
        backup._sync_dir(stage)
        backup._check_locked_path(uuid_path, uuid_fd)
        if _record_capture is not None:
            return seal(stage_name, _generation_pin(asdict(manifest), state))
        destination = Path(f"/proc/self/fd/{generations_fd}") / generation
        backup._rename_new(package, destination)
        # The generation is acknowledged only after the destination and source
        # parent directory entries are durable. The previous generation stays.
        os.fsync(generations_fd)
        backup._sync_dir(stage)
        os.fsync(staging_fd)
        backup._check_locked_path(uuid_path, uuid_fd)
        result = {"workspace_id": identity, "generation_id": generation,
                  "path": str(uuid_path / "generations" / generation),
                  "archive_sha256": digest, "archive_size": manifest.archive_size,
                  "staging_bytes_after_extraction": staging_bytes,
                  "state": state["state"], "lock_seconds": lock_seconds,
                  "lock_wait_seconds": lock_wait_seconds,
                  "duration_seconds": time.monotonic() - started}
        try:
            # Validate existing pointer file safety before replacing it. Its
            # contents never determine generation discovery or publication.
            modules._read_file(uuid_fd, "latest.json", missing=True)
            modules._publish_file(uuid_fd, "latest.json", _json({"generation_id": generation}), replace=True)
        except (OSError, profiles.ProfileError) as exc:
            result["pointer_error"] = str(exc)
        # Remove only this operation's disposable validation data on success.
        # Failures and process interruption retain their isolated staging tree.
        try:
            shutil.rmtree(stage)
            os.fsync(staging_fd)
        except OSError as exc:
            result["staging_cleanup_error"] = str(exc)
        return result


def _generation_pin(manifest, state):
    return sha256(_json({"manifest": manifest, "state": state})).hexdigest()


def _verify_record_package(package, work, pending, inventory, registration, pin, *, registration_digest=None):
    from cerebro.application.definitions.record_inventory import _database_pins
    from cerebro.recovery_validation import _validate_record_snapshot

    with backup._open_dir(package) as fd:
        profiles._check_directory(os.fstat(fd), private=True)
        with backup._open_dir(work) as work_fd:
            if backup._mount_id(fd) != backup._mount_id(work_fd):
                raise RecoveryStorageError("Declarative generation package crossed a mount boundary.")
        record = _verify_generation(fd, pending.workspace_id, pending.generation_id)
        manifest, state = record["manifest"], record["state"]
        if (_generation_pin(manifest, state) != pin or manifest["workspace_path"] != str(inventory.workspace)
                or _json(state.get("covered_intent")) != _json(asdict(pending)) or state.get("central_pending") is not None):
            raise RecoveryStorageError("Declarative generation does not match its sealed intent and digest.")
        if (("record_inventory" in state or any(not entry.enabled for entry in inventory.databases))
                and _json(state.get("record_inventory")) != _json(_database_pins(inventory))):
            raise RecoveryStorageError("Declarative generation inventory differs from the protected checkpoint.")
        staged, digest = backup._stage_backup(package, work)
        if digest != manifest["archive_sha256"]:
            raise RecoveryStorageError("Declarative generation archive changed during extraction.")
        if registration_digest is not None:
            registration = backup._registration(staged, inventory.workspace)
            if sha256(_json(registration)).hexdigest() != registration_digest:
                raise RecoveryStorageError("Declarative generation registration differs from its checkpoint.")
        actual = _validate_record_snapshot(staged.resolve(strict=True), inventory.workspace, inventory, registration)
        if any(state.get(key) != value for key, value in actual.items()):
            raise RecoveryStorageError("Declarative generation state differs from the extracted archive.")
        os.fsync(fd)
        return staged


def _publish_or_verify_record_generation(catalog, pending, inventory, registration, *, stage_name, pin,
                                         require_published, historical_parent=False, verify_staged=None,
                                         inspect_only=False):
    """Verify the sealed package or publish the exact pending generation."""
    _uuid(stage_name)
    if not isinstance(pending, _RecordPendingOperation) or not profiles._ACTIVE_WORKSPACE_LOCKS.get():
        raise RecoveryStorageError("Declarative generation requires a locked workspace and record intent.")
    if historical_parent:
        if not require_published:
            raise RecoveryStorageError("A parent generation must already be published.")
    elif catalog._operation_records()[0] != pending:
        raise RecoveryStorageError("Declarative generation requires the exact locked intent.")
    with modules._child(catalog._fd, "staging") as staging_fd, \
            modules._child(catalog._fd, "generations") as generations_fd, \
            modules._child(staging_fd, stage_name) as stage_fd:
        stage = Path(f"/proc/self/fd/{stage_fd}")
        destination = Path(f"/proc/self/fd/{generations_fd}") / pending.generation_id
        package = stage / "package"
        mount = backup._mount_id(catalog._fd)
        if any(backup._mount_id(fd) != mount for fd in (staging_fd, generations_fd, stage_fd)):
            raise RecoveryStorageError("Declarative generation paths must share the catalog mount.")
        with tempfile.TemporaryDirectory(prefix="record-verification-", dir=stage) as temporary:
            work = Path(temporary)
            if not os.path.lexists(destination):
                if require_published:
                    raise RecoveryStorageError("The durably checkpointed declarative generation is missing.")
                staged = _verify_record_package(package, work, pending, inventory, registration, pin)
                _verify_builtin_contents(staged.resolve(strict=True), inventory.workspace)
                if inspect_only:
                    return
                backup._rename_new(package, destination)
                work = work / "published"
                work.mkdir(mode=0o700)
            elif os.path.lexists(package):
                raise RecoveryStorageError("Declarative generation exists both in staging and in history.")
            os.fsync(generations_fd)
            os.fsync(stage_fd)
            os.fsync(staging_fd)
            os.fsync(catalog._fd)
            staged = _verify_record_package(destination, work, pending, inventory, registration, pin)
            if not historical_parent:
                _verify_builtin_contents(staged.resolve(strict=True), inventory.workspace)
            if verify_staged is not None:
                verify_staged(staged)


def _verify_generation(fd, identity, generation):
    sums = _read(fd, METADATA_SUMS)
    if not isinstance(sums, dict) or set(sums) != {MANIFEST, STATE}:
        raise RecoveryStorageError("Generation metadata checksums are missing or invalid.")
    records = {}
    for name in (MANIFEST, STATE):
        value = modules._read_file(fd, name)
        if sha256(value[0]).hexdigest() != sums[name]:
            raise RecoveryStorageError("Generation metadata checksum mismatch.")
        records[name] = _read(fd, name)
    try:
        manifest = GenerationManifest(**records[MANIFEST])
    except (TypeError, ValueError) as exc:
        raise RecoveryStorageError("Generation manifest is invalid.") from exc
    if manifest.workspace_id != identity or manifest.generation_id != generation:
        raise RecoveryStorageError("Generation manifest identity mismatch.")
    with backup._backup_file(fd, backup.ARCHIVE) as stream:
        if (os.fstat(stream.fileno()).st_size != manifest.archive_size
                or file_digest(stream, "sha256").hexdigest() != manifest.archive_sha256):
            raise RecoveryStorageError("Generation archive checksum mismatch.")
    with backup._backup_file(fd, backup.CHECKSUM) as stream:
        if stream.read(256) != f"{manifest.archive_sha256}  {backup.ARCHIVE}\n".encode("ascii"):
            raise RecoveryStorageError("Generation archive checksum file mismatch.")
    state = records[STATE]
    if (not isinstance(state, dict) or state.get("workspace_id") != identity
            or state.get("state") not in ("synchronized", "recoverable_pending", "recoverable_incomplete")):
        raise RecoveryStorageError("Invalid generation state metadata.")
    if datetime.fromisoformat(state.get("created_at", "")).utcoffset() is None:
        raise RecoveryStorageError("Generation creation time must include a timezone.")
    return {"manifest": asdict(manifest), "state": state}


def _bound_generation(parent_fd, catalog, name):
    _uuid(name)
    with modules._child(parent_fd, name) as fd:
        record = _verify_generation(fd, catalog.entry["workspace_id"], name)
    if record["manifest"]["workspace_path"] != catalog.entry["workspace_path"]:
        raise RecoveryStorageError("Generation workspace binding mismatch.")
    return record


def _generation_order(record):
    return datetime.fromisoformat(record["state"]["created_at"]), record["manifest"]["generation_id"]


def _generations(parent_fd, catalog):
    result = {"valid": [], "invalid": []}
    if parent_fd is not None:
        for name in sorted(os.listdir(parent_fd)):
            try:
                result["valid"].append(_bound_generation(parent_fd, catalog, name))
            except (ValueError, TypeError, OSError, profiles.ProfileError) as exc:
                result["invalid"].append({"generation_id": name, "error": str(exc)})
    result["valid"].sort(key=_generation_order, reverse=True)
    return result


def generations(workspace_id, *, storage=None):
    """Discover verified generations without latest.json or the original source.

    Invalid published directories are reported individually and never hide a
    preceding valid generation. Staging trees are never returned as generations.
    """
    storage = RecoveryStorage() if storage is None else storage
    with storage.workspace(workspace_id) as catalog:
        with modules._child(catalog._fd, "generations", missing=True) as parent_fd:
            return _generations(parent_fd, catalog)


def restore(workspace_id, *, generation_id=None, offline=False, replace=False, yes=False, storage=None):
    """Restore a validated generation at its saved path under the UUID lock."""
    from cerebro.integrations.mcp_bindings import storage_overlaps
    from cerebro.mutation import recovery_internal

    if yes is not True:
        raise RecoveryStorageError("Restore requires explicit --yes authorization.")
    backup._require_offline(offline)
    storage = RecoveryStorage() if storage is None else storage
    with recovery_internal(), storage.workspace(workspace_id) as catalog:
        pending = catalog._ordinary_pending()
        root = backup._absolute(Path(catalog.entry["workspace_path"]), missing=True)
        if storage_overlaps(root):
            raise RecoveryStorageError("Keep current MCP authorization storage outside the workspace.")
        if root.exists():
            storage._check_physical_layout(root)
        with modules._child(catalog._fd, "generations", missing=True) as parent_fd:
            if parent_fd is None:
                raise RecoveryStorageError("No published recovery generation is available.")
            if generation_id is None:
                valid = _generations(parent_fd, catalog)["valid"]
                if not valid:
                    raise RecoveryStorageError("No valid recovery generation is available.")
                record = valid[0]
            else:
                record = _bound_generation(parent_fd, catalog, generation_id)
            manifest = record["manifest"]
            generation_id = manifest["generation_id"]
            source = Path(f"/proc/self/fd/{parent_fd}") / generation_id
            result = backup._restore(root, source, replace=replace, generation=manifest)
        if pending is not None:
            catalog.complete(pending)
        return {**result, "workspace_id": workspace_id, "generation_id": generation_id,
                "state": record["state"]["state"]}


def delete_history(workspace_id, *, yes=False, storage=None):
    """Delete this UUID's generations and capture staging under its persistent lock."""
    if yes is not True:
        raise RecoveryStorageError("Deleting recovery history requires explicit --yes authorization.")
    storage = RecoveryStorage() if storage is None else storage
    with storage.workspace(workspace_id) as catalog:
        if catalog._ordinary_pending() is not None:
            raise RecoveryStorageError("Resolve pending recovery before deleting history.")
        if catalog.retention().protected_generation_ids:
            raise RecoveryStorageError("Unprotect all protected generations before deleting history.")
        mount_id = backup._mount_id(catalog._fd)
        names = []
        for name in ("generations", "staging"):
            with modules._child(catalog._fd, name, missing=True) as fd:
                if fd is not None:
                    backup._check_external_destination(fd, os.fstat(catalog._fd), mount_id)
                    names.append(name)
        for name in names:
            shutil.rmtree(name, dir_fd=catalog._fd)
        try:
            os.unlink("latest.json", dir_fd=catalog._fd)
        except FileNotFoundError:
            pass
        os.fsync(catalog._fd)
    return {"status": "success", "workspace_id": workspace_id}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    create = actions.add_parser("snapshot", help="Explicitly publish a full recovery generation.")
    create.add_argument("--workspace", type=Path, required=True)
    discover = actions.add_parser("list", help="Verify/discover generations without the source workspace.")
    discover.add_argument("--workspace-id", required=True)
    recover = actions.add_parser("restore", help="Restore a generation to its original workspace path.")
    recover.add_argument("--workspace-id", required=True)
    recover.add_argument("--generation-id")
    recover.add_argument("--offline", action="store_true", help="Confirm all workspace processes are stopped.")
    recover.add_argument("--replace", action="store_true", help="Authorize replacement and preserve the existing workspace.")
    recover.add_argument("--yes", action="store_true", help="Authorize restoration as the workspace owner.")
    purge = actions.add_parser("delete-history", help="Delete the recovery history for a workspace UUID.")
    purge.add_argument("--workspace-id", required=True)
    purge.add_argument("--yes", action="store_true", help="Authorize permanent recovery history deletion.")
    repair = actions.add_parser("reprotect", help="Protect current committed state without replaying the original operation.")
    repair.add_argument("--workspace", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.action == "snapshot":
            result = snapshot(args.workspace)
        elif args.action == "reprotect":
            from cerebro.mutation import reestablish_protection
            result = reestablish_protection(args.workspace)
        elif args.action == "restore":
            result = restore(args.workspace_id, generation_id=args.generation_id,
                             offline=args.offline, replace=args.replace, yes=args.yes)
        elif args.action == "delete-history":
            result = delete_history(args.workspace_id, yes=args.yes)
        else:
            result = generations(args.workspace_id)
    except (OSError, ValueError, TypeError, OverflowError, RecursionError, tarfile.TarError,
            sqlite3.Error, profiles.ProfileError,
            backup.RecoveryError, backup.ModuleError) as exc:
        print(_json({"status": "error", "message": str(exc)}).decode(), end="", file=sys.stderr)
        return 1
    print(_json(result).decode(), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
