"""E1 source-only checks. All metadata and authority are synthetic and in memory."""

from dataclasses import replace
import json
from uuid import UUID

import pytest

from cerebro.application.contacts import compose_declarative_contacts
from cerebro.application.definitions.format import DefinitionError
from cerebro.application.definitions.record_pilot import _contracts
from cerebro.application.definitions.store import DefinitionStore
from cerebro.application.definitions.workflow_plan import Bindings, PlanError, PlanHost, Predicate, check_plan
from cerebro.application.operations import ContractAccess, OperationRegistry, ReadOperationBinding
from cerebro.module_sdk import ModuleError
from cerebro.modules.forge import service as forge
from cerebro.modules.forge.values import ports
from cerebro.modules.workflows.plan import ToolPin


PROFILE = "synthetic"
NUMBER = {"type": "number"}
TEXT = {"type": "string"}
INTEGER = {"type": "integer"}


def encode(document):
    return json.dumps(document).encode()


def forbidden(*args, **kwargs):
    pytest.fail("Preview reached a reader, writer, script, approval or executor")


def ref(identity, revision=1):
    return {"id": identity, "revision": revision}


def pin(operation):
    return {"id": operation, "contract_version": 1}


def step(name, node):
    return {"id": name, "node": ref(node)}


def link(source, output, target, port):
    return {"from": {"source": source, "port": output}, "to": {"step": target, "port": port}}


def workflow(fields, steps, links, source, port):
    return {
        "schema_version": "1.0", "kind": "workflow", **ref("user.plan"),
        "name": "Synthetic plan", "description": "Check connections",
        "trigger": {"kind": "manual", "fields": fields},
        "steps": steps, "links": links, "outputs": {"result": {"source": source, "port": port}},
    }


class Metadata:
    def __init__(self):
        self.registry = OperationRegistry()
        self.denied = set()
        self.active = {"builtin.contacts": 1}
        self.disabled = set()
        self.tools = {}
        self.access = ContractAccess("internal", lambda scope, right: (scope, right) not in self.denied)
        self.contacts = compose_declarative_contacts(access=self.access, registry=self.registry)
        self.store = DefinitionStore(
            self.registry, profile_id=PROFILE, script_exists=lambda key, version: (key, version) in self.tools,
        )
        self.host = PlanHost(
            PROFILE, self.registry, self.access,
            lambda key, revision: self.contacts if key.startswith("builtin.contacts_") else self.store,
            lambda key: key not in self.disabled, self.active.get, lambda key, version: self.tools.get((key, version)),
        )

    def module(self, key, name, fields, *operations):
        document = {
            "schema_version": "1.0", "kind": "module", **ref(key), "name": name, "fields": fields,
            "operations": [pin(operation) for operation in operations],
        }
        self.active[key] = 1
        for contract, _ in _contracts(document):
            self.registry.bind_module_contract(PROFILE, (key, 1), contract, forbidden)
        self.store.register(encode(document), access=self.access)
        for operation in operations:
            node = {
                "schema_version": "1.0", "kind": "node", "name": name, "mode": "operation",
                **ref(f"{key}.{operation.split('.')[1]}"), "module": ref(key), "operation": pin(operation),
            }
            self.store.register(encode(node), access=self.access)

    def forge_node(self, key, name, source, target, *, kind="Number", required=True, declared=NUMBER):
        resource = f"scripts.{key}"
        operation = {
            "name": "run", "role": "Node",
            "inputs": ports({source: {"type": kind, "required": True}}),
            "outputs": ports({target: {"type": kind, "required": required}}),
        }
        tool = {
            "format": 1, "id": str(UUID(int=len(self.tools) + 1, version=4)), "version": 2,
            "name": name, "description": "Synthetic", "implementation": "Script",
            "executor": {"name": "python", "version": "1", "permissions": []},
            "source": "PRIVATE_SCRIPT_CONTENT", "operations": [operation],
        }
        fingerprint = forge.digest(tool)
        self.tools[resource, 2] = {**tool, "fingerprint": fingerprint, "approved": True}
        node = {
            "schema_version": "1.0", "kind": "node", "mode": "forge", **ref(f"user.{key}"),
            "name": name, "script": {"resource_id": resource, "version": 2},
            "inputs": {source: declared}, "outputs": {target: {**declared, "required": required}},
        }
        self.store.register(encode(node), access=self.access)
        return ToolPin(tool["id"], fingerprint)


