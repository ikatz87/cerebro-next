"""Declarative activation with real REC-3 intent, capture and publication."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from uuid import uuid4

import pytest

from cerebro import recovery_retention, recovery_snapshots, recovery_storage, workspace_recovery
from cerebro.application.definitions import record_graph, record_publication, record_recovery, record_restore
from cerebro.application.definitions.record_host import RecordHost
from cerebro.application.definitions.record_inventory import open_record_inventory
from cerebro.application.definitions.record_pilot import Confirmation, ModuleAvailabilityConfirmation, PilotAuthority
from cerebro.application.operations import ContractAccess, OperationRegistry
from cerebro.core import modules, profiles
from cerebro.core.access import invocation_scope
from cerebro.core.graph.registry import get_node, synchronize
from cerebro.core.graph.relationships import create_relationship
from cerebro.core.graph.storage import read_status
from cerebro.module_sdk import ModuleError
from cerebro.modules.notes import storage as notes_storage
from cerebro.modules.notes.queries import get_note
from cerebro.mutation import _fingerprint, before_change, mutation_scope, reestablish_protection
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


def _assert_completion_blocked(registered):
    _, identity, storage = registered
    with storage.workspace(identity) as catalog, pytest.raises(RecoveryStorageError) as failure:
        catalog.complete(None)
    assert failure.value.code == "declarative_publication_pending"


def _assert_ordinary_blocked(registered, *, can_reprotect=False, damaged_intent=False):
    workspace, identity, storage = registered
    catalog = storage.root / identity
    before = _fingerprint(workspace), _fingerprint(catalog)
    expected = "recovery_initialization_failed" if damaged_intent else "declarative_publication_pending"
    with pytest.raises(RecoveryStorageError) as failure:
        recovery_snapshots.snapshot(workspace, storage=storage)
    assert failure.value.code == expected
    with mutation_scope(workspace, storage=storage), pytest.raises(RecoveryStorageError) as failure:
        before_change()
    assert failure.value.code == expected
    _assert_completion_blocked(registered)
    if not can_reprotect:
        with pytest.raises((RecoveryStorageError, ModuleError, RecoveryError)):
            reestablish_protection(workspace, storage=storage)
    assert (_fingerprint(workspace), _fingerprint(catalog)) == before


def _assert_shared_ready(registered):
    workspace, identity, storage = registered
    _assert_completion_blocked(registered)
    before = recovery_snapshots.generations(identity, storage=storage)["valid"]
    with mutation_scope(workspace, storage=storage):
        before_change()
    assert recovery_snapshots.generations(identity, storage=storage)["valid"] == before
    for action in (recovery_snapshots.snapshot, reestablish_protection):
        parent = _settled_generation(registered)
        result = action(workspace, storage=storage)
        after = recovery_snapshots.generations(identity, storage=storage)["valid"]
        assert after[1:] == before
        assert after[0]["manifest"]["generation_id"] == result["generation_id"]
        assert after[0]["manifest"]["parent_generation"] == parent
        assert after[0]["state"]["record_inventory"] == before[0]["state"]["record_inventory"]
        assert after[0]["state"]["covered_intent"]["generation_id"] == result["generation_id"]
        before = after
    _assert_completion_blocked(registered)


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
    _assert_ordinary_blocked(registered, can_reprotect=True)
    assert recovery_snapshots.generations(identity, storage=storage) == generations
    protected = reestablish_protection(registered[0], storage=storage)
    assert protected["generation_id"] == transition["generation_id"]
    assert protected["operation_id"] == transition["operation_id"]
    assert (members[0].read_bytes(), members[0].stat().st_ino) == first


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
    _assert_ordinary_blocked(registered, damaged_intent=damage in {"missing_pending", "changed_pending"})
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


def _seed_notes(workspace, identity, *, linked=False):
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
        if linked:
            db.execute("INSERT INTO notes VALUES (?, 'Linked', 'Original', NULL, '[]', 0, ?, ?, NULL)",
                       (str(uuid4()), stamp, stamp))
    synchronize(workspace, modules._registration("notes").adapter)
    if linked:
        graph_path = workspace / ".cerebro/graph.sqlite3"
        with closing(sqlite3.connect(f"{graph_path.as_uri()}?mode=ro&immutable=1", uri=True)) as db:
            endpoints = db.execute("SELECT node_id FROM graph_nodes WHERE owner_module='notes'").fetchall()
        assert len(endpoints) == 2
        create_relationship(workspace, endpoints[0][0], endpoints[1][0], "RELATED_TO", available_modules={"notes"})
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
    with record_recovery._read_record_publication(storage, identity) as view:
        assert view.active_revision(CARS, authority=authority) == 1
        with pytest.raises(ModuleError):
            view.active_revision(CARS, authority=replace(authority, profile_id=other_id))
    assert recovery_snapshots.generations(other_id, storage=storage) == other_generations
    assert (other / ".cerebro/profile.json").read_bytes() == other_profile
    _assert_shared_ready(registered)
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
    _assert_shared_ready(registered)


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
    _assert_ordinary_blocked(registered, damaged_intent=damage == "foreign_intent")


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


APIARY = "demo.apiary"


def _internal_authority(identity, *, confirmation=None, revoked=None):
    def allows(scope, right):
        return scope in {CARS, APIARY, "declarative"} and (revoked is None or right not in revoked)

    return PilotAuthority(identity, ContractAccess("internal", allows), lambda request: request == confirmation)


def _protect_definition(identity, module, fixture, *, expected=None):
    payload = FIXTURE.with_name(fixture).read_bytes()
    approval = Confirmation(identity, module, "definition.activate", expected, sha256(payload).hexdigest())
    return record_recovery._activate_protected_record_definition(
        RecoveryStorage(), identity, module, payload, expected=expected,
        authority=_internal_authority(identity, confirmation=approval),
    )


def _write_record(identity, module, operation, inputs, request, *, revision=1, authority=None):
    return record_recovery._call_record_publication(
        RecoveryStorage(), identity, module, operation, inputs, revision=revision, request_id=request,
        authority=authority or _internal_authority(identity),
    )


def _verify_successor(registered, tmp_path, before, expected_modules, unaffected=None):
    workspace, identity, storage = registered
    catalog, journal, _ = _paths(registered)
    generations = recovery_snapshots.generations(identity, storage=storage)
    newest, *prior = generations["valid"]
    assert prior == before["valid"]
    assert generations["invalid"] == before["invalid"]
    intent = json.loads((catalog / "pending.json").read_bytes())
    assert intent == json.loads((catalog / "completion.json").read_bytes())
    assert newest["state"]["covered_intent"] == intent
    assert newest["manifest"]["generation_id"] == intent["generation_id"]
    transition = record_publication._parse((journal / "transition.json").read_bytes())
    if transition.before.transition_digest is not None:
        parent = catalog / f"record-parent-{transition.before.transition_digest}.json"
        assert sha256(parent.read_bytes()).hexdigest() == intent["checkpoint_digest"]
        previous = before["valid"][0]["state"]["covered_intent"]
        assert previous["transition_digest"] == transition.before.transition_digest
    checkpoint = _complete(identity)
    assert transition.checkpoint() == checkpoint
    assert {entry.module_id for entry in checkpoint.inventory.databases} == expected_modules
    if unaffected is not None:
        assert unaffected in checkpoint.inventory.databases

    extracted = tmp_path / intent["generation_id"]
    extracted.mkdir(mode=0o700)
    staged, archive = workspace_recovery._stage_backup(catalog / "generations" / intent["generation_id"], extracted)
    assert archive == newest["manifest"]["archive_sha256"]
    builtin = {Path(".cerebro/notes/notes.sqlite3"), Path(".cerebro/graph.sqlite3")}
    declarative = {Path(".cerebro/declarative-records") / entry.filename: entry.database_digest
                   for entry in checkpoint.inventory.databases}
    assert {path.relative_to(staged) for path in staged.rglob("*.sqlite3")} == builtin | declarative.keys()
    for path in builtin:
        assert _database_dump(staged / path) == _database_dump(workspace / path)
    for path, digest in declarative.items():
        assert sha256((staged / path).read_bytes()).hexdigest() == digest
    assert newest["state"]["databases"]["notes"]["pending_outbox"] == {"graph_outbox": 1}
    return generations, checkpoint


def _cars_storage_rows(path):
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro&immutable=1", uri=True)) as db:
        tables = ("identity", "definitions", "active", "records", "history", "outbox", "requests")
        columns = {name: db.execute(f"PRAGMA table_info({name})").fetchall() for name in tables}
        rows = {name: db.execute(f"SELECT * FROM {name} ORDER BY rowid").fetchall()
                for name in tables if name not in {"definitions", "active"}}
        return columns, rows, db.execute("SELECT name, sql FROM sqlite_schema ORDER BY name").fetchall()


def test_successive_generations_keep_two_modules_and_compatible_schema(registered, tmp_path):
    workspace, identity, storage = registered
    note_id = _seed_notes(workspace, identity, linked=True)
    graph_path = workspace / ".cerebro/graph.sqlite3"
    graph_rows = _database_dump(graph_path)
    with closing(sqlite3.connect(f"{graph_path.as_uri()}?mode=ro&immutable=1", uri=True)) as db:
        edges = db.execute("SELECT * FROM graph_relationships").fetchall()
        assert len(edges) == 1
    before = recovery_snapshots.generations(identity, storage=storage)
    record_recovery._initialize_record_checkpoint(storage, identity, approved=True)

    assert _protect_definition(identity, CARS, "cars-r1.json") == 1
    before, _ = _verify_successor(registered, tmp_path, before, {CARS})
    car = _write_record(identity, CARS, "record.create", {"fields": {"model": "Roadster"}}, "car")["record"]
    before, checkpoint = _verify_successor(registered, tmp_path, before, {CARS})
    car_entry, = checkpoint.inventory.databases

    assert _protect_definition(identity, APIARY, "apiary.json") == 1
    before, _ = _verify_successor(registered, tmp_path, before, {CARS, APIARY}, car_entry)
    hive = _write_record(identity, APIARY, "record.create", {
        "fields": {"label": "Hive 1", "inspection": "2026-12-21", "occupied": True, "honey_kg": None},
    }, "hive")["record"]
    before, checkpoint = _verify_successor(registered, tmp_path, before, {CARS, APIARY}, car_entry)
    apiary_entry = next(entry for entry in checkpoint.inventory.databases if entry.module_id == APIARY)

    updated = _write_record(identity, CARS, "record.update", {
        "ref": car["ref"], "version": 1, "fields": {"model": "Roadster S"},
    }, "update")["record"]
    assert updated["ref"] == car["ref"] and updated["version"] == 2
    before, _ = _verify_successor(registered, tmp_path, before, {CARS, APIARY}, apiary_entry)

    _, _, reserved = _paths(registered)
    car_path = reserved / car_entry.filename
    original_rows = _cars_storage_rows(car_path)
    authority = _internal_authority(identity)
    trash = {"ref": car["ref"], "version": 2}
    with record_recovery._read_record_publication(RecoveryStorage(), identity) as view:
        assert view.call(CARS, "record.read", {"ref": car["ref"]}, revision=1, authority=authority)["record"] == updated
    with pytest.raises(ModuleError) as failure:
        _write_record(identity, CARS, "record.delete", trash, "trash", authority=authority)
    assert failure.value.code == "operation_unavailable"
    assert _protect_definition(identity, CARS, "cars-r2.json", expected=1) == 2
    assert _cars_storage_rows(car_path) == original_rows
    assert _database_dump(graph_path) == graph_rows
    before, _ = _verify_successor(registered, tmp_path, before, {CARS, APIARY}, apiary_entry)

    with record_recovery._read_record_publication(RecoveryStorage(), identity) as view:
        assert view.active_revision(CARS, authority=authority) == 2
        assert view.call(CARS, "record.read", {"ref": car["ref"]}, revision=2, authority=authority)["record"] == updated
        assert view.call(CARS, "record.list", {}, revision=2, authority=authority)["items"] == [updated]
        assert view.call(CARS, "record.list", {"query": {"filter": {"eq": {"mileage": 0}}}},
                         revision=2, authority=authority)["items"] == []
        assert view.call(CARS, "record.search", {"query": {"text": "Roadster"}},
                         revision=2, authority=authority)["items"] == [updated]
        assert view.call(APIARY, "record.read", {"ref": hive["ref"]}, revision=1, authority=authority)["record"] == hive
    assert "mileage" not in updated["fields"]
    assert recovery_snapshots.generations(identity, storage=storage) == before

    with pytest.raises(ModuleError) as failure:
        _write_record(identity, CARS, "record.delete", trash, "trash", revision=2)
    assert failure.value.code == "confirmation_required"
    approval = Confirmation(identity, CARS, "record.delete", 2, car["ref"]["record_id"], 2)
    denied = _internal_authority(identity, confirmation=approval, revoked={"record.delete"})
    with pytest.raises(ModuleError) as failure:
        _write_record(identity, CARS, "record.delete", trash, "trash", revision=2, authority=denied)
    assert failure.value.code == "operation_unavailable"
    authority = _internal_authority(identity, confirmation=approval)
    assert _write_record(identity, CARS, "record.delete", trash, "trash", revision=2, authority=authority) == {
        "deleted": True,
    }
    after, _ = _verify_successor(registered, tmp_path, before, {CARS, APIARY}, apiary_entry)
    assert _write_record(identity, CARS, "record.delete", trash, "trash", revision=2, authority=authority) == {
        "deleted": True,
    }
    with record_recovery._read_record_publication(RecoveryStorage(), identity) as view:
        assert view.call(CARS, "record.list", {}, revision=2, authority=authority)["items"] == []
    with closing(sqlite3.connect(f"{graph_path.as_uri()}?mode=ro&immutable=1", uri=True)) as db:
        assert db.execute("SELECT entity_uid FROM graph_nodes WHERE entity_uid=?", (note_id,)).fetchall() == [(note_id,)]
        assert db.execute("SELECT * FROM graph_relationships").fetchall() == edges
    assert _database_dump(graph_path) == graph_rows
    assert recovery_snapshots.generations(identity, storage=storage) == after
    _assert_shared_ready(registered)


def test_succeeding_write_and_replay_require_current_rights(registered):
    _, identity, storage = registered
    record_recovery._initialize_record_checkpoint(storage, identity, approved=True)
    _protect_definition(identity, CARS, "cars-r1.json")
    fields = {"fields": {"model": "Roadster"}}
    response = _write_record(identity, CARS, "record.create", fields, "car")
    before = recovery_snapshots.generations(identity, storage=storage)
    assert _write_record(identity, CARS, "record.create", fields, "car") == response

    denied = _internal_authority(identity, revoked={"record.read"})
    foreign = _internal_authority(str(uuid4()))
    for authority, operation, arguments, request, error in (
        (denied, "record.create", fields, "car", "operation_unavailable"),
        (denied, "record.create", fields, "new", "operation_unavailable"),
        (foreign, "record.create", fields, "car", "operation_unavailable"),
        (None, "record.create", {"fields": {"model": "Other"}}, "car", "request_conflict"),
        (None, "record.replace", fields, "new", "operation_unavailable"),
    ):
        with pytest.raises(ModuleError) as failure:
            _write_record(identity, CARS, operation, arguments, request, authority=authority)
        assert failure.value.code == error
    assert recovery_snapshots.generations(identity, storage=storage) == before


@pytest.mark.parametrize("boundary", [
    "head", "image", "stage", "seal_prepare", "seal", "generation", "checkpoint", "completion",
    "missing_seal", "sealed_old_image", "stale_completion",
])
def test_next_record_write_recovers_real_exit(registered, monkeypatch, boundary):
    _, identity, storage = registered
    catalog, _, reserved = _paths(registered)
    record_recovery._initialize_record_checkpoint(storage, identity, approved=True)
    _protect_definition(identity, CARS, "cars-r1.json")
    prior = recovery_snapshots.generations(identity, storage=storage)
    image, = reserved.iterdir()
    original = image.read_bytes()
    fields = {"fields": {"model": "Roadster"}}
    pid = os.fork()
    if pid == 0:
        try:
            publish = modules._publish_file
            finish_image = record_publication.RecordPublication._finish
            rename = workspace_recovery._rename_new
            stop_file = {
                "head": "transition.json", "stage": recovery_snapshots.METADATA_SUMS,
                "checkpoint": "record-checkpoint.json", "completion": "completion.json",
            }.get(boundary)

            def interrupt_file(fd, name, content, **options):
                publish(fd, name, content, **options)
                if name == stop_file or (boundary == "seal_prepare" and name.startswith("record-open-")
                                         and "generation_digest" in json.loads(content)):
                    os._exit(71)

            replace_file = os.replace

            def interrupt_replace(source, destination, **options):
                replace_file(source, destination, **options)
                if (boundary in {"seal", "missing_seal", "sealed_old_image", "stale_completion"}
                        and str(destination).startswith("record-generation-")):
                    os._exit(71)

            def interrupt_image(*args):
                checkpoint = finish_image(*args)
                if boundary == "image":
                    os._exit(71)
                return checkpoint

            def interrupt_rename(source, destination):
                rename(source, destination)
                if boundary == "generation" and destination.parent.name != "declarative-records":
                    os._exit(71)

            modules._publish_file = interrupt_file
            os.replace = interrupt_replace
            record_publication.RecordPublication._finish = interrupt_image
            workspace_recovery._rename_new = interrupt_rename
            _write_record(identity, CARS, "record.create", fields, "car")
        except BaseException:
            os._exit(72)
        os._exit(73)
    _, status = os.waitpid(pid, 0)
    assert os.waitstatus_to_exitcode(status) == 71
    intent = json.loads((catalog / "pending.json").read_bytes())
    previous = prior["valid"][0]["state"]["covered_intent"]
    assert intent["generation_id"] != previous["generation_id"]
    assert json.loads((catalog / "completion.json").read_bytes()) == (
        intent if boundary == "completion" else previous
    )

    if boundary in {"missing_seal", "sealed_old_image", "stale_completion"}:
        if boundary == "missing_seal":
            (catalog / f"record-generation-{intent['transition_digest']}.json").rename(catalog / "displaced-seal")
        elif boundary == "sealed_old_image":
            image.write_bytes(original)
        else:
            (catalog / "completion.json").write_bytes(
                recovery_storage._json({**previous, "operation_id": str(uuid4())}),
            )
        canonical = image.read_bytes()
        with pytest.raises((RecoveryStorageError, ModuleError)):
            _complete(identity)
        assert image.read_bytes() == canonical
        assert recovery_snapshots.generations(identity, storage=storage) == prior
        return

    def unexpected_call(*_, **__):
        pytest.fail("continuation replayed the D1 request")

    with monkeypatch.context() as patch:
        patch.setattr(record_publication.RecordPilot, "call", unexpected_call)
        checkpoint = _complete(identity)
        assert _complete(identity) == checkpoint
    generation = recovery_snapshots.generations(identity, storage=storage)
    assert generation["valid"][1:] == prior["valid"]
    assert generation["valid"][0]["state"]["covered_intent"] == intent
    image, = reserved.iterdir()
    with closing(sqlite3.connect(f"{image.as_uri()}?mode=ro&immutable=1", uri=True)) as db:
        for table in ("records", "history", "requests", "outbox"):
            assert db.execute(f"SELECT count(*) FROM {table}").fetchone() == (1,)
    assert _write_record(identity, CARS, "record.create", fields, "car")["record"]["version"] == 1
    assert recovery_snapshots.generations(identity, storage=storage) == generation


@pytest.mark.parametrize("damage", ["missing", "extra", "foreign", "parent", "proof", "path"])
def test_next_write_blocks_inconsistent_settled_evidence(registered, monkeypatch, damage):
    workspace, identity, storage = registered
    catalog, _, reserved = _paths(registered)
    record_recovery._initialize_record_checkpoint(storage, identity, approved=True)
    _protect_definition(identity, CARS, "cars-r1.json")
    _protect_definition(identity, APIARY, "apiary.json")
    prior = recovery_snapshots.generations(identity, storage=storage)
    settled = (catalog / "pending.json").read_bytes()
    entry, other = sorted(reserved.iterdir())
    if damage == "missing":
        entry.rename(workspace / "displaced.sqlite3")
    elif damage == "extra":
        extra = reserved / "extra.sqlite3"
        extra.touch(mode=0o600)
    elif damage == "foreign":
        entry.write_bytes(other.read_bytes())
    elif damage == "parent":
        parent, = catalog.glob("record-parent-*.json")
        parent.write_bytes(parent.read_bytes() + b" ")
    elif damage == "proof":
        proof, = catalog.glob("record-generation-*.json")
        proof.write_bytes(proof.read_bytes() + b" ")
    elif damage == "path":
        entry.rename(workspace / "displaced.sqlite3")
        entry.symlink_to(workspace / "displaced.sqlite3")
    with pytest.raises((ModuleError, profiles.ProfileError, RecoveryError, OSError)):
        _write_record(identity, CARS, "record.create", {"fields": {"model": "Roadster"}}, "new")
    assert (catalog / "pending.json").read_bytes() == settled
    assert (catalog / "completion.json").read_bytes() == settled
    assert recovery_snapshots.generations(identity, storage=storage) == prior


def test_next_write_keeps_both_locks_through_capture(registered, monkeypatch):
    workspace, identity, storage = registered
    record_recovery._initialize_record_checkpoint(storage, identity, approved=True)
    _protect_definition(identity, CARS, "cars-r1.json")
    monkeypatch.setattr(recovery_storage, "_LOCK_TIMEOUT", 0)
    monkeypatch.setattr(profiles, "_WORKSPACE_LOCK_TIMEOUT", 0)
    snapshot = recovery_snapshots._snapshot_locked
    fields = {"fields": {"model": "Roadster"}}

    def competing_workspace():
        with profiles._workspace_directory(workspace):
            pytest.fail("competing workspace lock succeeded")

    def check_exclusion(*args, **kwargs):
        with ThreadPoolExecutor(max_workers=2) as pool:
            competitor = pool.submit(_write_record, identity, CARS, "record.create", fields, "other")
            workspace_lock = pool.submit(competing_workspace)
            with pytest.raises(RecoveryStorageError) as uuid_failure:
                competitor.result(timeout=5)
            with pytest.raises(profiles.ProfileError) as workspace_failure:
                workspace_lock.result(timeout=5)
        assert uuid_failure.value.code == "recovery_busy"
        assert workspace_failure.value.code == "workspace_busy"
        return snapshot(*args, **kwargs)

    monkeypatch.setattr(recovery_snapshots, "_snapshot_locked", check_exclusion)
    assert _write_record(identity, CARS, "record.create", fields, "car")["record"]["version"] == 1
    with record_recovery._read_record_publication(RecoveryStorage(), identity) as view:
        authority = _internal_authority(identity)
        assert len(view.call(CARS, "record.list", {}, revision=1, authority=authority)["items"]) == 1


def test_revocation_during_capture_blocks_write_response_and_receipt(registered, monkeypatch):
    _, identity, storage = registered
    record_recovery._initialize_record_checkpoint(storage, identity, approved=True)
    _protect_definition(identity, CARS, "cars-r1.json")
    rights_revoked = set()
    authority = _internal_authority(identity, revoked=rights_revoked)
    snapshot = recovery_snapshots._snapshot_locked

    def revoke_after_capture(*args, **kwargs):
        result = snapshot(*args, **kwargs)
        rights_revoked.add("record.read")
        return result

    monkeypatch.setattr(recovery_snapshots, "_snapshot_locked", revoke_after_capture)
    fields = {"fields": {"model": "Roadster"}}
    for _ in range(2):
        with pytest.raises(ModuleError) as failure:
            _write_record(identity, CARS, "record.create", fields, "car", authority=authority)
        assert failure.value.code == "operation_unavailable"

    before = recovery_snapshots.generations(identity, storage=storage)
    with storage.workspace(identity) as locked:
        assert locked.pending() is None
    assert _write_record(identity, CARS, "record.create", fields, "car")["record"]["version"] == 1
    assert recovery_snapshots.generations(identity, storage=storage) == before


def _lifecycle_change(identity, expected, enabled, parent, *, authority=None, revision=2):
    approval = ModuleAvailabilityConfirmation(identity, CARS, revision, expected, enabled, parent.transition_digest)
    return record_recovery._set_record_module_availability(
        RecoveryStorage(), identity, CARS, revision=revision, expected_enabled=expected, enabled=enabled,
        authority=authority or _internal_authority(identity, confirmation=approval),
    )


def _assert_disabled(call):
    with pytest.raises(ModuleError) as failure:
        call()
    assert failure.value.code == "operation_unavailable"
    assert str(failure.value) in {"Operation unavailable.", "Declarative pilot request rejected."}


def test_lifecycle_hides_module_and_reenables_unchanged_records(registered, tmp_path, monkeypatch):
    workspace, identity, storage = registered
    note_id = _seed_notes(workspace, identity)
    record_recovery._initialize_record_checkpoint(storage, identity, approved=True)
    _protect_definition(identity, CARS, "cars-r1.json")
    _protect_definition(identity, APIARY, "apiary.json")
    _protect_definition(identity, CARS, "cars-r2.json", expected=1)
    fields = {"fields": {"model": "Confidential Roadster"}}
    car = _write_record(identity, CARS, "record.create", fields, "car", revision=2)["record"]
    hive = _write_record(identity, APIARY, "record.create", {
        "fields": {"label": "Hive", "inspection": "2026-12-21", "occupied": True},
    }, "hive")["record"]
    before = recovery_snapshots.generations(identity, storage=storage)
    parent = _complete(identity)
    entry = next(item for item in parent.inventory.databases if item.module_id == CARS)
    apiary = next(item for item in parent.inventory.databases if item.module_id == APIARY)
    catalog, journal, directory = _paths(registered)
    cars_path = directory / entry.filename
    parked_bytes = cars_path.read_bytes()
    parked_inode = cars_path.stat().st_ino
    original_storage = _cars_storage_rows(cars_path)

    revoked = set()
    authority = _internal_authority(identity, revoked=revoked)
    registry = OperationRegistry()
    with record_recovery._read_record_publication(storage, identity, registry=registry) as old_view:
        assert old_view.call(CARS, "record.read", {"ref": car["ref"]}, revision=2, authority=authority)["record"] == car
        assert old_view.history(CARS, car["ref"], revision=2, authority=authority)[-1] == car
        assert registry.describe_contract("record.read", 1, access=authority.access, profile_id=identity,
                                          module_id=CARS, module_revision=2) is not None

    with monkeypatch.context() as patch:
        patch.setattr(recovery_storage, "_LOCK_TIMEOUT", 0)
        with record_recovery._read_record_publication(storage, identity):
            with ThreadPoolExecutor(max_workers=1) as pool:
                competing = pool.submit(_lifecycle_change, identity, True, False, parent)
                with pytest.raises(RecoveryStorageError) as failure:
                    competing.result(timeout=5)
        assert failure.value.code == "recovery_busy"

    approval = ModuleAvailabilityConfirmation(identity, CARS, 2, True, False, parent.transition_digest)
    for denied in (
        _internal_authority(identity),
        _internal_authority(identity, confirmation=approval, revoked={"module.lifecycle"}),
        _internal_authority(identity, confirmation=replace(approval, profile_id=str(uuid4()))),
        _internal_authority(identity, confirmation=replace(approval, definition_revision=1)),
        _internal_authority(identity, confirmation=replace(approval, expected_enabled=False)),
    ):
        with pytest.raises(ModuleError):
            _lifecycle_change(identity, True, False, parent, authority=denied)
    assert recovery_snapshots.generations(identity, storage=storage) == before
    assert _complete(identity) == parent

    assert _lifecycle_change(identity, True, False, parent) == {"module_id": CARS, "enabled": False}
    parked_generations, parked = _verify_successor(registered, tmp_path, before, {CARS, APIARY}, apiary)
    parked_entry = next(item for item in parked.inventory.databases if item.module_id == CARS)
    assert parked_entry == replace(entry, enabled=False)
    assert parked_generations["valid"][0]["state"]["record_inventory"] == json.loads(
        (catalog / "record-checkpoint.json").read_bytes(),
    )["databases"]
    assert cars_path.read_bytes() == parked_bytes and cars_path.stat().st_ino == parked_inode
    assert _cars_storage_rows(cars_path) == original_storage
    assert record_recovery._record_module_availability(storage, identity, CARS, authority=authority) == {
        "module_id": CARS, "enabled": False,
    }
    _assert_disabled(lambda: record_recovery._record_module_availability(
        storage, identity, CARS, authority=_internal_authority(identity, revoked={"module.lifecycle"}),
    ))

    with pytest.raises(ModuleError), open_record_inventory(parent.inventory, registry):
        pytest.fail("A detached inventory bypassed the registered Recovery host")
    stale = record_publication.RecordPublication(journal, identity, parent, guard=lambda _: True)
    with pytest.raises(ModuleError):
        stale.call(CARS, "record.create", fields, revision=2, request_id="car", authority=authority)
    _assert_disabled(lambda: old_view.active_revision(CARS, authority=authority))
    _assert_disabled(lambda: old_view.call(CARS, "record.read", {"ref": car["ref"]}, revision=2, authority=authority))
    _assert_disabled(lambda: registry.execute_module_contract(
        "record.read", 1, profile_id=identity, module=(CARS, 2), access=authority.access,
        inputs={"ref": car["ref"]}, invoke=lambda *_: pytest.fail("Executed a retired binding"),
    ))

    with record_recovery._read_record_publication(RecoveryStorage(), identity, registry=registry) as view:
        _assert_disabled(lambda: view.active_revision(CARS, authority=authority))
        _assert_disabled(lambda: view.history(CARS, car["ref"], revision=2, authority=authority))
        _assert_disabled(lambda: view._module(CARS, authority).export(authority))
        for operation, arguments in (
            ("record.read", {"ref": car["ref"]}),
            ("record.list", {}),
            ("record.search", {"query": {"text": "Confidential"}}),
            ("record.create", fields),
            ("record.update", {"ref": car["ref"], "version": 1, "fields": {"model": "Untouched"}}),
            ("record.delete", {"ref": car["ref"], "version": 1}),
        ):
            assert registry.describe_contract(operation, 1, access=authority.access, profile_id=identity,
                                              module_id=CARS, module_revision=2) is None
            _assert_disabled(lambda: view.call(CARS, operation, arguments, revision=2, authority=authority))
        assert view.call(APIARY, "record.read", {"ref": hive["ref"]}, revision=1, authority=authority)["record"] == hive

    for operation, arguments, request in (
        ("record.create", fields, "car"),
        ("record.create", fields, "new"),
        ("record.update", {"ref": car["ref"], "version": 1, "fields": {"model": "Untouched"}}, "edit"),
        ("record.delete", {"ref": car["ref"], "version": 1}, "trash"),
    ):
        _assert_disabled(lambda: _write_record(identity, CARS, operation, arguments, request, revision=2))
    draft = json.loads(FIXTURE.with_name("cars-r2.json").read_bytes())
    draft["revision"] = 3
    payload = json.dumps(draft).encode()
    activation = Confirmation(identity, CARS, "definition.activate", 2, sha256(payload).hexdigest())
    _assert_disabled(lambda: record_recovery._activate_protected_record_definition(
        storage, identity, CARS, payload, expected=2, authority=_internal_authority(identity, confirmation=activation),
    ))
    assert recovery_snapshots.generations(identity, storage=storage) == parked_generations

    assert get_note(workspace, note_id)["content"] == "Undelivered"
    updated_hive = _write_record(identity, APIARY, "record.update", {
        "ref": hive["ref"], "version": 1, "fields": {"label": "Hive updated"},
    }, "hive-edit")["record"]
    assert updated_hive["ref"] == hive["ref"]
    parked_generations, parked = _verify_successor(
        registered, tmp_path, parked_generations, {CARS, APIARY}, parked_entry,
    )
    apiary_updated = next(item for item in parked.inventory.databases if item.module_id == APIARY)
    revoked.add("record.read")
    assert _lifecycle_change(identity, False, True, parked) == {"module_id": CARS, "enabled": True}
    current, enabled = _verify_successor(registered, tmp_path, parked_generations, {CARS, APIARY}, apiary_updated)
    assert next(item for item in enabled.inventory.databases if item.module_id == CARS) == entry
    assert cars_path.read_bytes() == parked_bytes and cars_path.stat().st_ino == parked_inode
    assert _cars_storage_rows(cars_path) == original_storage
    with record_recovery._read_record_publication(RecoveryStorage(), identity) as view:
        assert view.active_revision(CARS, authority=authority) == 2
        _assert_disabled(lambda: view.call(CARS, "record.read", {"ref": car["ref"]}, revision=2, authority=authority))
    _assert_disabled(lambda: _write_record(identity, CARS, "record.create", fields, "car", revision=2,
                                          authority=authority))
    with pytest.raises(ModuleError) as failure:
        _lifecycle_change(identity, True, False, enabled, authority=_internal_authority(identity, confirmation=approval))
    assert failure.value.code == "confirmation_required"
    assert _write_record(identity, CARS, "record.create", fields, "car", revision=2)["record"] == car
    with record_recovery._read_record_publication(RecoveryStorage(), identity) as view:
        assert view.history(CARS, car["ref"], revision=2, authority=_internal_authority(identity))[-1] == car
    assert recovery_snapshots.generations(identity, storage=storage) == current


@pytest.mark.parametrize("enabled", [False, True], ids=["disable", "enable"])
@pytest.mark.parametrize("boundary", [
    "before_intent", "missing_head", "head", "publication", "seal", "generation",
    "checkpoint", "completion", "foreign_proof", "stale_completion",
])
def test_lifecycle_process_exit_and_recovery(registered, monkeypatch, enabled, boundary):
    _, identity, storage = registered
    catalog, journal, directory = _paths(registered)
    record_recovery._initialize_record_checkpoint(storage, identity, approved=True)
    _protect_definition(identity, CARS, "cars-r1.json")
    _protect_definition(identity, CARS, "cars-r2.json", expected=1)
    if enabled:
        _lifecycle_change(identity, True, False, _complete(identity))
    parent = _complete(identity)
    before = recovery_snapshots.generations(identity, storage=storage)
    old_checkpoint = (catalog / "record-checkpoint.json").read_bytes()
    old_intent = (catalog / "pending.json").read_bytes()
    image, = directory.iterdir()
    disk = image.stat().st_ino, image.read_bytes()

    pid = os.fork()
    if pid == 0:
        try:
            publish = modules._publish_file
            replace_file = os.replace
            rename = workspace_recovery._rename_new
            publication = record_publication.RecordPublication._finish
            publish_pending = recovery_storage._publish_file
            stop_file = {"head": "transition.json", "checkpoint": "record-checkpoint.json",
                         "completion": "completion.json"}.get(boundary)

            def interrupt_file(fd, name, content, **options):
                publish(fd, name, content, **options)
                if name == stop_file:
                    os._exit(71)

            def interrupt_pending(fd, name, content, **options):
                if name == "pending.json" and boundary == "before_intent":
                    os._exit(71)
                publish_pending(fd, name, content, **options)
                if name == "pending.json" and boundary == "missing_head":
                    os._exit(71)

            def interrupt_seal(source, destination, **options):
                replace_file(source, destination, **options)
                if (boundary in {"seal", "foreign_proof", "stale_completion"}
                        and str(destination).startswith("record-generation-")):
                    os._exit(71)

            def interrupt_publication(*args):
                result = publication(*args)
                if boundary == "publication":
                    os._exit(71)
                return result

            def interrupt_generation(source, destination):
                rename(source, destination)
                if boundary == "generation":
                    os._exit(71)

            modules._publish_file = interrupt_file
            if boundary in {"before_intent", "missing_head"}:
                recovery_storage._publish_file = interrupt_pending
            os.replace = interrupt_seal
            record_publication.RecordPublication._finish = interrupt_publication
            workspace_recovery._rename_new = interrupt_generation
            _lifecycle_change(identity, not enabled, enabled, parent)
        except BaseException:
            os._exit(72)
        os._exit(73)

    _, status = os.waitpid(pid, 0)
    assert os.waitstatus_to_exitcode(status) == 71
    assert (image.stat().st_ino, image.read_bytes()) == disk
    intent_bytes = (catalog / "pending.json").read_bytes()
    intent = json.loads(intent_bytes)
    if boundary == "before_intent":
        assert intent_bytes == old_intent
        assert _complete(identity) == parent
        assert recovery_snapshots.generations(identity, storage=storage) == before
        assert _lifecycle_change(identity, not enabled, enabled, parent) == {"module_id": CARS, "enabled": enabled}
        return

    assert intent_bytes != old_intent
    assert (catalog / "completion.json").read_bytes() == (intent_bytes if boundary == "completion" else old_intent)
    if boundary == "foreign_proof":
        proof = catalog / f"record-generation-{intent['transition_digest']}.json"
        raw = json.loads(proof.read_bytes())
        raw["intent"]["workspace_id"] = str(uuid4())
        proof.write_bytes(recovery_storage._json(raw))
    if boundary == "stale_completion":
        older = before["valid"][1]["state"]["covered_intent"]
        (catalog / "completion.json").write_bytes(recovery_storage._json(older))
    if boundary in {"missing_head", "foreign_proof", "stale_completion"}:
        with pytest.raises((RecoveryStorageError, ModuleError)):
            _complete(identity)
        with pytest.raises((RecoveryStorageError, ModuleError)):
            record_recovery._record_module_availability(storage, identity, CARS,
                                                        authority=_internal_authority(identity))
        assert (catalog / "record-checkpoint.json").read_bytes() == old_checkpoint
        assert (catalog / "pending.json").read_bytes() == intent_bytes
        assert recovery_snapshots.generations(identity, storage=storage) == before
        return

    def unexpected_request(*_, **__):
        pytest.fail("Recovery repeated the lifecycle request")

    monkeypatch.setattr(record_publication.RecordPublication, "set_availability", unexpected_request)
    settled = _complete(identity)
    assert _complete(identity) == settled
    after = recovery_snapshots.generations(identity, storage=storage)
    assert after["valid"][1:] == before["valid"]
    assert after["valid"][0]["state"]["covered_intent"] == intent
    assert (catalog / "completion.json").read_bytes() == intent_bytes
    assert settled.inventory.databases[0].enabled is enabled
    assert not list(journal.glob(f"{intent['generation_id']}.*.sqlite3"))
    assert (image.stat().st_ino, image.read_bytes()) == disk


def _restore_selection(registered, generation, current=None):
    workspace, identity, _ = registered
    return record_restore.RecordRestoreConfirmation(str(uuid4()), identity, workspace, generation, current or generation)


def _settled_generation(registered):
    catalog, _, _ = _paths(registered)
    return json.loads((catalog / "completion.json").read_bytes())["generation_id"]


def _restore(registered, selection, **options):
    _, identity, _ = registered
    return record_restore._restore_record_generation(
        RecoveryStorage(), identity, confirmation=selection, **{"approved": True, "offline": True, **options},
    )


def _restore_fixture(registered, *, disabled=False):
    workspace, identity, storage = registered
    note = _seed_notes(workspace, identity, linked=True)
    record_recovery._initialize_record_checkpoint(storage, identity, approved=True)
    _protect_definition(identity, CARS, "cars-r1.json")
    car_fields = {"fields": {"model": "Roadster"}}
    car = _write_record(identity, CARS, "record.create", car_fields, "car")["record"]
    _protect_definition(identity, CARS, "cars-r2.json", expected=1)
    _protect_definition(identity, APIARY, "apiary.json")
    hive = _write_record(identity, APIARY, "record.create", {
        "fields": {"label": "Hive One", "inspection": "2026-12-21", "occupied": True},
    }, "hive")["record"]
    second_hive = _write_record(identity, APIARY, "record.create", {
        "fields": {"label": "Hive Two", "inspection": "2026-12-22", "occupied": False},
    }, "second-hive")["record"]
    enabled_generation = _settled_generation(registered)
    if disabled:
        _lifecycle_change(identity, True, False, _complete(identity))
    generation = _settled_generation(registered)
    catalog, _, _ = _paths(registered)
    package = catalog / "generations" / generation
    expected = workspace.parent / "expected-generation"
    expected.mkdir(mode=0o700)
    extracted, _ = workspace_recovery._stage_backup(package, expected)
    fingerprint = _fingerprint(extracted)
    state = json.loads((package / "state.json").read_bytes())
    assert state["databases"]["notes"]["pending_outbox"] == {"graph_outbox": 1}
    discarded_module = APIARY if disabled else CARS
    fields = ({"fields": {"label": "Discarded", "inspection": "2026-12-23", "occupied": False}}
              if disabled else {"fields": {"model": "Discarded", "mileage": 3}})
    revision = 1 if disabled else 2
    _write_record(identity, discarded_module, "record.create", fields, "discarded", revision=revision)
    selection = _restore_selection(registered, generation, _settled_generation(registered))
    return selection, enabled_generation, note, car, (hive, second_hive), fingerprint, discarded_module, fields, revision


@pytest.mark.parametrize("disabled", [False, True])
def test_restore_record_generation_and_fence(registered, tmp_path, disabled):
    workspace, identity, storage = registered
    selection, enabled_generation, note, car, hives, fingerprint, module, fields, revision = _restore_fixture(
        registered, disabled=disabled,
    )
    hive, _ = hives
    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    profiles.register_profile(other)
    other_fingerprint = _fingerprint(other)
    preserved = tmp_path / "preserved"
    original = _fingerprint(workspace)
    workspace.rename(preserved)
    if disabled:
        with pytest.raises(RecoveryStorageError) as denied:
            _restore(registered, replace(selection, generation_id=enabled_generation))
        assert denied.value.code == "restore_availability_conflict"
        assert not workspace.exists()

    catalog, journal, _ = _paths(registered)
    evidence = {path: path.read_bytes() for path in catalog.glob("record-*.json")
                if path.name != "record-checkpoint.json"}
    assert _restore(registered, selection)["status"] == "restored"
    assert _fingerprint(workspace) == fingerprint
    assert _fingerprint(preserved) == original
    assert profiles.require_registration(workspace)["profile_id"] == identity
    assert all(path.read_bytes() == content for path, content in evidence.items())
    graph = workspace / ".cerebro/graph.sqlite3"
    with closing(sqlite3.connect(f"{graph.as_uri()}?mode=ro&immutable=1", uri=True)) as db:
        assert db.execute("SELECT COUNT(*) FROM graph_relationships").fetchone() == (1,)
        assert db.execute("SELECT entity_uid FROM graph_nodes WHERE entity_uid=?", (note,)).fetchone() == (note,)

    # Fresh process, no draft inputs. Whole-tree equality above includes exact
    # SQLite schemas, definitions, record history, outbox and request bytes.
    fresh_record = tmp_path / "fresh-record.json"
    for restart in range(2):
        pid = os.fork()
        if pid == 0:
            try:
                authority = _internal_authority(identity)
                counts = recovery_snapshots.generations(identity)
                current_fingerprint = _fingerprint(workspace)
                registry = OperationRegistry()
                with record_recovery._read_record_publication(RecoveryStorage(), identity, registry=registry) as view:
                    assert view.call(APIARY, "record.read", {"ref": hive["ref"]},
                                     revision=1, authority=authority)["record"] == hive
                    assert view.call(APIARY, "record.search", {"query": {"text": "Hive One"}},
                                     revision=1, authority=authority)["items"] == [hive]
                    expected_hives = list(hives)
                    if disabled and restart == 1:
                        expected_hives.append(json.loads(fresh_record.read_bytes()))
                    expected_hives.sort(key=lambda item: item["ref"]["record_id"])
                    offset = 0
                    for index, expected in enumerate(expected_hives):
                        page = view.call(APIARY, "record.list", {"limit": 1, "offset": offset},
                                         revision=1, authority=authority)
                        assert page["items"] == [expected]
                        assert page["next_offset"] == (index + 1 if index + 1 < len(expected_hives) else None)
                        offset = page["next_offset"]
                    if disabled:
                        _assert_disabled(lambda: view.active_revision(CARS, authority=authority))
                        assert registry.describe_contract("record.read", 1, access=authority.access,
                                                          profile_id=identity, module_id=CARS,
                                                          module_revision=2) is None
                    else:
                        assert view.active_revision(CARS, authority=authority) == 2
                        assert view.call(CARS, "record.read", {"ref": car["ref"]},
                                         revision=2, authority=authority)["record"] == car
                if disabled:
                    _assert_disabled(lambda: _write_record(
                        identity, CARS, "record.create", {"fields": {"model": "Roadster"}}, "car", revision=2,
                    ))
                replay = {"fields": {"label": "Hive One", "inspection": "2026-12-21", "occupied": True}}
                assert _write_record(identity, APIARY, "record.create", replay, "hive")["record"] == hive
                with pytest.raises(ModuleError) as denied:
                    _write_record(identity, APIARY, "record.create", replay, "hive",
                                  authority=_internal_authority(identity, revoked={"record.create"}))
                assert denied.value.code == "operation_unavailable"
                changed = {**fields, "fields": {
                    **fields["fields"], "label" if disabled else "model": "Other value",
                }}
                for payload in (fields, changed):
                    with pytest.raises(ModuleError) as conflict:
                        _write_record(identity, module, "record.create", payload, "discarded", revision=revision)
                    assert conflict.value.code == "request_conflict"
                    assert "Discarded" not in str(conflict.value)
                assert _fingerprint(workspace) == current_fingerprint
                assert recovery_snapshots.generations(identity) == counts
                assert _restore(registered, selection)["status"] == "already_restored"
                if restart == 0:
                    result = _write_record(identity, module, "record.create", fields, "fresh", revision=revision)
                    assert "record" in result
                    pending = json.loads((catalog / "pending.json").read_bytes())
                    restore_parent = catalog / f"record-restore-parent-{selection.restore_id}.json"
                    assert pending["checkpoint_digest"] == sha256(restore_parent.read_bytes()).hexdigest()
                    assert len(recovery_snapshots.generations(identity)["valid"]) == len(counts["valid"]) + 1
                    fresh_record.write_bytes(recovery_storage._json(result["record"]))
                os._exit(0)
            except BaseException:
                import traceback
                traceback.print_exc()
                os._exit(1)
        assert os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]) == 0

    assert len(list(journal.glob("*.transition.json"))) >= 2
    assert _fingerprint(preserved) == original
    assert _fingerprint(other) == other_fingerprint
    _assert_shared_ready(registered)


@pytest.mark.parametrize("boundary", ["before_intent", "intent", "rename", "transition.json", "pending.json",
                                      "completion.json", "record-checkpoint.json", "final"])
def test_restore_record_generation_process_exit(registered, tmp_path, monkeypatch, boundary):
    workspace, _, _ = registered
    selection, _, _, _, _, fingerprint, _, _, _ = _restore_fixture(registered)
    workspace.rename(tmp_path / "preserved")
    real_publish = modules._publish_file
    real_rename = workspace_recovery._rename_new
    pid = os.fork()
    if pid == 0:
        def publish(fd, name, content, **kwargs):
            if boundary == "before_intent" and name == record_restore._INTENT:
                os._exit(71)
            real_publish(fd, name, content, **kwargs)
            fault_name = {"intent": record_restore._INTENT, "final": record_restore._COMPLETE}.get(boundary, boundary)
            if name == fault_name:
                os._exit(71)

        def rename(source, destination):
            real_rename(source, destination)
            if boundary == "rename":
                os._exit(71)

        monkeypatch.setattr(modules, "_publish_file", publish)
        monkeypatch.setattr(workspace_recovery, "_rename_new", rename)
        _restore(registered, selection)
        os._exit(72)
    assert os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]) == 71
    if boundary != "final" and workspace.exists():
        with pytest.raises(RecoveryStorageError):
            _complete(registered[1])
    assert _restore(registered, selection)["status"] == ("already_restored" if boundary == "final" else "restored")
    assert _restore(registered, selection)["status"] == "already_restored"
    assert _fingerprint(workspace) == fingerprint


@pytest.mark.parametrize("damage", ["authorization", "confirmation", "offline", "nonempty", "stale", "pending",
                                    "seal", "archive", "rehashed", "symlink", "foreign", "foreign_package"])
def test_restore_record_generation_refuses_invalid_evidence(registered, tmp_path, damage):
    workspace, identity, _ = registered
    selection, _, _, _, _, _, _, _, _ = _restore_fixture(registered)
    catalog, _, _ = _paths(registered)
    preserved = tmp_path / "preserved"
    workspace.rename(preserved)
    original = _fingerprint(preserved)
    options = {}
    if damage == "authorization":
        options["approved"] = False
    elif damage == "confirmation":
        selection = None
    elif damage == "offline":
        options["offline"] = False
    elif damage == "nonempty":
        workspace.mkdir(mode=0o700)
        (workspace / "foreign").write_text("do not move")
    elif damage == "stale":
        selection = replace(selection, expected_current_generation=selection.generation_id)
    elif damage == "pending":
        pending = catalog / "pending.json"
        pending.write_bytes(recovery_storage._json({**json.loads(pending.read_bytes()), "operation_id": str(uuid4())}))
    elif damage == "seal":
        state = json.loads((catalog / "generations" / selection.generation_id / "state.json").read_bytes())
        seal = catalog / f"record-generation-{state['covered_intent']['transition_digest']}.json"
        seal.rename(catalog / "preserved-test-seal.json")
    elif damage in {"archive", "rehashed"}:
        archive = catalog / "generations" / selection.generation_id / workspace_recovery.ARCHIVE
        with archive.open("ab") as stream:
            stream.write(b"\0" * 512 if damage == "rehashed" else b"unsealed")
        if damage == "rehashed":
            package = archive.parent
            digest = sha256(archive.read_bytes()).hexdigest()
            (package / workspace_recovery.CHECKSUM).write_text(f"{digest}  {archive.name}\n")
            manifest = package / recovery_snapshots.MANIFEST
            manifest.write_bytes(recovery_storage._json({
                **json.loads(manifest.read_bytes()), "archive_sha256": digest, "archive_size": archive.stat().st_size,
            }))
            sums = package / recovery_snapshots.METADATA_SUMS
            sums.write_bytes(recovery_storage._json({
                **json.loads(sums.read_bytes()), manifest.name: sha256(manifest.read_bytes()).hexdigest(),
            }))
            assert any(item["manifest"]["generation_id"] == selection.generation_id
                       for item in recovery_snapshots.generations(identity)["valid"])
    elif damage == "symlink":
        workspace.symlink_to(preserved, target_is_directory=True)
    elif damage == "foreign":
        selection = replace(selection, workspace_id=str(uuid4()))
    elif damage == "foreign_package":
        other = tmp_path / "other"
        other.mkdir(mode=0o700)
        other_id = profiles.register_profile(other)["profile_id"]
        _seed_notes(other, other_id, linked=True)
        foreign = recovery_snapshots.snapshot(other)["path"]
        package = catalog / "generations" / selection.generation_id
        package.rename(catalog / "preserved-test-package")
        shutil.copytree(foreign, package)

    with pytest.raises((RecoveryStorageError, RecoveryError, ModuleError)):
        _restore(registered, selection, **options)
    assert not (catalog / record_restore._INTENT).exists()
    assert not (catalog / record_restore._COMPLETE).exists()
    assert _fingerprint(preserved) == original
    if damage == "nonempty":
        assert (workspace / "foreign").read_text() == "do not move"
    elif damage == "symlink":
        assert workspace.is_symlink()
    else:
        assert not workspace.exists()


def test_restore_record_generation_excludes_competing_process(registered, tmp_path, monkeypatch):
    workspace, _, _ = registered
    selection, _, _, _, _, fingerprint, _, _, _ = _restore_fixture(registered)
    workspace.rename(tmp_path / "preserved")
    reader, writer = os.pipe()
    # Fork before the restoring process opens either lock.
    pid = os.fork()
    if pid == 0:
        os.close(writer)
        if os.read(reader, 1) != b"1":
            os._exit(72)
        monkeypatch.setattr(recovery_storage, "_LOCK_TIMEOUT", 0)
        try:
            _restore(registered, selection)
        except RecoveryStorageError as error:
            os._exit(0 if error.code == "recovery_busy" else 73)
        os._exit(74)
    os.close(reader)
    original = workspace_recovery._rename_new

    def publish(source, destination):
        os.write(writer, b"1")
        assert os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]) == 0
        original(source, destination)

    try:
        monkeypatch.setattr(workspace_recovery, "_rename_new", publish)
        assert _restore(registered, selection)["status"] == "restored"
    finally:
        os.close(writer)
    assert _fingerprint(workspace) == fingerprint


@pytest.mark.parametrize("damage", ["foreign_completion", "missing_history", "copied_tree"])
def test_restore_record_generation_restart_rejects_unbound_evidence(registered, tmp_path, damage):
    workspace, identity, _ = registered
    selection, _, _, _, _, _, _, _, _ = _restore_fixture(registered)
    workspace.rename(tmp_path / "preserved")
    assert _restore(registered, selection)["status"] == "restored"
    catalog, _, _ = _paths(registered)
    if damage == "foreign_completion":
        path = catalog / record_restore._COMPLETE
        path.write_bytes(recovery_storage._json({"format": 1, "restore_digest": "0" * 64}))
    elif damage == "missing_history":
        newer = catalog / "generations" / selection.expected_current_generation
        newer.rename(catalog / "preserved-test-generation")
    else:
        workspace.rename(tmp_path / "actual-restored-tree")
        package = catalog / "generations" / selection.generation_id
        moved = tmp_path / "copied-test-stage"
        moved.mkdir(mode=0o700)
        extracted, _ = workspace_recovery._stage_backup(package, moved)
        extracted.rename(workspace)
    with pytest.raises((RecoveryStorageError, RecoveryError, profiles.ProfileError, ModuleError)) as load_failure:
        _complete(identity)
    with pytest.raises((RecoveryStorageError, RecoveryError, profiles.ProfileError, ModuleError)) as retry_failure:
        _restore(registered, selection)
    if damage == "missing_history":
        for failure in (load_failure, retry_failure):
            assert isinstance(failure.value, RecoveryStorageError)
            assert failure.value.code == "restore_history_unavailable"
            assert "/proc/self/fd" not in str(failure.value)


def test_restore_builtin_generation_without_install_or_replace(registered, tmp_path):
    workspace, identity, storage = registered
    _seed_notes(workspace, identity, linked=True)
    result = recovery_snapshots.snapshot(workspace, storage=storage)
    expected = tmp_path / "expected"
    expected.mkdir(mode=0o700)
    extracted, _ = workspace_recovery._stage_backup(Path(result["path"]), expected)
    original = _fingerprint(workspace)
    preserved = tmp_path / "preserved"
    workspace.rename(preserved)
    restored = recovery_snapshots.restore(identity, generation_id=result["generation_id"],
                                          offline=True, yes=True, storage=storage)
    assert restored["status"] == "success"
    assert profiles.require_registration(workspace)["profile_id"] == identity
    assert _fingerprint(workspace) == _fingerprint(extracted)
    assert _fingerprint(preserved) == original


def test_record_host_persistent_grants_confirmations_and_restore(registered, tmp_path):
    workspace, identity, storage = registered
    _seed_notes(workspace, identity, linked=True)
    record_recovery._initialize_record_checkpoint(storage, identity, approved=True)
    host = RecordHost(identity)
    catalog, _, _ = _paths(registered)
    ledger = catalog / "record-policy.json"
    rights = RIGHTS | {"effect.read", "definition.use", "record.read", "record.create", "record.update"}
    before = recovery_snapshots.generations(identity, storage=storage)
    control = tmp_path / "control-workspace"
    control.mkdir(mode=0o700)
    control_id = profiles.register_profile(control)["profile_id"]
    _seed_notes(control, control_id, linked=True)
    control_host = RecordHost(control_id)
    control_host.set_rights(CARS, {"definition.read", "effect.read"}, expected_revision=0, approved=True)
    control_ledger = storage.root / control_id / "record-policy.json"
    control_policy = control_ledger.read_bytes()
    control_contents = _fingerprint(control)

    def denied(action, code="operation_unavailable"):
        with pytest.raises(ModuleError) as failure:
            action()
        assert failure.value.code == code

    denied(lambda: host.active_revision(CARS))
    assert host.rights(CARS) == (0, frozenset())
    assert not ledger.exists()
    payload = FIXTURE.read_bytes()
    approval = Confirmation(identity, CARS, "definition.activate", None, sha256(payload).hexdigest())
    assert host.set_rights(CARS, rights, expected_revision=0, approved=True) == 1
    stale = host.confirm(approval, approved=True)
    assert host.set_rights(CARS, rights, expected_revision=1, approved=True) == 2
    denied(lambda: host.activate(CARS, payload, expected=None, approval=stale), "confirmation_required")
    confirmed = host.confirm(approval, approved=True)
    changed = payload.replace(b"Automobili", b"Vehicles")
    denied(lambda: host.activate(CARS, changed, expected=None, approval=confirmed), "confirmation_required")
    with invocation_scope({CARS}, {"read", "write"}):
        with pytest.raises(profiles.ProfileError) as error:
            host.activate(CARS, payload, expected=None, approval=confirmed)
        assert error.value.code == "not_authorized"
    with invocation_scope(None, {"read", "write"}):
        with pytest.raises(profiles.ProfileError) as error:
            host.rights(CARS)
        assert error.value.code == "not_authorized"
    assert host.activate(CARS, payload, expected=None, approval=confirmed) == 1
    before, _ = _verify_successor(registered, tmp_path, before, {CARS})
    fields = {"fields": {"model": "Roadster"}}
    car = host.call(CARS, "record.create", fields, revision=1, request_id="car")["record"]
    before, _ = _verify_successor(registered, tmp_path, before, {CARS})

    payload = FIXTURE.with_name("apiary.json").read_bytes()
    approval = Confirmation(identity, APIARY, "definition.activate", None, sha256(payload).hexdigest())
    assert host.set_rights(APIARY, rights, expected_revision=0, approved=True) == 1
    assert host.activate(APIARY, payload, expected=None, approval=host.confirm(approval, approved=True)) == 1
    before, _ = _verify_successor(registered, tmp_path, before, {CARS, APIARY})
    hive = host.call(APIARY, "record.create", {
        "fields": {"label": "Hive One", "inspection": "2026-12-21", "occupied": True},
    }, revision=1, request_id="hive")["record"]
    before, _ = _verify_successor(registered, tmp_path, before, {CARS, APIARY})
    completed = subprocess.run(
        [sys.executable, "-c", """
