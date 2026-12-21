"""Acceptance evidence for synthetic, connection-owned declarative modules."""

from contextlib import ExitStack, closing
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import sqlite3

import pytest

from cerebro.application.definitions.record_pilot import Confirmation, PilotAuthority, RecordPilot
from cerebro.application.operations import ContractAccess, OperationRegistry
from cerebro.module_sdk import ModuleError


PROFILE = "synthetic-record-profile"
CARS = "demo.cars"
APIARY = "demo.apiary"
FIXTURES = Path(__file__).parent / "fixtures" / "definitions" / "record-pilot"


@pytest.fixture
def host(tmp_path):
    grants = {(scope, right) for scope in (CARS, APIARY, "declarative") for right in (
        "definition.read", "definition.use", "definition.edit", "definition.activate", "definition.history",
        "effect.read", "effect.write", "record.create", "record.read", "record.update", "record.list",
        "record.search", "record.history",
    )}
    approvals = set()
    authority = PilotAuthority(PROFILE, ContractAccess("internal", lambda scope, right: (scope, right) in grants),
                               approvals.__contains__)
    with ExitStack() as stack:
        def open_db(module):
            path = tmp_path / f"{module}.sqlite"
            if not path.exists():
                path.touch(mode=0o600, exist_ok=False)
            return stack.enter_context(closing(sqlite3.connect(path, isolation_level=None, timeout=0)))

        yield open_db, authority, grants, approvals


def attach(registry, db, module, *, initialize=False, profile=PROFILE):
    return RecordPilot(registry, db, profile_id=profile, module_id=module, initialize=initialize)


def activate(pilot, authority, approvals, payload, expected):
    approvals.add(Confirmation(PROFILE, pilot.module_id, "definition.activate", expected,
                               sha256(payload).hexdigest()))
    return pilot.activate(payload, expected=expected, authority=authority)


def check_code(exc, code):
    assert exc.value.code == code