@pytest.fixture
def metadata(monkeypatch):
    for method in ("execute_module_contract", "execute_read_contract"):
        monkeypatch.setattr(OperationRegistry, method, forbidden)
    monkeypatch.setattr(ReadOperationBinding, "__call__", forbidden)
    for method in ("run", "tool_result", "check_tool", "approve", "details", "executor_for"):
        monkeypatch.setattr(forge, method, forbidden)
    return Metadata()


@pytest.fixture
def melting(metadata):
    metadata.module("user.materials", "Materijali", {"mass": NUMBER, "sample": NUMBER, "code": TEXT},
                    "record.read")
    metadata.module("user.melts", "Topljenja", {"cost": NUMBER, "note": {**TEXT, "required": False}},
                    "record.create")
    tools = {
        "alloy": metadata.forge_node("alloy", "Legura", "mass", "weight"),
        "loss": metadata.forge_node("loss", "Gubitak", "weight", "net"),
        "cost": metadata.forge_node("cost", "Trošak", "net", "total"),
    }
    plan = workflow(
        {"selected": {"type": "record"}},
        [step("read", "user.materials.read"), step("alloy", "user.alloy"), step("loss", "user.loss"),
         step("cost", "user.cost"), step("save", "user.melts.create")],
        [link("trigger", "selected", "read", "ref"), link("read", "mass", "alloy", "mass"),
         link("alloy", "weight", "loss", "weight"), link("loss", "net", "cost", "net"),
         link("cost", "total", "save", "cost")],
        "cost", "total",
    )
    return plan, Bindings(record_inputs={"selected": ("user.materials", 1)}, tools=tools)


def test_melting_metadata_proposes_only_one_create(metadata, melting):
    plan, bindings = melting
    preview = check_plan(encode(plan), host=metadata.host, bindings=bindings)
    assert preview["structurally_valid"] and not preview["executable"]
    cards = preview["cards"]
    assert [card["node"]["name"] for card in cards] == ["Materijali", "Legura", "Gubitak", "Trošak", "Topljenja"]
    assert preview["links"] == plan["links"]
    assert preview["trigger"]["record_inputs"] == {"selected": ["user.materials", 1]}
    assert cards[0]["output_path"] == ["record", "fields"]
    assert cards[0]["effect"] == "read" and cards[0]["channels"] == ["internal"]
    assert cards[1]["tool"]["fingerprint"] == bindings.tools["alloy"].fingerprint
    assert cards[1]["tool"]["version"] == 2 and cards[1]["tool"]["operation"] == "run"
    assert cards[1]["rights"]["scripts.alloy"] == ["script.use"]
    assert cards[1]["rights"]["forge"] == ["effect.write"]
    assert preview["outputs"]["result"] == {
        "source": "cost", "port": "total", "type": "number", "nullable": False, "required": True,
    }
    create = cards[-1]
    assert create["operation"] == pin("record.create") and create["proposal_only"]
    assert create["module"]["id"] == "user.melts" and create["input_path"] == ["fields"]
    assert create["effect"] == "write" and create["outputs"] == {}
    assert create["inputs"]["cost"]["required"] and not create["inputs"]["note"]["required"]
    rights = {"effect.read", "effect.write", "record.create", "record.read"}
    assert set(create["rights"]["declarative"]) == rights
    assert set(create["rights"]["user.melts"]) == rights | {"definition.read", "definition.use"}
    assert preview["blockers"] == [
        {"step": card["step"], "code": "workflow_channel_unavailable"} for card in cards
    ]
    assert not metadata.registry.list()
    assert "PRIVATE_SCRIPT_CONTENT" not in json.dumps(preview)
    assert "executor" not in json.dumps(preview)


