"""Internal staged-member validation and fail-closed Recovery boundaries."""

from contextlib import closing
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import shutil
import sqlite3
from uuid import uuid4

import pytest

from cerebro import recovery_snapshots, workspace_recovery
from cerebro.application.definitions.record_inventory import ExpectedRecordDatabase, RecordInventory
from cerebro.application.definitions.record_pilot import Confirmation, PilotAuthority, RecordPilot
from cerebro.application.operations import ContractAccess, OperationRegistry
from cerebro.core import profiles
from cerebro.mutation import before_change, mutation_scope, reestablish_protection
from cerebro.recovery_storage import PendingOperation, RecoveryStorage
from cerebro.recovery_validation import _validate_staged_record_members, validate_snapshot


FIXTURES = Path(__file__).parent / "fixtures" / "definitions" / "record-pilot"


@pytest.fixture
def registered_workspace(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    monkeypatch.setenv("HOME", str(home))
    for key in ("CONFIG", "STATE", "DATA", "CACHE"):
        monkeypatch.setenv(f"XDG_{key}_HOME", str(home / key.lower()))
    workspace = tmp_path / "workspace"
    workspace.mkdir(mode=0o700)
    profile_id = profiles.register_profile(workspace)["profile_id"]
    return workspace, profile_id


def _write_fixture_image(directory, profile_id, module_id, names, fields):
    rights = {"definition.read", "definition.use", "definition.edit", "definition.activate",
              "effect.read", "effect.write", "record.read", "record.create"}
    access = ContractAccess("internal", lambda scope, right: scope in {module_id, "declarative"} and right in rights)
    approvals = set()
    authority = PilotAuthority(profile_id, access, approvals.__contains__)
    digests = []
    with closing(sqlite3.connect(":memory:", isolation_level=None)) as db:
        pilot = RecordPilot(OperationRegistry(), db, profile_id=profile_id, module_id=module_id, initialize=True)
        for index, name in enumerate(names):
            payload = (FIXTURES / name).read_bytes()
            digest = sha256(payload).hexdigest()
            expected = index or None
            approvals.add(Confirmation(profile_id, module_id, "definition.activate", expected, digest))
            assert pilot.activate(payload, expected=expected, authority=authority) == index + 1
            digests.append(digest)
            if index == 0:
                pilot.call("record.create", {"fields": fields}, revision=1, request_id="create", authority=authority)
        assert db.execute("SELECT operation, version, definition_revision FROM outbox").fetchall() == [
            ("record.create", 1, 1),
        ]
        content = db.serialize()
    entry = ExpectedRecordDatabase(module_id, tuple(digests), sha256(content).hexdigest())
    member = directory / entry.filename
    member.touch(mode=0o600, exist_ok=False)
    member.write_bytes(content)
    return entry


@pytest.mark.parametrize("damage", [None, "missing", "extra", "unapproved_revision", "altered_image",
                                    "foreign_profile", "foreign_member"])
def test_staged_members_require_exact_trusted_binding(registered_workspace, tmp_path, damage):
    workspace, profile_id = registered_workspace
    stage = tmp_path / "stage"
    shutil.copytree(workspace, stage)
    directory = stage / ".cerebro" / "declarative-records"
    directory.mkdir(mode=0o700)
    cars = _write_fixture_image(directory, profile_id, "demo.cars", ("cars-r1.json", "cars-r2.json"),
                                {"model": "Synthetic Roadster"})
    apiary = _write_fixture_image(directory, profile_id, "demo.apiary", ("apiary.json",),
                                  {"label": "Synthetic Hive", "inspection": "2026-01-01", "occupied": False})
    inventory = RecordInventory(workspace, profile_id, (cars, apiary))
    member = directory / cars.filename
    if damage == "missing":
        member.unlink()
    elif damage == "extra":
        (directory / "unexpected.sqlite3").touch(mode=0o600)
    elif damage == "unapproved_revision":
        inventory = replace(inventory, databases=(replace(cars, revision_digests=("0" * 64, *cars.revision_digests[1:])),
                                                  apiary))
    elif damage == "altered_image":
        member.write_bytes(member.read_bytes() + b"extra")
    elif damage == "foreign_profile":
        inventory = replace(inventory, profile_id="00000000-0000-0000-0000-000000000001")
    elif damage == "foreign_member":
        member.unlink()
        foreign = _write_fixture_image(directory, "00000000-0000-0000-0000-000000000001", "demo.cars",
                                       ("cars-r1.json", "cars-r2.json"), {"model": "Foreign Roadster"})
        inventory = replace(inventory, databases=(foreign, apiary))
    before = {path.name: path.read_bytes() for path in directory.iterdir()}
    if damage is None:
        _validate_staged_record_members(stage, workspace, inventory)
    else:
        with pytest.raises(workspace_recovery.RecoveryError, match="Declarative inventory|declarative record members"):
            _validate_staged_record_members(stage, workspace, inventory)
    assert {path.name: path.read_bytes() for path in directory.iterdir()} == before


@pytest.mark.parametrize("entry_kind", ["empty_directory", "dangling_symlink"])
def test_recovery_and_mutation_refuse_reserved_storage(registered_workspace, tmp_path, entry_kind):
    workspace, profile_id = registered_workspace
    before = recovery_snapshots.generations(profile_id)
    reserved = workspace / ".cerebro" / "declarative-records"
    # A synthetic out-of-band entry must never be enrolled by discovery.
    if entry_kind == "empty_directory":
        reserved.mkdir(mode=0o700)
    else:
        reserved.symlink_to(tmp_path / "absent")
    match = "Declarative record storage requires trusted Recovery inventory support"
    with pytest.raises(workspace_recovery.RecoveryError, match=match):
        validate_snapshot(workspace, workspace)
    with pytest.raises(workspace_recovery.RecoveryError, match=match):
        recovery_snapshots.snapshot(workspace)
    with pytest.raises(workspace_recovery.RecoveryError, match=match):
        reestablish_protection(workspace)
    destination = tmp_path / "backup"
    with pytest.raises(workspace_recovery.RecoveryError, match=match):
        workspace_recovery.backup(workspace, destination, offline=True)
    assert not destination.exists()
    with pytest.raises(profiles.ProfileError, match=match), mutation_scope(workspace):
        before_change()
    assert recovery_snapshots.generations(profile_id) == before
    with RecoveryStorage().workspace(profile_id) as catalog:
        assert catalog.pending() is None


def test_reprotection_preserves_intent_when_members_are_unbound(registered_workspace):
    workspace, profile_id = registered_workspace
    storage = RecoveryStorage()
    before = recovery_snapshots.generations(profile_id, storage=storage)
    pending = PendingOperation(profile_id, str(uuid4()), str(uuid4()), "mutation")
    with storage.workspace(profile_id) as catalog:
        catalog.begin(pending)
    (workspace / ".cerebro" / "declarative-records").mkdir(mode=0o700)
    with pytest.raises(workspace_recovery.RecoveryError, match="Declarative record storage"):
        reestablish_protection(workspace, storage=storage)
    with storage.workspace(profile_id) as catalog:
        assert catalog.pending() == pending
    assert recovery_snapshots.generations(profile_id, storage=storage) == before
