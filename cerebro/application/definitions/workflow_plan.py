"""Check internal linear plans against authorized metadata, without dispatch.

The workflow and nodes retain the 1.0 JSON shape. A reserved count reference,
field projections, manual record scopes, predicates and Forge pins are internal
only. A successful preview is neither a stored workflow nor an execution grant.
"""

from collections.abc import Callable, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from graphlib import CycleError, TopologicalSorter

from cerebro.application.definitions.format import MAX_STRING_LENGTH, DefinitionError, load_definition
from cerebro.application.definitions.record_pilot import _check_storage_values, _contracts
from cerebro.application.definitions.store import DefinitionStore
from cerebro.application.definitions.types import Port, ValueType, ports_from_schema
from cerebro.application.execution import registry as execution_registry
from cerebro.application.operations import ContractAccess, OperationRegistry
from cerebro.module_sdk import ModuleError
from cerebro.modules.forge.service import digest
from cerebro.modules.workflows.plan import ToolPin, describe_tool


@dataclass(frozen=True)
class PlanHost:
    """Profile-scoped, trusted metadata only. Never accept these callbacks from a plan.

    catalog returns the existing store for a node. enabled and active_revision
    report current availability and revision independently. tool resolves a
    managed resource and exact version to current Forge details or None.
    """

    profile_id: str
    registry: OperationRegistry
    access: ContractAccess
    catalog: Callable[[str, int], DefinitionStore | None]
    enabled: Callable[[str], bool]
    active_revision: Callable[[str], int | None]
    tool: Callable[[str, int], dict | None]


@dataclass(frozen=True)
class Predicate:
    operator: str
    field: str
    value: str | bool | int | float | None


@dataclass(frozen=True)
class Bindings:
    """Extra definition data absent from 1.0. No execution inputs or authority."""

    record_inputs: Mapping[str, tuple[str, int]] = field(default_factory=dict)
    filters: Mapping[str, Predicate] = field(default_factory=dict)
    tools: Mapping[str, ToolPin] = field(default_factory=dict)


class PlanError(DefinitionError):
    def __init__(self, code, step, port):
        self.step, self.port = step, port
        super().__init__(code, f"{step}.{port}")


def _unavailable(step):
    raise PlanError("dependency_unavailable", step, "node")


@contextmanager
def _metadata(step):
    """Keep host diagnostics and hidden dependencies out of plan errors."""
    try:
        yield
    except PlanError:
        raise
    except (ModuleError, DefinitionError, LookupError):
        raise PlanError("dependency_unavailable", step, "node") from None


def _identity(ref):
    return ref["id"], ref["revision"]


def _label(document):
    return {key: document[key] for key in ("id", "revision", "name", "description") if key in document}


def _type_schema(value):
    schema = {"type": value.kind, "nullable": value.nullable}
    if value.kind == "object":
        schema["fields"] = _port_schema(value.fields)
    if value.kind == "array":
        schema["items"] = _type_schema(value.items)
    return schema


def _port_schema(ports):
    return {name: _describe_port(port) for name, port in ports.items()}


def _describe_port(port):
    return {**_type_schema(port.value_type), "required": port.required}


def _predicate(step, predicate, contract):
    if (type(predicate) is not Predicate or type(predicate.operator) is not str
            or type(predicate.field) is not str or "query" not in contract.inputs
            or type(predicate.value) not in (str, bool, int, float, type(None))
            or isinstance(predicate.value, str) and len(predicate.value) > MAX_STRING_LENGTH):
        raise PlanError("invalid_filter", step, "query")
    query = {"filter": {predicate.operator: {predicate.field: predicate.value}}}
    try:
        _check_storage_values(query)
    except ModuleError:
        raise PlanError("invalid_filter", step, "query") from None
    if not contract.inputs["query"].value_type.accepts(query):
        raise PlanError("invalid_filter", step, "query")
    return query


