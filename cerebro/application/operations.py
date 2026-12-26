"""Operation registration, argument validation, authorization and execution."""

from collections.abc import Callable, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from datetime import date
from enum import StrEnum
import math
import json
from pathlib import Path
import re
from threading import Lock
from types import MappingProxyType
from uuid import UUID

from cerebro.application.definitions.types import Port, QUALIFIED_ID, ValueType, freeze_ports, ports_flow
from cerebro.core.profiles import resolve_workspace
from cerebro.module_sdk import ModuleError


class ArgumentError(ModuleError):
    """Safe field-specific guidance produced only by trusted application validators."""

    def __init__(self, field_name, instruction, *, code="invalid_arguments"):
        self.field_name = field_name
        self.instruction = instruction
        super().__init__(f"{field_name}: {instruction}", code)


class Effect(StrEnum):
    READ = "read"
    WRITE = "write"


@dataclass(frozen=True)
class WorkspaceContext:
    """Trusted host configuration shared by operations in one workspace."""

    root: Path | str
    allowed_effects: frozenset[Effect] = frozenset()
    allowed_modules: frozenset[str] | None = None
    authorization_first: bool = False
    expected_profile_id: str | None = None

    def __post_init__(self):
        if isinstance(self.root, str) and not self.root.strip():
            raise ValueError("Select an explicit workspace path.")
        effects = frozenset(self.allowed_effects)
        if any(not isinstance(effect, Effect) for effect in effects):
            raise ValueError("Workspace grants must be Effect values.")
        object.__setattr__(self, "root", Path(self.root).absolute())
        object.__setattr__(self, "allowed_effects", effects)


@dataclass(frozen=True)
class Parameter:
    type: str
    description: str
    nullable: bool = False
    min_length: int | None = None
    max_length: int | None = None
    minimum: int | None = None
    maximum: int | None = None
    items: "Parameter | None" = None
    max_items: int | None = None
    choices: tuple[str, ...] = ()
    properties: Mapping[str, "Parameter"] = field(default_factory=dict)
    required: tuple[str, ...] = ()
    additional_properties: "Parameter | bool" = False

    def __post_init__(self):
        if self.type not in ("string", "integer", "number", "boolean", "array", "object"):
            raise ValueError("Unsupported parameter type.")

    def schema(self):
        schema = {"type": [self.type, "null"] if self.nullable else self.type, "description": self.description}
        for key, value in (
            ("minLength", self.min_length), ("maxLength", self.max_length), ("minimum", self.minimum),
            ("maximum", self.maximum), ("maxItems", self.max_items),
        ):
            if value is not None:
                schema[key] = value
        if self.type == "object":
            schema.update(properties={key: value.schema() for key, value in self.properties.items()},
                          required=list(self.required), additionalProperties=(self.additional_properties.schema()
                          if isinstance(self.additional_properties, Parameter) else self.additional_properties))
        if self.items is not None:
            schema["items"] = self.items.schema()
        if self.choices:
            schema["enum"] = [*self.choices, None] if self.nullable else list(self.choices)
        return schema

    def accepts(self, value):
        if value is None:
            return self.nullable
        if self.type == "integer" and type(value) is float and value.is_integer():
            value = int(value)
        if self.type == "number":
            return type(value) in (int, float) and (type(value) is int or math.isfinite(value)) and (self.minimum is None or value >= self.minimum) and (self.maximum is None or value <= self.maximum)
        if type(value) is not {"string": str, "integer": int, "boolean": bool, "array": list, "object": dict}[self.type]:
            return False
        if self.type == "object":
            return (set(self.required) <= value.keys() and all(
                self.properties[key].accepts(item) if key in self.properties else
                self.additional_properties.accepts(item) if isinstance(self.additional_properties, Parameter) else
                self.additional_properties is True for key, item in value.items()))
        if self.type == "string":
            return ((self.min_length is None or len(value) >= self.min_length)
                    and (self.max_length is None or len(value) <= self.max_length)
                    and (not self.choices or value in self.choices))
        if self.type == "integer":
            return ((self.minimum is None or value >= self.minimum)
                    and (self.maximum is None or value <= self.maximum))
        if self.type == "array":
            return ((self.max_items is None or len(value) <= self.max_items)
                    and (self.items is None or all(self.items.accepts(item) for item in value)))
        return True

    def normalize(self, value):
        if self.type == "object" and value is not None:
            return {key: self.properties[key].normalize(item) if key in self.properties else item
                    for key, item in value.items()}
        if self.type == "integer" and type(value) is float:
            return int(value)
        if self.type == "array" and self.items is not None and value is not None:
            return [self.items.normalize(item) for item in value]
        return value


@dataclass(frozen=True)
class Operation:
    name: str
    description: str
    group: str
    effect: Effect
    handler: Callable[..., dict]
    parameters: Mapping[str, Parameter] = field(default_factory=dict)
    required: tuple[str, ...] = ()
    min_properties: int = 0
    required_effects: frozenset[Effect] = frozenset()
    required_modules: frozenset[str] = frozenset()
    local_owner: bool = False

    def __post_init__(self):
        object.__setattr__(self, "parameters", MappingProxyType(dict(self.parameters)))
        object.__setattr__(self, "required_effects", frozenset(self.required_effects))
        object.__setattr__(self, "required_modules", frozenset(self.required_modules))
        if any(not valid_identifier(module) for module in self.required_modules):
            raise ValueError("Required modules must be module keys.")
        if any(not isinstance(effect, Effect) for effect in self.required_effects):
            raise ValueError("Required effects must be Effect values.")

    def schema(self):
        return {
            "type": "object", "additionalProperties": False,
            "properties": {name: parameter.schema() for name, parameter in self.parameters.items()},
            "required": list(self.required), "minProperties": self.min_properties,
        }

    def validate(self, arguments):
        if type(arguments) is not dict:
            return "Arguments must be an object."
        if arguments.keys() - self.parameters.keys():
            return "Unexpected arguments were supplied."
        if missing := set(self.required) - arguments.keys():
            return f"Required argument is missing: {min(missing)}."
        if len(arguments) < self.min_properties:
            return "Additional arguments are required."
        for name, value in arguments.items():
            if not self.parameters[name].accepts(value):
                return f"Argument does not match its schema: {name}."
        return None