import json
import sys
from cerebro.application.definitions.record_host import RecordHost

host = RecordHost(sys.argv[1])
for record in json.loads(sys.argv[2]):
    ref = record["ref"]
    assert host.call(ref["module_id"], "record.read", {"ref": ref}, revision=1)["record"] == record
""", identity, json.dumps([car, hive])],
        check=False, capture_output=True, text=True,
    )
    assert completed.returncode == 0, completed.stderr

    assert host.set_rights(CARS, rights - {"record.read"}, expected_revision=2, approved=True) == 3
    denied(lambda: host.call(CARS, "record.read", {"ref": car["ref"]}, revision=1))
    denied(lambda: host.call(CARS, "record.create", fields, revision=1, request_id="car"))
    assert host.call(APIARY, "record.read", {"ref": hive["ref"]}, revision=1)["record"] == hive
    assert recovery_snapshots.generations(identity, storage=storage) == before
    policy = ledger.read_bytes()
    # Restore requires the same lifecycle inventory; the selected generation
    # is the first confirmed checkpoint containing both enrolled definitions.
    generation = before["valid"][1]["manifest"]["generation_id"]
    selection = _restore_selection(registered, generation, _settled_generation(registered))
    workspace.rename(tmp_path / "preserved-policy-workspace")
    assert _restore(registered, selection)["status"] == "restored"
    assert ledger.read_bytes() == policy
    fresh = RecordHost(identity)
    assert fresh.rights(CARS) == (3, rights - {"record.read"})
    denied(lambda: fresh.call(CARS, "record.read", {"ref": car["ref"]}, revision=1))
    denied(lambda: fresh.call(CARS, "record.create", fields, revision=1, request_id="car"))
    assert fresh.active_revision(APIARY) == 1
    assert control_ledger.read_bytes() == control_policy
    assert _fingerprint(control) == control_contents


def test_record_host_rejects_replaced_policy(registered):
    _, identity, storage = registered
    record_recovery._initialize_record_checkpoint(storage, identity, approved=True)
    host = RecordHost(identity)
    host.set_rights(CARS, RIGHTS, expected_revision=0, approved=True)
    catalog, _, _ = _paths(registered)
    ledger = catalog / "record-policy.json"
    preserved = catalog / "preserved-policy.json"
    ledger.rename(preserved)
    ledger.touch(mode=0o600)
    ledger.write_bytes(preserved.read_bytes())
    with pytest.raises(ModuleError) as failure:
        host.set_rights(CARS, RIGHTS, expected_revision=1, approved=True)
    assert failure.value.code == "invalid_declarative_policy"
    assert ledger.read_bytes() == preserved.read_bytes()


_GRAPH_RIGHTS = RIGHTS | {
    "definition.use", "definition.history", "effect.read", "record.read", "record.create", "record.update",
    "record.list", "record.search", "module.lifecycle", "graph.sync", "graph.link",
}


def _host_activate(host, identity, module, fixture, expected=None):
    payload = FIXTURE.with_name(fixture).read_bytes()
    confirmation = Confirmation(identity, module, "definition.activate", expected, sha256(payload).hexdigest())
    return host.activate(module, payload, expected=expected, approval=host.confirm(confirmation, approved=True))


def _host_availability(host, identity, module, revision, enabled):
    checkpoint = _complete(identity)
    request = ModuleAvailabilityConfirmation(identity, module, revision, not enabled, enabled,
                                            checkpoint.transition_digest)
    return host.set_availability(module, revision=revision, expected_enabled=not enabled, enabled=enabled,
                                 approval=host.confirm(request, approved=True))


def _graph_generation(registered, tmp_path, before, module, delivered, pending):
    state, checkpoint = _verify_successor(registered, tmp_path, before, {CARS, APIARY})
    graph = state["valid"][0]["state"]["record_graph"]
    assert graph["digest"] == checkpoint.inventory.graph_digest
    assert graph["modules"][record_graph.module_key(module)] == {
        "delivered_through": delivered, "pending_events": pending,
    }
    return state


def _seed_host_graph(registered, tmp_path):
    workspace, identity, storage = registered
    note = _seed_notes(workspace, identity, linked=True)
    record_recovery._initialize_record_checkpoint(storage, identity, approved=True)
    host = RecordHost(identity)
    host.set_rights(CARS, _GRAPH_RIGHTS, expected_revision=0, approved=True)
    host.set_rights(APIARY, _GRAPH_RIGHTS, expected_revision=0, approved=True)
    assert _host_activate(host, identity, CARS, "cars-r1.json") == 1
    assert _host_activate(host, identity, APIARY, "apiary.json") == 1
    fields = {"fields": {"model": "Roadster"}}
    car = host.call(CARS, "record.create", fields, revision=1, request_id="roadster")["record"]
    hive = host.call(APIARY, "record.create", {
        "fields": {"label": "Hive One", "inspection": "2026-12-21", "occupied": True},
    }, revision=1, request_id="hive")["record"]
    previous = recovery_snapshots.generations(identity, storage=storage)
    assert host.sync_graph(CARS)["acknowledged"] == 1
    previous = _graph_generation(registered, tmp_path, previous, CARS, 1, 0)
    assert host.sync_graph(APIARY)["acknowledged"] == 1
    previous = _graph_generation(registered, tmp_path, previous, APIARY, 1, 0)
    return host, car, hive, note, previous


def _typed_endpoints(edge):
    return {(edge[side]["module_key"], edge[side]["entity_type"], edge[side]["entity_uid"])
            for side in ("source", "target")}


def test_record_host_graph_delivery_links_rights_and_restore(registered, tmp_path):
    workspace, identity, storage = registered
    host, car, hive, note, previous = _seed_host_graph(registered, tmp_path)
    car_reference, hive_reference = car["entity_ref"], hive["entity_ref"]
    car_key, hive_key = record_graph.module_key(CARS), record_graph.module_key(APIARY)
    car_node = host.resolve_graph(CARS, car_reference)
    assert car_node["local_id"] == car["ref"]["record_id"]
    assert car_node["entity_ref"] == car_reference
    car_uid = car_node["node_uid"]
    note_edge = host.link_graph(CARS, car_reference, f"notes:note:{note}", "RELATED_TO")
    assert _typed_endpoints(note_edge) == {(car_key, "record", car_node["local_id"]), ("notes", "note", note)}
    assert host.resolve_graph(CARS, f"notes:note:{note}")["local_id"] == note
    assert get_note(workspace, note)["content"] == "Undelivered"
    previous = _graph_generation(registered, tmp_path, previous, CARS, 1, 0)
    hive_edge = host.link_graph(CARS, car_reference, hive_reference, "RELATED_TO")
    assert _typed_endpoints(hive_edge) == {
        (car_key, "record", car["ref"]["record_id"]), (hive_key, "record", hive["ref"]["record_id"]),
    }
    assert note_edge["symmetric"] and hive_edge["symmetric"]
    previous = _graph_generation(registered, tmp_path, previous, CARS, 1, 0)
    historical = _settled_generation(registered)
    assert host.link_graph(CARS, hive_reference, car_reference, "RELATED_TO") == hive_edge
    assert recovery_snapshots.generations(identity, storage=storage) == previous

    query = {"query": {"text": "Roadster"}}
    assert host.call(CARS, "record.search", query, revision=1)["items"] == [car]
    traversal = host.traverse_graph(CARS, car_uid)
    assert {edge["relationship_uid"] for edge in traversal["relationships"]} == {
        note_edge["relationship_uid"], hive_edge["relationship_uid"],
    }
    assert {node["module_key"] for node in traversal["nodes"]} == {car_key, hive_key, "notes"}
    process = subprocess.run(
        [sys.executable, "-c", """
