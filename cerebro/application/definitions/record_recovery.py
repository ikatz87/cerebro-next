"""Internal REC-3 host for successive declarative publications."""

from contextlib import ExitStack, contextmanager, nullcontext
from dataclasses import asdict, replace
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from uuid import UUID, uuid4, uuid5

from cerebro import recovery_snapshots
from cerebro.application.definitions.record_inventory import (
    _database_pins, _open_record_inventory, _read_private_file, RecordInventory,
)
from cerebro.application.definitions.record_publication import (
    _HEAD, _WORKSPACE, _archive_name, _manifest_name, _parse, _Transition, RecordCheckpoint, RecordPublication,
)
from cerebro.application.operations import OperationRegistry
from cerebro.core import modules, profiles
from cerebro.recovery_storage import (
    _RECORD_CHECKPOINT,
    _RECORD_GENERATION,
    _RECORD_JOURNAL,
    _RECORD_PUBLICATION,
    PendingOperation,
    RecoveryStorageError,
    _has_record_evidence,
    _json,
    _RecordPendingOperation,
    _uuid,
)
from cerebro.workspace_recovery import (
    _check_locked_path, _mount_id, _open_dir, _reject_unbound_record_storage,
)


_AWAITING_GENERATION = "awaiting_verified_generation"


def _invalid():
    raise RecoveryStorageError("Declarative publication evidence is missing or inconsistent. "
                               "Preserve the workspace and catalog for inspection. Do not repeat the write.",
                               "invalid_declarative_publication", domain_changes_may_be_committed=True)


def _identity(fd):
    info = os.fstat(fd)
    return info.st_dev, info.st_ino


@contextmanager
def _locked_host(storage, workspace_id, *, catalog=None):
    lock = storage.workspace(workspace_id) if catalog is None else nullcontext(catalog)
    with lock as catalog:
        if catalog.entry["workspace_id"] != workspace_id:
            _invalid()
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
        "format": 2 if any(not item.enabled for item in checkpoint.inventory.databases) else 1,
        "workspace_id": catalog.entry["workspace_id"],
        "workspace": str(checkpoint.inventory.workspace),
        "profile_id": checkpoint.inventory.profile_id,
        "registration_digest": sha256(_json(registration)).hexdigest(),
        "workspace_inode": _identity(root),
        "profile_directory_inode": _identity(private_fd),
        "journal_inode": _identity(journal_fd),
        "databases": _database_pins(checkpoint.inventory),
        "transition_digest": checkpoint.transition_digest,
    }
    if proof_digest is not None:
        record["generation_proof_digest"] = proof_digest
    if checkpoint.inventory.graph_digest is not None:
        record.update(format=3, graph_digest=checkpoint.inventory.graph_digest, delivered=checkpoint.inventory.delivered)
    return _json(record)


def _initialize_record_checkpoint(storage, workspace_id, *, approved=False):
    """Explicit first enrollment only; no discovery, repair or adoption."""
    if approved is not True:
        raise RecoveryStorageError("Initializing declarative Recovery requires explicit approval.",
                                   "confirmation_required")
    with _locked_host(storage, workspace_id) as host:
        catalog, checkpoint, catalog_path, root, private_fd, registration, mount = host
        if _has_record_evidence(catalog._fd) or catalog.pending() is not None:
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


def _proof_name(head):
    if head.before.transition_digest is None:
        return _RECORD_GENERATION
    return f"record-generation-{head.intent().transition_digest}.json"


def _parent_name(digest):
    return f"record-parent-{digest}.json"


def _completed_name(digest):
    return f"record-completed-{digest}.json"


def _read_bytes(fd, name):
    with ExitStack() as files:
        try:
            return _read_private_file(files, fd, name, _mount_id(fd), [], max_size=modules.MAX_FILE_SIZE)
        except FileNotFoundError:
            return None


def _binding(intent, parent_bytes):
    return _RecordPendingOperation(
        intent.workspace_id, intent.operation_id, intent.generation_id, _RECORD_PUBLICATION,
        checkpoint_digest=sha256(parent_bytes).hexdigest(), transition_digest=intent.transition_digest,
    )


def _open_seal_name(pending):
    return f"record-open-{pending.generation_id}.json"


def _proof_record(catalog, name):
    content = _read_bytes(catalog._fd, name)
    if content is None:
        return None
    try:
        proof = json.loads(content)
        canonical = _json(proof)
    except (ValueError, RecursionError):
        _invalid()
    if not isinstance(proof, dict) or canonical != content:
        _invalid()
    return proof


def _read_proof(catalog, name, pending):
    proof = _proof_record(catalog, name)
    if proof is None:
        return None
    if (set(proof) != {"format", "intent", "stage", "generation_digest"}
            or type(proof["format"]) is not int or proof["format"] != 1
            or _json(proof["intent"]) != _json(asdict(pending))
            or type(proof["generation_digest"]) is not str
            or not re.fullmatch(r"[0-9a-f]{64}", proof["generation_digest"])):
        _invalid()
    return proof


