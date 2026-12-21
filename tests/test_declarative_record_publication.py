"""D2b1 filesystem tests with private synthetic state and fresh restart hosts."""

from contextlib import closing
from dataclasses import asdict, replace
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
from uuid import UUID

import pytest

from cerebro.application.definitions import record_publication
from cerebro.application.definitions.record_inventory import (
    ExpectedRecordDatabase, RecordInventory, open_record_inventory,
)
from cerebro.application.definitions.record_pilot import Confirmation, PilotAuthority, RecordPilot
from cerebro.application.definitions.record_publication import RecordCheckpoint, RecordPublication
from cerebro.application.operations import ContractAccess, OperationRegistry
from cerebro.module_sdk import ModuleError


PROFILE = "synthetic-publication"
WORKSPACE_ID = str(UUID(int=1))
CARS = "demo.cars"
APIARY = "demo.apiary"
FIXTURES = Path(__file__).parent / "fixtures" / "definitions" / "record-pilot"
CARS_R1 = "cars-r1.json"
CARS_R2 = "cars-r2.json"


def _persist(path, value):
    temporary = path.with_suffix(".tmp")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as stream:
        json.dump(value, stream, default=str)
        stream.flush()
        os.fsync(stream.fileno())
    temporary.replace(path)
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


class Host:
    def __init__(self, root):
        root.mkdir(mode=0o700)
        self.workspace = root / "workspace"
        self.workspace.mkdir(mode=0o700)
        self.journal = root / "journal"
        self.journal.mkdir(mode=0o700)
        self.anchor = root / "checkpoint.json"
        self.checkpoint = RecordCheckpoint(RecordInventory(self.workspace, PROFILE, ()))
        self.rights_denied = set()
        self.approvals = set()

    @property
    def checkpoint(self):
        raw = json.loads(self.anchor.read_bytes())
        inventory = raw["inventory"]
        entries = tuple(ExpectedRecordDatabase(
            entry["module_id"], tuple(entry["revision_digests"]), entry["database_digest"], entry["storage_version"],
        ) for entry in inventory["databases"])
        return RecordCheckpoint(
            RecordInventory(Path(inventory["workspace"]), inventory["profile_id"], entries),
            raw["transition_digest"],
        )

    @checkpoint.setter
    def checkpoint(self, value):
        _persist(self.anchor, asdict(value))

    @property
    def authority(self):
        return PilotAuthority(
            PROFILE, ContractAccess("internal", lambda scope, right: (scope, right) not in self.rights_denied),
            self.approvals.__contains__,
        )

    def coordinator(self, *, guard=None, checkpoint=None, workspace_id=WORKSPACE_ID):
        # In this fixture transition.json is the trusted durable intent.
        return RecordPublication(
            self.journal, workspace_id, checkpoint or self.checkpoint,
            guard=guard if guard is not None else lambda _: True,
        )

    def proposal(self, module, filename, expected=None):
        payload = (FIXTURES / filename).read_bytes()
        self.approvals.add(Confirmation(PROFILE, module, "definition.activate", expected,
                                        sha256(payload).hexdigest()))
        return payload

    def activate(self, module, filename, expected=None):
        result = self.coordinator().activate(module, self.proposal(module, filename, expected),
                                             expected=expected, authority=self.authority)
        self.checkpoint = result.checkpoint
        return result

    def create(self):
        result = self.coordinator().call(CARS, "record.create", {"fields": {"model": "Synthetic"}},
                                         revision=1, request_id="create", authority=self.authority)
        self.checkpoint = result.checkpoint
        return result.response["record"]

    def member(self, module):
        entry = next(item for item in self.checkpoint.inventory.databases if item.module_id == module)
        return self.workspace / ".cerebro" / "declarative-records" / entry.filename

    def view(self):
        return open_record_inventory(self.checkpoint.inventory, OperationRegistry())


def _tree(path):
    return {member.relative_to(path): None if member.is_dir() else member.read_bytes()
            for member in path.rglob("*")}


