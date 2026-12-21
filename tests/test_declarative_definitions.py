"""BTS-SCHEMA-004-B source checks with synthetic definitions and rights."""

from dataclasses import replace
from decimal import Decimal
import json
from pathlib import Path

import pytest

from cerebro.application.definitions.format import DefinitionError, load_definition
from cerebro.application.definitions.store import DefinitionStore
from cerebro.application.definitions.types import Port, ValueType
from cerebro.application.operations import (
    ContractAccess, Effect, Operation, OperationContract, OperationRegistry, Parameter,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "definitions"
CHAIN = ("garden", "garden-read", "forge-summary", "garden-workflow")


def fixture_bytes(name):
    return (FIXTURES / f"{name}.json").read_bytes()


def example(name):
    return json.loads(fixture_bytes(name))


def encode(document):
    return json.dumps(document).encode()


def never_execute(*_args, **_kwargs):
    pytest.fail("Definition registration or discovery invoked an executor")


@pytest.fixture
def context():
    registry = OperationRegistry()
    record = Port(ValueType("record"))
    records = Port(ValueType("array", items=record.value_type))
    text = Port(ValueType("string"))
    fields = Port(ValueType("object", fields={
        "model": text, "mileage": Port(ValueType("integer"), required=False),
    }))
    query = Port(ValueType("object", fields={"filter": Port(ValueType("string"), required=False)}), required=False)
    grants = set()
    for verb, effect, inputs, outputs in (
        ("create", Effect.WRITE, {"fields": fields}, {"record": record}),
        ("read", Effect.READ, {"record": record}, {"record": record}),
        ("update", Effect.WRITE, {"record": record, "fields": fields}, {"record": record}),
        ("delete", Effect.WRITE, {"record": record}, {"deleted": Port(ValueType("boolean"))}),
        ("list", Effect.READ, {"query": query}, {"records": records}),
        ("search", Effect.READ, {"term": text, "query": query}, {"records": records}),
    ):
        right = f"record.{verb}"
        registry.register_contract(OperationContract(
            right, 1, "records", effect, inputs, outputs, frozenset({right}), frozenset({"internal"}),
        ), never_execute)
        for scope in ("records", "demo.cars", "demo.garden"):
            grants.add((scope, f"effect.{effect.value}"))
            if verb != "delete":
                grants.add((scope, right))
    for name in (*CHAIN, "cars-r1"):
        grants.add((example(name)["id"], "definition.read"))
    grants.add(("scripts.observation_summary", "script.use"))
    access = ContractAccess("internal", lambda scope, right: (scope, right) in grants)
    store = DefinitionStore(registry, script_exists=lambda key, version: (key, version) == (
        "scripts.observation_summary", 2,
    ))
    return registry, access, store, grants


def test_local_resources_ignore_cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for name in (*CHAIN, "cars-r1", "cars-r2"):
        assert load_definition(fixture_bytes(name)) == example(name)


@pytest.mark.parametrize(("payload", "code"), [
    (b'{"schema_version":"2.0"}', "unsupported_schema_version"),
    (b'{"format":1,"kind":"module","id":"demo.cars"}', "invalid_structure"),
    (b'{"schema_version":"1.0","kind":"catalog"}', "invalid_kind"),
    (b'{"a":{"private_key":1,"private_key":2}}', "duplicate_key"),
    (b'{"x":NaN}', "invalid_number"),
    (b'{"x":Infinity}', "invalid_number"),
    (b'{"x":-Infinity}', "invalid_number"),
    (b'{"x":1e1000}', "invalid_number"),
    (b'{"x":"\\ud800"}', "invalid_unicode"),
    (b'\xff', "invalid_unicode"),
    (b'{"x":}', "invalid_json"),
    (b" " * 65537, "limit_exceeded"),
    (b"[" * 33 + b"]" * 33, "limit_exceeded"),
    (b"[" + b"0," * 128 + b"0]", "limit_exceeded"),
    (b"[" + (b"[" + b"0," * 63 + b"0],") * 64 + b"0]", "limit_exceeded"),
    (b'"' + b"x" * 4097 + b'"', "limit_exceeded"),
    (b"1" * 65, "limit_exceeded"),
])
def test_parser_rejects_unsafe_json_without_echo(payload, code):
    with pytest.raises(DefinitionError) as raised:
        load_definition(payload)
    assert raised.value.code == code
    assert raised.value.location
    assert "private_key" not in str(raised.value)


@pytest.mark.parametrize("property_name", ["$ref", "execute", "grant", "migrations", "sql", "private_field"])
def test_unknown_members_are_rejected_without_echo(property_name):
    document = example("cars-r1")
    document[property_name] = "private_value"
    with pytest.raises(DefinitionError) as raised:
        load_definition(encode(document))
    assert raised.value.code == "invalid_structure"
    assert property_name not in str(raised.value)
    assert "private_value" not in str(raised.value)


@pytest.mark.parametrize(("name", "path", "value"), [
    ("cars-r1", ("id",), "https://host/cars"),
    ("cars-r1", ("id",), "demo.cars\n"),
    ("cars-r1", ("revision",), 1.0),
    ("cars-r1", ("revision",), False),
    ("cars-r1", ("operations", 0, "contract_version"), 1.0),
    ("cars-r1", ("fields", "model"), {"type": "string", "items": {"type": "number"}}),
    ("cars-r1", ("fields", "model"), {"type": "array"}),
    ("cars-r1", ("fields", "model"), {"type": "object"}),
    ("garden-read", ("module", "revision"), 1.0),
    ("garden-read", ("module", "id"), "../garden"),
    ("forge-summary", ("script", "version"), 2.0),
    ("forge-summary", ("script", "resource_id"), "/tmp/script.py"),
    ("forge-summary", ("script",), {"resource_id": "scripts.safe", "version": 1, "contents": "private_value"}),
    ("garden-workflow", ("trigger", "predecessor"), "read"),
])
def test_definition_shapes_are_closed(name, path, value):
    document = example(name)
    parent = document
    for part in path[:-1]:
        parent = parent[part]
    parent[path[-1]] = value
    with pytest.raises(DefinitionError, match="invalid_structure"):
        load_definition(encode(document))


def test_annotations_are_inert_scalars():
    document = example("cars-r1")
    document["annotations"] = {"x_note": "ordinary text with [ and { and an escaped quote \"",
                               "x_metric": 0.5, "x_empty": ""}
    result = load_definition(encode(document))
    assert result["annotations"]["x_metric"] == Decimal("0.5")
    document["annotations"]["x_note"] = {"execute": "private_value"}
    with pytest.raises(DefinitionError, match="invalid_structure"):
        load_definition(encode(document))


def test_values_are_strict_and_optionality_is_presence():
    object_type = ValueType("object", fields={
        "text": Port(ValueType("string")),
        "flag": Port(ValueType("boolean"), required=False),
        "count": Port(ValueType("integer", nullable=True), required=False),
    })
    for value in ({"text": ""}, {"text": "", "flag": False, "count": 0}, {"text": "", "count": None}):
        assert object_type.accepts(value)
    for value in ({}, {"text": None}, {"text": "", "flag": 0}, {"text": "", "count": 0.0}, {"text": "", "x": 1}):
        assert not object_type.accepts(value)
    assert ValueType("null").accepts(None)
    assert ValueType("number").accepts(0)
    assert not ValueType("number").accepts(False)
    assert not ValueType("number").accepts(float("nan"))
    assert ValueType("date").accepts("2024-02-29")
    assert not ValueType("date").accepts("2025-02-29")
    assert not ValueType("date").accepts("20240229")
    assert ValueType("array", items=ValueType("boolean")).accepts([False])
    assert not ValueType("array", items=ValueType("boolean")).accepts([0])
    assert ValueType("record").accepts({"module_id": "demo.cars", "record_id": "123"})
    assert not ValueType("record").accepts({"module_id": "demo.cars", "record_id": "../private"})
    assert ValueType("file").accepts({"kind": "file", "artifact_id": "1234_abcd"})
    assert not ValueType("file").accepts("/tmp/file")
    assert not ValueType("image").accepts({"kind": "image", "artifact_id": "https://host/path"})
    assert not ValueType("image").accepts({"kind": "file", "artifact_id": "1234_abcd"})
    assert ValueType("image").can_flow_to(ValueType("artifact"))
    assert not ValueType("artifact").can_flow_to(ValueType("image"))


def test_registry_pages_details_channel_and_revocation(context):
    registry, access, _, grants = context
    first, cursor = registry.list_contracts(access=access, area="records", limit=2)
    assert [row.id for row in first] == ["record.create", "record.list"]
    assert cursor == 2 and not hasattr(first[0], "handler") and not hasattr(first[0], "inputs")
    second, cursor = registry.list_contracts(access=access, area="records", limit=2, offset=cursor)
    assert [row.id for row in second] == ["record.read", "record.search"]
    last, cursor = registry.list_contracts(access=access, area="records", limit=2, offset=cursor)
    assert [row.id for row in last] == ["record.update"]
    assert cursor is None
    assert registry.list_contracts(access=access, area="another") == ((), None)
    search = registry.describe_contract("record.search", 1, access=access)
    assert search.inputs["query"].value_type.fields["filter"].value_type.kind == "string"
    assert search.required_rights == {"record.search"}
    assert registry.describe_contract("query.filter", 1, access=access) is None
    assert registry.describe_contract("record.search", 2, access=access) is None
    assert registry.describe_contract("record.delete", 1, access=access) is None
    assert registry.describe_contract("record.search", 1, access=replace(access, channel="mcp")) is None
    grants.remove(("records", "record.search"))
    assert registry.describe_contract("record.search", 1, access=access) is None
    assert [row.id for row in registry.list_contracts(access=access)[0]] == [
        "record.create", "record.list", "record.read", "record.update",
    ]


def test_contract_evolution_preserves_pinned_contracts(context):
    registry, access, _, _ = context
    original = registry.describe_contract("record.read", 1, access=access)
    optional = Port(ValueType("integer"), required=False)
    next_version = replace(original, contract_version=2, inputs={**original.inputs, "limit": optional})
    for invalid in (
        replace(original, description="conflicting version"),
        replace(next_version, outputs={}),
        replace(next_version, effect=Effect.WRITE),
        replace(next_version, inputs={**original.inputs, "limit": replace(optional, required=True)}),
        replace(next_version, outputs={"record": replace(original.outputs["record"], required=False)}),
    ):
        with pytest.raises(ValueError, match="Incompatible operation contract"):
            registry.register_contract(invalid, never_execute)
        assert registry.describe_contract("record.read", 2, access=access) is None
        assert registry.describe_contract("record.read", 1, access=access) is original
    registry.register_contract(next_version, never_execute)
    assert registry.describe_contract("record.read", 1, access=access) is original
    assert registry.describe_contract("record.read", 2, access=access) is next_version
    with pytest.raises(TypeError):
        next_version.inputs["new"] = optional


def test_cars_revisions_require_the_explicit_delete_grant(context):
    registry, access, store, grants = context
    store.register(fixture_bytes("cars-r1"), access=access)
    store.register(fixture_bytes("cars-r1"), access=access)
    before = store.describe("module", "demo.cars", 1, access=access)
    with pytest.raises(DefinitionError, match="dependency_unavailable"):
        store.register(fixture_bytes("cars-r2"), access=access)
    grants.add(("records", "record.delete"))
    with pytest.raises(DefinitionError, match="dependency_unavailable"):
        store.register(fixture_bytes("cars-r2"), access=access)
    grants.add(("demo.cars", "record.delete"))
    assert store.describe("module", "demo.cars", 2, access=access) is None
    store.register(fixture_bytes("cars-r2"), access=access)
    after = store.describe("module", "demo.cars", 2, access=access)
    assert before == example("cars-r1")
    assert after == example("cars-r2")
    assert not after["fields"]["mileage"]["required"]
    create = registry.describe_contract("record.create", 1, access=access)
    assert create.inputs["fields"].value_type.accepts({"model": "Example", "mileage": 0})
    after["fields"].clear()
    assert store.describe("module", "demo.cars", 2, access=access) == example("cars-r2")
    grants.remove(("demo.cars", "record.delete"))
    assert store.describe("module", "demo.cars", 2, access=access) is None
    assert store.describe("module", "demo.cars", 1, access=access) == before
    attempted_replacement = {**before, "revision": 2}
    with pytest.raises(DefinitionError, match="dependency_unavailable"):
        store.register(encode(attempted_replacement), access=access)
    grants.add(("demo.cars", "record.delete"))
    assert store.describe("module", "demo.cars", 2, access=access) == example("cars-r2")


def test_conflicts_duplicates_and_missing_contract_leave_store_unchanged(context):
    _, access, store, _ = context
    store.register(fixture_bytes("cars-r1"), access=access)
    conflicting = example("cars-r1")
    conflicting["name"] = "Different name"
    duplicate = example("cars-r2")
    duplicate["operations"] = [duplicate["operations"][0]] * 2
    missing = example("cars-r2")
    missing["operations"] = [{"id": "record.unknown", "contract_version": 1}]
    for document, code in ((conflicting, "revision_conflict"), (duplicate, "duplicate_operation"),
                           (missing, "dependency_unavailable")):
        with pytest.raises(DefinitionError, match=code):
            store.register(encode(document), access=access)
        assert store.describe("module", "demo.cars", 1, access=access) == example("cars-r1")
        assert store.describe("module", "demo.cars", 2, access=access) is None


def test_pinned_garden_workflow_resolves_and_revocation_propagates(context):
    _, access, store, grants = context
    for name in CHAIN:
        store.register(fixture_bytes(name), access=access)
    workflow_id = "demo.garden_summary"
    assert store.describe("workflow", workflow_id, 1, access=access) == example("garden-workflow")
    for grant in (("demo.garden", "record.read"), ("demo.garden_read", "definition.read"),
                  ("scripts.observation_summary", "script.use")):
        grants.remove(grant)
        assert store.describe("workflow", workflow_id, 1, access=access) is None
        grants.add(grant)


def test_unavailable_dependency_codes_are_identical(context):
    _, access, store, grants = context
    store.register(fixture_bytes("garden"), access=access)
    missing = example("garden-read")
    missing["module"]["revision"] = 2
    with pytest.raises(DefinitionError) as absent:
        store.register(encode(missing), access=access)
    grants.remove(("demo.garden", "definition.read"))
    with pytest.raises(DefinitionError) as denied:
        store.register(fixture_bytes("garden-read"), access=access)
    assert str(absent.value) == str(denied.value)
    grants.add(("demo.garden", "definition.read"))
    missing = example("garden-read")
    missing["operation"]["contract_version"] = 2
    with pytest.raises(DefinitionError, match="dependency_unavailable"):
        store.register(encode(missing), access=access)
    script = example("forge-summary")
    script["script"]["version"] = 3
    with pytest.raises(DefinitionError, match="dependency_unavailable"):
        store.register(encode(script), access=access)


@pytest.mark.parametrize(("change", "code"), [
    ("producer", "unknown_port"),
    ("consumer", "unknown_port"),
    ("output", "unknown_port"),
    ("missing", "missing_input"),
    ("optional", "incompatible_port"),
    ("wrong_type", "incompatible_port"),
    ("cycle", "workflow_cycle"),
    ("duplicate_step", "duplicate_step"),
    ("duplicate_link", "duplicate_link"),
    ("branch", "nonlinear_workflow"),
])
def test_workflow_rejects_invalid_wiring(context, change, code):
    _, access, store, _ = context
    forged = example("forge-summary")
    forged["outputs"]["record"] = {"type": "record"}
    for name in ("garden", "garden-read"):
        store.register(fixture_bytes(name), access=access)
    store.register(encode(forged), access=access)
    workflow = example("garden-workflow")
    links = workflow["links"]
    selected = workflow["trigger"]["fields"]["selected"]
    match change:
        case "producer":
            links[0]["from"]["port"] = "missing"
        case "consumer":
            links[0]["to"]["port"] = "missing"
        case "output":
            workflow["outputs"]["summary"]["port"] = "missing"
        case "missing":
            links.pop()
        case "optional":
            selected["required"] = False
        case "wrong_type":
            selected["type"] = "string"
        case "cycle":
            links[0]["from"].update(source="summarize", port="record")
        case "duplicate_step":
            workflow["steps"].append(workflow["steps"][0])
        case "duplicate_link":
            links.append(links[0])
        case "branch":
            links[1]["from"] = dict(links[0]["from"])
    with pytest.raises(DefinitionError, match=code):
        store.register(encode(workflow), access=access)
    assert store.describe("workflow", workflow["id"], 1, access=access) is None


def test_existing_registry_discovery_validation_and_forge_alias(context):
    from cerebro.application.execution import registry as execution_registry

    registry, access, _, _ = context
    param = Parameter("integer", "Legacy integer")
    legacy = Operation("example_read", "Legacy example", "example", Effect.READ,
                       never_execute, {"count": param}, ("count",))
    registry.register(legacy)
    assert registry.get("example_read") is legacy
    assert registry.get("record.read") is None
    assert registry.list() == registry.list(group="example") == (legacy,)
    assert registry.list(group="records") == ()
    assert legacy.validate({"count": 1.0}) is None
    assert param.normalize(1.0) == 1
    assert legacy.validate({"count": False})
    with pytest.raises(ValueError, match="Duplicate operation"):
        registry.register(legacy)
    alias = execution_registry.get("forge_tool_help")
    original = execution_registry.get("forge_show")
    assert alias.handler is original.handler
    assert alias.schema() == original.schema()
    assert execution_registry.list_contracts(access=access) == ((), None)
