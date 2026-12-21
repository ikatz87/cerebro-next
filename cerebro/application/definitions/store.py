"""Resolve pinned dependencies and publish complete definitions in memory."""

from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter
from threading import Lock

from cerebro.application.definitions.format import DefinitionError, load_definition
from cerebro.application.definitions.types import ports_from_schema
from cerebro.application.operations import ContractAccess, OperationRegistry, declarative_read_denied


@dataclass(frozen=True)
class _Definition:
    payload: bytes
    document: dict


class DefinitionStore:
    """An internal catalog populated only through dependency-checked registration."""

    def __init__(self, registry: OperationRegistry, *, script_exists: Callable[[str, int], bool] | None = None,
                 profile_id: str | None = None):
        self._registry = registry
        self._script_exists = script_exists
        self._profile_id = profile_id
        self._definitions: dict[tuple[str, int], _Definition] = {}
        self._lock = Lock()

    def register(self, payload: bytes, *, access: ContractAccess):
        document = load_definition(payload)
        if not self._visible(document, access):
            raise DefinitionError("dependency_unavailable")
        match document["kind"]:
            case "module":
                self._module_contracts(document, access)
            case "node":
                self._node_ports(document, access)
            case "workflow":
                self._workflow(document, access)
        key = _identity(document)
        with self._lock:
            previous = self._definitions.get(key)
            if previous is None:
                self._definitions[key] = _Definition(payload, document)
                return
        if previous.payload != payload:
            if self.describe(previous.document["kind"], *key, access=access) is None:
                raise DefinitionError("dependency_unavailable")
            raise DefinitionError("revision_conflict", "$.revision")

    def describe(self, kind, definition_id, revision, *, access: ContractAccess):
        """Return a detached description after rechecking all dependency rights."""
        if type(definition_id) is not str or type(revision) is not int:
            return None
        reference = {"id": definition_id, "revision": revision}
        try:
            document = self._get(kind, reference, access, "$")
            match kind:
                case "module":
                    self._module_contracts(document, access)
                case "node":
                    self._node_ports(document, access)
                case "workflow":
                    self._workflow(document, access)
        except DefinitionError:
            return None
        return deepcopy(document)

    def execute_read_node(self, definition_id, revision, inputs, *, access: ContractAccess, context):
        """Run a pinned operation node through the registry's read-only path."""
        document = self.describe("node", definition_id, revision, access=access)
        if document is None or document["mode"] != "operation":
            return declarative_read_denied()
        operation = document["operation"]
        return self._registry.execute_read_contract(
            operation["id"], operation["contract_version"], module=_identity(document["module"]),
            access=access, context=context, inputs=inputs,
        )

    @staticmethod
    def _visible(document, access):
        return access.allows(document["id"], "definition.read") is True

    def _get(self, kind, reference, access, location):
        with self._lock:
            entry = self._definitions.get(_identity(reference))
        if entry is None or entry.document["kind"] != kind or not self._visible(entry.document, access):
            raise DefinitionError("dependency_unavailable", location)
        return entry.document

    def _module_contracts(self, document, access, location="$.operations"):
        contracts = {}
        for index, ref in enumerate(document["operations"]):
            entry_location = f"{location}[{index}]"
            if ref["id"] in contracts:
                raise DefinitionError("duplicate_operation", entry_location)
            contract = self._registry.describe_contract(
                ref["id"], ref["contract_version"], access=access, module_id=document["id"],
                module_revision=document["revision"], profile_id=self._profile_id,
            )
            if contract is None:
                raise DefinitionError("dependency_unavailable", entry_location)
            contracts[contract.id] = contract
        return contracts

    def _node_ports(self, document, access, location="$"):
        if document["mode"] == "forge":
            script = document["script"]
            if (access.allows(script["resource_id"], "script.use") is not True
                    or self._script_exists is None
                    or self._script_exists(script["resource_id"], script["version"]) is not True):
                raise DefinitionError("dependency_unavailable", f"{location}.script")
            return ports_from_schema(document["inputs"]), ports_from_schema(document["outputs"])
        module_location = f"{location}.module"
        module = self._get("module", document["module"], access, module_location)
        contracts = self._module_contracts(module, access, module_location)
        reference = document["operation"]
        contract = contracts.get(reference["id"])
        if contract is None or contract.contract_version != reference["contract_version"]:
            raise DefinitionError("dependency_unavailable", f"{location}.operation")
        return contract.inputs, contract.outputs

    def _workflow(self, document, access):
        inputs = {}
        outputs = {"trigger": ports_from_schema(document["trigger"]["fields"])}
        for index, step in enumerate(document["steps"]):
            step_id = step["id"]
            location = f"$.steps[{index}]"
            if step_id in outputs:
                raise DefinitionError("duplicate_step", location)
            node = self._get("node", step["node"], access, f"{location}.node")
            inputs[step_id], outputs[step_id] = self._node_ports(node, access, f"{location}.node")

        predecessors = {step_id: set() for step_id in inputs}
        successors = {source: set() for source in outputs}
        linked = {step_id: set() for step_id in inputs}
        for index, link in enumerate(document["links"]):
            location = f"$.links[{index}]"
            source, target = link["from"], link["to"]
            producer = _output_port(outputs, source, f"{location}.from")
            step_id, port = target["step"], target["port"]
            consumer = inputs.get(step_id, {}).get(port)
            if consumer is None:
                raise DefinitionError("unknown_port", f"{location}.to")
            if port in linked[step_id]:
                raise DefinitionError("duplicate_link", f"{location}.to")
            if ((consumer.required and not producer.required)
                    or not producer.value_type.can_flow_to(consumer.value_type)):
                raise DefinitionError("incompatible_port", location)
            linked[step_id].add(port)
            predecessors[step_id].add(source["source"])
            successors[source["source"]].add(step_id)

        try:
            tuple(TopologicalSorter(predecessors).static_order())
        except CycleError:
            raise DefinitionError("workflow_cycle", "$.links") from None
        for index, (step_id, ports) in enumerate(inputs.items()):
            if any(port.required and name not in linked[step_id] for name, port in ports.items()):
                raise DefinitionError("missing_input", f"$.steps[{index}]")
        if (any(len(sources) != 1 for sources in predecessors.values())
                or any(len(targets) > 1 for targets in successors.values())):
            raise DefinitionError("nonlinear_workflow", "$.links")
        for index, endpoint in enumerate(document["outputs"].values()):
            _output_port(outputs, endpoint, f"$.outputs.member[{index}]")


def _identity(reference):
    return reference["id"], reference["revision"]


def _output_port(outputs, endpoint, location):
    port = outputs.get(endpoint["source"], {}).get(endpoint["port"])
    if port is None:
        raise DefinitionError("unknown_port", location)
    return port
