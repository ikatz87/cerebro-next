"""Owner-approved offline restore of a sealed declarative Recovery generation."""

from contextlib import ExitStack, closing
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import tempfile
from uuid import uuid4

from cerebro import recovery_snapshots as snapshots, workspace_recovery as backup
from cerebro.application.definitions import record_recovery as host
from cerebro.application.definitions.record_inventory import _DATABASES, _PRIVATE, _database_pins
from cerebro.application.definitions.record_publication import _HEAD, _parse
from cerebro.core import modules, profiles
from cerebro.integrations.mcp_bindings import storage_overlaps
from cerebro.mutation import _fingerprint
from cerebro.recovery_storage import (
    _RECORD_CHECKPOINT, _RECORD_GENERATION, _RECORD_JOURNAL, RecoveryStorageError,
    _RecordPendingOperation, _json, _uuid,
)
from cerebro.recovery_validation import _connect, _validate_record_snapshot

_INTENT = "record-restore-intent.json"
_COMPLETE = "record-restore-completion.json"


@dataclass(frozen=True)
class RecordRestoreConfirmation:
    """Confirm the restore UUID and exact selection against the current generation."""

    restore_id: str
    workspace_id: str
    destination: Path
    generation_id: str
    expected_current_generation: str


@dataclass(frozen=True)
class _Restored:
    pending: _RecordPendingOperation
    checkpoint: bytes
    parent_name: str
    requests: dict
    digest: str


def _digest(value):
    return sha256(value).hexdigest()


def _save(fd, name, content):
    previous = host._read_bytes(fd, name)
    if previous is None:
        modules._publish_file(fd, name, content)
    elif previous != content:
        host._invalid()


def _manifest(fd, generation):
    content = host._read_bytes(fd, f"{_uuid(generation)}.transition.json")
    if content is None:
        host._invalid()
    transition = _parse(content)
    if transition.generation_id != generation:
        host._invalid()
    return transition


def _sealed_intent(catalog, name):
    proof = host._proof_record(catalog, name)
    if proof is None:
        host._invalid()
    try:
        pending = _RecordPendingOperation(**proof["intent"])
    except (KeyError, TypeError, ValueError):
        host._invalid()
    return host._read_proof(catalog, name, pending), pending


def _checkpoint_record(template, checkpoint, proof):
    record = {**template, "format": 2 if any(not item.enabled for item in checkpoint.inventory.databases) else 1,
              "databases": _database_pins(checkpoint.inventory), "transition_digest": checkpoint.transition_digest}
    if proof is None:
        record.pop("generation_proof_digest")
    else:
        record["generation_proof_digest"] = _digest(_json(proof))
    record.pop("graph_digest", None)
    record.pop("delivered", None)
    if checkpoint.inventory.graph_digest is not None:
        record.update(format=3, graph_digest=checkpoint.inventory.graph_digest, delivered=checkpoint.inventory.delivered)
    return record


