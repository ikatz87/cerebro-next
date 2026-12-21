"""Source-only tests for the internal Contacts read bindings."""

from contextlib import ExitStack, closing, contextmanager
from dataclasses import dataclass, replace
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3

import pytest

from cerebro.application.contacts import compose_declarative_contacts, register_contacts
from cerebro.application.definitions.format import DefinitionError
from cerebro.application.definitions.record_pilot import Confirmation, PilotAuthority, RecordPilot
from cerebro.application.operations import (
    ContractAccess, Effect, OperationContract, OperationRegistry, WorkspaceContext, execute,
)
from cerebro.core.profiles import PROFILE_VERSION
from cerebro.module_sdk import ModuleError
from cerebro.modules import contacts


PROFILE = "824d418a-8423-4aac-a625-75d40ddf6a00"


@dataclass
class Pilot:
    store: object
    access: ContractAccess
    context: WorkspaceContext
    grants: set
    db: sqlite3.Connection
    opened: list
    legacy: OperationRegistry

    def call(self, operation, inputs, *, revision=1, access=None, context=None):
        return self.store.execute_read_node(f"builtin.contacts_{operation}", revision, inputs,
                                            access=access or self.access, context=context or self.context)

    def existing(self, operation, **arguments):
        result = execute(self.context, self.legacy.get(f"cerebro_contacts_{operation}"), arguments)
        assert result["status"] == "ok", result
        return result["data"]

    def add(self, contact_id, name, *, deleted_at=None):
        with self.db:
            self.db.execute(
                "INSERT INTO contacts (id, name, surname, email, deleted_at) VALUES (?, ?, ?, ?, ?)",
                (contact_id, name, f"Synthetic {contact_id}", "private@example.invalid", deleted_at),
            )


def private_json(path, document):
    path.write_text(json.dumps(document, sort_keys=True) + "\n", encoding="utf-8")
    path.chmod(0o600)