def test_cars_revision_persistence_replay_and_trash(host, tmp_path):
    open_db, authority, grants, approvals = host
    db = open_db(CARS)
    registry = OperationRegistry()
    cars = attach(registry, db, CARS, initialize=True)
    first = (FIXTURES / "cars-r1.json").read_bytes()
    source = tmp_path / "proposal.json"
    source.write_bytes((FIXTURES / "cars-r2.json").read_bytes())
    second = source.read_bytes()
    assert activate(cars, authority, approvals, first, None) == 1

    def call(operation, inputs, revision=1, key=None):
        return cars.call(f"record.{operation}", inputs, revision=revision, authority=authority, request_id=key)

    first_input = {"fields": {"model": "Prototype"}}
    old = call("create", first_input, key="first")["record"]
    survivor = call("create", {"fields": {"model": "Roadster"}}, key="second")["record"]
    assert call("create", first_input, key="first") == {"record": old}
    with pytest.raises(ModuleError) as exc:
        call("create", {"fields": {"model": "Changed"}}, key="first")
    check_code(exc, "request_conflict")
    reference = {"ref": old["ref"]}
    old = call("update", {**reference, "version": 1, "fields": {"model": "Prototype A"}}, key="rename")["record"]
    assert old["ref"] == reference["ref"]
    assert call("search", {"query": {"text": "Prototype"}})["items"] == [old]
    with pytest.raises(ModuleError) as exc:
        call("delete", {**reference, "version": 2}, key="unavailable")
    check_code(exc, "operation_unavailable")
    before = set(db.execute("SELECT * FROM records"))
    columns = tuple(db.execute("PRAGMA table_info(records)"))
    previous_grants = grants.copy()
    diff = cars.propose(second, expected=1, authority=authority)
    assert diff == {
        "revision": 2, "sha256": sha256(second).hexdigest(),
        "fields_added": {"mileage": {"type": "integer", "required": False}},
        "operations_added": ["record.delete"], "metadata_changed": {},
    }
    assert cars.export(authority) == first
    with pytest.raises(ModuleError) as exc:
        cars.activate(second, expected=1, authority=authority)
    check_code(exc, "confirmation_required")
    assert activate(cars, authority, approvals, second, 1) == 2
    assert set(db.execute("SELECT * FROM records")) == before
    assert tuple(db.execute("PRAGMA table_info(records)")) == columns
    assert grants == previous_grants
    assert cars.revisions(authority) == (1, 2)
    assert cars.export(authority, revision=1) == first
    assert cars.export(authority) == second
    grants.remove((CARS, "definition.history"))
    with pytest.raises(ModuleError) as exc:
        cars.export(authority, revision=1)
    check_code(exc, "operation_unavailable")
    assert cars.export(authority) == second
    grants.add((CARS, "definition.history"))
    with pytest.raises(ModuleError) as exc:
        call("read", reference)
    check_code(exc, "definition_revision_conflict")
    assert call("read", reference, 2) == {"record": old}
    assert call("list", {"query": {"filter": {"eq": {"mileage": 0}}}}, 2)["items"] == []

    update = {**reference, "version": 2, "fields": {"mileage": False}}
    with pytest.raises(ModuleError) as exc:
        call("update", update, 2, "false")
    check_code(exc, "invalid_arguments")
    update["fields"]["mileage"] = 0
    zero = call("update", update, 2, "zero")["record"]
    assert zero["fields"]["mileage"] == 0
    with pytest.raises(ModuleError) as exc:
        call("update", update, 2, "stale")
    check_code(exc, "record_revision_conflict")
    update.update(version=3, fields={"mileage": 120})
    latest = call("update", update, 2, "positive")["record"]
    assert latest["fields"]["mileage"] == 120
    db.close()
    source.unlink()
    db = open_db(CARS)
    cars = attach(OperationRegistry(), db, CARS)
    assert cars.export(authority) == second
    assert call("read", reference, 2) == {"record": latest}
    assert cars.history(old["ref"], revision=2, authority=authority)[-2:] == [zero, latest]

    delete = {**reference, "version": 4}
    confirmation = Confirmation(PROFILE, CARS, "record.delete", 2, old["ref"]["record_id"], 4)
    approvals.add(confirmation)
    with pytest.raises(ModuleError) as exc:
        call("delete", delete, 2, "delete")
    check_code(exc, "operation_unavailable")
    approvals.remove(confirmation)
    grants.update({(scope, "record.delete") for scope in ("declarative", CARS)})
    for wrong in (None, replace(confirmation, record_version=3), replace(confirmation, profile_id="foreign")):
        if wrong:
            approvals.add(wrong)
        with pytest.raises(ModuleError) as exc:
            call("delete", delete, 2, "delete")
        check_code(exc, "confirmation_required")
    approvals.add(confirmation)
    grants.remove((CARS, "record.delete"))
    with pytest.raises(ModuleError) as exc:
        call("delete", delete, 2, "delete")
    check_code(exc, "operation_unavailable")
    grants.add((CARS, "record.delete"))
    grants.remove((CARS, "effect.read"))
    assert call("delete", delete, 2, "delete") == {"deleted": True}
    assert call("delete", delete, 2, "delete") == {"deleted": True}
    grants.add((CARS, "effect.read"))
    grants.remove((CARS, "record.delete"))
    with pytest.raises(ModuleError) as exc:
        call("delete", delete, 2, "delete")
    check_code(exc, "operation_unavailable")
    with pytest.raises(ModuleError) as exc:
        call("read", reference, 2)
    check_code(exc, "record_not_found")
    with pytest.raises(ModuleError) as exc:
        cars.history(old["ref"], revision=2, authority=authority)
    check_code(exc, "record_not_found")
    with pytest.raises(ModuleError) as exc:
        call("update", update, 2, "positive")
    check_code(exc, "record_not_found")
    assert call("list", {}, 2)["items"] == [survivor]
    assert call("search", {"query": {"text": "Prototype", "filter": {"gt": {"mileage": 0}}}}, 2)["items"] == []
    events = db.execute("SELECT operation, version FROM outbox ORDER BY sequence").fetchall()
    assert events == [("record.create", 1), ("record.create", 1), ("record.update", 2),
                      ("record.update", 3), ("record.update", 4), ("record.delete", 5)]
    history = [json.loads(row[0]) for row in db.execute(
        "SELECT snapshot FROM history WHERE record_id = ? ORDER BY version", (reference["ref"]["record_id"],)
    )]
    assert [item["state"] for item in history] == ["active"] * 4 + ["trash"]