def _verify_parent(catalog, head, publication, encode_checkpoint, registration, restored=None):
    digest = head.before.transition_digest
    if digest is None:
        if head.before.inventory.databases:
            _invalid()
        return encode_checkpoint(head.before), None

    if type(digest) is not str or not re.fullmatch(r"[0-9a-f]{64}", digest):
        _invalid()
    name = f"record-generation-{digest}.json"
    proof = _proof_record(catalog, name)
    if proof is None:
        name = _RECORD_GENERATION
        proof = _proof_record(catalog, name)
    try:
        parent = _RecordPendingOperation(**proof["intent"])
    except (KeyError, TypeError, ValueError):
        _invalid()
    if parent.workspace_id != catalog.entry["workspace_id"] or parent.transition_digest != digest:
        _invalid()
    proof = _read_proof(catalog, name, parent)
    publication.verify_predecessor(parent.generation_id)
    parent_bytes = encode_checkpoint(head.before, proof_digest=sha256(_json(proof)).hexdigest())
    parent_name = _parent_name(digest)
    if restored is not None and digest == restored.pending.transition_digest:
        parent_bytes = restored.checkpoint
        parent_name = restored.parent_name
    if (_read_bytes(catalog._fd, parent_name) != parent_bytes
            or _read_bytes(catalog._fd, _completed_name(digest)) != _json(asdict(parent))):
        _invalid()

    def verify_staged(staged):
        if head.module_id == _WORKSPACE:
            from cerebro.recovery_validation import database_paths

            # A missing receipt and its missing database could otherwise look
            # like an uninstalled module. Managed removal retains its data.
            live = database_paths(head.after.workspace)
            if any(path.exists() and not live[name].exists() for name, path in database_paths(staged).items()):
                _invalid()
        if head.changes_graph() and head.before.inventory.graph_digest is None:
            from .record_graph import verify_graph_parent
            with publication._journal() as (directory, mount):
                verify_graph_parent(directory, mount, head, staged)

    recovery_snapshots._publish_or_verify_record_generation(
        catalog, parent, head.before.inventory, registration,
        stage_name=proof["stage"], pin=proof["generation_digest"], require_published=True,
        historical_parent=True, verify_staged=verify_staged,
    )
    return parent_bytes, parent


def _verify_graph_history(catalog, journal_fd, mount, head):
    """Require retained delivery evidence for the current branch only."""
    from .record_graph import journal_graph_image

    seen = set()
    latest = None
    while head.after.graph_digest is not None:
        digest = head.intent().transition_digest
        if digest in seen:
            _invalid()
        seen.add(digest)
        if head.changes_graph():
            image = journal_graph_image(journal_fd, mount, head)
            if latest is None:
                latest = image
        parent_digest = head.before.transition_digest
        if head.before.inventory.graph_digest is None:
            break
        proof = _proof_record(catalog, f"record-generation-{parent_digest}.json")
        try:
            parent = _RecordPendingOperation(**proof["intent"])
        except (KeyError, TypeError, ValueError):
            _invalid()
        _read_proof(catalog, f"record-generation-{parent_digest}.json", parent)
        previous = _parse(_read_bytes(journal_fd, f"{parent.generation_id}.transition.json"))
        if (previous.checkpoint() != head.before or previous.workspace_id != head.workspace_id
                or previous.intent().transition_digest != parent.transition_digest
                or previous.generation_id != parent.generation_id or previous.operation_id != parent.operation_id
                or parent.workspace_id != head.workspace_id):
            _invalid()
        previous.entries()
        head = previous
    return latest


def _pending_graph_transition(journal_fd, pending):
    if not isinstance(pending, _RecordPendingOperation):
        return None
    content = _read_bytes(journal_fd, f"{pending.generation_id}.transition.json")
    if content is None:
        return None
    candidate = _parse(content)
    if not candidate.changes_graph():
        return None
    if (candidate.generation_id != pending.generation_id or candidate.workspace_id != pending.workspace_id
            or candidate.intent().transition_digest != pending.transition_digest
            or candidate.operation_id != pending.operation_id):
        _invalid()
    return candidate


def _is_workspace_transition(journal_fd, pending):
    if not isinstance(pending, _RecordPendingOperation):
        return False
    content = _read_bytes(journal_fd, f"{pending.generation_id}.transition.json")
    if content is None:
        return False
    candidate = _parse(content)
    if candidate.module_id != _WORKSPACE:
        return False
    if (candidate.workspace_id != pending.workspace_id or candidate.operation_id != pending.operation_id
            or candidate.generation_id != pending.generation_id
            or candidate.intent().transition_digest != pending.transition_digest):
        _invalid()
    return True


def _archive_parent(catalog, current, saved, completed, restored):
    digest = current.transition_digest
    if digest is None:
        return
    name = _parent_name(digest)
    if restored is not None and digest == restored.pending.transition_digest:
        name = restored.parent_name
    for filename, evidence in ((name, saved), (_completed_name(digest), _json(asdict(completed)))):
        _retain(catalog._fd, filename, evidence)
    os.fsync(catalog._fd)