def _operation(host, store, step, node, filters):
    module_id, revision = module = _identity(node["module"])
    pin = node["operation"]
    operation, version = pin["id"], pin["contract_version"]
    if host.enabled(module_id) is not True:
        _unavailable(step)
    document = store.describe("module", *module, access=host.access)
    active = host.active_revision(module_id)
    if (document is None or type(active) is not int or active != revision
            or pin not in document["operations"]):
        _unavailable(step)
    if operation not in {"record.read", "record.list", "record.create"}:
        raise PlanError("unsupported_operation", step, "operation")

    contacts = module_id == "builtin.contacts"
    definitions = ["definition.read"]
    if contacts:
        contract = host.registry.describe_bound_read(operation, version, module=module, access=host.access)
        if contract is None or contract.area != "contacts" or operation == "record.create":
            _unavailable(step)
        projection = (contract.outputs["contact"].value_type if operation == "record.read"
                      else contract.outputs["items"].value_type.items)
        if projection != ValueType("object", fields=ports_from_schema(document["fields"])):
            _unavailable(step)
    else:
        if (not module_id.startswith(("user.", "demo."))
                or host.access.allows(module_id, "definition.use") is not True):
            _unavailable(step)
        definitions.append("definition.use")
        contract = host.registry.describe_contract(
            operation, version, profile_id=host.profile_id, module_id=module_id,
            module_revision=revision, access=host.access,
        )
        # A generic contract or another module's shape cannot stand in for the pilot.
        expected, _ = next(_contracts({**document, "operations": [pin]}))
        if contract != expected:
            _unavailable(step)

    rights = sorted(contract.required_rights | {f"effect.{contract.effect.value}"})
    card = {
        "kind": operation, "module": _label(document), "operation": pin,
        "effect": contract.effect.value, "channels": sorted(contract.channels),
        "rights": {contract.area: rights, module_id: definitions + rights},
        "parameters": {},
    }
    inputs, outputs = contract.inputs, contract.outputs
    if operation == "record.read":
        if contacts:
            outputs = outputs["contact"].value_type.fields
            card["output_path"] = ["contact"]
        else:
            outputs = outputs["record"].value_type.fields["fields"].value_type.fields
            card["output_path"] = ["record", "fields"]
    elif operation == "record.list":
        # Never link a free-form query. Allow only a single contract-typed predicate.
        inputs = {name: port for name, port in inputs.items() if name != "query"}
        if step in filters:
            card["parameters"]["query"] = _predicate(step, filters.pop(step), contract)
    else:
        fields = inputs["fields"].value_type.fields
        system = outputs["record"].value_type.fields.keys() | {"id", "record_id", "module_id", "deleted_at"}
        if system & fields.keys():
            raise PlanError("system_field", step, min(system & fields.keys()))
        inputs, outputs = fields, {}
        card["input_path"] = ["fields"]
        card["proposal_only"] = True
    return card, inputs, outputs


def _forge(host, step, node, tools):
    script = node["script"]
    resource, version = script["resource_id"], script["version"]
    run = execution_registry.get("forge_run")
    right = f"effect.{run.effect.value}"
    if (host.enabled(run.group) is not True or host.access.allows(resource, "script.use") is not True
            or host.access.allows(run.group, right) is not True):
        _unavailable(step)
    tool = describe_tool(host.tool(resource, version), version, tools.pop(step, None))
    if tool is None:
        _unavailable(step)
    inputs, outputs = ports_from_schema(node["inputs"]), ports_from_schema(node["outputs"])
    if inputs != ports_from_schema(tool.pop("inputs")) or outputs != ports_from_schema(tool.pop("outputs")):
        _unavailable(step)
    # The legacy run operation writes execution history. It supplies no
    # declarative Workflow channel and its CLI authority is never inherited.
    card = {
        "kind": "forge", "script": script, "tool": tool, "effect": run.effect.value, "effect_source": run.name,
        "rights": {resource: ["script.use"], run.group: [right]}, "channels": [],
        "parameters": {},
    }
    return card, inputs, outputs


def _order(steps, links):
    predecessors = {step: set() for step in steps}
    for link in links:
        source, target = link["from"], link["to"]
        before, after = source["source"], target["step"]
        if before != "trigger" and before not in steps:
            raise PlanError("unknown_step", before, source["port"])
        if after not in steps:
            raise PlanError("unknown_step", after, target["port"])
        predecessors[after].add(before)
    try:
        order = tuple(TopologicalSorter(predecessors).static_order())
    except CycleError as error:
        step = error.args[1][0]
        port = next(link["to"]["port"] for link in links if link["to"]["step"] == step)
        raise PlanError("workflow_cycle", step, port) from None
    return [step for step in order if step != "trigger"]


def _resolve(host, step, ref, filters, tools, previous, outputs):
    if ref["id"] == "builtin.count":
        if ref["revision"] != 1 or previous != "record.list":
            raise PlanError("invalid_count", step, "items")
        return ({"kind": "count", "node": {**ref, "name": "Count"}, "effect": None,
                 "parameters": {}, "rights": {}, "channels": []},
                {"items": outputs["items"]}, {"count": Port(ValueType("integer"))})

    if host.access.allows(ref["id"], "definition.read") is not True:
        _unavailable(step)
    store = host.catalog(*_identity(ref))
    node = store.describe("node", *_identity(ref), access=host.access) if store else None
    if node is None:
        _unavailable(step)
    if node["mode"] == "forge":
        card, inputs, result = _forge(host, step, node, tools)
    else:
        card, inputs, result = _operation(host, store, step, node, filters)
    card["node"] = _label(node)
    card["rights"].setdefault(node["id"], []).append("definition.read")
    return card, inputs, result


