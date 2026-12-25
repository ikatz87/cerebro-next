"""Local owner composition of E1 cards and E2/E3 hosts under shared Recovery locks."""

from contextlib import ExitStack, contextmanager, nullcontext
from hashlib import sha256

from cerebro.application.definitions import record_recovery
from cerebro.application.definitions.format import DefinitionError, load_definition
from cerebro.application.definitions.record_host import RecordHost, _load
from cerebro.application.definitions.record_inventory import RecordReadView, _read_private_file
from cerebro.application.definitions.record_pilot import _contracts
from cerebro.application.definitions.record_publication import _active, _validate_image, _workflow_operation
from cerebro.application.definitions.record_storage import encode, reject
from cerebro.application.definitions.store import DefinitionStore
from cerebro.application.definitions.types import IDENTIFIER, QUALIFIED_ID
from cerebro.application.definitions.workflow_plan import (
    Bindings, PlanError, PlanHost, Predicate, _operation, _port_schema, check_plan,
)
from cerebro.application.definitions.workflow_run import Approval, RunHost, _Rejected, _require, check_sequence
from cerebro.application.definitions.workflow_write import Proposal, RegisteredWriteHost
from cerebro.application.execution import registry
from cerebro.application.operations import ContractAccess, Effect, WorkspaceContext
from cerebro.core import modules, profiles
from cerebro.core.access import require_local_owner
from cerebro.module_sdk import ModuleError
from cerebro.modules.forge import service as forge
from cerebro.modules.forge.storage import transaction
from cerebro.modules.workflows import service
from cerebro.modules.workflows.plan import ToolPin, describe_tool
from cerebro.mutation import current_scope, mutation_scope


def _positive(value):
    return type(value) is int and 0 < value < 2**31


def _identity(selection):
    return "nodes.n" + forge.digest(selection)[:60]


def _record_node(selection, name):
    return {
        "schema_version": "1.0", "kind": "node", "id": _identity(selection), "revision": 1,
        "mode": "operation", "name": name,
        "module": {"id": selection["module"], "revision": selection["revision"]},
        "operation": {"id": selection["operation"], "contract_version": selection["version"]},
    }


@contextmanager
def session(root, profile, *, write=False, reference=None):
    """Use one lock order even when a protected SQLite operation encloses E3 reads."""
    require_local_owner()
    _require(current_scope() is None)
    owner = RecordHost(profile)
    with registry.scoped_bindings(), ExitStack() as stack:
        scope = stack.enter_context(mutation_scope(root, storage=owner._storage) if write else nullcontext())
        locked = stack.enter_context(record_recovery._locked_host(
            owner._storage, profile, catalog=scope.catalog if scope else None,
        ))
        _require(root == locked[1].inventory.workspace)
        options = dict(locked_host=locked)
        if locked[0].pending() is not None:
            _require(not write and reference is not None)
            head, published = stack.enter_context(record_recovery._publication_host(
                owner._storage, profile, mode="inspect",
                workflow_operation=_workflow_operation(profile, reference), **options,
            ))
            checkpoint = head.checkpoint() if published else head.before
        else:
            publication, _ = stack.enter_context(record_recovery._publication_host(
                owner._storage, profile, mode="write", **options,
            ))
            checkpoint = publication.checkpoint
        host = WorkflowHost(owner, locked, checkpoint, stack)
        host.check()
        yield host
        host.check()


