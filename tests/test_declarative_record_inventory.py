"""Synthetic restart and failure evidence for the internal D2a loader."""

from contextlib import closing
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import sqlite3

import pytest

from cerebro.application.definitions import record_inventory
from cerebro.application.definitions.record_inventory import (
    ExpectedRecordDatabase, RecordInventory, open_record_inventory,
)
from cerebro.application.definitions.record_pilot import Confirmation, PilotAuthority, RecordPilot
from cerebro.application.operations import ContractAccess, OperationRegistry
from cerebro.module_sdk import ModuleError


PROFILE = "synthetic-inventory-profile"
CARS = "demo.cars"
APIARY = "demo.apiary"
FIXTURES = Path(__file__).parent / "fixtures" / "definitions" / "record-pilot"


def _contents(root):
    entries = {}
    for path in root.rglob("*"):
        if path.is_symlink():
            value = path.readlink()
        elif path.is_dir():
            value = None
        else:
            value = path.read_bytes()
        entries[path.relative_to(root)] = (path.lstat().st_mode, value)
    return entries


def _path(inventory, index):
    return inventory.workspace / ".cerebro" / "declarative-records" / inventory.databases[index].filename


def _repin_image(inventory, index):
    entries = list(inventory.databases)
    entries[index] = replace(entries[index], database_digest=sha256(_path(inventory, index).read_bytes()).hexdigest())
    return replace(inventory, databases=tuple(entries))


@pytest.fixture
def host(tmp_path):
    workspace = tmp_path / "workspace"
    private = workspace / ".cerebro" / "declarative-records"
    workspace.mkdir(mode=0o700)
    private.parent.mkdir(mode=0o700)
    private.mkdir(mode=0o700)
    proposals = tmp_path / "proposals"
    proposals.mkdir(mode=0o700)
    entries = []
    allowed = {
        (scope, right) for scope in (CARS, APIARY, "declarative")
        for right in ("definition.read", "definition.use", "definition.edit", "definition.activate",
                      "effect.read", "effect.write", "record.read", "record.create", "record.update",
                      "record.delete", "record.list", "record.search", "record.history")
    }
    access = ContractAccess("internal", lambda scope, right: (scope, right) in allowed)
    confirmations = set()
    authority = PilotAuthority(PROFILE, access, confirmations.__contains__)
    registry = OperationRegistry()
    records = {}
    for module, sources, fields in (
        (CARS, ("cars-r1.json", "cars-r2.json"), {"model": "Synthetic Roadster"}),
        (APIARY, ("apiary.json",), {"label": "Synthetic Hive", "inspection": "2026-01-01", "occupied": False}),
    ):
        files = [proposals / source for source in sources]
        for source in files:
            source.touch(mode=0o600, exist_ok=False)
            source.write_bytes((FIXTURES / source.name).read_bytes())
        payloads = [source.read_bytes() for source in files]
        digests = tuple(sha256(payload).hexdigest() for payload in payloads)
        entry = ExpectedRecordDatabase(module, digests, "")
        path = private / entry.filename
        path.touch(mode=0o600, exist_ok=False)
        with closing(sqlite3.connect(path, isolation_level=None)) as db:
            pilot = RecordPilot(registry, db, profile_id=PROFILE, module_id=module, initialize=True)
            for revision, (payload, digest) in enumerate(zip(payloads, digests, strict=True), 1):
                confirmations.add(Confirmation(PROFILE, module, "definition.activate", revision - 1 or None, digest))
                assert pilot.activate(payload, expected=revision - 1 or None, authority=authority) == revision
                if revision == 1:
                    records[module] = pilot.call("record.create", {"fields": fields}, revision=1,
                                                 authority=authority, request_id="create")["record"]
            if module == CARS:
                ref = records[module]["ref"]
                records[module] = pilot.call("record.update", {"ref": ref, "version": 1, "fields": {"mileage": 0}},
                                             revision=2, authority=authority, request_id="update")["record"]
                removed = pilot.call("record.create", {"fields": fields}, revision=2,
                                     authority=authority, request_id="create-trash")["record"]
                target = removed["ref"]
                confirmations.add(Confirmation(PROFILE, CARS, "record.delete", 2, target["record_id"], 1))
                assert pilot.call("record.delete", {"ref": target, "version": 1}, revision=2,
                                  authority=authority, request_id="delete") == {"deleted": True}
        entries.append(replace(entry, database_digest=sha256(path.read_bytes()).hexdigest()))
        for source in files:
            source.unlink()

    assert not list(proposals.iterdir())
    return RecordInventory(workspace, PROFILE, tuple(entries)), authority, allowed, records


def _denied(call):
    with pytest.raises(ModuleError) as exc:
        call()
    assert exc.value.code == "operation_unavailable"