def test_second_pair_and_contacts_share_registry_without_binding_fallback(metadata, melting):
    metadata.module("user.books", "Books", {"title": TEXT}, "record.read")
    metadata.module("user.labels", "Labels", {"caption": TEXT}, "record.create")
    tool = metadata.forge_node("label", "Label", "text", "label", kind="Text", declared=TEXT)
    plan = workflow({"book": {"type": "record"}},
                    [step("read", "user.books.read"), step("label", "user.label"), step("save", "user.labels.create")],
                    [link("trigger", "book", "read", "ref"), link("read", "title", "label", "text"),
                     link("label", "label", "save", "caption")], "label", "label")
    bindings = Bindings(record_inputs={"book": ("user.books", 1)}, tools={"label": tool})
    other = check_plan(encode(plan), host=metadata.host, bindings=bindings)
    assert set(other["cards"][0]["outputs"]) == {"title"}
    assert set(other["cards"][-1]["inputs"]) == {"caption"}
    assert not other["executable"]

    contacts = workflow({"selected": INTEGER}, [step("read", "builtin.contacts_read")],
                        [link("trigger", "selected", "read", "contact_id")], "read", "name")
    preview = check_plan(encode(contacts), host=metadata.host)
    contact, = preview["cards"]
    assert contact["module"]["id"] == "builtin.contacts" and contact["effect"] == "read"
    assert set(contact["outputs"]) == {"id", "name", "entity_ref"}
    assert contact["output_path"] == ["contact"] and preview["blockers"]
    assert set(contact["rights"]["contacts"]) == {"record.read", "effect.read"}
    assert metadata.registry.describe_bound_read("record.read", 1, module=("user.books", 1),
                                                 access=metadata.access) is None
    first, pins = melting
    original = check_plan(encode(first), host=metadata.host, bindings=pins)
    assert set(original["cards"][0]["outputs"]) == {"mass", "sample", "code"}
    metadata.registry.discard_module_contracts(PROFILE, {"user.books"})
    with pytest.raises(PlanError, match="dependency_unavailable"):
        check_plan(encode(plan), host=metadata.host, bindings=bindings)
    assert check_plan(encode(first), host=metadata.host, bindings=pins) == original
    assert check_plan(encode(contacts), host=metadata.host) == preview


@pytest.fixture
def apiary(metadata):
    metadata.module("user.apiary", "Pčelinjak", {"occupied": {"type": "boolean"}, "hives": INTEGER},
                    "record.list")
    return workflow({}, [step("list", "user.apiary.list"), step("count", "builtin.count")],
                    [link("list", "items", "count", "items")], "count", "count")


def test_count_filtered_items_without_forge(metadata, apiary):
    host = replace(metadata.host, tool=forbidden)
    bindings = Bindings(filters={"list": Predicate("eq", "occupied", True)})
    preview = check_plan(encode(apiary), host=host, bindings=bindings)
    listing, count = preview["cards"]
    assert listing["parameters"] == {"query": {"filter": {"eq": {"occupied": True}}}}
    assert listing["outputs"]["items"] == count["inputs"]["items"]
    assert preview["outputs"]["result"]["type"] == "integer"
    assert count["effect"] is None and not count["rights"]
    assert preview["blockers"] == [{"step": "list", "code": "workflow_channel_unavailable"}]
    assert not preview["executable"]
    changed = Bindings(filters={"list": Predicate("eq", "occupied", False)})
    assert check_plan(encode(apiary), host=host, bindings=changed)["fingerprint"] != preview["fingerprint"]


@pytest.mark.parametrize("predicate", [
    Predicate("eq", "occupied", 1), Predicate("lt", "occupied", True), Predicate("eq", "hidden", True),
    Predicate("gt", "hives", None), Predicate("eq", "hives", 2**63), Predicate("sql", "hives", 1),
    Predicate("eq", "occupied", {"code": "PRIVATE"}), Predicate("eq", "occupied", None),
])
def test_only_single_typed_filter(metadata, apiary, predicate):
    with pytest.raises(PlanError, match="invalid_filter at list.query"):
        check_plan(encode(apiary), host=metadata.host, bindings=Bindings(filters={"list": predicate}))


@pytest.mark.parametrize(("change", "code", "step_id", "port"), [
    ("text", "incompatible_port", "alloy", "mass"),
    ("unknown", "unknown_port", "read", "unknown"),
    ("cycle", "workflow_cycle", "loss", "weight"),
    ("missing", "missing_input", "save", "cost"),
    ("system", "unknown_port", "save", "version"),
    ("undeclared", "unknown_port", "save", "undeclared"),
    ("duplicate", "duplicate_link", "save", "cost"),
    ("branch", "nonlinear_workflow", "cost", "net"),
    ("swapped", "reference_mismatch", "read", "ref"),
    ("result", "unknown_port", "save", "record"),
])
def test_reject_bad_connections(metadata, melting, change, code, step_id, port):
    plan, bindings = melting
    links = plan["links"]
    match change:
        case "text" | "unknown":
            links[1]["from"]["port"] = "code" if change == "text" else "unknown"
        case "cycle":
            links[2]["from"]["source"] = "loss"
        case "missing":
            links.pop()
        case "system" | "undeclared":
            links[-1]["to"]["port"] = "version" if change == "system" else change
        case "duplicate":
            links.append(links[-1])
        case "branch":
            links.append(link("read", "mass", "cost", "net"))
        case "swapped":
            bindings = replace(bindings, record_inputs={"selected": ("user.melts", 1)})
        case "result":
            plan["outputs"]["result"] = {"source": "save", "port": "record"}
    with pytest.raises(PlanError) as error:
        check_plan(encode(plan), host=metadata.host, bindings=bindings)
    assert (error.value.code, error.value.step, error.value.port) == (code, step_id, port)