def _history(catalog, journal_fd, workspace, current, selected, work, *, live):
    """Verify the confirmed chain against retained checkpoints and independent seals."""
    head = _manifest(journal_fd, current)
    name = host._parent_name(head.intent().transition_digest)
    source = host._read_bytes(catalog._fd, _RECORD_CHECKPOINT if live else name)
    if source is None:
        host._invalid()
    try:
        template = json.loads(source)
    except (ValueError, RecursionError):
        host._invalid()
    expected_keys = {
        "format", "workspace_id", "workspace", "profile_id", "registration_digest", "workspace_inode",
        "profile_directory_inode", "journal_inode", "databases", "transition_digest", "generation_proof_digest",
    }
    if head.after.graph_digest is not None:
        expected_keys.update(("graph_digest", "delivered"))
    workspace_id = catalog.entry["workspace_id"]
    if (not isinstance(template, dict) or set(template) != expected_keys or _json(template) != source
            or template["workspace_id"] != workspace_id or template["profile_id"] != workspace_id
            or template["workspace"] != str(workspace)
            or template["journal_inode"] != list(host._identity(journal_fd))
            or type(template["registration_digest"]) is not str
            or not re.fullmatch(r"[0-9a-f]{64}", template["registration_digest"])):
        host._invalid()
    for key in ("workspace_inode", "profile_directory_inode", "journal_inode"):
        pair = template[key]
        if type(pair) is not list or len(pair) != 2 or any(type(n) is not int or n <= 0 for n in pair):
            host._invalid()

    selected_version = None
    prior = None
    child = None
    visited = set()
    requests = {}
    with modules._child(catalog._fd, "generations") as generations_fd:
        if backup._mount_id(generations_fd) != backup._mount_id(catalog._fd):
            host._invalid()
        while True:
            checkpoint = head.checkpoint()
            transition_digest = checkpoint.transition_digest
            if (transition_digest in visited or head.workspace_id != workspace_id
                    or any(inv.workspace != workspace or inv.profile_id != workspace_id
                           for inv in (head.before.inventory, head.after))):
                host._invalid()
            visited.add(transition_digest)
            head.entries()
            proof, pending = _sealed_intent(catalog, host._proof_name(head))
            if (pending.workspace_id, pending.operation_id, pending.generation_id, pending.transition_digest) != (
                workspace_id, head.operation_id, head.generation_id, transition_digest,
            ):
                host._invalid()
            checkpoint_bytes = _json(_checkpoint_record(template, checkpoint, proof))
            if child is None:
                if checkpoint_bytes != source:
                    host._invalid()
                if live:
                    pending_bytes = _json(asdict(pending))
                    if (host._read_bytes(catalog._fd, "pending.json") != pending_bytes
                            or host._read_bytes(catalog._fd, "completion.json") != pending_bytes
                            or host._read_bytes(journal_fd, _HEAD) != head.payload()):
                        host._invalid()
                prior = (head, pending, checkpoint_bytes)
            else:
                if (child[0].before != checkpoint or child[1] != host._binding(child[0].intent(), checkpoint_bytes)
                        or host._read_bytes(catalog._fd, host._parent_name(transition_digest)) != checkpoint_bytes):
                    host._invalid()
            if not (live and child is None):
                if host._read_bytes(catalog._fd, host._completed_name(transition_digest)) != _json(asdict(pending)):
                    host._invalid()

            # Verify the retained transition images as well as the published generation.
            host.RecordPublication._images(journal_fd, backup._mount_id(journal_fd), head)
            stage_name = _uuid(proof["stage"])
            with modules._child(catalog._fd, "staging") as staging_fd, \
                    modules._child(staging_fd, stage_name) as sealed_fd:
                if any(backup._mount_id(fd) != backup._mount_id(catalog._fd) for fd in (staging_fd, sealed_fd)):
                    host._invalid()
                if os.path.lexists(f"/proc/self/fd/{sealed_fd}/package"):
                    host._invalid()
            with tempfile.TemporaryDirectory(dir=work) as temporary:
                try:
                    staged = snapshots._verify_record_package(
                        Path(f"/proc/self/fd/{generations_fd}") / pending.generation_id, Path(temporary),
                        pending, head.after, None, proof["generation_digest"],
                        registration_digest=template["registration_digest"],
                    )
                except OSError as exc:
                    raise RecoveryStorageError(
                        "A required historical Recovery generation could not be read or verified.",
                        "restore_history_unavailable", domain_changes_may_be_committed=True,
                    ) from exc
                if child is not None and child[0].changes_graph() and checkpoint.inventory.graph_digest is None:
                    from .record_graph import verify_graph_parent
                    verify_graph_parent(journal_fd, backup._mount_id(journal_fd), child[0], staged)
                if selected_version is None:
                    for entry in head.after.databases:
                        path = staged / _PRIVATE / _DATABASES / entry.filename
                        with closing(_connect(path)) as db:
                            rows = db.execute("SELECT request_id, fingerprint FROM requests").fetchall()
                        for request, fingerprint in rows:
                            key = (entry.module_id, request)
                            if pending.generation_id == selected:
                                if key in requests and requests[key] != fingerprint:
                                    host._invalid()
                                requests.pop(key, None)
                            elif requests.setdefault(key, fingerprint) != fingerprint:
                                host._invalid()
                    if pending.generation_id == selected:
                        # Historical archives may contain a dormant legacy XDG MCP store.
                        if any(path.is_dir() and path.parent.name in {"cerebro", ".cerebro"}
                               for path in staged.rglob("mcp")):
                            host._invalid()
                        selected_version = (head, pending, checkpoint_bytes, _fingerprint(staged.resolve(strict=True)))
            if head.before.transition_digest is None:
                if (head.before.inventory.databases
                        or pending != host._binding(head.intent(), _json(_checkpoint_record(template, head.before, None)))):
                    host._invalid()
                break
            child = (head, pending)
            digest = head.before.transition_digest
            if type(digest) is not str or not re.fullmatch(r"[0-9a-f]{64}", digest):
                host._invalid()
            name = f"record-generation-{digest}.json"
            if host._read_bytes(catalog._fd, name) is None:
                name = _RECORD_GENERATION
            _, parent = _sealed_intent(catalog, name)
            if parent.transition_digest != digest:
                host._invalid()
            head = _manifest(journal_fd, parent.generation_id)
    if selected_version is None:
        host._invalid()
    disabled = {entry.module_id for entry in prior[0].after.databases if not entry.enabled}
    restored_disabled = {entry.module_id for entry in selected_version[0].after.databases if not entry.enabled}
    if not disabled <= restored_disabled:
        raise RecoveryStorageError("The selected generation would enable a disabled module.", "restore_availability_conflict")
    return prior, selected_version, requests