def _rejected(inventory, authority):
    before = _contents(inventory.workspace)
    registry = OperationRegistry()
    with pytest.raises(ModuleError) as exc, open_record_inventory(inventory, registry):
        pytest.fail("Published an invalid inventory")
    assert exc.value.code == "invalid_declarative_inventory"
    assert str(exc.value) == "Declarative database inventory rejected."
    assert _contents(inventory.workspace) == before
    assert registry.describe_contract("record.read", 1, access=authority.access, module_id=CARS,
                                      module_revision=2, profile_id=PROFILE) is None


def test_restart_without_source_definitions(host, monkeypatch):
    inventory, old_authority, allowed, records = host
    authority = PilotAuthority(PROFILE, ContractAccess("internal", old_authority.access.allows), lambda _: False)
    registry = OperationRegistry()
    before = _contents(inventory.workspace)

    def no_source_files(*args, **kwargs):
        pytest.fail("Attempted to read a record definition from the filesystem")

    with monkeypatch.context() as patch:
        patch.setattr(Path, "read_bytes", no_source_files)
        with open_record_inventory(inventory, registry) as view:
            for module, revision in ((CARS, 2), (APIARY, 1)):
                assert view.active_revision(module, authority=authority) == revision
                args = {"ref": records[module]["ref"]}
                assert view.call(module, "record.read", args, revision=revision, authority=authority) == {
                    "record": records[module],
                }
                assert view.call(module, "record.list", {}, revision=revision, authority=authority) == {
                    "items": [records[module]], "next_offset": None,
                }
                assert view.history(module, args["ref"], revision=revision, authority=authority)[-1] == records[module]
            assert view.call(APIARY, "record.search", {"query": {"text": "Hive"}}, revision=1,
                             authority=authority)["items"] == [records[APIARY]]
            allowed.remove(("declarative", "record.read"))
            _denied(lambda: view.call(CARS, "record.read", {"ref": records[CARS]["ref"]},
                                      revision=2, authority=authority))
            allowed.remove((APIARY, "definition.read"))
            _denied(lambda: view.active_revision(APIARY, authority=authority))
            _denied(lambda: view.active_revision("user.unknown", authority=authority))
            _denied(lambda: view.active_revision(CARS, authority=replace(authority, profile_id="wrong")))
            _denied(lambda: view.call(CARS, "record.create", {}, revision=2, authority=authority))

    _denied(lambda: view.active_revision(CARS, authority=authority))
    assert _contents(inventory.workspace) == before


@pytest.mark.parametrize("private_exists", [True, False])
def test_empty_inventory(tmp_path, private_exists):
    if private_exists:
        private = tmp_path / ".cerebro"
        private.mkdir(mode=0o700)
        (private / "declarative-records").mkdir(mode=0o700)
    inventory = RecordInventory(tmp_path, PROFILE, ())
    authority = PilotAuthority(PROFILE, ContractAccess("internal", lambda *_: True), lambda _: True)
    before = _contents(tmp_path)
    with open_record_inventory(inventory, OperationRegistry()) as view:
        _denied(lambda: view.active_revision(CARS, authority=authority))
    assert _contents(tmp_path) == before


@pytest.mark.parametrize("fault", ["missing", "extra", "swapped", "symlink", "hardlink", "mode",
                                  "directory-mode", "directory-link", "wal", "shm", "journal", "wal-header"])
def test_database_inventory_and_layout_rejection(host, fault):
    inventory, authority, _, _ = host
    first, second = (_path(inventory, index) for index in range(2))
    outside = inventory.workspace / "outside"
    if fault == "missing":
        second.unlink()
    elif fault == "extra":
        (second.parent / "unexpected.sqlite3").write_bytes(second.read_bytes())
    elif fault == "swapped":
        contents = first.read_bytes()
        first.write_bytes(second.read_bytes())
        second.write_bytes(contents)
        inventory = _repin_image(_repin_image(inventory, 0), 1)
    elif fault in {"symlink", "hardlink"}:
        second.rename(outside)
        if fault == "symlink":
            second.symlink_to(outside)
        else:
            second.hardlink_to(outside)
    elif fault == "mode":
        second.chmod(0o644)
    elif fault == "directory-mode":
        second.parent.chmod(0o755)
    elif fault == "directory-link":
        second.parent.rename(outside)
        second.parent.symlink_to(outside, target_is_directory=True)
    elif fault == "wal-header":
        with closing(sqlite3.connect(second)) as db:
            assert db.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
        inventory = _repin_image(inventory, 1)
    else:
        second.with_name(second.name + "-" + fault).touch()
    _rejected(inventory, authority)