def _retain(fd, name, content):
    with ExitStack() as files:
        try:
            previous = _read_private_file(files, fd, name, _mount_id(fd), [], max_size=len(content))
        except FileNotFoundError:
            modules._publish_file(fd, name, content)
        else:
            if previous != content:
                _invalid()


def _workspace_intent(identity, generation, kind, saved, completed, *, workspace=None):
    # The ordinary intent precedes the domain transaction. Bind it to the
    # exact predecessor, including the last completion before first activation.
    parent = None if completed is None else asdict(completed)
    binding = _json([identity, kind, sha256(saved).hexdigest(), parent])
    if kind == "snapshot":
        from cerebro.mutation import _fingerprint

        binding += _fingerprint(workspace).encode("ascii")
    operation = uuid5(UUID(generation), sha256(binding).hexdigest())
    return PendingOperation(identity, str(operation), generation, kind)


def _finish_unchanged(catalog, intent):
    """A no-op may return the pending slot to its verified predecessor."""
    pending, completed = catalog._operation_records()
    saved = _read_bytes(catalog._fd, _RECORD_CHECKPOINT)
    if (saved is None or intent != pending or pending == completed or intent.kind != "mutation"
            or intent != _workspace_intent(intent.workspace_id, intent.generation_id, "mutation", saved, completed)):
        _invalid()
    if completed is None:
        modules._publish_file(catalog._fd, "completion.json", _json(asdict(intent)), replace=True)
    else:
        modules._publish_file(catalog._fd, "pending.json", _json(asdict(completed)), replace=True)


def _verify_workspace_operation(pending, completed, parent_bytes, workspace):
    for kind in ("mutation", "snapshot"):
        intent = _workspace_intent(pending.workspace_id, pending.generation_id, kind, parent_bytes,
                                   completed, workspace=workspace)
        if intent.operation_id == pending.operation_id:
            return
    raise RecoveryStorageError(
        "Shared Recovery intent or workspace contents differ from the prepared operation. "
        "Preserve the workspace and catalog for inspection. Do not repeat the original write.",
        "invalid_declarative_publication", domain_changes_may_be_committed=True,
    )


def _pending_error():
    raise RecoveryStorageError(
        "A shared Recovery operation is unresolved. Preserve the workspace and catalog. "
        "Use recovery reprotect for the pending operation. Do not repeat the original write.",
        "declarative_publication_pending", domain_changes_may_be_committed=True,
    )


def _check_open_seals(catalog, pending, completed):
    allowed = {_open_seal_name(pending)} if pending is not None and pending != completed else set()
    if any(name.startswith("record-open-") and name not in allowed for name in os.listdir(catalog._fd)):
        _invalid()


def _mutation_generation(identity, saved, fingerprint):
    # A matching before-image distinguishes an interrupted preparation from
    # a changed source without claiming that a particular business call ran.
    return str(uuid5(UUID(identity), sha256(saved).hexdigest() + fingerprint))


def _begin_workspace(storage, catalog, *, kind, generation_id=None, initial=None, deactivating_payment=None):
    """Validate the settled cut before permitting the first domain write."""
    from cerebro.recovery_validation import _validate_record_snapshot

    identity = catalog.entry["workspace_id"]
    generation = str(uuid4()) if generation_id is None else _uuid(generation_id)
    with _locked_host(storage, identity, catalog=catalog) as host:
        if catalog.pending() is not None:
            _pending_error()
        with _publication_host(storage, identity, mode="workspace", locked_host=host) as (current, prepare):
            root = current.inventory.workspace
            _validate_record_snapshot(root, root, current.inventory, host[5], published=True,
                                      deactivating_payment=deactivating_payment)
            saved = _read_bytes(catalog._fd, _RECORD_CHECKPOINT)
            if kind == "mutation":
                generation = _mutation_generation(identity, saved, initial)
            with modules._child(catalog._fd, "generations", missing=True) as history:
                if history is not None and generation in os.listdir(history):
                    raise RecoveryStorageError("Recovery generation already exists.")
            pending, completed = catalog._operation_records()
            if pending != completed:
                _invalid()
            intent = _workspace_intent(identity, generation, kind, saved, completed, workspace=root)
            prepare(intent)
            return intent


