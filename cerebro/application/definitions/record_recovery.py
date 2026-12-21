"""Internal REC-3 host for one confirmed first declarative activation."""

from contextlib import contextmanager
from dataclasses import asdict
from hashlib import sha256
import os
from pathlib import Path
import re

from cerebro import recovery_snapshots
from cerebro.application.definitions.record_inventory import RecordInventory
from cerebro.application.definitions.record_publication import RecordCheckpoint, RecordPublication
from cerebro.core import modules, profiles
from cerebro.recovery_storage import (
    _RECORD_CHECKPOINT,
    _RECORD_GENERATION,
    _RECORD_JOURNAL,
    _RECORD_PUBLICATION,
    RecoveryStorageError,
    _json,
    _read,
    _RecordPendingOperation,
)
from cerebro.workspace_recovery import (
    _check_locked_path, _mount_id, _open_dir, _reject_unbound_record_storage,
)


_AWAITING_GENERATION = "awaiting_verified_generation"


def _invalid():
    raise RecoveryStorageError("Declarative publication evidence is missing or inconsistent.",
                               "invalid_declarative_publication", domain_changes_may_be_committed=True)


def _identity(fd):
    info = os.fstat(fd)
    return info.st_dev, info.st_ino


@contextmanager
def _locked_host(storage, workspace_id):
    with storage.workspace(workspace_id) as catalog:
        workspace = Path(catalog.entry["workspace_path"])
        with profiles._workspace_directory(workspace) as (canonical, private_fd), \
                _open_dir(canonical, noatime=True) as root:
            registration = profiles._read_registration(private_fd, canonical, noatime=True)
            if (registration["profile_id"] != workspace_id or canonical != workspace
                    or _identity(root) not in profiles._ACTIVE_WORKSPACE_LOCKS.get()):
                _invalid()
            catalog_path = storage.root / workspace_id
            _check_locked_path(catalog_path, catalog._fd)
            mount = _mount_id(root)
            if mount != _mount_id(catalog._fd) or mount != _mount_id(private_fd):
                raise RecoveryStorageError("Declarative Recovery journal must share the workspace mount.")
            checkpoint = RecordCheckpoint(RecordInventory(canonical, registration["profile_id"], ()))
            yield catalog, checkpoint, catalog_path, root, private_fd, registration, mount


def _checkpoint_bytes(checkpoint, catalog, root, private_fd, registration, journal_fd, *, proof_digest=None):
    record = {
        "format": 1,
        "workspace_id": catalog.entry["workspace_id"],
        "workspace": str(checkpoint.inventory.workspace),
        "profile_id": checkpoint.inventory.profile_id,
        "registration_digest": sha256(_json(registration)).hexdigest(),
        "workspace_inode": _identity(root),
        "profile_directory_inode": _identity(private_fd),
        "journal_inode": _identity(journal_fd),
        "databases": [asdict(database) for database in checkpoint.inventory.databases],
        "transition_digest": checkpoint.transition_digest,
    }
    if proof_digest is not None:
        record["generation_proof_digest"] = proof_digest
    return _json(record)


def _initialize_record_checkpoint(storage, workspace_id, *, approved=False):
    """Explicit first enrollment only; no discovery, repair or adoption."""
    if approved is not True:
        raise RecoveryStorageError("Initializing declarative Recovery requires explicit approval.",
                                   "confirmation_required")
    with _locked_host(storage, workspace_id) as host:
        catalog, checkpoint, catalog_path, root, private_fd, registration, mount = host
        if ({_RECORD_CHECKPOINT, _RECORD_JOURNAL, _RECORD_GENERATION}.intersection(os.listdir(catalog._fd))
                or catalog.pending() is not None):
            _invalid()
        _reject_unbound_record_storage(private_fd)
        _check_locked_path(checkpoint.inventory.workspace / ".cerebro", private_fd)
        _check_locked_path(catalog_path, catalog._fd)
        os.mkdir(_RECORD_JOURNAL, 0o700, dir_fd=catalog._fd)
        os.fsync(catalog._fd)
        with modules._child(catalog._fd, _RECORD_JOURNAL) as journal_fd:
            _check_locked_path(catalog_path / _RECORD_JOURNAL, journal_fd)
            if _mount_id(journal_fd) != mount or os.fstat(journal_fd).st_mode & 0o7000:
                _invalid()
            content = _checkpoint_bytes(checkpoint, catalog, root, private_fd, registration, journal_fd)
            modules._publish_file(catalog._fd, _RECORD_CHECKPOINT, content)


@contextmanager
def _publication_host(storage, workspace_id, *, finishing=False):
    with _locked_host(storage, workspace_id) as host:
        catalog, checkpoint, catalog_path, root, private_fd, registration, mount = host
        journal = catalog_path / _RECORD_JOURNAL
        with modules._child(catalog._fd, _RECORD_JOURNAL, missing=True) as journal_fd:
            if journal_fd is None or _mount_id(journal_fd) != mount:
                _invalid()
            content = _checkpoint_bytes(checkpoint, catalog, root, private_fd, registration, journal_fd)

            def read_checkpoint():
                workspace = checkpoint.inventory.workspace
                _check_locked_path(workspace, root)
                _check_locked_path(workspace / ".cerebro", private_fd)
                _check_locked_path(catalog_path, catalog._fd)
                _check_locked_path(journal, journal_fd)
                saved = modules._read_file(catalog._fd, _RECORD_CHECKPOINT, missing=True)
                if (saved is None
                        or profiles._read_registration(private_fd, workspace, noatime=True) != registration):
                    _invalid()
                return saved[0]

            def verify_checkpoint():
                if read_checkpoint() != content:
                    _invalid()

            def binding(intent):
                return _RecordPendingOperation(
                    intent.workspace_id, intent.operation_id, intent.generation_id, _RECORD_PUBLICATION,
                    checkpoint_digest=sha256(content).hexdigest(), transition_digest=intent.transition_digest,
                )

            def prepare(intent):
                verify_checkpoint()
                catalog.begin(binding(intent))
                return True

            def guard(intent):
                verify_checkpoint()
                if catalog.pending() != binding(intent):
                    _invalid()
                os.fsync(catalog._fd)
                return True

            publication = RecordPublication(journal, workspace_id, checkpoint, guard=guard, prepare=prepare)
            if finishing:
                yield _finish_generation(storage, catalog, publication, binding, read_checkpoint, content,
                                         root, private_fd, registration, journal_fd)
            else:
                verify_checkpoint()
                if _RECORD_GENERATION in os.listdir(catalog._fd):
                    _invalid()
                yield catalog, journal_fd, publication