def _request_record(confirmation):
    return {**asdict(confirmation), "destination": str(confirmation.destination)}


def _read_intent(catalog, workspace):
    result = host._proof_record(catalog, _INTENT)
    if result is None:
        if host._read_bytes(catalog._fd, _COMPLETE) is not None:
            host._invalid()
        return None
    if (set(result) != {"format", "confirmation", "stage", "workspace_inode", "profile_inode",
                        "source_digest", "target_digest", "tree_digest", "requests_digest"}
            or type(result["format"]) is not int or result["format"] != 1):
        host._invalid()
    fields = result["confirmation"]
    try:
        approval = RecordRestoreConfirmation(**{**fields, "destination": Path(fields["destination"])})
    except (TypeError, KeyError, ValueError):
        host._invalid()
    _validate_confirmation(approval, catalog, workspace)
    if _request_record(approval) != fields:
        host._invalid()
    _uuid(result["stage"])
    for key in ("source_digest", "target_digest", "tree_digest", "requests_digest"):
        if type(result[key]) is not str or not re.fullmatch(r"[0-9a-f]{64}", result[key]):
            host._invalid()
    return result


def _validate_confirmation(approval, catalog, workspace):
    if (type(approval) is not RecordRestoreConfirmation or approval.workspace_id != catalog.entry["workspace_id"]
            or approval.destination != workspace):
        host._invalid()
    for value in (approval.restore_id, approval.generation_id, approval.expected_current_generation):
        _uuid(value)


def _completion(intent):
    return _json({"format": 1, "restore_digest": _digest(_json(intent))})


def _check_history(intent, prior, selected, requests):
    if (intent["source_digest"] != _digest(prior[2]) or intent["target_digest"] != _digest(selected[2])
            or intent["tree_digest"] != selected[3]
            or intent["requests_digest"] != _digest(_json(sorted((m, k, f) for (m, k), f in requests.items())))):
        host._invalid()


def _rebound(intent, selected, root, private_fd):
    if (_json(intent["workspace_inode"]) != _json(host._identity(root))
            or _json(intent["profile_inode"]) != _json(host._identity(private_fd))):
        host._invalid()
    record = json.loads(selected[2])
    record["workspace_inode"] = intent["workspace_inode"]
    record["profile_directory_inode"] = intent["profile_inode"]
    record["restore_digest"] = _digest(_json(intent))
    return _json(record)


def _verify_restore_history(catalog, journal_fd, workspace, staging, intent):
    approval = intent["confirmation"]
    prior, selected, requests = _history(
        catalog, journal_fd, workspace, approval["expected_current_generation"],
        approval["generation_id"], staging, live=False,
    )
    _check_history(intent, prior, selected, requests)
    return prior, selected, requests