def _workspace_head(host, journal_fd, pending, completed, saved, restored):
    """Reconstruct one successor from a locked, prepared ordinary operation."""
    from .record_graph import read_graph_image, verify_workspace_graph
    from cerebro.recovery_validation import _validate_record_snapshot

    catalog, initial, path, root, private, registration, mount = host
    workspace = initial.inventory.workspace
    if (type(pending) is not PendingOperation or pending.kind not in ("mutation", "snapshot")
            or pending.phase not in ("prepared", "source_committed")
            or replace(pending, phase="prepared") != _workspace_intent(
                pending.workspace_id, pending.generation_id, pending.kind, saved, completed, workspace=workspace)):
        _invalid()
    content = _read_bytes(journal_fd, _HEAD)
    before = initial
    old_graph = None
    if content is not None:
        previous = _parse(content)
        if (not isinstance(completed, _RecordPendingOperation)
                or previous.workspace_id != pending.workspace_id
                or previous.generation_id != completed.generation_id
                or previous.operation_id != completed.operation_id
                or previous.intent().transition_digest != completed.transition_digest
                or previous.after.workspace != workspace or previous.after.profile_id != pending.workspace_id):
            _invalid()
        before = previous.checkpoint()
        old_graph = _verify_graph_history(catalog, journal_fd, mount, previous)
    elif isinstance(completed, _RecordPendingOperation) or restored is not None:
        _invalid()

    def encode(checkpoint, *, proof_digest=None):
        content = _checkpoint_bytes(checkpoint, catalog, root, private, registration, journal_fd,
                                    proof_digest=proof_digest)
        if restored is not None:
            content = _json({**json.loads(content), "restore_digest": restored.digest})
        return content

    after = before.inventory
    head = _Transition(pending.workspace_id, pending.operation_id, pending.generation_id, before, after, _WORKSPACE)
    publication = RecordPublication(path / _RECORD_JOURNAL, pending.workspace_id, before, guard=None)
    parent_bytes, parent = _verify_parent(catalog, head, publication, encode, registration, restored)
    if saved != parent_bytes or (parent is not None and parent != completed):
        _invalid()
    if after.graph_digest is not None:
        graph = read_graph_image(workspace)
        if graph is None or old_graph is None or sha256(old_graph).hexdigest() != after.graph_digest:
            _invalid()
        if old_graph != graph:
            if pending.kind != "mutation":
                _invalid()
            verify_workspace_graph(old_graph, graph)
            head = replace(head, after=replace(after, graph_digest=sha256(graph).hexdigest()),
                           graph_parent=after.graph_digest, graph_effect="graph.sync")
    head.entries()
    _validate_record_snapshot(workspace, workspace, head.after, registration, published=True)
    return head, old_graph


def _advance_workspace(host, pending):
    """Promote the same operation to the existing sealed record publisher."""
    from .record_graph import _ack_graph, read_graph_image
    from .record_restore import _load_restore

    catalog, initial, path, root, private, registration, mount = host
    workspace = initial.inventory.workspace
    current, completed = catalog._operation_records()
    if pending != current or pending == completed:
        _invalid()
    _check_open_seals(catalog, pending, completed)
    with modules._child(catalog._fd, _RECORD_JOURNAL) as journal_fd:
        if _mount_id(journal_fd) != mount:
            _invalid()
        saved = _read_bytes(catalog._fd, _RECORD_CHECKPOINT)
        if saved is None:
            _invalid()
        restored = _load_restore(host, journal_fd, advancing=True)
        head, old = _workspace_head(host, journal_fd, pending, completed, saved, restored)
        bound = _binding(head.intent(), saved)
        _check_locked_path(workspace, root)
        _check_locked_path(workspace / ".cerebro", private)
        _check_locked_path(path, catalog._fd)
        _check_locked_path(path / _RECORD_JOURNAL, journal_fd)
        if (profiles._read_registration(private, workspace, noatime=True) != registration
                or catalog._operation_records() != (pending, completed)
                or _read_bytes(catalog._fd, _RECORD_CHECKPOINT) != saved):
            _invalid()
        if head.changes_graph():
            graph = read_graph_image(workspace)
            if graph is None or sha256(graph).hexdigest() != head.after.graph_digest:
                _invalid()
            _retain(journal_fd, _archive_name(head, "old"), old)
            _retain(journal_fd, _archive_name(head, "new"), graph)
            _ack_graph(journal_fd, mount, head)
        _retain(journal_fd, _manifest_name(head), head.payload())
        os.fsync(journal_fd)
        if head.before.transition_digest is not None:
            _retain(catalog._fd, _open_seal_name(bound), _json(asdict(bound)))
        modules._publish_file(catalog._fd, "pending.json", _json(asdict(bound)), replace=True)
        modules._publish_file(journal_fd, _HEAD, head.payload(), replace=head.before.transition_digest is not None)