class WorkflowHost:
    """Only local management is implicit in verified ownership.

    Use of a plan and its generated nodes requires a separate approval of
    their complete fingerprint. Module rights are always explicit. Script
    resources name one exact checked Forge ID/version, never a namespace.
    """

    def __init__(self, owner, locked, checkpoint, stack):
        self.owner, self.locked, self.checkpoint = owner, locked, checkpoint
        self.root = checkpoint.inventory.workspace
        self.profile = checkpoint.inventory.profile_id
        self.policy, self.grants = _load(locked)
        self.nodes, self.tools, self.plans = {}, {}, {}
        self.access = ContractAccess("internal", self.allows)
        self.store = DefinitionStore(registry, script_exists=self.script_exists, profile_id=self.profile)
        self.metadata = PlanHost(self.profile, registry, self.access, lambda *_: self.store,
                                 self.enabled, self.active, self.tool)
        self.documents, pilots = {}, {}
        with _active(checkpoint.inventory) as (files, pinned, _, directory, mount, expected):
            for entry in expected.values():
                name = entry.module_id
                if not entry.enabled or not self.permits(name, "definition.read", "definition.use", "effect.read"):
                    continue
                image = _read_private_file(files, directory, entry.filename, mount, pinned)
                pilot = _validate_image(stack, image, entry, self.profile, registry=registry)
                with pilot._storage.transaction():
                    payload = pilot._storage.definition(pilot._storage.active_revision())
                document = load_definition(payload)
                contracts = list(_contracts(document))
                if not all(self.access.can_describe(contract, module_id=name) for contract, _ in contracts):
                    continue
                for contract, handler in contracts:
                    registry.bind_module_contract(self.profile, (name, document["revision"]), contract, handler)
                self.store.register(payload, access=self.access)
                self.documents[name] = document
                pilots[name] = pilot
        self.records = RecordReadView(pilots)

    def check(self):
        require_local_owner()
        _require(profiles.require_registration(self.root) == self.locked[5]
                 and _load(self.locked)[0] == self.policy and self.enabled("workflows"))

    def permits(self, module, *rights):
        return set(rights) <= set(self.grants.get(module, {}).get("rights", ()))

    def enabled(self, name):
        if name in ("workflows", "forge"):
            try:
                modules.ensure_module_enabled(self.root, name, require_receipt=True)
                return True
            except ModuleError:
                return False
        return name in self.documents

    def allows(self, scope, right):
        require_local_owner()
        if scope in self.nodes or scope in self.plans:
            return right == "definition.read"
        if scope in self.tools:
            return right == "script.use" and self.script_exists(scope, self.tools[scope]["tool_version"])
        if scope == "forge":
            return right == "effect.write" and self.enabled(scope)
        if scope == "declarative":
            # Each registry call also checks the exact module's grant.
            return right in {"record.read", "record.create", "record.list", "record.search",
                             "record.update", "record.delete", "effect.read", "effect.write"}
        return self.permits(scope, right)

    def context(self):
        self.check()
        names = {"workflows", *self.documents}
        if self.tools and self.enabled("forge"):
            names.add("forge")
        return WorkspaceContext(self.root, frozenset(Effect), frozenset(names), expected_profile_id=self.profile)

    def active(self, name):
        if name in self.nodes:
            return 1
        if name in self.documents:
            return self.documents[name]["revision"]
        if name in self.plans:
            return service.saved_plan(self.root, name)[0]["version"]
        return None

    def tool(self, resource, version, *, check_executor=False):
        spec = self.tools.get(resource)
        if spec is None or spec["tool_version"] != version:
            return None
        with transaction(self.root, "forge") as (db, profile):
            tool = forge.lookup(db, "tool", spec["tool_id"], version)
            _require(profile == self.profile and tool["id"] == spec["tool_id"]
                     and tool["version"] == version and tool["fingerprint"] == spec["fingerprint"])
            if check_executor:
                forge.check_tool(db, tool)
            else:
                forge.validate_fingerprint(tool)
                _require(forge.approved(db, tool))
            return {**tool, "approved": True}

    def script_exists(self, resource, version):
        return self.tool(resource, version) is not None

    def _script(self, spec):
        resource = "scripts.s" + forge.digest(spec)[:60]
        self.tools[resource] = spec
        pin = ToolPin(spec["tool_id"], spec["fingerprint"])
        version = spec["tool_version"]
        details = self.tool(resource, version, check_executor=True)
        tool = describe_tool(details, version, pin)
        _require(tool is not None)
        node = {
            "schema_version": "1.0", "kind": "node", "id": _identity(spec), "revision": 1,
            "name": tool["name"], "mode": "forge", "inputs": tool["inputs"], "outputs": tool["outputs"],
            "script": {"resource_id": resource, "version": version},
        }
        return node, pin

    def choices(self):
        """Project the same E1 contract metadata used to validate each link."""
        result = []
        for name, document in sorted(self.documents.items()):
            for contract, _ in _contracts(document):
                if contract.id not in {"record.read", "record.list", "record.create"}:
                    continue
                selection = {"module": name, "revision": document["revision"],
                             "operation": contract.id, "version": contract.contract_version}
                node = _record_node(selection, document["name"])
                try:
                    card, inputs, outputs = _operation(self.metadata, self.store, "step", node, {})
                except PlanError:
                    continue
                constraints = {}
                if contract.id == "record.list":
                    constraints = {"limit": {"minimum": 1, "maximum": 100}, "offset": {"const": 0},
                                   "filter": _port_schema(contract.inputs["query"].value_type.fields["filter"].value_type.fields)}
                if contract.id == "record.read":
                    constraints = {"ref": {"module_id": name}}
                result.append({"selection": selection, "name": document["name"], "effect": card["effect"],
                               "inputs": _port_schema(inputs), "outputs": _port_schema(outputs),
                               "constraints": constraints})
        result.append({"selection": {"operation": "count", "version": 1}, "name": "Count", "effect": None,
                       "inputs": {"items": {"type": "array", "required": True, "nullable": False}},
                       "outputs": {"count": {"type": "integer", "required": True, "nullable": False}},
                       "constraints": {"predecessor": "record.list"}})
        if self.enabled("forge"):
            for item in forge.list_tools(self.root):
                for version in forge.versions(self.root, target=item["id"]):
                    if not version["approval"]:
                        continue
                    spec = {"operation": "forge.run", "version": 1, "tool_id": item["id"],
                            "tool_version": version["version"], "fingerprint": version["approval"]}
                    try:
                        node, _ = self._script(spec)
                        load_definition(encode(node).encode())
                    except (ModuleError, DefinitionError, ValueError, KeyError, _Rejected):
                        continue
                    result.append({"selection": spec, "name": node["name"], "inputs": node["inputs"],
                                   "outputs": node["outputs"], "effect": "write", "constraints": {}})
        return result

    def compile(self, definition):
        if (type(definition) is not dict or not {"id", "revision", "name", "trigger", "steps", "links", "outputs"}
                <= definition.keys() <= {"id", "revision", "name", "description", "trigger", "steps", "links",
                                         "outputs", "filters"} or type(definition["steps"]) is not list
                or not 1 <= len(definition["steps"]) <= 32 or type(definition["id"]) is not str
                or not definition["id"].startswith("flow.") or not QUALIFIED_ID.fullmatch(definition["id"])
                or not _positive(definition["revision"])):
            reject("invalid_arguments")
        self.plans[definition["id"]] = definition["revision"]
        nodes, tools, records, filters = [], {}, {}, {}
        for item in definition["steps"]:
            if type(item) is not dict or type(item.get("id")) is not str or not IDENTIFIER.fullmatch(item["id"]):
                reject("invalid_arguments")
            step = item["id"]
            spec = {key: value for key, value in item.items() if key != "id"}
            kind = spec.get("operation")
            if not _positive(spec.get("version")) or spec["version"] != 1:
                raise PlanError("unsupported_operation", step, "version")
            if kind == "count" and set(spec) == {"operation", "version"}:
                nodes.append({"id": step, "node": {"id": "builtin.count", "revision": 1}})
                continue
            if kind == "forge.run":
                if (set(spec) != {"operation", "version", "tool_id", "tool_version", "fingerprint"}
                        or not _positive(spec["tool_version"]) or type(spec["tool_id"]) is not str
                        or type(spec["fingerprint"]) is not str):
                    reject("invalid_arguments")
                node, tools[step] = self._script(spec)
            elif kind in ("record.read", "record.list", "record.create"):
                if set(spec) != {"operation", "version", "module", "revision"} or not _positive(spec["revision"]):
                    reject("invalid_arguments")
                document = self.documents.get(spec["module"])
                _require(document is not None and document["revision"] == spec["revision"])
                node = _record_node(spec, document["name"])
                if kind == "record.read":
                    for link in definition["links"]:
                        if link["to"] == {"step": step, "port": "ref"}:
                            records[link["from"]["port"]] = (spec["module"], spec["revision"])
            else:
                raise PlanError("unsupported_operation", step, "operation")
            self.nodes[node["id"]] = node
            self.store.register(encode(node).encode(), access=self.access)
            nodes.append({"id": step, "node": {"id": node["id"], "revision": 1}})
        for step, value in definition.get("filters", {}).items():
            if type(value) is not dict or set(value) != {"operator", "field", "value"}:
                raise PlanError("invalid_filter", "trigger", "filters")
            filters[step] = Predicate(**value)
        workflow = {key: value for key, value in definition.items() if key != "filters"}
        payload = encode({**workflow, "steps": nodes, "schema_version": "1.0", "kind": "workflow"}).encode()
        bindings = Bindings(records, filters, tools)
        plan = check_plan(payload, host=self.metadata, bindings=bindings)
        return Compiled(self, definition, payload, bindings, plan)


