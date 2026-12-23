"""Resolve one reviewed calculation through existing D1 and REC-3 evidence."""

from contextlib import ExitStack
from dataclasses import asdict, replace

from cerebro import recovery_snapshots
from cerebro.application.definitions import record_recovery as recovery
from cerebro.application.definitions.record_inventory import _open_image, _read_database
from cerebro.application.definitions.record_publication import _active, _workflow_operation
from cerebro.application.definitions.record_restore import _manifest, _sealed_intent
from cerebro.application.definitions.record_storage import RecordStorage, encode, reject
from cerebro.application.definitions.record_validation import _DIGEST
from cerebro.application.definitions.workflow_run import _require
from cerebro.recovery_storage import _RECORD_GENERATION, _json


def _find(locked, publication, request_id):
    """Follow verified parents, never arbitrary generations or a discarded restore branch."""
    catalog = locked[0]
    operation = _workflow_operation(publication.workspace_id, request_id)
    checkpoint = publication.checkpoint
    seen = set()
    with publication._journal() as (directory, mount):
        while checkpoint.transition_digest is not None:
            digest = checkpoint.transition_digest
            _require(type(digest) is str and _DIGEST.fullmatch(digest) and digest not in seen)
            seen.add(digest)
            name = f"record-generation-{digest}.json"
            if recovery._read_bytes(catalog._fd, name) is None:
                name = _RECORD_GENERATION
            proof, intent = _sealed_intent(catalog, name)
            head = _manifest(directory, intent.generation_id)
            head.entries()
            _require(head.checkpoint() == checkpoint and head.workspace_id == publication.workspace_id
                     and head.operation_id == intent.operation_id and intent.workspace_id == head.workspace_id
                     and intent.transition_digest == digest and name == recovery._proof_name(head))
            if checkpoint == publication.checkpoint:
                _require(catalog._operation_records() == (intent, intent))
            else:
                _require(recovery._read_bytes(catalog._fd, recovery._completed_name(digest)) == _json(asdict(intent)))
            if head.operation_id == operation:
                publication._images(directory, mount, head)
                return head, intent, proof
            checkpoint = head.before
    return None


def _fence_replay(locked, publication, module_id, request_id):
    from .workflow_write import _REQUEST

    if _REQUEST.fullmatch(request_id):
        try:
            found = _find(locked, publication, request_id)
        except Exception:
            reject("operation_unavailable")
        if found is not None and found[0].module_id == module_id:
            publication.request_fence = {*(publication.request_fence or ()), (module_id, request_id)}


def _draft_record(publication, head, request_id):
    """Check a pending create against the exact journal image, even before its rename."""
    old, new = head.entries()
    _require(old is not None and old.enabled and new.enabled and old.revision_digests == new.revision_digests)
    with publication._journal() as (directory, mount), ExitStack() as stack:
        image = publication._images(directory, mount, head)
        db = _open_image(stack, image, new)
        storage = RecordStorage(db, head.workspace_id, head.module_id)
        with storage.transaction():
            record = storage.create_receipt(request_id)
            _require(record is not None and encode(storage.record(record["ref"]["record_id"])) == encode(record))
            return record


def _protected(locked, publication, run, request_id, receipt):
    """Verify the original generation and read its source version, even after later edits."""
    found = _find(locked, publication, request_id)
    _require(found is not None)
    head, intent, proof = found
    source = run.source["module"]["id"]
    target = run.destination["module"]["id"]
    _require(head.module_id == target and not head.changes_graph() and not head.changes_availability())
    snapshot = {}

    def verify(staged):
        inventory = replace(head.after, workspace=staged.resolve(strict=True))
        with _active(inventory) as (files, pinned, _, directory, mount, expected):
            entries = {entry.module_id: entry for entry in expected.values()}
            for module in (source, target):
                entry = entries[module]
                _require(entry.enabled)
                db = _read_database(files, directory, entry, mount, pinned)
                storage = RecordStorage(db, inventory.profile_id, module)
                with storage.transaction():
                    if module == source:
                        snapshot["record"] = storage.record(run.inputs["ref"]["record_id"])
                    else:
                        original = storage.create_receipt(request_id)
                        _require(encode(original) == encode(receipt)
                                 and encode(storage.record(receipt["ref"]["record_id"])) == encode(receipt))

    recovery_snapshots._publish_or_verify_record_generation(
        locked[0], intent, head.after, locked[5], stage_name=proof["stage"], pin=proof["generation_digest"],
        require_published=True, historical_parent=True, verify_staged=verify,
    )
    return head, snapshot


def write_history(payload, *, bindings, values, host, request_id):
    """One authorized reference, with the original plan and source selector. No cached approvals or output."""
    from .workflow_write import _registered_result

    return _registered_result(payload, bindings, values, host, request_id, history=True)