def _protect_workspace(storage, catalog, *, pending=None, generation_id=None, resolve=False):
    """Publish a shared snapshot or finish only the durable operation in progress."""
    identity = catalog.entry["workspace_id"]
    with _locked_host(storage, identity, catalog=catalog) as host:
        current = catalog.pending()
        outcome = None
        if current is None:
            if pending is not None:
                _invalid()
            current = _begin_workspace(storage, catalog, kind="snapshot", generation_id=generation_id)
        elif pending != current and not resolve:
            _pending_error()
        elif resolve:
            outcome = "publication_pending"
            if type(current) is PendingOperation and current.kind == "mutation":
                from cerebro.mutation import _fingerprint

                saved = _read_bytes(catalog._fd, _RECORD_CHECKPOINT)
                if saved is None:
                    _invalid()
                before = _mutation_generation(identity, saved, _fingerprint(host[1].inventory.workspace))
                outcome = "source_unchanged" if before == current.generation_id else "source_changed"
                if outcome == "source_unchanged" and current.phase == "source_committed":
                    _invalid()
            elif isinstance(current, _RecordPendingOperation):
                _require_executed(host, current)
        if type(current) is PendingOperation:
            _advance_workspace(host, current)
        with _publication_host(storage, identity, mode="complete", locked_host=host) as checkpoint:
            pending, completed = catalog._operation_records()
            if (pending != completed or not isinstance(completed, _RecordPendingOperation)
                    or completed.operation_id != current.operation_id or completed.generation_id != current.generation_id
                    or checkpoint.transition_digest != completed.transition_digest):
                _invalid()
        with modules._child(catalog._fd, "generations") as history:
            record = recovery_snapshots._bound_generation(history, catalog, completed.generation_id)
        manifest, state = record["manifest"], record["state"]
        return {"workspace_id": identity, "generation_id": completed.generation_id,
                **({"reprotected": outcome, "operation_id": current.operation_id} if outcome else {}),
                "path": str(host[2] / "generations" / completed.generation_id),
                "archive_sha256": manifest["archive_sha256"], "archive_size": manifest["archive_size"],
                "state": state["state"], "lock_seconds": state["lock_seconds"],
                "lock_wait_seconds": state["lock_wait_seconds"], "duration_seconds": state["capture_seconds"]}


def _require_executed(host, pending):
    """Public reprotection must never execute an outstanding domain write."""
    from .record_publication import _inspect

    catalog, initial, *_ = host
    with modules._child(catalog._fd, _RECORD_JOURNAL) as journal_fd:
        if _is_workspace_transition(journal_fd, pending):
            return
        content = _read_bytes(journal_fd, _HEAD)
        if content is None:
            _invalid()
        head = _parse(content)
        if (head.intent().transition_digest != pending.transition_digest
                or head.after.workspace != initial.inventory.workspace
                or head.after.profile_id != pending.workspace_id):
            _invalid()
        head.entries()
        try:
            _inspect(head.after)
        except (OSError, profiles.ProfileError) as exc:
            raise RecoveryStorageError(
                "The intended change cannot be confirmed in the workspace. Reprotection will not execute it. "
                "Preserve the workspace, catalog and request ID for inspection. Do not repeat the write.",
                "invalid_declarative_publication", domain_changes_may_be_committed=True,
            ) from exc