_IDENTIFIER = re.compile(r"[a-z][a-z0-9_]{0,63}")


def valid_identifier(name):
    return isinstance(name, str) and _IDENTIFIER.fullmatch(name) is not None


@dataclass(frozen=True)
class OperationContract:
    """Trusted, versioned metadata for declarative definitions."""

    id: str
    contract_version: int
    area: str
    effect: Effect
    inputs: Mapping[str, Port]
    outputs: Mapping[str, Port]
    required_rights: frozenset[str]
    channels: frozenset[str]
    description: str = ""

    def __post_init__(self):
        if (not QUALIFIED_ID.fullmatch(self.id) or not valid_identifier(self.area)
                or type(self.contract_version) is not int or not 1 <= self.contract_version <= 2**31 - 1
                or not isinstance(self.effect, Effect)):
            raise ValueError("Invalid operation contract identity or effect.")
        object.__setattr__(self, "inputs", freeze_ports(self.inputs))
        object.__setattr__(self, "outputs", freeze_ports(self.outputs))
        object.__setattr__(self, "required_rights", frozenset(self.required_rights))
        object.__setattr__(self, "channels", frozenset(self.channels))
        if (not self.channels or any(not valid_identifier(channel) for channel in self.channels)
                or any(not QUALIFIED_ID.fullmatch(right) for right in self.required_rights)):
            raise ValueError("Invalid operation contract rights or channels.")


@dataclass(frozen=True)
class ContractAccess:
    """Host-supplied function that evaluates current rights in a named scope."""

    channel: str
    allows: Callable[[str, str], bool]

    def can_describe(self, contract, *, module_id=None):
        if self.channel not in contract.channels:
            return False
        scopes = (contract.area,) if module_id is None else (contract.area, module_id)
        rights = {f"effect.{contract.effect.value}"} | contract.required_rights
        return all(self.allows(scope, right) is True for scope in scopes for right in sorted(rights))


@dataclass(frozen=True)
class ContractSummary:
    id: str
    contract_version: int
    area: str
    effect: Effect
    description: str


@dataclass(frozen=True)
class ReadOperationBinding:
    """Trusted adapter to one existing application read and one module revision."""

    module: tuple[str, int]
    operation: Operation
    arguments: Callable
    project: Callable

    def __post_init__(self):
        if self.operation.effect is not Effect.READ or self.operation.required_effects - {Effect.READ}:
            raise ValueError("A read binding requires a read-only operation.")

    def __call__(self, context, inputs):
        try:
            arguments = self.arguments(inputs)
        except ArgumentError as exc:
            return _domain_result(exc, Effect.READ, self.operation.group)
        result = execute(context, self.operation, arguments, require_active_module=True)
        if result["status"] != "ok":
            return {key: result[key] for key in ("status", "error")}
        try:
            return {"status": "ok", "data": self.project(result["data"], arguments)}
        except (KeyError, TypeError, ValueError):
            return _invalid_contract_output()


def _invalid_contract_output():
    return _failure(Effect.READ, "invalid_operation_output")


def declarative_read_denied():
    return _error("rejected", "operation_unavailable", "The read is unavailable.", stage="authorization")


@dataclass(frozen=True)
class _ModuleBinding:
    contract: OperationContract
    handler: Callable
    workflow_root: Path | None = None
    workflow_view: object | None = None


