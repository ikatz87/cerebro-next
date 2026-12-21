"""Declarative activation with real REC-3 intent, capture and publication."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
from uuid import uuid4

import pytest

from cerebro import recovery_retention, recovery_snapshots, recovery_storage, workspace_recovery
from cerebro.application.definitions import record_publication, record_recovery
from cerebro.application.definitions.record_inventory import open_record_inventory
from cerebro.application.definitions.record_pilot import Confirmation, PilotAuthority
from cerebro.application.operations import ContractAccess, OperationRegistry
from cerebro.core import modules, profiles
from cerebro.core.graph.registry import synchronize
from cerebro.module_sdk import ModuleError
from cerebro.modules.notes import storage as notes_storage
from cerebro.mutation import before_change, mutation_scope, reestablish_protection
from cerebro.recovery_storage import RecoveryStorage, RecoveryStorageError, WorkspaceRecovery
from cerebro.workspace_recovery import RecoveryError


CARS = "demo.cars"
FIXTURE = Path(__file__).parent / "fixtures" / "definitions" / "record-pilot" / "cars-r1.json"
RIGHTS = {"definition.read", "definition.edit", "definition.activate", "effect.write"}


@pytest.fixture
def registered(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    monkeypatch.setenv("HOME", str(home))
    for key in ("CONFIG", "STATE", "DATA", "CACHE"):
        monkeypatch.setenv(f"XDG_{key}_HOME", str(home / key.lower()))
    workspace = tmp_path / "workspace"
    workspace.mkdir(mode=0o700)
    identity = profiles.register_profile(workspace)["profile_id"]
    return workspace, identity, RecoveryStorage()


def _authority(identity, payload):
    approval = Confirmation(identity, CARS, "definition.activate", None, sha256(payload).hexdigest())
    return PilotAuthority(identity, ContractAccess("internal", lambda scope, right: scope == CARS and right in RIGHTS),
                          lambda request: request == approval)


def _activate(storage, identity, payload=None, authority=None):
    payload = FIXTURE.read_bytes() if payload is None else payload
    if authority is None:
        authority = _authority(identity, payload)
    return record_recovery._activate_record_publication(storage, identity, CARS, payload,
                                                        expected=None, authority=authority)


def _paths(registered):
    workspace, identity, storage = registered
    catalog = storage.root / identity
    return catalog, catalog / "record-journal", workspace / ".cerebro" / "declarative-records"


def _assert_ordinary_blocked(registered):
    workspace, identity, storage = registered
    for action in (recovery_snapshots.snapshot, reestablish_protection):
        with pytest.raises(RecoveryStorageError) as failure:
            action(workspace, storage=storage)
        assert failure.value.code == "declarative_publication_pending"
    with mutation_scope(workspace, storage=storage), pytest.raises(RecoveryStorageError) as failure:
        before_change()
    assert failure.value.code == "declarative_publication_pending"
    with storage.workspace(identity) as catalog, pytest.raises(RecoveryStorageError) as failure:
        catalog.complete(None)
    assert failure.value.code == "declarative_publication_pending"


def test_bound_publication_survives_exit_and_proposal_removal(registered, tmp_path, monkeypatch):
    _, identity, storage = registered
    catalog, journal, reserved = _paths(registered)
    generations = recovery_snapshots.generations(identity, storage=storage)
    record_recovery._initialize_record_checkpoint(storage, identity, approved=True)
    checkpoint = (catalog / "record-checkpoint.json").read_bytes()
    proposal = tmp_path / "proposal.json"
    proposal.write_bytes(FIXTURE.read_bytes())
    pid = os.fork()
    if pid == 0:
        try:
            def exit_before_canonical(*_):
                os._exit(71)

            record_publication.RecordPublication._publication_directory = exit_before_canonical
            _activate(storage, identity, proposal.read_bytes())
        except BaseException:
            os._exit(72)
        os._exit(73)
    _, state = os.waitpid(pid, 0)
    assert os.waitstatus_to_exitcode(state) == 71
    assert not reserved.exists()
    proposal.rename(tmp_path / "withdrawn.json")
    assert not proposal.exists()
    head = (journal / "transition.json").read_bytes()
    transition = json.loads(head)
    pending_file = catalog / "pending.json"
    pending_bytes = pending_file.read_bytes()
    completion = (catalog / "completion.json").read_bytes()
    with RecoveryStorage().workspace(identity) as locked:
        pending = locked.pending()
        assert pending.phase == "prepared"
        assert pending.operation_id == transition["operation_id"]
        assert pending.generation_id == transition["generation_id"]
        assert pending.transition_digest == sha256(head).hexdigest()
        assert pending.checkpoint_digest == sha256(checkpoint).hexdigest()
    assert recovery_retention.status(identity, storage=storage)["pending"] == {
        "kind": "record_publication", "phase": "prepared",
    }
    _assert_ordinary_blocked(registered)

    def unexpected_replay(*_, **__):
        pytest.fail("resume replayed activation")

    monkeypatch.setattr(record_publication.RecordPilot, "activate", unexpected_replay)
    first = None
    for _ in range(2):
        assert record_recovery._resume_record_publication(RecoveryStorage(), identity) == "awaiting_verified_generation"
        members = list(reserved.iterdir())
        assert len(members) == 1
        image = members[0].read_bytes(), members[0].stat().st_ino
        if first is None:
            first = image
        assert image == first
        assert sha256(image[0]).hexdigest() == transition["after"]["databases"][0]["database_digest"]
        assert len(list(journal.glob("*.transition.json"))) == 1
        assert (journal / "transition.json").read_bytes() == head
        assert pending_file.read_bytes() == pending_bytes
        assert (catalog / "completion.json").read_bytes() == completion
        assert (catalog / "record-checkpoint.json").read_bytes() == checkpoint
    _assert_ordinary_blocked(registered)
    assert recovery_snapshots.generations(identity, storage=storage) == generations


def test_initialization_needs_approval_and_refuses_traces_or_wrong_binding(registered, monkeypatch):
    workspace, identity, storage = registered
    catalog, journal, reserved = _paths(registered)
    before = set(catalog.iterdir())
    with pytest.raises(RecoveryStorageError, match="explicit approval"):
        record_recovery._initialize_record_checkpoint(storage, identity)
    with pytest.raises(RecoveryStorageError, match="missing or inconsistent"):
        record_recovery._resume_record_publication(storage, identity)
    with pytest.raises(FileNotFoundError):
        record_recovery._initialize_record_checkpoint(storage, str(uuid4()), approved=True)
    with monkeypatch.context() as patch:
        patch.setattr(record_recovery, "_mount_id", lambda fd: int(os.path.samestat(os.fstat(fd), workspace.stat())))
        with pytest.raises(RecoveryStorageError, match="share the workspace mount"):
            record_recovery._initialize_record_checkpoint(storage, identity, approved=True)
    assert set(catalog.iterdir()) == before
    reserved.mkdir(mode=0o700)
    with pytest.raises(RecoveryError, match="trusted Recovery inventory"):
        record_recovery._initialize_record_checkpoint(storage, identity, approved=True)
    reserved.rename(workspace / "synthetic-trace")
    profile = workspace / ".cerebro" / "profile.json"
    registration = profile.read_bytes()
    profile.write_text(json.dumps({**json.loads(registration), "profile_id": str(uuid4())}))
    with pytest.raises(RecoveryStorageError, match="missing or inconsistent"):
        record_recovery._initialize_record_checkpoint(storage, identity, approved=True)
    profile.write_bytes(registration)
    assert set(catalog.iterdir()) == before
    record_recovery._initialize_record_checkpoint(storage, identity, approved=True)
    journal.rename(catalog / "displaced-journal")
    journal.mkdir(mode=0o700)
    with pytest.raises(RecoveryStorageError, match="missing or inconsistent"):
        _activate(storage, identity)


def test_before_binding_denial_and_interruption_leave_no_intent(registered, monkeypatch):
    _, identity, storage = registered
    _, journal, reserved = _paths(registered)
    record_recovery._initialize_record_checkpoint(storage, identity, approved=True)
    payload = FIXTURE.read_bytes()
    authority = _authority(identity, payload)
    for denied, code in (
        (replace(authority, confirms=lambda _: False), "confirmation_required"),
        (replace(authority, profile_id=str(uuid4())), "operation_unavailable"),
        (replace(authority, access=ContractAccess("internal", lambda *_: False)), "operation_unavailable"),
    ):
        with pytest.raises(ModuleError) as failure:
            _activate(storage, identity, payload, denied)
        assert failure.value.code == code

    def stop_before_binding(*_):
        assert recovery_storage._ACTIVE.get() == (identity,)
        assert profiles._ACTIVE_WORKSPACE_LOCKS.get()
        raise RuntimeError("before binding")

    with monkeypatch.context() as patch:
        patch.setattr(WorkspaceRecovery, "begin", stop_before_binding)
        with pytest.raises(RuntimeError, match="before binding"):
            _activate(storage, identity, payload, authority)
    with storage.workspace(identity) as catalog:
        assert catalog.pending() is None
    assert not list(journal.iterdir())
    assert not reserved.exists()
    assert _activate(storage, identity, payload, authority) == "awaiting_verified_generation"


@pytest.mark.parametrize("damage", [
    "before_head", "missing_pending", "changed_pending", "missing_checkpoint", "changed_checkpoint",
    "missing_head", "changed_parent", "missing_image",
])
def test_incomplete_or_damaged_evidence_cannot_resume(registered, monkeypatch, damage):
    _, identity, storage = registered
    catalog, journal, reserved = _paths(registered)
    record_recovery._initialize_record_checkpoint(storage, identity, approved=True)

    def stop(*_, **__):
        raise RuntimeError("synthetic interruption")

    with monkeypatch.context() as patch:
        if damage == "before_head":
            write_file = record_publication.modules._write_file

            def stop_at_image(fd, name, content):
                if name.endswith(".new.sqlite3"):
                    stop()
                return write_file(fd, name, content)

            patch.setattr(record_publication.modules, "_write_file", stop_at_image)
        else:
            patch.setattr(record_publication.RecordPublication, "_publication_directory", stop)
        with pytest.raises(RuntimeError, match="synthetic interruption"):
            _activate(storage, identity)
    pending = catalog / "pending.json"
    checkpoint = catalog / "record-checkpoint.json"
    head = journal / "transition.json"
    if damage == "missing_pending":
        pending.rename(catalog / "displaced-pending")
    elif damage == "changed_pending":
        pending.write_text(json.dumps({**json.loads(pending.read_bytes()), "transition_digest": "0" * 64}))
    elif damage == "missing_checkpoint":
        checkpoint.rename(catalog / "displaced-checkpoint")
    elif damage == "changed_checkpoint":
        checkpoint.write_bytes(checkpoint.read_bytes() + b" ")
    elif damage == "missing_head":
        head.rename(journal / "displaced-head")
    elif damage == "changed_parent":
        transition = record_publication._parse(head.read_bytes())
        changed = replace(transition, before=replace(transition.before, transition_digest="0" * 64)).payload()
        head.write_bytes(changed)
        (journal / f"{transition.generation_id}.transition.json").write_bytes(changed)
    elif damage == "missing_image":
        next(journal.glob("*.new.sqlite3")).rename(journal / "displaced-image")
    before = {path: path.read_bytes() for path in [*catalog.glob("*.json"), *journal.iterdir()]}
    with pytest.raises((RecoveryStorageError, ModuleError)):
        record_recovery._resume_record_publication(RecoveryStorage(), identity)
    _assert_ordinary_blocked(registered)
    assert not reserved.exists()
    assert {path: path.read_bytes() for path in before} == before


def test_publication_excludes_a_second_session(registered, monkeypatch):
    _, identity, storage = registered
    record_recovery._initialize_record_checkpoint(storage, identity, approved=True)
    monkeypatch.setattr(recovery_storage, "_LOCK_TIMEOUT", 0)
    monkeypatch.setattr(profiles, "_WORKSPACE_LOCK_TIMEOUT", 0)
    payload = FIXTURE.read_bytes()
    authority = _authority(identity, payload)

    def competing_workspace_lock():
        with profiles._workspace_directory(registered[0]):
            pytest.fail("acquired the workspace lock during publication")

    def confirm(approval):
        with ThreadPoolExecutor(max_workers=2) as pool:
            competing = pool.submit(record_recovery._resume_record_publication, RecoveryStorage(), identity)
            workspace_lock = pool.submit(competing_workspace_lock)
            with pytest.raises(RecoveryStorageError) as uuid_failure:
                competing.result(timeout=5)
            with pytest.raises(profiles.ProfileError) as workspace_failure:
                workspace_lock.result(timeout=5)
        assert uuid_failure.value.code == "recovery_busy"
        assert workspace_failure.value.code == "workspace_busy"
        return authority.confirms(approval)

    assert _activate(storage, identity, payload, replace(authority, confirms=confirm)) == "awaiting_verified_generation"


def _seed_notes(workspace, identity):
    """Materialize a pre-existing synthetic Notes workspace without an installer."""
    descriptor = modules._descriptor("notes")
    receipt_dir = workspace / ".cerebro/modules/notes"
    receipt_dir.parent.mkdir(mode=0o700)
    receipt_dir.mkdir(mode=0o700)
    code = b"# Synthetic historical module file\n"
    receipt = {
        **descriptor, "root": str(workspace), "profile_id": identity,
        "skills_dir": str(workspace / "skills"), "module_hash": sha256(code).hexdigest(),
        "skill_hash": sha256(b"").hexdigest(), "state": "installed",
    }
    for name, content in (("module.json", json.dumps(receipt).encode()), (descriptor["module_path"], code)):
        path = receipt_dir / name
        path.touch(mode=0o600, exist_ok=False)
        path.write_bytes(content)
    path = workspace / ".cerebro/notes/notes.sqlite3"
    path.parent.mkdir(mode=0o700)
    path.touch(mode=0o600, exist_ok=False)
    stamp = "2026-01-01T00:00:00.000000Z"
    note_id = str(uuid4())
    with closing(sqlite3.connect(path)) as db, db:
        for statement in notes_storage.SCHEMA.values():
            db.execute(statement)
        db.execute(f"PRAGMA user_version={notes_storage.SCHEMA_VERSION}")
        db.execute("INSERT INTO notes_metadata VALUES (1, ?, ?, ?, ?)",
                   (str(uuid4()), identity, str(workspace), os.getuid()))
        db.execute("INSERT INTO notes VALUES (?, 'Synthetic', 'Original', NULL, '[]', 0, ?, ?, NULL)",
                   (note_id, stamp, stamp))
    synchronize(workspace, modules._registration("notes").adapter)
    with notes_storage.database(workspace, write=True) as db:
        db.execute("UPDATE notes SET content=?, updated_at=? WHERE id=?",
                   ("Undelivered", "2026-01-02T00:00:00.000000Z", note_id))
    return note_id


def _complete(identity):
    return record_recovery._complete_record_publication(RecoveryStorage(), identity)


def _database_dump(path):
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro&immutable=1", uri=True)) as db:
        return list(db.iterdump())


def test_complete_generation_protects_all_members_and_reloads(registered, tmp_path):
    workspace, identity, storage = registered
    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    other_id = profiles.register_profile(other)["profile_id"]
    other_generations = recovery_snapshots.generations(other_id, storage=storage)
    other_profile = (other / ".cerebro/profile.json").read_bytes()
    note_id = _seed_notes(workspace, identity)
    before = recovery_snapshots.generations(identity, storage=storage)
    record_recovery._initialize_record_checkpoint(storage, identity, approved=True)
    proposal = tmp_path / "proposal.json"
    proposal.write_bytes(FIXTURE.read_bytes())
    assert _activate(storage, identity, proposal.read_bytes()) == "awaiting_verified_generation"
    proposal.rename(tmp_path / "withdrawn.json")
    catalog, journal, reserved = _paths(registered)
    intent = json.loads((catalog / "pending.json").read_bytes())
    checkpoint = _complete(identity)
    assert _complete(identity) == checkpoint
    assert checkpoint.transition_digest == sha256((journal / "transition.json").read_bytes()).hexdigest()
    entry, = checkpoint.inventory.databases
    assert entry.revision_digests == (sha256(FIXTURE.read_bytes()).hexdigest(),)
    assert json.loads((catalog / "completion.json").read_bytes()) == intent
    persisted = json.loads((catalog / "record-checkpoint.json").read_bytes())
    assert persisted["databases"][0]["database_digest"] == entry.database_digest
    assert persisted["generation_proof_digest"] == sha256((catalog / "record-generation.json").read_bytes()).hexdigest()
    with storage.workspace(identity) as locked:
        assert locked.pending() is None
    generations = recovery_snapshots.generations(identity, storage=storage)
    current, *prior = generations["valid"]
    assert prior == before["valid"]
    assert generations["invalid"] == before["invalid"]
    assert current["manifest"]["generation_id"] == intent["generation_id"]
    assert current["state"]["covered_intent"] == intent
    assert current["state"]["databases"]["notes"]["pending_outbox"] == {"graph_outbox": 1}
    extracted = tmp_path / "extracted"
    extracted.mkdir(mode=0o700)
    staged, digest = workspace_recovery._stage_backup(catalog / "generations" / intent["generation_id"], extracted)
    assert digest == current["manifest"]["archive_sha256"]
    expected = {
        Path(".cerebro/notes/notes.sqlite3"), Path(".cerebro/graph.sqlite3"),
        (reserved / entry.filename).relative_to(workspace),
    }
    assert {path.relative_to(staged) for path in staged.rglob("*.sqlite3")} == expected
    for path in expected:
        assert _database_dump(staged / path) == _database_dump(workspace / path)
    assert sha256((staged / (reserved.relative_to(workspace) / entry.filename)).read_bytes()).hexdigest() == (
        entry.database_digest
    )
    with closing(sqlite3.connect(staged / ".cerebro/graph.sqlite3")) as db:
        assert db.execute("SELECT entity_uid FROM graph_nodes WHERE owner_module='notes'").fetchall() == [(note_id,)]
    authority = PilotAuthority(identity, ContractAccess("internal", lambda scope, right: scope == CARS and right in {
        "definition.read", "definition.use", "effect.read",
    }), lambda _: False)
    with open_record_inventory(_complete(identity).inventory, OperationRegistry()) as view:
        assert view.active_revision(CARS, authority=authority) == 1
        with pytest.raises(ModuleError):
            view.active_revision(CARS, authority=replace(authority, profile_id=other_id))
    assert recovery_snapshots.generations(other_id, storage=storage) == other_generations
    assert (other / ".cerebro/profile.json").read_bytes() == other_profile
    _assert_ordinary_blocked(registered)
    with pytest.raises(RecoveryStorageError, match="Declarative publication"):
        recovery_snapshots.restore(identity, generation_id=intent["generation_id"], offline=True, yes=True, storage=storage)


@pytest.mark.parametrize("boundary", ["stage", "seal", "generation", "checkpoint", "completion"])
def test_complete_recovers_real_process_exit(registered, monkeypatch, boundary):
    _, identity, storage = registered
    catalog, journal, reserved = _paths(registered)
    record_recovery._initialize_record_checkpoint(storage, identity, approved=True)
    _activate(storage, identity)
    intent = (catalog / "pending.json").read_bytes()
    generation = catalog / "generations" / json.loads(intent)["generation_id"]
    prior = set(generation.parent.iterdir())
    old_checkpoint = (catalog / "record-checkpoint.json").read_bytes()
    image, = reserved.iterdir()
    before = image.stat().st_ino, image.read_bytes()
    head = (journal / "transition.json").read_bytes()
    pid = os.fork()
    if pid == 0:
        try:
            publish = modules._publish_file
            rename = workspace_recovery._rename_new
            stop_file = {
                "stage": recovery_snapshots.METADATA_SUMS, "seal": "record-generation.json",
                "checkpoint": "record-checkpoint.json", "completion": "completion.json",
            }.get(boundary)

            def interrupt_file(fd, name, content, **options):
                publish(fd, name, content, **options)
                if name == stop_file:
                    os._exit(71)

            def interrupt_rename(source, destination):
                rename(source, destination)
                if boundary == "generation":
                    os._exit(71)

            modules._publish_file = interrupt_file
            workspace_recovery._rename_new = interrupt_rename
            _complete(identity)
        except BaseException:
            os._exit(72)
        os._exit(73)
    _, status = os.waitpid(pid, 0)
    assert os.waitstatus_to_exitcode(status) == 71
    assert generation.exists() == (boundary in {"generation", "checkpoint", "completion"})
    assert ((catalog / "record-checkpoint.json").read_bytes() == old_checkpoint) == (
        boundary in {"stage", "seal", "generation"}
    )
    with storage.workspace(identity) as locked:
        assert (locked.pending() is None) == (boundary == "completion")
    if generation.exists():
        generation_inode = generation.stat().st_ino
    else:
        generation_inode = None

    def unexpected_replay(*_, **__):
        pytest.fail("activation was replayed")

    monkeypatch.setattr(record_publication.RecordPilot, "activate", unexpected_replay)
    checkpoint = _complete(identity)
    assert _complete(identity) == checkpoint
    assert (image.stat().st_ino, image.read_bytes()) == before
    assert (journal / "transition.json").read_bytes() == head
    assert (catalog / "pending.json").read_bytes() == (catalog / "completion.json").read_bytes() == intent
    if generation_inode is not None:
        assert generation.stat().st_ino == generation_inode
    assert set(generation.parent.iterdir()) == prior | {generation}


def test_complete_republishes_missing_image_from_bound_journal_before_seal(registered, monkeypatch):
    workspace, identity, storage = registered
    catalog, journal, reserved = _paths(registered)
    record_recovery._initialize_record_checkpoint(storage, identity, approved=True)
    assert _activate(storage, identity) == "awaiting_verified_generation"
    image, = reserved.iterdir()
    displaced = workspace / "displaced-image"
    image.rename(displaced)
    assert not (catalog / "record-generation.json").exists()
    head = (journal / "transition.json").read_bytes()
    pending = (catalog / "pending.json").read_bytes()
    generation = catalog / "generations" / json.loads(pending)["generation_id"]
    prior = set(generation.parent.iterdir())
    assert generation not in prior

    def unexpected_replay(*_, **__):
        pytest.fail("activation was replayed")

    monkeypatch.setattr(record_publication.RecordPilot, "activate", unexpected_replay)
    checkpoint = _complete(identity)
    entry, = checkpoint.inventory.databases
    assert checkpoint.transition_digest == sha256(head).hexdigest()
    assert image.read_bytes() == displaced.read_bytes()
    assert sha256(image.read_bytes()).hexdigest() == entry.database_digest
    assert (journal / "transition.json").read_bytes() == head
    assert (catalog / "pending.json").read_bytes() == (catalog / "completion.json").read_bytes() == pending
    assert set(generation.parent.iterdir()) == prior | {generation}
    assert _complete(identity) == checkpoint
    _assert_ordinary_blocked(registered)


@pytest.mark.parametrize("boundary", ["seal", "checkpoint"])
def test_complete_fails_closed_on_missing_image_after_durable_boundary(registered, monkeypatch, boundary):
    workspace, identity, storage = registered
    catalog, journal, reserved = _paths(registered)
    record_recovery._initialize_record_checkpoint(storage, identity, approved=True)
    assert _activate(storage, identity) == "awaiting_verified_generation"
    publish = modules._publish_file
    boundary_file = "record-generation.json" if boundary == "seal" else "record-checkpoint.json"
    parent_checkpoint = (catalog / "record-checkpoint.json").read_bytes()

    def stop_after_boundary(fd, name, content, **options):
        publish(fd, name, content, **options)
        if name == boundary_file:
            raise RuntimeError("after durable boundary")

    with monkeypatch.context() as patch:
        patch.setattr(modules, "_publish_file", stop_after_boundary)
        with pytest.raises(RuntimeError, match="after durable boundary"):
            _complete(identity)

    with storage.workspace(identity) as locked:
        pending = locked.pending()
        assert pending.kind == "record_publication"
    proof = json.loads((catalog / "record-generation.json").read_bytes())
    package = catalog / "staging" / proof["stage"] / "package"
    generation = catalog / "generations" / pending.generation_id
    assert package.is_dir() == (boundary == "seal")
    assert generation.is_dir() == (boundary == "checkpoint")
    assert ((catalog / "record-checkpoint.json").read_bytes() == parent_checkpoint) == (boundary == "seal")
    evidence = [catalog / name for name in (
        "pending.json", "completion.json", "record-checkpoint.json", "record-generation.json",
    )] + list(journal.iterdir())
    saved = {path: path.read_bytes() for path in evidence}
    image, = reserved.iterdir()
    displaced = workspace / "displaced-image"
    image.rename(displaced)
    contents = displaced.read_bytes()
    prior = set(generation.parent.iterdir())
    for _ in range(2):
        with pytest.raises((RecoveryStorageError, ModuleError)):
            _complete(identity)
        assert not image.exists()
        assert displaced.read_bytes() == contents
        assert set(generation.parent.iterdir()) == prior
        assert {path: path.read_bytes() for path in evidence} == saved
        with storage.workspace(identity) as locked:
            assert locked.pending() == pending
    _assert_ordinary_blocked(registered)


@pytest.mark.parametrize("damage", ["wrong_image", "foreign_intent", "stale_completion",
                                    "truncated_generation", "rehashed_generation", "missing_proof"])
def test_complete_fails_closed_on_inconsistent_evidence(registered, monkeypatch, damage):
    _, identity, storage = registered
    catalog, _, reserved = _paths(registered)
    record_recovery._initialize_record_checkpoint(storage, identity, approved=True)
    _activate(storage, identity)
    checkpoint = catalog / "record-checkpoint.json"
    saved = checkpoint.read_bytes()
    pending = catalog / "pending.json"
    proof = catalog / "record-generation.json"
    image, = reserved.iterdir()
    generation = catalog / "generations" / json.loads(pending.read_bytes())["generation_id"]
    if damage == "wrong_image":
        image.write_bytes(image.read_bytes() + b"changed")
    elif damage == "foreign_intent":
        pending.write_bytes(recovery_storage._json({**json.loads(pending.read_bytes()), "workspace_id": str(uuid4())}))
    elif damage == "stale_completion":
        stale = {**json.loads(pending.read_bytes()), "operation_id": str(uuid4())}
        (catalog / "completion.json").write_bytes(recovery_storage._json(stale))
    else:
        publish = modules._publish_file

        def stop_before_checkpoint(fd, name, content, **options):
            if name == "record-checkpoint.json":
                raise RuntimeError("before checkpoint")
            return publish(fd, name, content, **options)

        with monkeypatch.context() as patch:
            patch.setattr(modules, "_publish_file", stop_before_checkpoint)
            with pytest.raises(RuntimeError, match="before checkpoint"):
                _complete(identity)
        if damage == "truncated_generation":
            with (generation / "workspace.tar").open("r+b") as archive:
                archive.truncate(512)
        elif damage == "rehashed_generation":
            state_path = generation / recovery_snapshots.STATE
            state = json.loads(state_path.read_bytes())
            state_path.write_bytes(recovery_storage._json({**state, "capture_seconds": 0}))
            sums = generation / recovery_snapshots.METADATA_SUMS
            sums.write_bytes(recovery_storage._json({
                **json.loads(sums.read_bytes()), recovery_snapshots.STATE: sha256(state_path.read_bytes()).hexdigest(),
            }))
            assert recovery_snapshots.generations(identity, storage=storage)["valid"][0]["state"]["capture_seconds"] == 0
        else:
            proof.rename(catalog / "displaced-proof")
    completion = (catalog / "completion.json").read_bytes()
    evidence = pending.read_bytes()
    for _ in range(2):
        with pytest.raises((RecoveryStorageError, ModuleError)):
            _complete(identity)
    assert checkpoint.read_bytes() == saved
    assert (catalog / "completion.json").read_bytes() == completion
    assert pending.read_bytes() == evidence
    _assert_ordinary_blocked(registered)


def test_incomplete_builtin_database_blocks_new_generation(registered):
    workspace, identity, storage = registered
    _seed_notes(workspace, identity)
    prior = recovery_snapshots.generations(identity, storage=storage)
    record_recovery._initialize_record_checkpoint(storage, identity, approved=True)
    _activate(storage, identity)
    catalog, _, _ = _paths(registered)
    database = workspace / ".cerebro/notes/notes.sqlite3"
    database.rename(workspace / "displaced-notes.sqlite3")
    with pytest.raises(RecoveryError, match="requires complete built-in Recovery state"):
        _complete(identity)
    assert not (catalog / "record-generation.json").exists()
    assert recovery_snapshots.generations(identity, storage=storage) == prior
    with storage.workspace(identity) as locked:
        assert locked.pending().kind == "record_publication"


def test_completed_intent_cannot_resolve_a_different_operation(registered):
    _, identity, storage = registered
    record_recovery._initialize_record_checkpoint(storage, identity, approved=True)
    _activate(storage, identity)
    _complete(identity)
    catalog, _, _ = _paths(registered)
    completion = catalog / "completion.json"
    completed = completion.read_bytes()
    pending = catalog / "pending.json"
    newer = {**json.loads(completed), "operation_id": str(uuid4())}
    pending.write_bytes(recovery_storage._json(newer))
    with storage.workspace(identity) as locked:
        assert locked.pending().operation_id == newer["operation_id"]
    with pytest.raises(RecoveryStorageError, match="missing or inconsistent"):
        _complete(identity)
    assert completion.read_bytes() == completed
    assert json.loads(pending.read_bytes()) == newer
    _assert_ordinary_blocked(registered)