@contextmanager
def _publication_host(storage, workspace_id, *, mode, locked_host=None, registry=None,
                      workflow_operation=None, before_effect=None):
    from cerebro.application.definitions.record_restore import _load_restore

    lock = _locked_host(storage, workspace_id) if locked_host is None else nullcontext(locked_host)
    with lock as host:
        catalog, initial, catalog_path, root, private_fd, registration, mount = host
        journal = catalog_path / _RECORD_JOURNAL
        with modules._child(catalog._fd, _RECORD_JOURNAL, missing=True) as journal_fd:
            if journal_fd is None or _mount_id(journal_fd) != mount:
                _invalid()
            workspace = initial.inventory.workspace
            pending, completed = catalog._operation_records()
            if mode in {"read", "write", "workspace"} and pending != completed:
                _invalid()
            _check_open_seals(catalog, pending, completed)
            advancing = mode == "complete" and pending != completed and _is_workspace_transition(journal_fd, pending)
            restored = _load_restore(host, journal_fd, advancing=advancing)

            def read_checkpoint():
                _check_locked_path(workspace, root)
                _check_locked_path(workspace / ".cerebro", private_fd)
                _check_locked_path(catalog_path, catalog._fd)
                _check_locked_path(journal, journal_fd)
                saved = _read_bytes(catalog._fd, _RECORD_CHECKPOINT)
                if (saved is None
                        or profiles._read_registration(private_fd, workspace, noatime=True) != registration):
                    _invalid()
                return saved

            def encode_checkpoint(value, *, proof_digest=None):
                content = _checkpoint_bytes(value, catalog, root, private_fd, registration, journal_fd,
                                            proof_digest=proof_digest)
                if restored is not None:
                    content = _json({**json.loads(content), "restore_digest": restored.digest})
                return content

            saved = read_checkpoint()
            content = _read_bytes(journal_fd, _HEAD)
            draft = False
            preparing = False
            if workflow_operation is not None:
                # A complete draft may precede HEAD. Only an exact, newly
                # authorized retry may install it. Inspection never advances it.
                if (mode not in {"inspect", "complete"} or pending == completed
                        or not isinstance(pending, _RecordPendingOperation)
                        or pending.operation_id != workflow_operation or content is None):
                    _invalid()
                candidate = _parse(_read_bytes(journal_fd, f"{pending.generation_id}.transition.json"))
                old, new = candidate.entries()
                if (candidate.module_id == _WORKSPACE or candidate.changes_graph() or old is None
                        or old.revision_digests != new.revision_digests or not old.enabled or not new.enabled
                        or candidate.generation_id != pending.generation_id or candidate.workspace_id != workspace_id):
                    _invalid()
                if candidate.payload() != content:
                    previous = _parse(content)
                    slot = _read_bytes(catalog._fd, _open_seal_name(pending))
                    if (previous.checkpoint() != candidate.before or pending != _binding(candidate.intent(), saved)
                            or _read_bytes(catalog._fd, _proof_name(candidate)) is not None
                            or slot not in (None, _json(asdict(pending)))):
                        _invalid()
                    # begin() precedes the open slot. Only the exact old HEAD,
                    # old live image and complete bound draft can prove this cut.
                    preparing = slot is None
                    draft = True
                    content = candidate.payload()
            elif mode == "inspect":
                _invalid()
            elif advancing:
                candidate = _parse(_read_bytes(journal_fd, f"{pending.generation_id}.transition.json"))
                if candidate.payload() != content:
                    previous = initial if content is None else _parse(content).checkpoint()
                    if (candidate.before != previous or pending != _binding(candidate.intent(), saved)
                            or _read_bytes(catalog._fd, _proof_name(candidate)) is not None
                            or (content is not None and _read_bytes(
                                catalog._fd, _open_seal_name(pending)) != _json(asdict(pending)))):
                        _invalid()
                    publication = RecordPublication(journal, workspace_id, previous, guard=None)
                    parent_bytes, parent = _verify_parent(
                        catalog, candidate, publication, encode_checkpoint, registration, restored,
                    )
                    if (saved != parent_bytes or (parent is not None and parent != completed)
                            or isinstance(completed, _RecordPendingOperation) and parent is None):
                        _invalid()
                    _verify_workspace_operation(pending, completed, parent_bytes, workspace)
                    candidate.entries()
                    publication._images(journal_fd, mount, candidate)
                    from cerebro.recovery_validation import _validate_record_snapshot
                    _validate_record_snapshot(workspace, workspace, candidate.after, registration, published=True)
                    modules._publish_file(journal_fd, _HEAD, candidate.payload(), replace=content is not None)
                    content = candidate.payload()
            elif mode == "complete" and content is not None and pending != completed:
                candidate = _pending_graph_transition(journal_fd, pending)
                if candidate is not None and candidate.payload() != content:
                    from .record_graph import verify_unpublished_graph
                    previous = _parse(content)
                    if (candidate.before != previous.checkpoint()
                            or pending != _binding(candidate.intent(), saved)
                            or _read_bytes(catalog._fd, _open_seal_name(pending)) != _json(asdict(pending))):
                        _invalid()
                    publication = RecordPublication(journal, workspace_id, candidate.before, guard=None)
                    parent_bytes, parent = _verify_parent(
                        catalog, candidate, publication, encode_checkpoint, registration, restored,
                    )
                    if parent_bytes != saved or completed != parent:
                        _invalid()
                    verify_unpublished_graph(journal_fd, mount, candidate)
                    modules._publish_file(journal_fd, _HEAD, candidate.payload(), replace=True)
                    content = candidate.payload()
            if content is None:
                if (mode not in {"write", "workspace"} or saved != encode_checkpoint(initial) or os.listdir(journal_fd)
                        or any(name.startswith(("record-generation", "record-parent-", "record-completed-"))
                               for name in os.listdir(catalog._fd))
                        or isinstance(pending, _RecordPendingOperation) or pending != completed):
                    _invalid()
                _reject_unbound_record_storage(private_fd)
                current = initial
            else:
                head = _parse(content)
                if (head.workspace_id != workspace_id
                        or head.before.inventory.workspace != workspace
                        or head.before.inventory.profile_id != initial.inventory.profile_id):
                    _invalid()
                prior = RecordPublication(journal, workspace_id, head.before, guard=None)
                with prior._journal() as (directory, journal_mount):
                    if prior._head(directory, journal_mount) != (previous if draft else head):
                        _invalid()
                if restored is not None and head.intent().transition_digest == restored.pending.transition_digest:
                    if mode == "resume" or pending != completed or pending != restored.pending or saved != restored.checkpoint:
                        _invalid()
                    current = head.checkpoint()
                    settled = RecordPublication(journal, workspace_id, current, guard=None)
                    if settled.recover() != current:
                        _invalid()
                    if mode == "complete":
                        _verify_graph_history(catalog, journal_fd, mount, head)
                        yield current
                        return
                else:
                    parent_bytes, parent = _verify_parent(
                        catalog, head, prior, encode_checkpoint, registration, restored,
                    )
                    if pending != _binding(head.intent(), parent_bytes):
                        _invalid()
                    if head.module_id == _WORKSPACE and completed != pending:
                        _verify_workspace_operation(pending, completed, parent_bytes, workspace)
                    if completed != pending and (isinstance(completed, _RecordPendingOperation) or parent is not None):
                        if completed != parent:
                            _invalid()
                    if completed != pending and head.before.inventory.graph_digest is not None:
                        parent_head = _parse(_read_bytes(journal_fd, f"{parent.generation_id}.transition.json"))
                        _verify_graph_history(catalog, journal_fd, mount, parent_head)

                    if workflow_operation is not None:
                        prior._images(journal_fd, mount, head)
                        published = prior._published(head, mount)
                        if draft and published:
                            _invalid()
                        if preparing:
                            with modules._child(catalog._fd, "generations") as generations_fd:
                                if pending.generation_id in os.listdir(generations_fd):
                                    _invalid()
                            if mode == "inspect":
                                yield head, False
                                return
                        if mode == "complete" and not published:
                            if (before_effect is None or before_effect() is not True or read_checkpoint() != saved
                                    or catalog._operation_records() != (pending, completed)):
                                _invalid()
                            if draft:
                                if _read_bytes(journal_fd, _HEAD) != previous.payload():
                                    _invalid()
                                if preparing:
                                    modules._publish_file(catalog._fd, _open_seal_name(pending), _json(asdict(pending)))
                                modules._publish_file(journal_fd, _HEAD, head.payload(), replace=True)

                    def resume_guard(intent):
                        if read_checkpoint() != parent_bytes or catalog.pending() != _binding(intent, parent_bytes):
                            _invalid()
                        if workflow_operation is not None:
                            if not published and before_effect() is not True:
                                _invalid()
                        elif head.module_id != _WORKSPACE and UUID(head.operation_id).version == 5:
                            # A workflow UUID binds a confirmed request. Generic
                            # Recovery may protect its effect, never initiate it.
                            _require_executed(host, pending)
                        os.fsync(catalog._fd)
                        return True

                    prior.guard = resume_guard
                    current = _finish_generation(
                        storage, catalog, prior, head, pending, completed, read_checkpoint, saved,
                        parent_bytes, encode_checkpoint, registration, mode,
                    )
                    if mode == "inspect":
                        yield head, published
                        return
                    if mode in {"complete", "resume"}:
                        if mode == "complete":
                            _verify_graph_history(catalog, journal_fd, mount, head)
                        yield current
                        return

                _verify_graph_history(catalog, journal_fd, mount, head)

            def archive():
                if read_checkpoint() != saved or catalog._operation_records() != (pending, completed):
                    _invalid()
                _archive_parent(catalog, current, saved, completed, restored)

            if mode == "workspace":
                def prepare_workspace(intent):
                    archive()
                    modules._publish_file(catalog._fd, "pending.json", _json(asdict(intent)), replace=True)

                yield current, prepare_workspace
                return

            def prepare(intent):
                bound = _binding(intent, saved)
                archive()
                catalog.begin(bound)
                if current.transition_digest is not None:
                    modules._publish_file(catalog._fd, _open_seal_name(bound), _json(asdict(bound)))
                return True

            def guard(intent):
                bound = _binding(intent, saved)
                if read_checkpoint() != saved or catalog.pending() != bound:
                    _invalid()
                if (current.transition_digest is not None
                        and _read_bytes(catalog._fd, _open_seal_name(bound)) != _json(asdict(bound))):
                    _invalid()
                if current.inventory.graph_digest is None:
                    next_head = _parse(_read_bytes(journal_fd, _HEAD))
                    if next_head.changes_graph():
                        parent_bytes, _ = _verify_parent(
                            catalog, next_head, publication, encode_checkpoint, registration, restored,
                        )
                        if parent_bytes != saved:
                            _invalid()
                os.fsync(catalog._fd)
                return True

            publication = RecordPublication(
                journal, workspace_id, current, guard=guard, prepare=prepare,
                request_fence=None if restored is None else restored.requests, locked_host=host,
            )
            if mode == "read":
                if registry is None:
                    registry = OperationRegistry()
                with _open_record_inventory(current.inventory, registry, trusted_registered=True) as view:
                    yield view
            else:
                def finish():
                    with _publication_host(storage, workspace_id, mode="complete", locked_host=host) as checkpoint:
                        return checkpoint

                yield publication, finish