import json
import sys
from cerebro.application.definitions.record_host import RecordHost

host = RecordHost(sys.argv[1])
for module, record in json.loads(sys.argv[2]):
    node = host.resolve_graph(module, record["entity_ref"])
    assert node["local_id"] == record["ref"]["record_id"]
    assert host.call(module, "record.read", {"ref": record["ref"]}, revision=1)["record"] == record
""", identity, json.dumps([(CARS, car), (APIARY, hive)])],
        check=False, capture_output=True, text=True,
    )
    assert process.returncode == 0, process.stderr

    # The direct unscoped Graph view exposes only the built-in Graph state.
    assert read_status(workspace)["nodes"] == 2
    assert read_status(workspace)["relationships"] == 1
    with pytest.raises(profiles.ProfileError):
        get_node(workspace, car_uid)
    with invocation_scope(None, {"read"}):
        with pytest.raises(profiles.ProfileError):
            host.resolve_graph(CARS, car_reference)

    with pytest.raises(ModuleError) as denied:
        host.set_availability(CARS, revision=1, expected_enabled=True, enabled=False, approval=None)
    assert denied.value.code == "confirmation_required"
    assert _host_availability(host, identity, CARS, 1, False)["enabled"] is False
    previous = _graph_generation(registered, tmp_path, previous, CARS, 1, 0)
    assert {node["module_key"] for node in host.search_graph(APIARY)} == {hive_key, "notes"}
    with pytest.raises(profiles.ProfileError):
        host.resolve_graph(APIARY, car_uid)
    hive_uid = host.resolve_graph(APIARY, hive_reference)["node_uid"]
    assert host.traverse_graph(APIARY, hive_uid)["relationships"] == []

    assert host.set_rights(CARS, _GRAPH_RIGHTS - {"record.read"}, expected_revision=1, approved=True) == 2
    assert _host_availability(host, identity, CARS, 1, True)["enabled"] is True
    previous = _graph_generation(registered, tmp_path, previous, CARS, 1, 0)
    assert host.traverse_graph(APIARY, hive_uid)["relationships"] == []
    with pytest.raises(profiles.ProfileError):
        host.resolve_graph(APIARY, car_reference)
    host.set_rights(CARS, _GRAPH_RIGHTS, expected_revision=2, approved=True)
    assert [edge["relationship_uid"] for edge in host.traverse_graph(APIARY, hive_uid)["relationships"]] == [
        hive_edge["relationship_uid"],
    ]

    assert host.export(CARS, revision=1) == FIXTURE.read_bytes()
    assert host.revisions(CARS) == (1,)
    _, _, source_directory = _paths(registered)
    car_path = source_directory / f"{sha256(CARS.encode('ascii')).hexdigest()}.sqlite3"
    source_rows = _cars_storage_rows(car_path)
    assert _host_activate(host, identity, CARS, "cars-r2.json", expected=1) == 2
    assert _cars_storage_rows(car_path) == source_rows
    assert host.rights(CARS) == (3, _GRAPH_RIGHTS)
    previous = _graph_generation(registered, tmp_path, previous, CARS, 1, 0)
    assert "mileage" not in host.call(CARS, "record.read", {"ref": car["ref"]}, revision=2)["record"]["fields"]
    updated = host.call(CARS, "record.update", {
        "ref": car["ref"], "version": 1, "fields": {"model": "Roadster S"},
    }, revision=2, request_id="update")["record"]
    assert updated["entity_ref"] == car_reference
    previous = _graph_generation(registered, tmp_path, previous, CARS, 1, 1)
    assert host.sync_graph(CARS)["acknowledged"] == 1
    previous = _graph_generation(registered, tmp_path, previous, CARS, 2, 0)
    assert host.resolve_graph(CARS, car_reference)["node_uid"] == car_uid
    assert host.call(CARS, "record.search", {"query": {"text": "Roadster S"}}, revision=2)["items"] == [updated]

    trash = {"ref": car["ref"], "version": 2}
    with pytest.raises(ModuleError) as denied:
        host.call(CARS, "record.delete", trash, revision=2, request_id="trash")
    assert denied.value.code == "operation_unavailable"
    host.set_rights(CARS, _GRAPH_RIGHTS | {"record.delete"}, expected_revision=3, approved=True)
    with pytest.raises(ModuleError) as denied:
        host.call(CARS, "record.delete", trash, revision=2, request_id="trash")
    assert denied.value.code == "confirmation_required"
    stale_request = Confirmation(identity, CARS, "record.delete", 2, car["ref"]["record_id"], 1)
    with pytest.raises(ModuleError) as denied:
        host.call(CARS, "record.delete", {**trash, "version": 1}, revision=2, request_id="trash",
                  approval=host.confirm(stale_request, approved=True))
    assert denied.value.code == "record_revision_conflict"
    request = Confirmation(identity, CARS, "record.delete", 2, car["ref"]["record_id"], 2)
    approval = host.confirm(request, approved=True)
    assert host.call(CARS, "record.delete", trash, revision=2, request_id="trash", approval=approval) == {"deleted": True}
    previous = _graph_generation(registered, tmp_path, previous, CARS, 2, 1)
    assert host.traverse_graph(APIARY, hive_uid)["relationships"] == []
    assert host.sync_graph(CARS)["acknowledged"] == 1
    previous = _graph_generation(registered, tmp_path, previous, CARS, 3, 0)
    graph_path = workspace / ".cerebro/graph.sqlite3"
    with closing(sqlite3.connect(f"{graph_path.as_uri()}?mode=ro&immutable=1", uri=True)) as db:
        assert db.execute("SELECT status FROM graph_nodes WHERE node_id=?", (car_uid,)).fetchone() == ("soft_deleted",)
        assert db.execute("SELECT status FROM graph_relationships WHERE relationship_uid=?",
                          (hive_edge["relationship_uid"],)).fetchone() == ("active",)
    with pytest.raises(ModuleError):
        host.call(CARS, "record.read", {"ref": car["ref"]}, revision=2)
    host.set_rights(CARS, _GRAPH_RIGHTS - {"definition.history", "record.read"}, expected_revision=4, approved=True)
    with pytest.raises(ModuleError):
        host.export(CARS, revision=2)
    assert host.export(CARS) == FIXTURE.with_name("cars-r2.json").read_bytes()

    selection = _restore_selection(registered, historical, _settled_generation(registered))
    workspace.rename(tmp_path / "preserved-graph-workspace")
    assert _restore(registered, selection)["status"] == "restored"
    fresh = RecordHost(identity)
    with pytest.raises(ModuleError):
        fresh.resolve_graph(CARS, car_reference)
    assert fresh.traverse_graph(APIARY, hive_uid)["relationships"] == []
    assert fresh.resolve_graph(APIARY, hive_reference)["node_uid"] == hive_uid
    restored_generations = recovery_snapshots.generations(identity, storage=storage)
    newer = fresh.call(APIARY, "record.update", {
        "ref": hive["ref"], "version": 1, "fields": {"label": "Hive After Restore"},
    }, revision=1, request_id="new-after-restore")["record"]
    assert newer["entity_ref"] == hive_reference
    assert fresh.sync_graph(APIARY)["acknowledged"] == 1
    checkpoint = _complete(identity)
    assert dict(checkpoint.inventory.delivered) == {CARS: 1, APIARY: 2}
    generations = recovery_snapshots.generations(identity, storage=storage)
    assert generations["valid"][2:] == restored_generations["valid"]
    assert generations["valid"][0]["state"]["record_graph"]["digest"] == checkpoint.inventory.graph_digest
    assert fresh.resolve_graph(APIARY, hive_reference)["node_uid"] == hive_uid


@pytest.mark.parametrize("boundary", ["before_head", "before_graph", "before_ack", "before_generation"])
def test_record_host_graph_actual_exit_retries(registered, tmp_path, boundary):
    workspace, identity, storage = registered
    host, car, _, _, previous = _seed_host_graph(registered, tmp_path)
    uid = host.resolve_graph(CARS, car["entity_ref"])["node_uid"]
    update = {"ref": car["ref"], "version": 1, "fields": {"model": "Roadster S"}}
    updated = host.call(CARS, "record.update", update, revision=1, request_id="updated")["record"]
    previous = _graph_generation(registered, tmp_path, previous, CARS, 1, 1)
    graph = workspace / ".cerebro/graph.sqlite3"
    old_digest = sha256(graph.read_bytes()).hexdigest()
    pid = os.fork()
    if pid == 0:
        def stop(*args, **kwargs):
            os._exit(71)

        if boundary == "before_head":
            publish = modules._publish_file

            def stop_before_head(fd, name, content, **options):
                if name == record_publication._HEAD:
                    stop()
                return publish(fd, name, content, **options)

            modules._publish_file = stop_before_head
        elif boundary == "before_graph":
            record_graph._commit_graph = stop
        elif boundary == "before_ack":
            record_graph._ack_graph = stop
        else:
            recovery_snapshots._snapshot_locked = stop
        try:
            RecordHost(identity).sync_graph(CARS)
        except BaseException:
            os._exit(72)
        os._exit(73)
    _, status = os.waitpid(pid, 0)
    assert os.waitstatus_to_exitcode(status) == 71
    catalog, journal, _ = _paths(registered)
    pending = json.loads((catalog / "pending.json").read_bytes())
    assert pending != json.loads((catalog / "completion.json").read_bytes())
    assert (sha256(graph.read_bytes()).hexdigest() == old_digest) == (boundary in {"before_head", "before_graph"})
    assert (journal / f"{pending['generation_id']}.graph-ack").exists() == (boundary == "before_generation")

    fresh = RecordHost(identity)
    assert fresh.sync_graph(CARS)["acknowledged"] == 0
    previous = _graph_generation(registered, tmp_path, previous, CARS, 2, 0)
    assert fresh.resolve_graph(CARS, car["entity_ref"])["node_uid"] == uid
    assert fresh.call(CARS, "record.update", update, revision=1, request_id="updated")["record"] == updated
    assert recovery_snapshots.generations(identity, storage=storage) == previous
    final = fresh.call(CARS, "record.update", {
        "ref": car["ref"], "version": 2, "fields": {"model": "Roadster Final"},
    }, revision=1, request_id="final")["record"]
    assert final["version"] == 3
    previous = _graph_generation(registered, tmp_path, previous, CARS, 2, 1)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: RecordHost(identity).sync_graph(CARS), range(2)))
    assert sorted(result["acknowledged"] for result in results) == [0, 1]
    _graph_generation(registered, tmp_path, previous, CARS, 3, 0)
    assert fresh.resolve_graph(CARS, car["entity_ref"])["node_uid"] == uid


def test_record_host_graph_lost_ack_fails_closed(registered, tmp_path):
    workspace, identity, storage = registered
    host, car, _, _, previous = _seed_host_graph(registered, tmp_path)
    update = {"ref": car["ref"], "version": 1, "fields": {"model": "Roadster S"}}
    host.call(CARS, "record.update", update, revision=1, request_id="updated")
    previous = _graph_generation(registered, tmp_path, previous, CARS, 1, 1)
    _, journal, _ = _paths(registered)
    ack, *_ = sorted(journal.glob("*.graph-ack"))
    ack.rename(tmp_path / "preserved-ack")
    contents = _fingerprint(workspace)
    with pytest.raises((ModuleError, RecoveryStorageError, profiles.ProfileError)):
        host.sync_graph(CARS)
    assert recovery_snapshots.generations(identity, storage=storage) == previous
    assert _fingerprint(workspace) == contents