class OperationRegistry:
    """Register trusted Python operations and discover them in name order."""

    def __init__(self):
        self._entries = ContextVar("operations", default={})
        self._bindings = ContextVar("module_contracts", default={})
        self._lock = Lock()

    @property
    def _operations(self) -> dict[str | tuple[str, int], Operation | tuple[OperationContract, Callable]]:
        return self._entries.get()

    @contextmanager
    def _packaged_list_binding(self):
        """Validate the full Contacts package privately. Publish only its pinned list binding."""
        from cerebro.application.contacts import _WorkflowContactsRead

        token = self._entries.set({})
        try:
            yield
            contract, binding = self._operations["record.list", 1]
            if (type(binding) is not _WorkflowContactsRead or binding.module != ("builtin.contacts", 1)
                    or contract.area != "contacts" or contract.effect is not Effect.READ):
                raise ValueError("Invalid Contacts list binding.")
        finally:
            self._entries.reset(token)
        self.register_contract(contract, binding)

    @property
    def _module_contracts(self):
        return self._bindings.get()

    @contextmanager
    def scoped_bindings(self):
        """Keep workspace image handlers local to one invocation of this registry."""
        token = self._bindings.set({})
        try:
            yield
        finally:
            self._bindings.reset(token)

    def register(self, operation: Operation):
        if not valid_identifier(operation.name) or not valid_identifier(operation.group):
            raise ValueError("Operation names and groups must be lowercase identifiers.")
        if not isinstance(operation.effect, Effect) or not callable(operation.handler):
            raise ValueError("Operations require an effect and a callable handler.")
        if not set(operation.required) <= operation.parameters.keys():
            raise ValueError("Required arguments must have parameter definitions.")
        with self._lock:
            if operation.name in self._operations:
                raise ValueError(f"Duplicate operation: {operation.name}")
            self._operations[operation.name] = operation

    def get(self, name):
        return self._operations.get(name) if type(name) is str else None

    def list(self, *, group=None):
        with self._lock:
            legacy = [(key, entry) for key, entry in self._operations.items() if isinstance(key, str)]
        return tuple(operation for _, operation in sorted(legacy)
                     if group is None or operation.group == group)

    def register_contract(self, contract: OperationContract, handler: Callable):
        """Bind trusted metadata to a host executor without publishing a legacy tool."""
        if not isinstance(contract, OperationContract) or not callable(handler):
            raise ValueError("A contract requires a trusted callable.")
        with self._lock:
            self._register_contract(contract, handler)

    def _register_contract(self, contract, handler):
        key = (contract.id, contract.contract_version)
        previous = max((entry[0] for identity, entry in self._operations.items()
                        if isinstance(identity, tuple) and identity[0] == contract.id),
                       key=lambda item: item.contract_version, default=None)
        if previous is not None:
            # Existing callers must still be able to supply their original inputs
            # and receive their original outputs.
            preserved_outputs = {name: contract.outputs[name] for name in previous.outputs
                                 if name in contract.outputs}
            if (contract.contract_version <= previous.contract_version
                    or (contract.area, contract.effect, contract.required_rights, contract.channels)
                    != (previous.area, previous.effect, previous.required_rights, previous.channels)
                    or not ports_flow(previous.inputs, contract.inputs)
                    or preserved_outputs.keys() != previous.outputs.keys()
                    or not ports_flow(preserved_outputs, previous.outputs)):
                raise ValueError("Incompatible operation contract.")
        self._operations[key] = (contract, handler)

    def bind_module_contract(self, profile_id, module, contract, handler):
        """Install an exact, trusted binding without replacing the legacy catalog entry."""
        if not isinstance(contract, OperationContract) or not callable(handler):
            raise ValueError("A contract requires a trusted callable.")
        key = (profile_id, module, contract.id, contract.contract_version)
        with self._lock:
            previous = self._module_contracts.setdefault(key, _ModuleBinding(contract, handler))
            if (previous.contract, previous.handler) != (contract, handler):
                raise ValueError("Conflicting module contract.")

    def _bind_workflow_read(self, operation, *, module, access, context, records):
        """Trusted host opt-in on a scoped record view. Never bind writes or search."""
        from cerebro.application.definitions.record_inventory import RecordReadView
        from cerebro.application.definitions.record_pilot import PilotAuthority

        profile_id = context.expected_profile_id
        name, _ = module
        if (type(records) is not RecordReadView or operation not in {"record.read", "record.list"}
                or Effect.READ not in context.allowed_effects or context.allowed_modules is None
                or name not in context.allowed_modules):
            raise ModuleError("Workflow read unavailable.", "operation_unavailable")
        authority = PilotAuthority(profile_id, access, lambda request: False)
        pilot = records._module(name, authority)
        contract, handler = pilot._workflow_binding(self, module, operation, authority)
        key = (profile_id, module, operation, contract.contract_version)
        binding = _ModuleBinding(contract, handler, context.root, records)
        with self._lock:
            previous = self._module_contracts.get(key)
            if previous not in (None, binding, _ModuleBinding(contract, handler)):
                raise ValueError("Conflicting Workflow read binding.")
            self._module_contracts[key] = binding

    def _workflow_endpoints(self, profile_id, source, destination):
        """Require the actual D1 handlers, even when another contract has the same shape."""
        from cerebro.application.definitions.record_pilot import _create, _read

        for module, operation, handler in ((source, "record.read", _read),
                                           (destination, "record.create", _create)):
            entry = self._module_contracts.get((profile_id, module, operation, 1))
            if entry is None or entry.handler is not handler:
                raise ModuleError("Workflow endpoint unavailable.", "operation_unavailable")

    @contextmanager
    def _workflow_source(self, *, module, access, context, records):
        """Temporarily scope existing metadata to the host's locked, read-only image."""
        key = (context.expected_profile_id, module, "record.read", 1)
        previous = self._module_contracts.get(key)
        if previous is None or previous.workflow_view is not None:
            raise ModuleError("Workflow source unavailable.", "operation_unavailable")
        self._bind_workflow_read("record.read", module=module, access=access, context=context, records=records)
        try:
            yield
        finally:
            with self._lock:
                current = self._module_contracts.get(key)
                if current is not None and current.workflow_view is records:
                    self._module_contracts[key] = previous

    def discard_module_contracts(self, profile_id, modules):
        """Retire bindings from a closed declarative read scope."""
        with self._lock:
            for key in tuple(self._module_contracts):
                if key[0] == profile_id and key[1][0] in modules:
                    del self._module_contracts[key]

    def describe_contract(self, contract_id, contract_version, *, access: ContractAccess,
                          module_id=None, module_revision=None, profile_id=None):
        if type(contract_id) is not str or type(contract_version) is not int:
            return None
        if profile_id is None:
            entry = self._operations.get((contract_id, contract_version))
            contract = entry[0] if entry else None
        else:
            entry = self._module_contracts.get(
                (profile_id, (module_id, module_revision), contract_id, contract_version)
            )
            contract = entry.contract if entry else None
        if contract is not None and access.can_describe(contract, module_id=module_id):
            return contract
        return None

    def describe_bound_read(self, contract_id, contract_version, *, module, access: ContractAccess):
        """Describe only an exact built-in read binding, without exposing its handler."""
        if (type(module) is not tuple or len(module) != 2
                or type(module[0]) is not str or type(module[1]) is not int):
            return None
        contract = self.describe_contract(contract_id, contract_version, module_id=module[0], access=access)
        if contract is None or contract.effect is not Effect.READ:
            return None
        _, binding = self._operations[(contract.id, contract.contract_version)]
        if (isinstance(binding, ReadOperationBinding) and binding.module == module
                and binding.operation.group == contract.area):
            return contract
        return None

    def execute_module_contract(self, contract_id, version, *, profile_id, module, access, invoke, inputs):
        """Dispatch an exact host binding inside the caller's authorization and transaction."""
        entry = self._module_contracts.get((profile_id, module, contract_id, version))
        if entry is None or not access.can_describe(entry.contract, module_id=module[0]):
            raise ModuleError("Operation unavailable.", "operation_unavailable")
        contract, handler = entry.contract, entry.handler
        if not ValueType("object", fields=contract.inputs).accepts(inputs):
            raise ModuleError("Invalid contract inputs.", "invalid_arguments")
        output = invoke(handler, inputs)
        if not ValueType("object", fields=contract.outputs).accepts(output):
            raise ModuleError("Invalid contract output.", "invalid_operation_output")
        return output

    def execute_read_contract(self, contract_id, contract_version, *, module, access, context, inputs):
        """Dispatch only explicitly bound reads after checking current host authority."""
        return self._bound_read(contract_id, contract_version, module, access, context, inputs)

    def _bound_read(self, contract_id, contract_version, module, access, context, inputs, *, workflow_page=False):
        contract = self.describe_contract(contract_id, contract_version, access=access, module_id=module[0])
        if contract is None or contract.effect is not Effect.READ:
            return declarative_read_denied()
        _, binding = self._operations[(contract.id, contract.contract_version)]
        if (not isinstance(binding, ReadOperationBinding) or binding.module != module
                or binding.operation.group != contract.area or not context.expected_profile_id
                or Effect.READ not in context.allowed_effects or context.allowed_modules is None
                or not ({contract.area} | binding.operation.required_modules) <= context.allowed_modules):
            return declarative_read_denied()
        if not ValueType("object", fields=contract.inputs).accepts(inputs):
            return _error("rejected", "invalid_arguments", "Inputs do not match the contract.", stage="validation")
        scoped = replace(context, allowed_modules=frozenset({contract.area}) | binding.operation.required_modules,
                         allowed_effects=frozenset({Effect.READ}), authorization_first=True)
        result = binding.workflow_page(scoped, inputs) if workflow_page else binding(scoped, inputs)
        if result["status"] == "ok":
            if workflow_page:
                result["total"] = result["data"].pop("total")
            if not ValueType("object", fields=contract.outputs).accepts(result["data"]):
                return _invalid_contract_output()
        return result

    def _workflow_read(self, operation, version, *, module, profile_id, access, context, inputs=None, dry_run=False):
        """Check or dispatch an exact existing read. No fallback to generic contracts."""
        from cerebro.application.contacts import _WorkflowContactsRead
        from cerebro.application.definitions.record_pilot import PilotAuthority

        def deny():
            raise ModuleError("Workflow read unavailable.", "operation_unavailable")

        key, revision = module
        if ((dry_run and inputs is not None) or operation not in {"record.read", "record.list"}
                or type(version) is not int or version != 1
                or type(revision) is not int or access.channel != "internal" or not profile_id
                or context.expected_profile_id != profile_id or Effect.READ not in context.allowed_effects
                or context.allowed_modules is None or access.allows(key, "definition.read") is not True):
            deny()
        if key == "builtin.contacts":
            contract = self.describe_bound_read(operation, version, module=module, access=access)
            if (contract is None or contract.area != "contacts" or "contacts" not in context.allowed_modules
                    or type(self._operations[operation, version][1]) is not _WorkflowContactsRead):
                deny()
            if inputs is None:
                return
            result = self._bound_read(operation, version, module, access, context, inputs,
                                      workflow_page=operation == "record.list")
            if result["status"] != "ok":
                deny()
            return result["data"], result.get("total")

        entry = self._module_contracts.get((profile_id, module, operation, version))
        if (not key.startswith(("user.", "demo.")) or key not in context.allowed_modules
                or entry is None or entry.contract.effect is not Effect.READ
                or entry.workflow_root != context.root or entry.workflow_view is None
                or not access.can_describe(entry.contract, module_id=key)):
            deny()
        authority = PilotAuthority(profile_id, access, lambda request: False)
        records = entry.workflow_view
        pilot = records._module(key, authority)
        if pilot._registry is not self or pilot.module_id != key or pilot.profile_id != profile_id:
            deny()
        if inputs is not None:
            return records.call(key, operation, inputs, revision=revision, authority=authority), None
        if not dry_run and records.active_revision(key, authority=authority) != revision:
            deny()

    def list_contracts(self, *, access: ContractAccess, area=None, offset=0, limit=25):
        """Return summaries and the next offset, counting only visible contracts."""
        if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("Invalid catalog page.")
        with self._lock:
            candidates = tuple(entry[0] for key, entry in self._operations.items() if isinstance(key, tuple)
                               and (area is None or entry[0].area == area))
        visible = (item for item in candidates if access.can_describe(item))
        page = sorted(visible, key=lambda item: (item.id, item.contract_version))[offset:offset + limit + 1]
        summaries = tuple(ContractSummary(item.id, item.contract_version, item.area, item.effect, item.description)
                          for item in page[:limit])
        return summaries, offset + limit if len(page) > limit else None