def _activate_record_publication(storage, workspace_id, module_id, payload, *, expected, authority):
    """Stage activation using the existing two-step internal handoff."""
    with _publication_host(storage, workspace_id, mode="write") as (publication, _):
        result = publication.activate(module_id, payload, expected=expected, authority=authority)
        if result.checkpoint == publication.checkpoint:
            return result.response
        return _AWAITING_GENERATION


def _resume_record_publication(storage, workspace_id):
    with _publication_host(storage, workspace_id, mode="resume"):
        return _AWAITING_GENERATION


def _finish_generation(storage, catalog, publication, head, pending, completed, read_checkpoint, saved,
                       parent_bytes, encode_checkpoint, registration, mode):
    checkpoint = head.checkpoint()
    name = _proof_name(head)
    proof = _read_proof(catalog, name, pending)
    open_name = _open_seal_name(pending)
    sealing = False
    if head.before.transition_digest is not None:
        open_bytes = _read_bytes(catalog._fd, open_name)
        if proof is None:
            # The prepared slot is renamed into the immutable seal. If both
            # names disappear after that rename, this is not an unsealed intent.
            if open_bytes is None:
                _invalid()
            if open_bytes != _json(asdict(pending)):
                proof = _read_proof(catalog, open_name, pending)
                if proof is None:
                    _invalid()
                sealing = True
        elif open_bytes is not None:
            _invalid()

    def finish_seal():
        if _read_bytes(catalog._fd, name) is not None:
            _invalid()
        os.replace(open_name, name, src_dir_fd=catalog._fd, dst_dir_fd=catalog._fd)
        os.fsync(catalog._fd)

    if proof is None:
        if saved != parent_bytes or completed == pending:
            _invalid()
        with modules._child(catalog._fd, "generations", missing=True) as generations_fd:
            if generations_fd is not None and pending.generation_id in os.listdir(generations_fd):
                _invalid()
        if mode == "inspect":
            return checkpoint
        # Resume the exact transition, including a pre-rename interruption.
        if publication.recover() != checkpoint:
            _invalid()

        if mode == "resume":
            return checkpoint

        def seal(stage, pin):
            evidence = {"format": 1, "intent": asdict(pending), "stage": stage, "generation_digest": pin}
            if head.before.transition_digest is None:
                modules._publish_file(catalog._fd, name, _json(evidence))
            else:
                if _read_bytes(catalog._fd, open_name) != _json(asdict(pending)):
                    _invalid()
                modules._publish_file(catalog._fd, open_name, _json(evidence), replace=True)
                finish_seal()
            return evidence

        proof = recovery_snapshots._snapshot_locked(
            checkpoint.inventory.workspace, storage=storage, catalog=catalog,
            generation_id=pending.generation_id, include_pending=False,
            _record_capture=(pending, checkpoint.inventory, registration, seal),
        )
    else:
        if mode == "resume":
            _invalid()
        # Once a capture was sealed, the successor must already be canonical.
        # Reloading validates the journal, its closed image and live membership.
        settled = RecordPublication(publication.journal, pending.workspace_id, checkpoint, guard=None)
        if settled.recover() != checkpoint:
            _invalid()

    proof_bytes = _json(proof)
    successor_bytes = encode_checkpoint(checkpoint, proof_digest=sha256(proof_bytes).hexdigest())
    if saved not in (parent_bytes, successor_bytes) or (completed == pending and saved != successor_bytes):
        _invalid()
    if mode == "inspect":
        if sealing and saved != parent_bytes:
            _invalid()
        recovery_snapshots._publish_or_verify_record_generation(
            catalog, pending, checkpoint.inventory, registration, stage_name=proof["stage"],
            pin=proof["generation_digest"], require_published=saved == successor_bytes, inspect_only=True,
        )
        return checkpoint
    if sealing:
        if saved != parent_bytes or completed == pending:
            _invalid()
        finish_seal()
    if _read_proof(catalog, name, pending) != proof:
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
    """Protect or reload a publication without an original proposal or request."""
    with _publication_host(storage, workspace_id, mode="complete") as checkpoint:
        return checkpoint