def _connect(step, card, inputs, links, previous, outputs, records):
    linked = set()
    for link in links:
        if link["to"]["step"] != step:
            continue
        source, target = link["from"], link["to"]["port"]
        name = source["port"]
        if source["source"] != previous:
            raise PlanError("nonlinear_workflow", step, target)
        if name not in outputs:
            raise PlanError("unknown_port", previous, name)
        if target not in inputs:
            raise PlanError("unknown_port", step, target)
        if target in linked:
            raise PlanError("duplicate_link", step, target)
        producer, consumer = outputs[name], inputs[target]
        if ((consumer.required and not producer.required)
                or not producer.value_type.can_flow_to(consumer.value_type)):
            raise PlanError("incompatible_port", step, target)
        if card["kind"] == "record.read" and target == "ref":
            scope = records.pop(name, None)
            if (type(scope) is not tuple or len(scope) != 2 or type(scope[1]) is not int
                    or scope != _identity(card["module"])):
                raise PlanError("reference_mismatch", step, target)
        linked.add(target)
    for name, port in inputs.items():
        if port.required and name not in linked:
            raise PlanError("missing_input", step, name)
    # Lists can start from a fixed filter or no parameters at all.
    if not linked and card["kind"] != "record.list":
        raise PlanError("nonlinear_workflow", step, "inputs")


def check_plan(payload: bytes, *, host: PlanHost, bindings: Bindings | None = None):
    """Return a detached metadata preview or raise a safe, localized definition error."""
    workflow = load_definition(payload)
    if workflow["kind"] != "workflow":
        raise DefinitionError("invalid_kind")
    with _metadata("trigger"):
        if (type(host.profile_id) is not str or not host.profile_id or host.access.channel != "internal"
                or host.access.allows(workflow["id"], "definition.read") is not True):
            _unavailable("trigger")

    if bindings is None:
        bindings = Bindings()
    if type(bindings) is not Bindings or not all(isinstance(group, Mapping) for group in (
            bindings.record_inputs, bindings.filters, bindings.tools)):
        raise PlanError("invalid_bindings", "trigger", "bindings")
    steps = {}
    for item in workflow["steps"]:
        step = item["id"]
        if step == "trigger" or step in steps:
            raise PlanError("duplicate_step", step, "node")
        steps[step] = item["node"]

    links = workflow["links"]
    order = _order(steps, links)
    records, filters, tools = dict(bindings.record_inputs), dict(bindings.filters), dict(bindings.tools)
    record_inputs = records.copy()
    trigger = workflow["trigger"]
    outputs = ports_from_schema(trigger["fields"])
    previous, kind = "trigger", "manual"
    cards, blockers = [], []
    for step in order:
        with _metadata(step):
            card, inputs, result = _resolve(host, step, steps[step], filters, tools, kind, outputs)
        current = card["kind"]
        _connect(step, card, inputs, links, previous, outputs, records)
        if ((current in {"record.read", "record.list"} and previous != "trigger")
                or (current == "record.create" and step != order[-1])
                or (current == "forge" and kind == "count")):
            raise PlanError("invalid_sequence", step, "node")
        cards.append({**card, "step": step, "inputs": _port_schema(inputs), "outputs": _port_schema(result)})
        if current != "count" and "workflow" not in card["channels"]:
            blockers.append({"step": step, "code": "workflow_channel_unavailable"})
        if current != "record.create":
            previous, kind, outputs = step, current, result

    if records or filters or tools:
        raise PlanError("unused_binding", "trigger", "bindings")
    if not workflow["outputs"]:
        raise PlanError("missing_result", previous, "outputs")
    results = {}
    for name, endpoint in workflow["outputs"].items():
        if endpoint["source"] != previous or endpoint["port"] not in outputs:
            raise PlanError("unknown_port", endpoint["source"], endpoint["port"])
        results[name] = {**endpoint, **_describe_port(outputs[endpoint["port"]])}

    # Inert annotations (including card layout), runtime values, current grants
    # and execution state are deliberately absent from the definition digest.
    definition = {
        **_label(workflow), "schema_version": workflow["schema_version"],
        "rights": {workflow["id"]: ["definition.read"]},
        "trigger": {**trigger, "record_inputs": {key: list(value) for key, value in record_inputs.items()}},
        "cards": cards, "links": links, "outputs": results,
    }
    return {**definition, "fingerprint": digest(definition), "structurally_valid": True,
            "blockers": blockers, "executable": False}