# Translate only known domain codes. Exception text and details may contain local paths.
_DOMAIN_REJECTIONS = {
    "invalid_arguments": "One or more arguments violate Notes rules.",
    "invalid_uuid": "A valid Note UUIDv4 is required.",
    "invalid_pagination": "Pagination is outside the supported range.",
    "note_not_found": "The note was not found in this workspace.",
    "note_deleted": "The note is in Trash.",
    "module_not_installed": "Notes is not installed in this workspace.",
    "module_disabled": "The module is disabled in this workspace.",
    "workspace_not_registered": "The workspace is not registered.",
    "workspace_busy": "The workspace is busy.",
    "unsupported_identity": "The workspace requires an ordinary user.",
    "unsafe_permissions": "Workspace permissions are unsafe.",
    "invalid_profile": "Workspace registration is invalid.",
    "profile_mismatch": "Workspace registration does not match.",
    "notes_profile_mismatch": "Notes storage belongs to a different workspace or owner.",
    "notes_schema_unsupported": "Notes storage requires a newer version.",
    "invalid_notes_schema": "Notes storage has an incompatible schema.",
    "invalid_module": "Notes module configuration is invalid.",
    "invalid_skills_path": "The installed module has an unsafe skills directory.",
    "unsafe_module": "Notes module storage is unsafe.",
    "unsafe_database": "Notes database storage is unsafe.",
    "modified_module": "A managed Notes module file was modified.",
}
_VALIDATION_CODES = {"invalid_arguments", "invalid_uuid", "invalid_pagination"}