def _activate_protected_record_definition(storage, workspace_id, module_id, payload, *, expected, authority):
    """Activate and verify under the same ordered locks."""
    with _publication_host(storage, workspace_id, mode="write") as (publication, finish):
        result = publication.activate(module_id, payload, expected=expected, authority=authority)
        if result.checkpoint != publication.checkpoint:
            if finish() != result.checkpoint:
                _invalid()
        return result.response


def _call_record_publication(storage, workspace_id, module_id, operation, inputs, *, revision, request_id, authority):
    """Execute an authorized D1 write and acknowledge only after protection."""
    with _publication_host(storage, workspace_id, mode="write") as (publication, finish):
        result = publication.call(module_id, operation, inputs, revision=revision,
                                  request_id=request_id, authority=authority)
        if result.checkpoint != publication.checkpoint:
            if finish() != result.checkpoint:
                _invalid()
        if isinstance(result.response, dict) and "record" in result.response:
            publication.authorize_response(result.checkpoint, module_id, operation, revision, authority)
        return result.response


def _read_record_publication(storage, workspace_id, *, registry=None):
    """Open a scoped view, using a fresh registry if the caller does not supply one."""
    return _publication_host(storage, workspace_id, mode="read", registry=registry)


def _record_module_availability(storage, workspace_id, module_id, *, authority):
    """Return only the requested module's administrative identity and state."""
    with _publication_host(storage, workspace_id, mode="write") as (publication, _):
        return publication.availability(module_id, authority=authority)


def _set_record_module_availability(
    storage, workspace_id, module_id, *, revision, expected_enabled, enabled, authority,
):
    """Protect an explicit lifecycle transition without changing database bytes."""
    with _publication_host(storage, workspace_id, mode="write") as (publication, finish):
        result = publication.set_availability(
            module_id, revision=revision, expected_enabled=expected_enabled, enabled=enabled, authority=authority,
        )
        if result.checkpoint != publication.checkpoint and finish() != result.checkpoint:
            _invalid()
        return result.response