@pytest.mark.parametrize(("scope", "right"), [
    ("user.melts", "record.read"), ("declarative", "effect.read"), ("user.melts", "effect.read"),
    ("declarative", "record.create"), ("user.melts", "effect.write"), ("user.melts", "definition.use"),
    ("user.materials", "definition.read"), ("user.loss", "definition.read"), ("scripts.cost", "script.use"),
    ("forge", "effect.write"), ("user.plan", "definition.read"),
])
def test_current_rights_are_rechecked(metadata, melting, scope, right):
    plan, bindings = melting
    check_plan(encode(plan), host=metadata.host, bindings=bindings)
    metadata.denied.add((scope, right))
    with pytest.raises(PlanError) as error:
        check_plan(encode(plan), host=metadata.host, bindings=bindings)
    assert error.value.code == "dependency_unavailable"
    assert scope not in str(error.value) and right not in str(error.value)


@pytest.mark.parametrize("change", [
    "disabled", "forge_disabled", "stale", "profile", "channel", "unknown", "revision", "fingerprint", "tamper",
    "approval", "missing_pin", "tool_id", "tool_version", "missing_tool",
])
def test_hidden_or_changed_dependencies_fail_closed(metadata, melting, change):
    plan, bindings = melting
    host = metadata.host
    tool = metadata.tools["scripts.alloy", 2]
    match change:
        case "disabled":
            metadata.disabled.add("user.materials")
        case "forge_disabled":
            metadata.disabled.add("forge")
        case "stale":
            metadata.active["user.melts"] = 2
        case "profile":
            host = replace(host, profile_id="other")
        case "channel":
            host = replace(host, access=replace(metadata.access, channel="workflow"))
        case "unknown":
            plan["steps"][0]["node"]["id"] = "user.hidden"
        case "revision":
            plan["steps"][0]["node"]["revision"] = 2
        case "fingerprint":
            bindings.tools["alloy"] = replace(bindings.tools["alloy"], fingerprint="a" * 64)
        case "tamper":
            tool["source"] = "PRIVATE_CHANGED_SOURCE"
        case "approval":
            tool["approved"] = False
        case "missing_pin":
            del bindings.tools["alloy"]
        case "tool_id":
            bindings.tools["alloy"] = replace(bindings.tools["alloy"], tool_id=bindings.tools["loss"].tool_id)
        case "tool_version":
            tool["version"] = 3
        case "missing_tool":
            metadata.tools.clear()
    with pytest.raises(PlanError) as error:
        check_plan(encode(plan), host=host, bindings=bindings)
    assert error.value.code == "dependency_unavailable"
    assert str(error.value) == f"dependency_unavailable at {error.value.step}.node"


@pytest.mark.parametrize("operation", ["record.update", "record.delete", "record.search"])
def test_ineligible_operation_even_if_registered_and_visible(metadata, operation):
    metadata.module("user.other", "Other", {"title": TEXT}, operation)
    plan = workflow({"ref": {"type": "record"}}, [step("other", "user.other." + operation.split(".")[1])],
                    [link("trigger", "ref", "other", "ref")], "other", "record")
    with pytest.raises(PlanError, match="unsupported_operation"):
        check_plan(encode(plan), host=metadata.host)


@pytest.mark.parametrize("kind", ["JSON", "File", "Image", "Text"])
def test_no_opaque_coercion_or_node_type_override(metadata, kind):
    tool = metadata.forge_node("convert", "Convert", "x", "y", kind=kind)
    plan = workflow({"x": NUMBER}, [step("tool", "user.convert")],
                    [link("trigger", "x", "tool", "x")], "tool", "y")
    with pytest.raises(PlanError, match="dependency_unavailable"):
        check_plan(encode(plan), host=metadata.host, bindings=Bindings(tools={"tool": tool}))


def test_optional_result_does_not_guarantee_required_field(metadata):
    metadata.module("user.target", "Target", {"value": NUMBER}, "record.create")
    tool = metadata.forge_node("convert", "Convert", "x", "y", required=False)
    plan = workflow({"x": INTEGER}, [step("tool", "user.convert"), step("save", "user.target.create")],
                    [link("trigger", "x", "tool", "x"), link("tool", "y", "save", "value")], "tool", "y")
    with pytest.raises(PlanError, match="incompatible_port at save.value"):
        check_plan(encode(plan), host=metadata.host, bindings=Bindings(tools={"tool": tool}))