def _load_restore(locked_host, journal_fd, *, advancing=False):
    catalog, initial, _, root, private_fd, registration, mount = locked_host
    workspace = initial.inventory.workspace
    intent = _read_intent(catalog, workspace)
    if intent is None:
        return None
    if host._read_bytes(catalog._fd, _COMPLETE) != _completion(intent):
        host._invalid()
    with modules._child(catalog._fd, "staging") as staging_fd:
        if backup._mount_id(staging_fd) != mount:
            host._invalid()
        staging = Path(f"/proc/self/fd/{staging_fd}")
        _, selected, requests = _verify_restore_history(catalog, journal_fd, workspace, staging, intent)
        if json.loads(selected[2])["registration_digest"] != _digest(_json(registration)):
            host._invalid()
        os.fsync(catalog._fd)
        rebound = _rebound(intent, selected, root, private_fd)
        if (not advancing and host._read_bytes(journal_fd, _HEAD) == selected[0].payload()
                and _fingerprint(workspace) != selected[3]):
            host._invalid()
        return _Restored(selected[1], rebound,
                         f"record-restore-parent-{intent['confirmation']['restore_id']}.json", requests,
                         _digest(_json(intent)))


def _restore_record_generation(storage, workspace_id, *, confirmation, approved=False, offline=False):
    """Restore at the original absent path; an exact retry resumes the same intent."""
    if approved is not True or type(confirmation) is not RecordRestoreConfirmation:
        raise RecoveryStorageError("Restore requires explicit owner approval and exact confirmation.",
                                   "confirmation_required")
    backup._require_offline(offline is True)
    with storage.workspace(workspace_id) as catalog, ExitStack() as stack:
        workspace = backup._absolute(Path(catalog.entry["workspace_path"]), missing=True)
        _validate_confirmation(confirmation, catalog, workspace)
        if workspace == workspace.parent or storage_overlaps(workspace):
            host._invalid()
        parent, parent_fd = stack.enter_context(backup._destination_parent(workspace.parent))
        staging_fd = stack.enter_context(modules._child(catalog._fd, "staging"))
        journal_fd = stack.enter_context(modules._child(catalog._fd, _RECORD_JOURNAL))
        catalog_path = storage.root / workspace_id
        def check_paths():
            backup._check_locked_path(catalog_path, catalog._fd)
            backup._check_locked_path(catalog_path / "staging", staging_fd)
            backup._check_locked_path(catalog_path / _RECORD_JOURNAL, journal_fd)
            backup._check_locked_path(workspace.parent, parent_fd)

        check_paths()
        mount = backup._mount_id(catalog._fd)
        if any(backup._mount_id(fd) != mount for fd in (parent_fd, staging_fd, journal_fd)):
            host._invalid()
        staging = Path(f"/proc/self/fd/{staging_fd}")
        target = parent / workspace.name
        intent = _read_intent(catalog, workspace)
        if intent is None:
            if os.path.lexists(target) or any(name.startswith("record-open-") for name in os.listdir(catalog._fd)):
                host._invalid()
            prior, selected, requests = _history(
                catalog, journal_fd, workspace, confirmation.expected_current_generation,
                confirmation.generation_id, staging, live=True,
            )
            stage_name = str(uuid4())
            stage = staging / stage_name
            stage.mkdir(mode=0o700)
            with modules._child(catalog._fd, "generations") as generations_fd:
                package = Path(f"/proc/self/fd/{generations_fd}") / confirmation.generation_id
                staged, _ = backup._stage_backup(package, stage)
            if _fingerprint(staged.resolve(strict=True)) != selected[3]:
                host._invalid()
            registration = backup._registration(staged, workspace)
            _validate_record_snapshot(staged.resolve(strict=True), workspace, selected[0].after, registration)
            with backup._open_dir(staged) as root, backup._open_dir(staged / ".cerebro") as private:
                intent = {
                    "format": 1, "confirmation": _request_record(confirmation), "stage": stage_name,
                    "workspace_inode": list(host._identity(root)), "profile_inode": list(host._identity(private)),
                    "source_digest": _digest(prior[2]), "target_digest": _digest(selected[2]),
                    "tree_digest": selected[3],
                    "requests_digest": _digest(_json(sorted((m, k, f) for (m, k), f in requests.items()))),
                }
            backup._sync_dir(stage)
            os.fsync(staging_fd)
            check_paths()
            if os.path.lexists(target):
                host._invalid()
            digest = prior[0].intent().transition_digest
            _save(catalog._fd, host._parent_name(digest), prior[2])
            _save(catalog._fd, host._completed_name(digest), _json(asdict(prior[1])))
            _save(catalog._fd, _INTENT, _json(intent))
        elif intent["confirmation"] != _request_record(confirmation):
            host._invalid()

        prior, selected, _ = _verify_restore_history(catalog, journal_fd, workspace, staging, intent)
        check_paths()
        complete = host._read_bytes(catalog._fd, _COMPLETE)
        if complete is not None:
            if complete != _completion(intent):
                host._invalid()
            # The restored workspace may already have advanced. This acknowledges
            # the immutable restore only after checking its physical binding.
            with backup._open_dir(target) as root, profiles._workspace_lock(root), \
                    backup._open_dir(target / ".cerebro") as private:
                backup._check_locked_path(workspace, root)
                _rebound(intent, selected, root, private)
                registration = profiles._read_registration(private, workspace, noatime=True)
                locked_host = (catalog, selected[0].checkpoint(), catalog_path, root, private, registration, mount)
                with host._publication_host(storage, workspace_id, mode="read", locked_host=locked_host):
                    pass
                os.fsync(catalog._fd)
            return {"status": "already_restored", "generation_id": confirmation.generation_id}

        _publish_restore(catalog, workspace, parent_fd, staging_fd, journal_fd, target, intent, prior, selected)
    return {"status": "restored", "generation_id": confirmation.generation_id}