def _activate_record_publication(storage, workspace_id, module_id, payload, *, expected, authority):
    with _publication_host(storage, workspace_id) as (catalog, journal_fd, publication):
        if catalog.pending() is not None or os.listdir(journal_fd):
            _invalid()
        result = publication.activate(module_id, payload, expected=expected, authority=authority)
        pending = catalog.pending()
        if pending is None or pending.kind != _RECORD_PUBLICATION or (
            result.checkpoint.transition_digest != pending.transition_digest
        ):
            _invalid()
        return _AWAITING_GENERATION


def _resume_record_publication(storage, workspace_id):
    with _publication_host(storage, workspace_id) as (catalog, _, publication):
        pending = catalog.pending()
        if pending is None or pending.kind != _RECORD_PUBLICATION:
            _invalid()
        if publication.recover().transition_digest != pending.transition_digest:
            _invalid()
        return _AWAITING_GENERATION


def _finish_generation(storage, catalog, publication, binding, read_checkpoint, parent_bytes,
                       root, private_fd, registration, journal_fd):
    saved = read_checkpoint()
    pending, completed = catalog._operation_records()
    with publication._journal() as (directory, mount):
        head = publication._head(directory, mount)
        if (head is None or head.before != publication.checkpoint or head.before.inventory.databases
                or len(head.after.databases) != 1 or pending != binding(head.intent())):
            _invalid()
    checkpoint = head.checkpoint()
    proof = _read(catalog._fd, _RECORD_GENERATION)
    if completed is not None and completed.kind == _RECORD_PUBLICATION and completed != pending:
        _invalid()
    if proof is None:
        if saved != parent_bytes or completed == pending:
            _invalid()
        with modules._child(catalog._fd, "generations", missing=True) as generations_fd:
            if generations_fd is not None and pending.generation_id in os.listdir(generations_fd):
                _invalid()
        # Resume the exact transition, including a pre-rename interruption.
        if publication.recover() != checkpoint:
            _invalid()

        def seal(stage, pin):
            evidence = {"format": 1, "intent": asdict(pending), "stage": stage, "generation_digest": pin}
            modules._publish_file(catalog._fd, _RECORD_GENERATION, _json(evidence))
            return evidence

        proof = recovery_snapshots._snapshot_locked(
            checkpoint.inventory.workspace, storage=storage, catalog=catalog,
            generation_id=pending.generation_id, include_pending=False,
            _record_capture=(pending, checkpoint.inventory, registration, seal),
        )
    else:
        # Once a capture was sealed, the successor must already be canonical.
        # Reloading validates the journal, its closed image and live membership.
        settled = RecordPublication(publication.journal, pending.workspace_id, checkpoint, guard=None)
        if settled.recover() != checkpoint:
            _invalid()

    proof_bytes = _json(proof)
    if (set(proof) != {"format", "intent", "stage", "generation_digest"}
            or type(proof["format"]) is not int or proof["format"] != 1
            or _json(proof["intent"]) != _json(asdict(pending))
            or type(proof["generation_digest"]) is not str
            or not re.fullmatch(r"[0-9a-f]{64}", proof["generation_digest"])
            or modules._read_file(catalog._fd, _RECORD_GENERATION)[0] != proof_bytes):
        _invalid()
    successor_bytes = _checkpoint_bytes(
        checkpoint, catalog, root, private_fd, registration, journal_fd,
        proof_digest=sha256(proof_bytes).hexdigest(),
    )
    if saved not in (parent_bytes, successor_bytes) or (completed == pending and saved != successor_bytes):
        _invalid()
    # If a prior proof rename was visible after failed fsync, pin it durably
    # before admitting the same package to history.
    os.fsync(catalog._fd)
    recovery_snapshots._publish_or_verify_record_generation(
        catalog, pending, checkpoint.inventory, registration,
        stage_name=proof["stage"], pin=proof["generation_digest"], require_published=saved == successor_bytes,
    )
    if read_checkpoint() != saved or catalog._operation_records() != (pending, completed):
        _invalid()
    if saved == parent_bytes:
        modules._publish_file(catalog._fd, _RECORD_CHECKPOINT, successor_bytes, replace=True)
    else:
        os.fsync(catalog._fd)
    if completed != pending:
        modules._publish_file(catalog._fd, "completion.json", _json(asdict(pending)), replace=True)
    return checkpoint


def _complete_record_publication(storage, workspace_id):
    """Protect and reload the confirmed activation without a proposal or replay."""
    with _publication_host(storage, workspace_id, finishing=True) as checkpoint:
        return checkpoint