@pytest.mark.parametrize("operation", ["record.create", "record.update"])
@pytest.mark.parametrize("scope", [CARS, "declarative"])
@pytest.mark.parametrize("right", ["record.read", "effect.read"])
def test_snapshot_writes_require_current_read_grants(host, operation, scope, right):
    open_db, authority, grants, approvals = host
    db = open_db(CARS)
    cars = attach(OperationRegistry(), db, CARS, initialize=True)
    activate(cars, authority, approvals, (FIXTURES / "cars-r1.json").read_bytes(), None)
    activate(cars, authority, approvals, (FIXTURES / "cars-r2.json").read_bytes(), 1)
    options = {"revision": 2, "authority": authority}
    original = cars.call("record.create", {"fields": {"model": "Synthetic sentinel"}},
                         request_id="seed", **options)["record"]
    if operation == "record.update":
        inputs = {"ref": original["ref"], "version": 1, "fields": {"mileage": 9}}
    else:
        inputs = {"fields": {"model": "Synthetic new record", "mileage": 9}}

    def request():
        return cars.call(operation, inputs, request_id="u", **options)

    def assert_denied_without_changes():
        before = tuple(db.iterdump()), db.total_changes
        grants.remove((scope, right))
        with pytest.raises(ModuleError) as exc:
            cars.call("record.read", {"ref": original["ref"]}, **options)
        check_code(exc, "operation_unavailable")
        with pytest.raises(ModuleError) as exc:
            request()
        check_code(exc, "operation_unavailable")
        assert (tuple(db.iterdump()), db.total_changes) == before
        grants.add((scope, right))

    assert_denied_without_changes()
    response = request()
    expected_model = "Synthetic sentinel" if operation == "record.update" else "Synthetic new record"
    assert response["record"]["fields"] == {"model": expected_model, "mileage": 9}
    assert_denied_without_changes()
    before_replay = tuple(db.iterdump()), db.total_changes
    assert request() == response
    assert (tuple(db.iterdump()), db.total_changes) == before_replay


def test_apiary_filter_pagination_and_identity(host):
    open_db, authority, _, approvals = host
    registry = OperationRegistry()
    db = open_db(APIARY)
    apiary = attach(registry, db, APIARY, initialize=True)
    payload = (FIXTURES / "apiary.json").read_bytes()
    assert activate(apiary, authority, approvals, payload, None) == 1

    def call(operation, inputs, key=None, actor=authority):
        return apiary.call(f"record.{operation}", inputs, revision=1, authority=actor, request_id=key)

    rows = [
        {"label": "Hive A", "inspection": "2026-01-01", "occupied": False, "honey_kg": None},
        {"label": "Hive B", "inspection": "2026-01-02", "occupied": True, "honey_kg": 0},
        {"label": "", "inspection": "2026-01-03", "occupied": False},
        {"label": "Hive C", "inspection": "2026-01-04", "occupied": True, "honey_kg": 2.5},
    ]
    records = [call("create", {"fields": row}, key=str(index))["record"] for index, row in enumerate(rows)]
    query = {"text": "Hive", "filter": {"gte": {"honey_kg": 0}}}
    page = call("search", {"query": query, "limit": 1})
    assert page["next_offset"] == 1
    last = call("search", {"query": query, "limit": 1, "offset": page["next_offset"]})
    assert last["next_offset"] is None
    expected = sorted([records[1], records[3]], key=lambda item: item["ref"]["record_id"])
    assert page["items"] + last["items"] == expected
    assert call("list", {"query": {"filter": {"eq": {"honey_kg": None}}}})["items"] == [records[0]]
    assert call("list", {"query": {"filter": {"eq": {"label": ""}}}})["items"] == [records[2]]
    assert len(call("list", {"query": {"filter": {"eq": {"occupied": False}}}})["items"]) == 2
    for filter_value in ({"gt": {"occupied": False}}, {"eq": {"unknown": 0}}, {"eq": {"honey_kg": False}},
                         {"eq": {"honey_kg": 0}, "lt": {"honey_kg": 1}}):
        with pytest.raises(ModuleError) as exc:
            call("list", {"query": {"filter": filter_value}})
        check_code(exc, "invalid_arguments")
    before = tuple(db.iterdump())
    for module, profile in ((CARS, PROFILE), (APIARY, "other-profile")):
        with pytest.raises(ModuleError) as exc:
            attach(registry, db, module, profile=profile)
        check_code(exc, "invalid_pilot_storage")
    with pytest.raises(ModuleError) as exc:
        attach(registry, db, "builtin.contacts", initialize=True)
    check_code(exc, "invalid_pilot_identity")
    for actor in (replace(authority, profile_id="wrong"),
                  replace(authority, access=replace(authority.access, channel="mcp"))):
        with pytest.raises(ModuleError) as exc:
            call("list", {}, actor=actor)
        check_code(exc, "operation_unavailable")
    with pytest.raises(ModuleError) as exc:
        call("unknown", {})
    check_code(exc, "operation_unavailable")
    assert tuple(db.iterdump()) == before
    db.close()
    apiary = attach(OperationRegistry(), open_db(APIARY), APIARY)
    assert call("read", {"ref": records[3]["ref"]}) == {"record": records[3]}