@pytest.mark.parametrize("fault", ["profile", "omitted", "duplicate", "built-in", "escape", "future", "approval"])
def test_expected_inventory_is_exhaustive_and_trusted(host, fault):
    inventory, authority, _, _ = host
    first, second = inventory.databases
    match fault:
        case "profile":
            inventory = replace(inventory, profile_id="another-profile")
        case "omitted":
            inventory = replace(inventory, databases=(first,))
        case "duplicate":
            inventory = replace(inventory, databases=(first, second, second))
        case _:
            changes = {
                "built-in": {"module_id": "builtin.contacts"},
                "escape": {"module_id": "demo../escape"},
                "future": {"storage_version": 2},
                "approval": {"revision_digests": ("0" * 64,)},
            }
            inventory = replace(inventory, databases=(first, replace(second, **changes[fault])))
    _rejected(inventory, authority)


@pytest.mark.parametrize("sql", [
    "PRAGMA user_version=2",
    "CREATE VIEW surplus AS SELECT * FROM records",
    "UPDATE active SET revision=2",
    "UPDATE definitions SET payload=CAST(replace(CAST(payload AS TEXT), 'Pčelinjak', 'Altered') AS BLOB)",
    "UPDATE records SET fields='{}'",
    "UPDATE records SET definition_revision=3",
    "UPDATE history SET snapshot='{}'",
    "UPDATE outbox SET operation='record.delete'",
    "DELETE FROM outbox",
    "UPDATE requests SET fingerprint=printf('%064d', 0)",
    "UPDATE requests SET response='{}'",
    "DELETE FROM requests",
])
def test_valid_first_database_invalid_second_publishes_nothing(host, sql):
    inventory, authority, _, _ = host
    with closing(sqlite3.connect(_path(inventory, 1), isolation_level=None)) as db:
        db.execute(sql)
    _rejected(_repin_image(inventory, 1), authority)


def test_same_identity_and_approved_definitions_do_not_authorize_another_image(host):
    inventory, authority, _, _ = host
    with closing(sqlite3.connect(_path(inventory, 1), isolation_level=None)) as db:
        db.execute("VACUUM")
    assert _repin_image(inventory, 1) != inventory
    _rejected(inventory, authority)
    with open_record_inventory(_repin_image(inventory, 1), OperationRegistry()) as view:
        assert view.active_revision(APIARY, authority=authority) == 1


def test_matching_digest_cannot_disguise_false_revision(host):
    inventory, authority, _, _ = host
    first, second = inventory.databases
    with closing(sqlite3.connect(_path(inventory, 1), isolation_level=None)) as db:
        payload, = db.execute("SELECT payload FROM definitions").fetchone()
        forged = payload.replace(b'"revision": 1', b'"revision": 2')
        assert forged != payload
        db.execute("UPDATE definitions SET payload=?", (forged,))
    inventory = replace(inventory, databases=(first, replace(second, revision_digests=(sha256(forged).hexdigest(),))))
    _rejected(_repin_image(inventory, 1), authority)


@pytest.mark.parametrize("replace_inode", [True, False])
def test_file_change_during_validation_fails_closed(host, monkeypatch, replace_inode):
    inventory, _, _, _ = host
    path = _path(inventory, 1)
    validate = record_inventory.validate_record_storage
    after_external_change = None

    def change_after_read(pilot, digests):
        nonlocal after_external_change
        validate(pilot, digests)
        if pilot.module_id == APIARY:
            content = path.read_bytes()
            if replace_inode:
                replacement = path.with_suffix(".tmp")
                replacement.touch(mode=0o600)
                replacement.write_bytes(content)
                replacement.replace(path)
            else:
                with path.open("ab") as stream:
                    stream.write(b"synthetic external change")
            after_external_change = _contents(inventory.workspace)

    monkeypatch.setattr(record_inventory, "validate_record_storage", change_after_read)
    with pytest.raises(ModuleError) as exc, open_record_inventory(inventory, OperationRegistry()):
        pytest.fail("Published an inventory after a concurrent file change")
    assert exc.value.code == "invalid_declarative_inventory"
    assert after_external_change is not None
    assert _contents(inventory.workspace) == after_external_change


def test_replacement_between_descriptor_check_and_read(host, monkeypatch):
    inventory, _, _, _ = host
    path = _path(inventory, 1)
    replacement = path.with_suffix(".tmp")
    content = path.read_bytes()
    open_file = record_inventory.os.open
    after_replacement = None

    def replace_before_read(name, flags, *args, **kwargs):
        nonlocal after_replacement
        if isinstance(name, str) and name.startswith("/proc/self/fd/") and Path(name).readlink() == path:
            replacement.touch(mode=0o600, exist_ok=False)
            replacement.write_bytes(content)
            replacement.replace(path)
            after_replacement = _contents(inventory.workspace)
        return open_file(name, flags, *args, **kwargs)

    monkeypatch.setattr(record_inventory.os, "open", replace_before_read)
    with pytest.raises(ModuleError) as exc, open_record_inventory(inventory, OperationRegistry()):
        pytest.fail("Published a database replaced between inspection and read")
    assert exc.value.code == "invalid_declarative_inventory"
    assert after_replacement is not None
    assert _contents(inventory.workspace) == after_replacement