# Expected pre-commit rejections from the public Learning and Projects services.
# Publish codes with fixed messages. Domain exception text can include local data.
_VALIDATION_BY_GROUP = {
    "learning": frozenset("""
        invalid_concept_id invalid_area_id invalid_parent_id invalid_session_id invalid_evidence_id
        invalid_concept invalid_area invalid_session invalid_evidence_title invalid_evidence_type
        invalid_evidence_field invalid_search_query invalid_source_kind invalid_source_ref
        invalid_request_id invalid_activity_at invalid_occurred_at invalid_duration_minutes
        invalid_actor_kind invalid_actor_ref invalid_progress_reason invalid_progress_status
        invalid_content_revision invalid_verifier empty_search
    """.split()),
    "projects": frozenset({"invalid_url", "invalid_path"}),
    "contacts": frozenset({"invalid_contact", "invalid_relation", "invalid_group"}),
    "companies": frozenset({"invalid_email", "invalid_url", "invalid_entity_reference", "invalid_relationship_type"}),
}
_REJECTIONS_BY_GROUP = {
    "learning": frozenset("""
        concept_not_found area_not_found parent_not_found session_not_found evidence_not_found
        concept_deleted area_deleted parent_deleted session_deleted evidence_deleted
        name_conflict area_changed concept_changed content_revision_conflict idempotency_conflict
        already_active area_cycle area_hierarchy_limit area_has_active_children area_has_active_concepts
        invalid_area_hierarchy inconsistent_progress learning_upgrade_required learning_profile_mismatch
        invalid_learning_schema confirmation_required
    """.split()),
    "projects": frozenset("""
        project_not_found project_deleted project_changed record_not_found record_deleted record_not_deleted
        record_changed revision_not_found revision_record_mismatch revision_conflict confirmation_required
        projects_profile_mismatch projects_schema_unsupported projects_schema_upgrade_required invalid_projects_schema
    """.split()),
}
_REJECTIONS_BY_GROUP.update({
    "timeline": frozenset("""
        timeline_entity_not_found timeline_entity_deleted timeline_entity_changed timeline_has_children
        timeline_cycle timeline_ownership_mismatch timeline_traversal_limit invalid_timeline_hierarchy
        timeline_output_budget timeline_profile_mismatch timeline_schema_unsupported invalid_timeline_schema
    """.split()),
    "contacts_context": frozenset("""
        invalid_entity_reference graph_entity_not_found graph_module_unavailable graph_sync_required
        graph_node_inactive inactive_graph_node module_unavailable relationship_type_not_found
        invalid_relationship_type relationship_deleted inactive_relationship
        contact_not_found contact_deleted invalid_context_target
    """.split()),
    "contacts": frozenset("request_conflict contact_not_found contact_deleted duplicate_contact contact_changed already_deleted "
                          "already_active group_not_found group_already_exists group_changed confirmation_required".split()),
    "companies": frozenset("company_not_found company_deleted company_changed companies_profile_mismatch "
                           "companies_schema_unsupported invalid_companies_schema graph_entity_not_found graph_node_inactive "
                           "graph_sync_required graph_module_unavailable graph_resolution_unsupported "
                           "graph_node_not_found relationship_type_not_found relationship_deleted".split()),
})
_REJECTIONS_BY_GROUP["contacts"] |= _REJECTIONS_BY_GROUP.pop("contacts_context")
_VALIDATION_BY_GROUP["places"] = frozenset({"invalid_coordinates", "invalid_pagination"})
_REJECTIONS_BY_GROUP["places"] = frozenset({"place_not_found", "place_deleted", "place_changed", "invalid_places_schema",
                                            "places_profile_mismatch"})
_REJECTIONS_BY_GROUP["companies"] |= frozenset({
    "branch_not_found", "inactive_relationship", "inactive_graph_node", "directory_link_conflict",
    "invalid_relationship_endpoint", "directory_link_required", "legacy_source_changed", "legacy_target_conflict",
    "relationship_type_conflict", "place_not_found", "place_deleted", "migration_required", "relationship_not_found",
})
_REJECTIONS_BY_GROUP["contacts"] |= frozenset({"invalid_relationship_endpoint"})
_VALIDATION_BY_GROUP["timeline"] = frozenset({"invalid_timeline_date"})
for _group, _entity in (("tasks", "task"), ("calendar", "event")):
    _VALIDATION_BY_GROUP[_group] = frozenset({
        "invalid_timestamp", "invalid_time_range", "invalid_timezone", "invalid_date", "invalid_stats_period",
    })
    _REJECTIONS_BY_GROUP[_group] = frozenset({
        f"{_entity}_not_found", f"{_entity}_deleted", f"{_entity}_changed", "task_finished",
        f"{_group}_profile_mismatch", f"{_group}_schema_unsupported", f"invalid_{_group}_schema",
    })