@pytest.fixture
def pilot(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    private = root / ".cerebro"
    private.mkdir(mode=0o700)
    private_json(private / "profile.json", {
        "root": str(root), "uid": os.getuid(), "schema_version": PROFILE_VERSION, "profile_id": PROFILE,
    })
    node_ids = {"builtin.contacts", "builtin.contacts_read", "builtin.contacts_search", "builtin.contacts_list"}
    grants = {(node, "definition.read") for node in node_ids}
    grants.update((scope, right) for scope in ("contacts", "builtin.contacts")
                  for right in ("effect.read", "record.read", "record.search", "record.list"))
    access = ContractAccess("internal", lambda scope, right: (scope, right) in grants)
    context = WorkspaceContext(root, frozenset({Effect.READ, Effect.WRITE}), frozenset({"contacts"}),
                               expected_profile_id=PROFILE)
    legacy = OperationRegistry()
    register_contacts(legacy, mcp=True)
    opened = []
    with closing(sqlite3.connect(":memory:")) as db:
        db.row_factory = sqlite3.Row
        db.executescript("""
            CREATE TABLE contacts (
                id INTEGER PRIMARY KEY, name TEXT NOT NULL, surname TEXT, phone TEXT, email TEXT,
                city TEXT, company TEXT, is_favorite INTEGER DEFAULT 0, updated_at TEXT,
                deleted_at TEXT, nickname TEXT, "groups" TEXT DEFAULT '[]', tags TEXT DEFAULT '[]'
            );
            CREATE TABLE relations (id INTEGER PRIMARY KEY, contact_id INTEGER, target_id INTEGER, type TEXT);
        """)

        @contextmanager
        def open_test_storage(selected_root, *, migrate=False):
            assert selected_root == root
            assert not migrate
            opened.append(selected_root)
            db.execute("PRAGMA query_only = ON")
            try:
                with db:
                    db.execute("BEGIN")
                    yield db
            finally:
                db.execute("PRAGMA query_only = OFF")

        # Replace only the Contacts storage context; registration and activation use real checks.
        monkeypatch.setattr(contacts, "_read_database", open_test_storage)
        store = compose_declarative_contacts(access=access, registry=legacy)
        harness = Pilot(store, access, context, grants, db, opened, legacy)
        for contact_id in range(1, 11):
            harness.add(contact_id, "Marko" if contact_id in {2, 7} else f"Person {contact_id}")
        harness.add(15, "Marko", deleted_at="2026-01-01")
        yield harness


def project(record):
    return {key: record[key] for key in ("id", "name", "entity_ref")}


def test_contacts_and_two_json_modules_share_registry(pilot, tmp_path):
    fixtures = Path(__file__).parent / "fixtures" / "definitions" / "record-pilot"
    modules = (
        ("demo.cars", "cars-r1.json", {"model": "Shared"}),
        ("demo.apiary", "apiary.json", {"label": "Shared", "inspection": "2026-02-01", "occupied": False}),
    )
    rights = {
        "definition.read", "definition.use", "definition.edit", "definition.activate",
        "effect.read", "effect.write", "record.create", "record.read", "record.list", "record.search",
    }
    pilot.grants.update((scope, right) for scope in ("declarative", *(module[0] for module in modules))
                        for right in rights)
    active = []
    with ExitStack() as connections:
        for module, filename, fields in modules:
            path = tmp_path / f"{module}.sqlite"
            path.touch(mode=0o600, exist_ok=False)
            connection = connections.enter_context(closing(sqlite3.connect(path, isolation_level=None)))
            instance = RecordPilot(pilot.legacy, connection, profile_id=PROFILE, module_id=module, initialize=True)
            payload = (fixtures / filename).read_bytes()
            confirmation = Confirmation(PROFILE, module, "definition.activate", None, sha256(payload).hexdigest())
            authority = PilotAuthority(PROFILE, pilot.access, lambda value, expected=confirmation: value == expected)
            assert instance.activate(payload, expected=None, authority=authority) == 1
            options = {"revision": 1, "authority": authority}
            record = instance.call("record.create", {"fields": fields}, request_id="create", **options)["record"]
            active.append((instance, options, record))
        for index, (instance, options, record) in enumerate(active):
            assert instance.call("record.read", {"ref": record["ref"]}, **options) == {"record": record}
            assert instance.call("record.list", {}, **options)["items"] == [record]
            assert instance.call("record.search", {"query": {"text": "Shared"}}, **options)["items"] == [record]
            with pytest.raises(ModuleError) as exc:
                instance.call("record.read", {"contact_id": 7}, **options)
            assert exc.value.code == "invalid_arguments"
            with pytest.raises(ModuleError) as exc:
                instance.call("record.read", {"ref": active[1 - index][2]["ref"]}, **options)
            assert exc.value.code == "record_not_found"
            assert pilot.call("read", {"contact_id": 7})["data"]["contact"]["id"] == 7
            assert len(pilot.call("search", {"name": "Marko"})["data"]["items"]) == 2
            assert len(pilot.call("list", {})["data"]["items"]) == 10


def rejected(result, code):
    assert result["error"]["code"] == code, result
    assert set(result) == {"status", "error"}


def test_search_candidates_and_selected_read(pilot):
    for filter_name in ("name", "query"):
        inputs = {filter_name: "Marko"}
        expected = [project(item) for item in pilot.existing("search", **inputs)]
        assert expected == [
            {"id": 2, "name": "Marko", "entity_ref": "contacts:contact:2"},
            {"id": 7, "name": "Marko", "entity_ref": "contacts:contact:7"},
        ]
        assert pilot.call("search", inputs) == {"status": "ok", "data": {"items": expected}}
        assert pilot.call("search", {**inputs, "limit": 1})["data"]["items"] == expected[:1]
    selected = pilot.existing("get", contact_id=7)
    assert selected["surname"] == "Synthetic 7"
    assert pilot.call("read", {"contact_id": 7})["data"] == {"contact": project(selected)}
    for contact_id in (15, 99):
        rejected(pilot.call("read", {"contact_id": contact_id}), "contact_not_found")
    for contact_id in (0, True, "7", 7.0, 2**63):
        rejected(pilot.call("read", {"contact_id": contact_id}), "invalid_arguments")


def test_pagination_reads_current_source_without_mutation(pilot):
    for count in (10, 11):
        if count == 11:
            pilot.add(23, "Fresh")
        before = tuple(pilot.db.iterdump()), pilot.db.total_changes
        offset = 0
        seen = []
        while offset is not None:
            result = pilot.call("list", {"limit": 5, "offset": offset})
            reference = pilot.existing("overview", detail="list", limit=5, offset=offset)
            assert result == {"status": "ok", "data": {
                "items": [project(item) for item in reference["items"]],
                "next_offset": reference["next_offset"], "has_more": reference["has_more"],
            }}
            assert reference["total"] == count
            seen.extend(result["data"]["items"])
            offset = result["data"]["next_offset"]
        ids = [*range(1, 11), *([23] if count == 11 else [])]
        assert [item["id"] for item in seen] == ids
        assert [item["entity_ref"] for item in seen] == [f"contacts:contact:{item}" for item in ids]
        if count == 11:
            assert seen[-1] == {"id": 23, "name": "Fresh", "entity_ref": "contacts:contact:23"}
        assert (tuple(pilot.db.iterdump()), pilot.db.total_changes) == before


def test_current_authorization_and_pin_before_domain_call(pilot, monkeypatch):
    inputs = {"name": "Marko"}
    node = "builtin.contacts_search"
    assert pilot.store.describe("node", node, 1, access=pilot.access)
    assert pilot.call("search", inputs)["status"] == "ok"

    def forbidden(*args, **kwargs):
        pytest.fail("Denied invocation reached a Contacts domain reader")

    monkeypatch.setattr(contacts, "find_contacts", forbidden)
    monkeypatch.setattr(contacts, "get_contact", forbidden)
    monkeypatch.setattr(contacts, "page_contacts", forbidden)
    for grant in (("builtin.contacts", "record.search"), ("contacts", "effect.read"),
                  (node, "definition.read"), ("builtin.contacts", "definition.read")):
        pilot.grants.remove(grant)
        rejected(pilot.call("search", inputs), "operation_unavailable")
        pilot.grants.add(grant)
    rejected(pilot.call("search", inputs, access=replace(pilot.access, channel="mcp")), "operation_unavailable")
    rejected(pilot.call("search", inputs, context=replace(pilot.context, allowed_modules=frozenset())),
             "operation_unavailable")
    rejected(pilot.call("search", inputs, context=replace(pilot.context, allowed_modules=None)),
             "operation_unavailable")
    rejected(pilot.call("search", inputs, context=replace(pilot.context, allowed_effects=frozenset({Effect.WRITE}))),
             "operation_unavailable")
    rejected(pilot.call("search", inputs, context=replace(pilot.context, expected_profile_id=None)),
             "operation_unavailable")
    rejected(pilot.call("search", inputs, context=replace(pilot.context, expected_profile_id="wrong")),
             "binding_invalid")
    rejected(pilot.call("search", inputs, revision=2), "operation_unavailable")
    rejected(pilot.call("search", inputs, context=replace(pilot.context, root=pilot.context.root.parent)),
             "workspace_not_registered")

    changed = pilot.store.describe("node", node, 1, access=pilot.access)
    changed["operation"]["contract_version"] = 2
    with pytest.raises(DefinitionError, match="dependency_unavailable"):
        pilot.store.register(json.dumps(changed).encode(), access=pilot.access)
    changed["operation"] = {"id": "record.read", "contract_version": 1}
    with pytest.raises(DefinitionError, match="revision_conflict"):
        pilot.store.register(json.dumps(changed).encode(), access=pilot.access)
    module = pilot.store.describe("module", "builtin.contacts", 1, access=pilot.access)
    module["revision"] = 2
    pilot.store.register(json.dumps(module).encode(), access=pilot.access)
    changed.update(revision=2, module={"id": "builtin.contacts", "revision": 2},
                   operation={"id": "record.search", "contract_version": 1})
    pilot.store.register(json.dumps(changed).encode(), access=pilot.access)
    assert pilot.store.describe("node", node, 2, access=pilot.access)
    rejected(pilot.call("search", inputs, revision=2), "operation_unavailable")

    modules = pilot.context.root / ".cerebro/modules"
    modules.mkdir(mode=0o700)
    private_json(modules / "contacts.inactive", {
        "module": "contacts", "root": str(pilot.context.root), "profile_id": PROFILE,
    })
    rejected(pilot.call("search", inputs), "module_disabled")
    assert len(pilot.opened) == 1


@pytest.mark.parametrize(("node", "inputs"), [
    ("read", {"contact_id": 15, "include_deleted": True}),
    ("list", {"detail": "statistics"}),
    ("list", {"detail": "audit"}),
    ("list", {"detail": "trash"}),
    ("list", {"offset": -1}),
    ("list", {"offset": 1000001}),
    ("search", {"name": "Marko", "limit": 1001}),
    ("search", {"limit": 1}),
    ("search", {"name": "Marko", "root": "/elsewhere"}),
])
def test_unwanted_arguments_never_open_storage(pilot, node, inputs):
    rejected(pilot.call(node, inputs), "invalid_arguments")
    assert not pilot.opened


def test_invalid_output_is_rejected_without_payload(pilot, monkeypatch):
    original = contacts.find_contacts

    def malformed(*args, **kwargs):
        records = original(*args, **kwargs)
        records[0]["name"] = 123
        return records

    monkeypatch.setattr(contacts, "find_contacts", malformed)
    rejected(pilot.call("search", {"name": "Marko"}), "invalid_operation_output")
    assert len(pilot.opened) == 1


def test_discoverable_callables_and_write_contracts_cannot_run(pilot):
    registry = OperationRegistry()

    def forbidden(*args, **kwargs):
        pytest.fail("Unbound callable reached execution")

    for effect in (Effect.READ, Effect.WRITE):
        contract = OperationContract(f"example.{effect}", 1, "contacts", effect, {}, {},
                                     frozenset(), frozenset({"internal"}))
        registry.register_contract(contract, forbidden)
    grants = {("contacts", f"effect.{effect}") for effect in Effect}
    grants |= {("builtin.contacts", right) for _, right in grants}
    access = ContractAccess("internal", lambda scope, right: (scope, right) in grants)
    for effect in Effect:
        assert registry.describe_contract(f"example.{effect}", 1, access=access)
        rejected(registry.execute_read_contract(
            f"example.{effect}", 1, module=("builtin.contacts", 1), access=access,
            context=pilot.context, inputs={},
        ), "operation_unavailable")
    assert not pilot.opened


def test_legacy_contacts_operation_shapes():
    native, mcp = OperationRegistry(), OperationRegistry()
    register_contacts(native)
    register_contacts(mcp, mcp=True)
    expected = {"create", "get", "group_update", "groups", "lifecycle", "overview",
                "relations_remove", "relations_replace", "search", "update"}
    for registry in (native, mcp):
        assert {operation.name.removeprefix("cerebro_contacts_") for operation in registry.list()} == expected
        assert registry.get("cerebro_contacts_get").validate({"contact_id": 1, "include_deleted": True}) is None
        for detail in ("statistics", "recent", "audit", "trash"):
            assert registry.get("cerebro_contacts_overview").validate({"detail": detail}) is None
    assert native.get("cerebro_contacts_overview").validate({"detail": "list"})
    assert mcp.get("cerebro_contacts_overview").validate({"detail": "list", "limit": 5, "offset": 5}) is None