def test_activation_conflict_and_transaction_interrupt(host):
    open_db, authority, _, approvals = host
    registry = OperationRegistry()
    db = open_db(CARS)
    cars = attach(registry, db, CARS, initialize=True)
    peer_db = open_db(CARS)
    peer = attach(registry, peer_db, CARS)
    first = (FIXTURES / "cars-r1.json").read_bytes()
    second = (FIXTURES / "cars-r2.json").read_bytes()
    activate(cars, authority, approvals, first, None)
    changed = json.loads(second)
    changed["name"] = "Alternate"
    alternate = json.dumps(changed).encode()
    assert peer.propose(alternate, expected=1, authority=authority)["revision"] == 2
    db.execute("BEGIN IMMEDIATE")
    try:
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            activate(peer, authority, approvals, alternate, 1)
    finally:
        db.execute("ROLLBACK")

    def fail_commit(action, argument, *_):
        if action == sqlite3.SQLITE_TRANSACTION and argument == "COMMIT":
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    db.set_authorizer(fail_commit)
    with pytest.raises(sqlite3.DatabaseError):
        activate(cars, authority, approvals, second, 1)
    db.set_authorizer(None)
    assert peer.export(authority) == first
    assert peer.revisions(authority) == (1,)
    assert activate(cars, authority, approvals, second, 1) == 2
    assert activate(cars, authority, approvals, second, 1) == 2
    with pytest.raises(ModuleError) as exc:
        activate(peer, authority, approvals, alternate, 1)
    check_code(exc, "definition_revision_conflict")

    for changes in (
        {"fields": {}},
        {"fields": {"model": {"type": "integer"}, "mileage": {"type": "integer", "required": False}}},
        {"operations": json.loads(second)["operations"][1:]},
    ):
        proposed = {**json.loads(second), "revision": 3, **changes}
        with pytest.raises(ModuleError) as exc:
            cars.propose(json.dumps(proposed).encode(), expected=2, authority=authority)
        check_code(exc, "incompatible_definition")

    def fail_event(action, table, *_):
        if action == sqlite3.SQLITE_INSERT and table == "outbox":
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    before = tuple(db.iterdump())
    db.set_authorizer(fail_event)
    with pytest.raises(sqlite3.DatabaseError):
        cars.call("record.create", {"fields": {"model": "Synthetic"}}, revision=2,
                  authority=authority, request_id="interrupted")
    db.set_authorizer(None)
    assert tuple(db.iterdump()) == before


def test_unknown_storage_is_read_only(host):
    open_db, _, _, _ = host
    db = open_db(CARS)
    db.execute("CREATE TABLE stranger (value TEXT)")
    before = tuple(db.iterdump())
    for initialize in (False, True):
        with pytest.raises(ModuleError) as exc:
            attach(OperationRegistry(), db, CARS, initialize=initialize)
        check_code(exc, "invalid_pilot_storage")
    assert tuple(db.iterdump()) == before