def _publish_restore(catalog, workspace, parent_fd, staging_fd, journal_fd, target, intent, prior, selected):
    if any(name.startswith("record-open-") for name in os.listdir(catalog._fd)):
        host._invalid()
    with modules._child(staging_fd, intent["stage"]) as stage_fd, ExitStack() as stack:
        staged = Path(f"/proc/self/fd/{stage_fd}") / backup.ARCHIVE_ROOT
        published = os.path.lexists(target)
        if published == os.path.lexists(staged) or backup._mount_id(stage_fd) != backup._mount_id(staging_fd):
            host._invalid()
        candidate = target if published else staged
        root = stack.enter_context(backup._open_dir(candidate, noatime=True))
        stack.enter_context(profiles._workspace_lock(root))
        private = stack.enter_context(backup._open_dir(candidate / ".cerebro", noatime=True))
        if any(backup._mount_id(fd) != backup._mount_id(staging_fd) for fd in (root, private)):
            host._invalid()
        rebound = _rebound(intent, selected, root, private)
        old_pending, selected_pending = (_json(asdict(version[1])) for version in (prior, selected))
        slots = (
            (journal_fd, _HEAD, prior[0].payload(), selected[0].payload()),
            (catalog._fd, "pending.json", old_pending, selected_pending),
            (catalog._fd, "completion.json", old_pending, selected_pending),
            (catalog._fd, _RECORD_CHECKPOINT, prior[2], rebound),
        )
        observed = [host._read_bytes(fd, name) for fd, name, _, _ in slots]
        if not any(observed == [slot[3 if i < boundary else 2] for i, slot in enumerate(slots)]
                   for boundary in range(len(slots) + 1 if published else 1)):
            host._invalid()

        def validate(path):
            backup._check_locked_path(path, root)
            backup._check_locked_path(path / ".cerebro", private)
            registration = profiles._read_registration(private, workspace, noatime=True)
            if (_digest(_json(registration)) != json.loads(selected[2])["registration_digest"]
                    or _fingerprint(path) != selected[3]):
                host._invalid()
            _validate_record_snapshot(path, workspace, selected[0].after, registration, published=path == workspace)

        os.fsync(catalog._fd)
        if not published:
            validate(staged.resolve(strict=True))
            backup._check_locked_path(workspace.parent, parent_fd)
            backup._rename_new(staged, target)
        os.fsync(parent_fd)
        os.fsync(stage_fd)
        validate(workspace)
        for (fd, name, _, after), before in zip(slots, observed, strict=True):
            if before != after:
                modules._publish_file(fd, name, after, replace=True)
            else:
                os.fsync(fd)
        _save(catalog._fd, _COMPLETE, _completion(intent))