# Predictable service rejections are safe pre-commit outcomes; never label them uncertain writes.
_VALIDATION_BY_GROUP.update({
    "assets": frozenset("invalid_name invalid_field_name invalid_field_type invalid_property_value".split()),
    "links": frozenset("invalid_observed_at".split()),
    "bills": frozenset("invalid_name invalid_notes invalid_note invalid_description invalid_reference invalid_amount invalid_amount_kind invalid_amount_precision invalid_amount_state invalid_billing_period invalid_currency invalid_date invalid_filter invalid_frequency invalid_idempotency_key invalid_metric invalid_pause_boundary invalid_recurrence_range invalid_method invalid_channel currency_required amount_required".split()),
    "shopping": frozenset("invalid_name invalid_notes invalid_note invalid_description invalid_quantity invalid_purchase_time price_required currency_required currency_conflict invalid_time_range".split()),
    "retrieval": frozenset("invalid_entity_reference invalid_graph_depth invalid_graph_direction invalid_graph_limit invalid_graph_filter entity_type_unsupported unknown_module invalid_relationship_type".split()),
})
_REJECTIONS_BY_GROUP.update({
    "notes": frozenset({"note_changed"}),
    "assets": frozenset("asset_changed asset_deleted asset_field_conflict asset_field_not_found asset_group_ambiguous asset_group_changed asset_group_deleted asset_group_name_conflict asset_group_not_empty asset_group_not_found asset_not_found asset_type_has_properties asset_type_not_found assets_profile_mismatch assets_upgrade_required invalid_assets_schema type_name_conflict".split()),
    "links": frozenset("duplicate_deleted_url duplicate_url invalid_links_schema link_changed link_deleted link_not_found links_profile_mismatch links_schema_unsupported links_schema_upgrade_required observation_changed observation_deleted observation_not_found".split()),
    "bills": frozenset("bill_not_found bill_deleted category_not_found category_deleted provider_not_found provider_deleted template_not_found template_deleted payment_not_found payment_deleted category_name_conflict provider_name_conflict duplicate_payment payment_currency_conflict payment_exceeds_balance payment_inactive idempotency_conflict record_changed template_schedule_locked bills_upgrade_required bills_schema_unsupported bills_profile_mismatch invalid_bills_schema bills_integrity_error recurrence_limit_exceeded".split()),
    "shopping": frozenset("duplicate_item duplicate_list already_purchased item_not_pending item_list_mismatch ambiguous_list shopping_list_not_found shopping_item_not_found shopping_list_deleted shopping_item_deleted shopping_record_changed shopping_profile_mismatch shopping_schema_unsupported invalid_shopping_schema".split()),
    "retrieval": frozenset("place_deleted place_not_found company_deleted company_not_found branch_not_found directory_link_conflict entity_deleted entity_type_unsupported graph_entity_not_found graph_node_not_found graph_node_inactive inactive_graph_node graph_module_unavailable graph_resolution_unsupported graph_sync_required relationship_type_not_found".split()),
})
_STORAGE_ERRORS = {"places_database_error", "companies_database_error", "notes_database_error", "timeline_database_error", "learning_database_error", "projects_database_error", "unsafe_path", "assets_database_error", "links_database_error", "bills_database_error", "shopping_database_error"}


def _committed_entity(exc, group):
    if group == "contacts":
        details = exc.details or {}
        identifier = details.get("id")
        if details.get("committed") is True and type(identifier) is int and 0 < identifier <= 9223372036854775807:
            return {"id": identifier, "entity_ref": f"contacts:contact:{identifier}"}
        return None
    if group == "assets":
        details = exc.details or {}
        return {"id": details["id"]} if details.get("committed") is True and isinstance(details.get("id"), str) else None
    if group == "learning":
        identifier = getattr(exc, "concept_id", None)
    else:
        details = exc.details
        identifier = details.get("id") if isinstance(details, dict) and details.get("committed") is True else None
    if isinstance(identifier, str):
        try:
            parsed = UUID(identifier)
        except ValueError:
            return None
        if parsed.version == 4 and str(parsed) == identifier:
            entity_type = {
                "learning": "concept", "projects": "project", "companies": "company", "places": "place",
                "notes": "note", "tasks": "task", "calendar": "event", "links": "link",
                "assets": "asset",
                "shopping": "item" if "item" in (exc.details or {}) else "list",
            }[group]
            return {"id": identifier, "entity_ref": f"{group}:{entity_type}:{identifier}"}
    return None


def _error(status, code, message, *, stage="execution", data=None):
    if status in {"commit_unknown", "committed_pending_sync", "incomplete"}:
        retryability, recovery = "inspect_state", "Inspect authoritative state and use existing synchronization/request-ID recovery. Do not blindly repeat writes."
    elif stage == "authorization":
        retryability, recovery = "never", "Stop. Ask the workspace owner to inspect authorization; do not seek another execution method."
    elif stage == "validation":
        retryability, recovery = "after_correction", "Correct the indicated argument before issuing a corrected request."
    elif code in {"workspace_busy", "recovery_busy"}:
        retryability, recovery = "later", "Retry later with a bounded attempt; execution has not begun."
    else:
        retryability, recovery = "never", "Inspect the error and consult the workspace owner."
    result = {"status": status, "error": {"code": code, "message": message, "stage": stage,
                                        "retryability": retryability, "recovery": recovery}}
    if stage == "validation":
        match = re.search(r"(?:missing|schema): ([a-z_]+)\.", message)
        if match:
            result["error"]["field"] = match[1]
    if data is not None:
        result["data"] = data
    return result


def _failure(effect, code="internal_error"):
    if effect is Effect.WRITE:
        return _error("commit_unknown", code, "The write outcome is unknown. Verify workspace state before retrying.")
    return _error("internal_error", code, "The operation could not complete.")


def _json_data(data):
    return json.loads(json.dumps(data, allow_nan=False))


