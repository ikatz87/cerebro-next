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


def _non_database_state(root):
    """Use REC-2's pinned traversal. REC-3 separately compares live built-in databases."""
    from hashlib import file_digest, sha256

    from cerebro import workspace_recovery as backup
    from cerebro.recovery_validation import database_paths

    databases = {"workspace/" + path.relative_to(root).as_posix() for path in database_paths(root).values()}
    state = sha256()

    class Observer:
        def addfile(self, item, source=None):
            if item.name not in databases:
                state.update(encode([item.name, item.mode, item.isdir()]).encode())
                if source is not None:
                    state.update(file_digest(source, "sha256").digest())

    with backup._open_dir(root, noatime=True) as directory:
        backup._capture(Observer(), directory, "workspace", backup._mount_id(directory))
        backup._check_locked_path(root, directory)
    return state.digest()


def _evidence_state(staged, key, expected):
    """Compare complete sealed trees except for one exact runs row.

    SQLite backup can rewrite the file header. Compare the Workflows store by
    rows, including artifacts, and all other archived files by content.
    """
    from contextlib import closing
    from hashlib import file_digest, sha256

    from cerebro.modules.forge.service import digest
    from cerebro.recovery_validation import _connect, database_paths

    root = staged.resolve(strict=True)
    store = database_paths(root)["workflows"]
    state = sha256()
    for path in sorted(database_paths(root).values()):
        if path.exists() and path != store:
            state.update(encode(str(path.relative_to(root))).encode())
            with path.open("rb") as stream:
                state.update(file_digest(stream, "sha256").digest())
    with closing(_connect(store)) as db:
        row = db.execute("SELECT * FROM runs WHERE id=?", (key,)).fetchone()
        _require(row == (None if expected is None else (key, None, digest(expected), encode(expected))))
        for table in ("identity", "definitions", "approvals", "runs", "artifacts"):
            state.update(table.encode())
            for values in db.execute(f"SELECT rowid,* FROM {table} ORDER BY rowid"):
                if table == "runs" and values[1] == key:
                    continue
                if table == "artifacts":
                    values = (*values[:-1], sha256(values[-1]).hexdigest())
                state.update(encode(values).encode())
    return state.digest(), _non_database_state(root)


def evidence_parent(locked, checkpoint, body):
    """Prove the unbroken base -> proposal [-> decision] chain for this request.

    The caller supplies the verified current cut or the exact predecessor of
    the E3.2 write. No search for a nearby matching state or changed parent.
    """
    from cerebro.application.definitions.record_publication import _WORKSPACE
    from cerebro.core import modules
    from cerebro.modules.workflows.service import RUN_PREFIX

    catalog = locked[0]
    preview = {key: value for key, value in body.items() if key != "decision"}
    changes = [(preview["publication"], preview), (None, None)]
    if "decision" in body:
        changes.insert(0, (body["decision"], body))
    states = []
    current = catalog._operation_records()
    live = current[0] == current[1] and current[1].transition_digest == checkpoint.transition_digest
    workspace = checkpoint.inventory.workspace
    with modules._child(catalog._fd, recovery._RECORD_JOURNAL) as directory:
        for operation, expected in changes:
            pin = checkpoint.transition_digest
            _require(type(pin) is str and _DIGEST.fullmatch(pin))
            name = f"record-generation-{pin}.json"
            if recovery._read_bytes(catalog._fd, name) is None:
                name = _RECORD_GENERATION
            proof, intent = _sealed_intent(catalog, name)
            head = _manifest(directory, intent.generation_id)
            head.entries()
            _require(head.checkpoint() == checkpoint and head.workspace_id == intent.workspace_id == body["workspace"]
                     and head.operation_id == intent.operation_id and intent.transition_digest == pin
                     and name == recovery._proof_name(head))
            if catalog._operation_records()[1] != intent:
                _require(recovery._read_bytes(catalog._fd, recovery._completed_name(pin)) == _json(asdict(intent)))
            if expected is None:
                _require(pin == body["parent"])
            else:
                _require(operation == intent.operation_id and head.module_id == _WORKSPACE
                         and head.before.inventory == head.after)

            def inspect(staged):
                states.append(_evidence_state(staged, RUN_PREFIX + body["reference"], expected))

            recovery_snapshots._publish_or_verify_record_generation(
                catalog, intent, head.after, locked[5], stage_name=proof["stage"], pin=proof["generation_digest"],
                require_published=True, historical_parent=True, verify_staged=inspect,
            )
            checkpoint = head.before
    _require(len(states) == len(changes) and len(set(states)) == 1)
    if live:
        _require(_non_database_state(workspace) == states[0][1])
    return body["parent"]