def test_fingerprint_includes_definition_but_excludes_layout(metadata, melting):
    plan, bindings = melting

    def fingerprint():
        return check_plan(encode(plan), host=metadata.host, bindings=bindings)["fingerprint"]

    initial = fingerprint()
    plan["annotations"] = {"x_layout": "read 100 120"}
    assert fingerprint() == initial
    plan["annotations"]["x_layout"] = "read 200 240"
    assert fingerprint() == initial
    for key in ("name", "description"):
        original = plan[key]
        plan[key] += " changed"
        assert fingerprint() != initial
        plan[key] = original
    plan["links"][1]["from"]["port"] = "sample"
    assert fingerprint() != initial


@pytest.mark.parametrize("key", ["grants", "path", "source", "approved", "executor", "inputs"])
def test_workflow_cannot_supply_authority_code_or_runtime_values(metadata, melting, key):
    plan, bindings = melting
    plan[key] = "PRIVATE"
    with pytest.raises(DefinitionError, match="invalid_structure"):
        check_plan(encode(plan), host=metadata.host, bindings=bindings)


def test_hidden_metadata_errors_are_indistinguishable_from_absence(metadata, melting):
    def hidden(module_id):
        raise ModuleError("PRIVATE_HOST_DIAGNOSTIC", "module_disabled")

    plan, bindings = melting
    for lookup in (hidden, lambda key: None):
        with pytest.raises(PlanError) as error:
            check_plan(encode(plan), host=replace(metadata.host, active_revision=lookup), bindings=bindings)
        assert str(error.value) == "dependency_unavailable at read.node"


def test_required_field_omitted_among_linked_fields(metadata):
    metadata.module("user.destination", "Destination", {"title": TEXT, "amount": NUMBER}, "record.create")
    plan = workflow({"title": TEXT}, [step("save", "user.destination.create")],
                    [link("trigger", "title", "save", "title")], "trigger", "title")
    with pytest.raises(PlanError, match="missing_input at save.amount"):
        check_plan(encode(plan), host=metadata.host)


def test_declared_system_name_cannot_be_written(metadata):
    metadata.module("user.destination", "Destination", {"created_at": TEXT}, "record.create")
    plan = workflow({"date": TEXT}, [step("save", "user.destination.create")],
                    [link("trigger", "date", "save", "created_at")], "trigger", "date")
    with pytest.raises(PlanError, match="system_field at save.created_at"):
        check_plan(encode(plan), host=metadata.host)


def test_contacts_list_is_read_only_and_has_no_user_module_filter(metadata, apiary):
    apiary["steps"][0] = step("list", "builtin.contacts_list")
    preview = check_plan(encode(apiary), host=metadata.host)
    assert preview["cards"][0]["effect"] == "read"
    assert not preview["executable"]
    with pytest.raises(PlanError, match="invalid_filter at list.query"):
        check_plan(encode(apiary), host=metadata.host, bindings=Bindings(filters={"list": Predicate("eq", "id", 7)}))
    metadata.disabled.add("builtin.contacts")
    with pytest.raises(PlanError, match="dependency_unavailable"):
        check_plan(encode(apiary), host=metadata.host)


def test_no_implicit_pins_or_unknown_configuration(metadata, melting):
    plan, bindings = melting
    for invalid in (replace(bindings, record_inputs={}),
                    replace(bindings, record_inputs={"selected": ("user.materials", True)}),
                    replace(bindings, filters={"save": Predicate("eq", "cost", 1)})):
        with pytest.raises(PlanError):
            check_plan(encode(plan), host=metadata.host, bindings=invalid)
    del plan["steps"][0]["node"]["revision"]
    with pytest.raises(DefinitionError, match="invalid_structure"):
        check_plan(encode(plan), host=metadata.host, bindings=bindings)


def test_other_contract_version_cannot_replace_pinned_read(metadata, melting):
    plan, bindings = melting
    registry = metadata.registry
    module = ("user.materials", 1)
    contract = registry.describe_contract("record.read", 1, access=metadata.access, profile_id=PROFILE,
                                          module_id=module[0], module_revision=module[1])
    registry.discard_module_contracts(PROFILE, {module[0]})
    registry.bind_module_contract(PROFILE, module, replace(contract, contract_version=2), forbidden)
    with pytest.raises(PlanError, match="dependency_unavailable at read.node"):
        check_plan(encode(plan), host=metadata.host, bindings=bindings)