# Static, path-free guidance for common scalar validation failures. Conditional
# contracts use ArgumentError and retain their more specific required field.
_FIELD_GUIDANCE = {
    "invalid_amount": ("amount", "Use an exact decimal money string with supported currency precision."),
    "invalid_amount_precision": ("amount", "Use an exact decimal string with the currency's supported fractional digits."),
    "invalid_amount_kind": ("amount_kind", "Use unknown, estimated or confirmed; unknown has no amount."),
    "invalid_amount_state": ("amount_kind", "Unknown requires no amount; estimated/confirmed require amount and currency."),
    "amount_required": ("amount", "Supply amount for an estimated or confirmed obligation."),
    "currency_required": ("currency", "Supply a supported ISO currency when an amount or price is provided."),
    "invalid_currency": ("currency", "Supply a supported ISO currency code."),
    "invalid_quantity": ("quantity", "Use a positive decimal string with up to six fractional digits."),
    "invalid_purchase_time": ("purchased_at", "Use an ISO timestamp with explicit timezone."),
    "invalid_observed_at": ("observed_at", "Use an ISO timestamp with explicit timezone."),
    "invalid_idempotency_key": ("idempotency_key", "Use a stable 1..128 character ASCII key; retain it for identical explicit recovery."),
    "invalid_frequency": ("frequency", "Use monthly, quarterly or yearly."),
    "invalid_field_type": ("data_type", "Use a custom field type returned by the catalog contract."),
    "invalid_property_value": ("properties", "Use the declared custom field value grammar; inspect its definition in the catalog."),
    "invalid_content_revision": ("expected_revision", "Supply the current content revision returned by get."),
}


def _domain_result(exc, effect, group):
    if exc.code in {"recovery_busy", "recovery_initialization_failed"}:
        result = _error("rejected", exc.code, str(exc))
        result["error"]["domain_changes_may_be_committed"] = False
        return result
    if exc.code in {"recovery_publication_failed", "recovery_pending", "mutation_partial_commit"}:
        original_code = (exc.details or {}).get("original_code")
        if exc.code == "mutation_partial_commit" and (original_code is None or original_code in _STORAGE_ERRORS):
            result = _failure(effect, original_code) if original_code else _failure(effect)
            result["error"]["domain_changes_may_be_committed"] = True
            result["error"]["retry_original_operation"] = False
            return result
        data = (_committed_entity(exc, group)
                if exc.code == "mutation_partial_commit" and original_code == "graph_sync_pending" else None)
        result = _error("error", exc.code, str(exc), data=data)
        result["error"]["domain_changes_may_be_committed"] = True
        result["error"]["retry_original_operation"] = False
        return result
    if isinstance(exc, ArgumentError):
        result = _error("rejected", exc.code, str(exc), stage="validation")
        result["error"].update(field=exc.field_name, recovery=exc.instruction)
        return result
    if exc.code in _FIELD_GUIDANCE:
        field_name, instruction = _FIELD_GUIDANCE[exc.code]
        result = _error("rejected", exc.code, f"{field_name}: {instruction}", stage="validation")
        result["error"].update(field=field_name, recovery=instruction)
        return result
    if group == "timeline" and exc.code in {"invalid_arguments", "invalid_uuid", "invalid_timeline_date", "timeline_entity_changed"}:
        field_name = (exc.details or {}).get("field")
        expected = {"timeline_id": "Owning Timeline UUIDv4 is required for Branch and Event; omit for Timeline.",
                    "expected_updated_at": "Supply the current updated_at from get before deleting; reread after a revision conflict.",
                    "status": "Only a Timeline accepts lifecycle status; omit for Branch/Event.",
                    "started_at": "Only a Timeline accepts started_at; omit for Branch/Event. Use a historical date or timezone-qualified timestamp.",
                    "ended_at": "Only a Timeline accepts ended_at; omit for Branch/Event. Use a historical date or timezone-qualified timestamp.",
                    "parent_id": "Optional parent Branch UUIDv4, allowed only for Branch.",
                    "branch_id": "Optional owning Branch UUIDv4, allowed only for Event.",
                    "occurred_at": "Historical YYYY-MM-DD or timezone-qualified ISO occurrence is required for Event; forbidden for Timeline/Branch."}
        if field_name in expected:
            result = _error("rejected", exc.code, f"{field_name}: {expected[field_name]}", stage="validation")
            result["error"]["field"] = field_name
            return result
    if exc.code == "directory_link_pending":
        return _error("incomplete", exc.code, str(exc), data={key: (exc.details or {}).get(key)
                      for key in ("company_id", "place_id", "relationship_uid")})
    if exc.code == "module_not_authorized":
        return _error("rejected", exc.code, "Action denied. This endpoint is outside the module grant. Do not retry or search for alternative execution methods. Inform the user that authorization from the workspace owner is required.", stage="authorization")
    if group == "contacts" and exc.code in {"context_incomplete", "context_uncertain"}:
        return _error("incomplete" if exc.code == "context_incomplete" else "commit_unknown", exc.code,
                      "Contextual operation did not complete. Inspect state and explicitly retry the identical request.",
                      data=_json_data((exc.details or {}).get("result")))
    if exc.code == "graph_sync_pending" and group == "timeline":
        details = exc.details or {}
        entity = details.get("entity")
        return _error("committed_pending_sync", exc.code,
                      "The Timeline mutation committed. Run graph sync; do not recreate the entity.",
                      data=_json_data(entity) if isinstance(entity, dict) else None)
    if exc.code == "graph_sync_pending" and effect is Effect.WRITE:
        if group in {"contacts", "companies", "places", "learning", "projects", "tasks", "calendar", "assets", "links", "shopping"}:
            return _error(
                "committed_pending_sync", exc.code, "The write committed. Graph synchronization is pending.",
                data=_committed_entity(exc, group),
            )
        # Only the committed Notes record is public, never arbitrary exception details.
        try:
            note = _json_data((exc.details or {}).get("note"))
        except (AttributeError, TypeError, ValueError, RecursionError):
            note = None
        identity = _committed_entity(exc, "notes")
        if identity is not None and isinstance(note, dict) and note.get("id") == identity["id"]:
            note = {**note, "entity_ref": identity["entity_ref"]}
        return _error("committed_pending_sync", exc.code, "The note committed. Graph synchronization is pending.",
                      data=note)
    if group in {"forge", "workflows"} and exc.code in {
        "invalid_arguments", "invalid_port_value", "invalid_file", "invalid_image", "invalid_link", "invalid_step",
        "invalid_artifact", "invalid_destination", "invalid_script", "invalid_script_result", "script_failed",
        "missing_required_input", "definition_not_found", "execution_not_found", "ambiguous_name", "approval_required",
        "definition_changed", "incompatible_executor", "executor_unavailable", "execution_limit", "request_conflict",
    }:
        return _error("rejected", exc.code, str(exc))
    if exc.code in _DOMAIN_REJECTIONS:
        stage = "validation" if exc.code in _VALIDATION_CODES else "execution"
        message = _DOMAIN_REJECTIONS[exc.code]
        if group != "notes":
            message = {
                "invalid_arguments": "One or more arguments violate domain rules.",
                "invalid_uuid": "A valid entity UUID is required.",
                "module_not_installed": "The module is not installed in this workspace.",
                "invalid_module": "Module configuration is invalid.",
                "unsafe_module": "Module storage is unsafe.",
                "unsafe_database": "Database storage is unsafe.",
                "modified_module": "A managed module file was modified.",
            }.get(exc.code, message)
        return _error("rejected", exc.code, message, stage=stage)
    if exc.code in _VALIDATION_BY_GROUP.get(group, ()):
        return _error("rejected", exc.code, "One or more arguments violate domain rules.", stage="validation")
    if exc.code in _REJECTIONS_BY_GROUP.get(group, ()):
        message = f"{exc.code.replace('_', ' ').capitalize()}."
        return _error("rejected", exc.code, message)
    if exc.code in _STORAGE_ERRORS:
        return _failure(effect, exc.code)
    return _failure(effect)