def test_d2a_compatibility_revision_and_receipts(tmp_path, monkeypatch):
    host = Host(tmp_path / "host")
    connect = sqlite3.connect

    def memory_only(location, *args, **kwargs):
        assert location == ":memory:"
        return connect(location, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", memory_only)
    host.activate(APIARY, "apiary.json")
    hive = host.member(APIARY)
    hive_image = hive.read_bytes(), hive.stat().st_ino
    host.activate(CARS, CARS_R1)
    record = host.create()
    host.activate(CARS, CARS_R2, 1)
    ref = record["ref"]
    patch = {"ref": ref, "version": 1, "fields": {"mileage": 35}}

    def update(inputs):
        return host.coordinator().call(CARS, "record.update", inputs, revision=2,
                                       request_id="update", authority=host.authority)

    result = update(patch)
    host.checkpoint = result.checkpoint
    settled = _tree(host.workspace), _tree(host.journal)
    assert update(patch) == result
    assert host.activate(CARS, CARS_R2, 1).checkpoint == result.checkpoint
    with pytest.raises(ModuleError, match="request rejected") as error:
        update({**patch, "fields": {"mileage": 36}})
    assert error.value.code == "request_conflict"

    with host.view() as view:
        assert view.active_revision(CARS, authority=host.authority) == 2
        assert view.active_revision(APIARY, authority=host.authority) == 1
        assert view.call(CARS, "record.read", {"ref": ref}, revision=2, authority=host.authority) == result.response
        assert [row["version"] for row in view.history(ref["module_id"], ref, revision=2, authority=host.authority)] == [
            1, 2,
        ]
    with closing(sqlite3.connect(":memory:")) as db:
        db.deserialize(host.member(CARS).read_bytes())
        for table in ("outbox", "history", "requests"):
            assert db.execute(f"SELECT count(*) FROM {table}").fetchone() == (2,)
    assert (hive.read_bytes(), hive.stat().st_ino) == hive_image
    assert (_tree(host.workspace), _tree(host.journal)) == settled

    host.rights_denied.add((CARS, "record.read"))
    with pytest.raises(ModuleError) as error:
        update(patch)
    assert error.value.code == "operation_unavailable"
    assert (_tree(host.workspace), _tree(host.journal)) == settled


def test_denied_preparation_leaves_no_writes(tmp_path):
    host = Host(tmp_path / "host")
    payload = host.proposal(CARS, CARS_R1)
    wrong_profile = replace(host.authority, profile_id="different-profile")
    no_confirmation = replace(host.authority, confirms=lambda _: False)
    for authority, code in ((wrong_profile, "operation_unavailable"), (no_confirmation, "confirmation_required")):
        with pytest.raises(ModuleError) as error:
            host.coordinator().activate(CARS, payload, expected=None, authority=authority)
        assert error.value.code == code
        assert _tree(host.workspace) == _tree(host.journal) == {}

    host.activate(CARS, CARS_R1)
    approved = host.proposal(CARS, CARS_R2, 1)
    changed = approved.replace(b"Automobili", b"Unapproved")
    settled = _tree(host.workspace), _tree(host.journal)
    with pytest.raises(ModuleError) as error:
        host.coordinator().activate(CARS, changed, expected=1, authority=host.authority)
    assert error.value.code == "confirmation_required"
    assert (_tree(host.workspace), _tree(host.journal)) == settled


def test_restart_requires_exact_host_intent_before_first_publication(tmp_path):
    host = Host(tmp_path / "host")
    payload = host.proposal(CARS, CARS_R1)
    observed = []

    def refuse(intent):
        observed.append(intent)
        assert _tree(host.workspace) == {}
        return False

    with pytest.raises(ModuleError) as error:
        host.coordinator(guard=refuse).activate(CARS, payload, expected=None, authority=host.authority)
    assert error.value.code == "declarative_publication_pending"
    before = _tree(host.journal)
    with pytest.raises(ModuleError) as error:
        host.coordinator(guard=refuse).recover()
    assert error.value.code == "declarative_publication_pending"
    assert len(observed) == 2 and observed[0] == observed[1]
    assert _tree(host.journal) == before
    receipt = host.anchor.with_name("host-intent.json")
    _persist(receipt, asdict(observed[0]))
    observed.clear()
    host.approvals.clear()
    recovered = host.coordinator(guard=lambda intent: asdict(intent) == json.loads(receipt.read_bytes())).recover()
    assert recovered.transition_digest == json.loads(receipt.read_bytes())["transition_digest"]
    host.checkpoint = recovered
    with host.view() as view:
        assert view.active_revision(CARS, authority=host.authority) == 1


@pytest.mark.parametrize("damage", ["missing-image", "changed-image", "changed-active", "foreign", "stale"])
def test_recovery_rejects_inconsistent_evidence(tmp_path, damage):
    host = Host(tmp_path / "host")
    host.activate(CARS, CARS_R1)
    stale_head = (host.journal / "transition.json").read_bytes()
    host.create()
    payload = host.proposal(CARS, CARS_R2, 1)
    intents = []

    def stop(intent):
        intents.append(intent)
        return False

    with pytest.raises(ModuleError) as error:
        host.coordinator(guard=stop).activate(CARS, payload, expected=1, authority=host.authority)
    assert error.value.code == "declarative_publication_pending"
    assert sha256((host.journal / "transition.json").read_bytes()).hexdigest() == intents[0].transition_digest
    prepared = host.journal / f"{intents[0].generation_id}.new.sqlite3"
    if damage == "missing-image":
        prepared.unlink()
    elif damage == "changed-image":
        prepared.write_bytes(host.member(CARS).read_bytes())
    elif damage == "changed-active":
        host.member(CARS).write_bytes(prepared.read_bytes() + b"changed")
    elif damage == "stale":
        (host.journal / "transition.json").write_bytes(stale_head)

    workspace_id = str(UUID(int=2)) if damage == "foreign" else WORKSPACE_ID
    before = _tree(host.workspace), _tree(host.journal)
    with pytest.raises(ModuleError):
        host.coordinator(workspace_id=workspace_id).recover()
    with pytest.raises(ModuleError):
        host.coordinator(workspace_id=workspace_id).call(
            CARS, "record.create", {"fields": {"model": "other"}},
            revision=1, request_id="another", authority=host.authority,
        )
    assert (_tree(host.workspace), _tree(host.journal)) == before


def _operation(host, update):
    if not update:
        payload = host.proposal(CARS, CARS_R1)
        return lambda: host.coordinator().activate(CARS, payload, expected=None, authority=host.authority)
    host.activate(APIARY, "apiary.json")
    host.activate(CARS, CARS_R1)
    record = host.create()
    inputs = {"ref": record["ref"], "version": 1, "fields": {"model": "Updated"}}
    return lambda: host.coordinator().call(CARS, "record.update", inputs, revision=1,
                                           request_id="update", authority=host.authority)


def _boundaries(patch, visit):
    def wrap(target, name):
        original = getattr(target, name)

        def invoke(*args, **kwargs):
            visit()
            result = original(*args, **kwargs)
            visit()
            return result

        patch.setattr(target, name, invoke)

    for name in ("fsync", "replace", "mkdir"):
        wrap(os, name)
    wrap(record_publication, "_rename_new")


@pytest.mark.parametrize("update", [False, True], ids=["initial", "existing"])
def test_process_exit_at_each_publication_boundary(tmp_path, monkeypatch, update):
    baseline = Host(tmp_path / "baseline")
    operation = _operation(baseline, update)
    count = 0

    def increment():
        nonlocal count
        count += 1

    with monkeypatch.context() as patch:
        _boundaries(patch, increment)
        operation()
    assert count > 10

    for index in range(1, count + 1):
        host = Host(tmp_path / f"cut-{index}")
        operation = _operation(host, update)
        old_checkpoint = host.checkpoint
        old_members = _tree(host.workspace)
        pid = os.fork()
        if pid == 0:
            try:
                position = 0

                def cut():
                    nonlocal position
                    position += 1
                    if position == index:
                        os._exit(71)

                with monkeypatch.context() as patch:
                    _boundaries(patch, cut)
                    operation()
            except BaseException:
                os._exit(72)
            os._exit(73)
        assert os.waitpid(pid, 0)[1] == 71 << 8, index

        head = host.journal / "transition.json"
        version = json.loads(head.read_bytes()) if head.is_file() else None
        prepared = version is not None and version["parent"] == old_checkpoint.transition_digest
        with monkeypatch.context() as patch:
            def no_replay(*args, **kwargs):
                pytest.fail("Recovery replayed a D1 operation")

            patch.setattr(RecordPilot, "activate", no_replay)
            patch.setattr(RecordPilot, "call", no_replay)
            recovered = host.coordinator().recover()
            assert host.coordinator().recover() == recovered

        if not prepared:
            assert recovered == old_checkpoint
            assert _tree(host.workspace) == old_members
        else:
            assert recovered != old_checkpoint
            host.checkpoint = recovered
            with host.view() as view:
                assert view.active_revision(CARS, authority=host.authority) == 1
                if update:
                    assert view.active_revision(APIARY, authority=host.authority) == 1
                    hive = host.member(APIARY)
                    assert hive.read_bytes() == old_members[hive.relative_to(host.workspace)]
                    rows = view.call(CARS, "record.list", {}, revision=1, authority=host.authority)["items"]
                    assert [(row["version"], row["fields"]["model"]) for row in rows] == [(2, "Updated")]