class Compiled:
    def __init__(self, host, definition, payload, bindings, plan):
        self.host, self.definition, self.payload, self.bindings, self.plan = host, definition, payload, bindings, plan
        self.identity, self.revision = plan["id"], plan["revision"]
        data = {"format": service.PLAN_KIND, "id": self.identity, "name": plan["name"], "version": self.revision,
                "definition": definition, "plan_digest": plan["fingerprint"], "workspace": host.profile}
        self.saved = {**data, "fingerprint": forge.digest(data)}
        self.trace = []
        self.run = RunHost(host.metadata, host.root, host.context, self.approval, self.trace.append)
        self.write = plan["cards"][-1]["kind"] == "record.create"
        check_sequence(plan, create=self.write)

    def approval(self, identity):
        current, approved = service.saved_plan(self.host.root, identity)
        if approved and current == self.saved and identity == self.identity:
            return Approval(self.host.profile, self.host.root, identity, self.revision,
                            self.plan["fingerprint"], sha256(self.payload).hexdigest())
        return None

    def can_inspect_history(self):
        return all(self.host.permits(card["module"]["id"], "record.history")
                   for card in self.plan["cards"] if "module" in card)

    def authorize(self, *, history=False):
        self.host.check()
        _require(self.approval(self.identity) is not None)
        _require(check_plan(self.payload, host=self.host.metadata, bindings=self.bindings) == self.plan)
        if history:
            _require(self.can_inspect_history())

    def reader(self):
        card = self.plan["cards"][0]
        module = card["module"]
        registry._bind_workflow_read(card["kind"], module=(module["id"], module["revision"]),
                                     access=self.host.access, context=self.host.context(), records=self.host.records)
        return self.run

    def writer(self, body=None):
        def confirmed(key):
            current = service.plan_run(self.host.root, reference=key)
            if (body is None or current != body or "decision" not in current
                    or current["policy"] != self.host.policy):
                return None
            return Proposal(key, current["module_id"], current["revision"], encode(current["fields"]))

        return RegisteredWriteHost(self.run, self.host.owner, confirmed, self.host.locked, body)