def execute(context: WorkspaceContext, operation: Operation, arguments, *, require_active_module=False):
    """Validate and authorize before accessing workspace state."""
    if operation.local_owner:
        return _error("rejected", "not_authorized", "Local owner authority required.", stage="authorization")
    if not context.authorization_first and (problem := operation.validate(arguments)):
        return _error("rejected", "invalid_arguments", problem, stage="validation")
    if not ({operation.effect} | operation.required_effects) <= context.allowed_effects:
        return _error("rejected", "not_authorized", "Action denied. Effective workspace access is read-only or lacks a required effect. Do not retry or search for alternative execution methods. Inform the user that authorization from the workspace owner is required.", stage="authorization")
    if context.allowed_modules is not None and (
            not operation.required_modules <= context.allowed_modules or
            (operation.group not in {"capabilities", "retrieval"} and operation.group not in context.allowed_modules)):
        return _error("rejected", "module_not_authorized", "Action denied. Module access requires workspace owner authorization. Do not retry or search for alternative execution methods.", stage="authorization")
    if context.authorization_first and (problem := operation.validate(arguments)):
        return _error("rejected", "invalid_arguments", problem, stage="validation")
    try:
        root = resolve_workspace(context.root)
    except ModuleError as exc:
        if exc.code == "unsafe_path":
            return _error("rejected", "unsafe_path", "The configured workspace cannot be accessed.")
        return _domain_result(exc, Effect.READ, operation.group)
    try:
        fields = {name: operation.parameters[name].normalize(value) for name, value in arguments.items()}
        from cerebro.core.access import invocation_scope
        from contextlib import nullcontext
        from cerebro.mutation import mutation_scope
        # Bootstrap services establish their own reserved identity scope. Pure
        # handlers that need no workspace storage retain their read-only contract.
        scope = (mutation_scope(root) if operation.effect is not Effect.READ
                 and (root / ".cerebro/profile.json").exists() else nullcontext())
        with invocation_scope(context.allowed_modules, context.allowed_effects), scope:
            if context.expected_profile_id is not None:
                from cerebro.core.profiles import require_registration
                if require_registration(root)["profile_id"] != context.expected_profile_id:
                    return _error("rejected", "binding_invalid", "The bound workspace identity changed.",
                                  stage="authorization")
            if require_active_module:
                from cerebro.core.modules import ensure_module_enabled
                ensure_module_enabled(root, operation.group)
            return {"status": "ok", "data": _json_data(operation.handler(root, **fields))}
    except ModuleError as exc:
        result = _domain_result(exc, operation.effect, operation.group)
        error = result.get("error", {})
        if result["status"] == "rejected" and error.get("stage") == "validation" and "field" not in error:
            if exc.code == "invalid_uuid":
                candidates = [key for key, value in fields.items() if key.endswith("_id") and isinstance(value, str)]
                invalid = []
                for key in candidates:
                    try:
                        UUID(fields[key])
                    except (ValueError, AttributeError):
                        invalid.append(key)
                if invalid or len(candidates) == 1:
                    error["field"] = (invalid or candidates)[0]
                    error["recovery"] = "Supply the full entity UUID returned by get or search for this field."
            elif exc.code == "invalid_date":
                for key in ("due_date", "payment_date", "start_date", "end_date", "period_start", "period_end", "effective_date", "through", "from_date"):
                    if key in fields and fields[key] is not None:
                        try:
                            date.fromisoformat(fields[key])
                        except (ValueError, TypeError):
                            error.update(field=key, recovery="Supply a valid calendar date in YYYY-MM-DD format.")
                            break
        return result
    except Exception:
        return _failure(operation.effect)
