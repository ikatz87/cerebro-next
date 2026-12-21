"""D2b2b acceptance with real REC-3 metadata and D2b1 image publication."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from hashlib import sha256
import json
import os
from pathlib import Path
from uuid import uuid4

import pytest

from cerebro import recovery_retention, recovery_snapshots, recovery_storage
from cerebro.application.definitions import record_publication, record_recovery
from cerebro.application.definitions.record_pilot import Confirmation, PilotAuthority
from cerebro.application.operations import ContractAccess
from cerebro.core import profiles
from cerebro.module_sdk import ModuleError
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
