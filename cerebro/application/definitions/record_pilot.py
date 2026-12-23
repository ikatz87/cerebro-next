"""Host-only composition of the synthetic declarative record pilot."""

from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from hashlib import sha256
import json
import re

from cerebro.application.definitions.format import load_definition
from cerebro.application.definitions.record_storage import RecordStorage, encode, reject
from cerebro.application.definitions.store import DefinitionStore
from cerebro.application.definitions.types import QUALIFIED_ID, Port, ValueType, ports_from_schema
from cerebro.application.operations import ContractAccess, Effect, OperationContract


_STRING = ValueType("string")
_INTEGER = ValueType("integer")
_RECORD = ValueType("record")
_REQUEST_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")
_CATALOG_ACCESS = ContractAccess("internal", lambda scope, right: True)
_READ = {"record.read", "record.list", "record.search"}
_WRITES = {"record.create", "record.update", "record.delete"}
_OPERATIONS = _READ | _WRITES
_FILTERABLE = {"boolean", "date", "integer", "null", "number", "string"}


@dataclass(frozen=True)
class Confirmation:
    profile_id: str
    module_id: str
    action: str
    definition_revision: int | None
    target: str
    record_version: int | None = None


@dataclass(frozen=True)
class ModuleAvailabilityConfirmation:
    profile_id: str
    module_id: str
    definition_revision: int
    expected_enabled: bool
    enabled: bool
    parent_transition_digest: str


@dataclass(frozen=True)
class PilotAuthority:
    profile_id: str
    access: ContractAccess
    confirms: Callable[[Confirmation | ModuleAvailabilityConfirmation], bool]


def _object(fields):
    return ValueType("object", fields=fields)


def _effect(operation):
    return Effect.READ if operation in _READ else Effect.WRITE


def _required_rights(operation):
    rights = frozenset({operation})
    if operation in {"record.create", "record.update"}:
        rights |= {"record.read", "effect.read"}
    return rights


def _snapshot_type(document):
    return _object({
        "ref": Port(_RECORD), "version": Port(_INTEGER), "definition_revision": Port(_INTEGER),
        "created_at": Port(_STRING), "updated_at": Port(_STRING), "state": Port(_STRING),
        "fields": Port(_object(ports_from_schema(document["fields"]))),
    })


def _contracts(document):
    fields = ports_from_schema(document["fields"])
    values = _object(fields)
    patch = _object({name: Port(port.value_type, required=False) for name, port in fields.items()})
    snapshot = _snapshot_type(document)
    scalar = {name: Port(port.value_type, required=False) for name, port in fields.items()
              if port.value_type.kind in _FILTERABLE}
    numeric = {name: Port(ValueType(port.value_type.kind), required=False) for name, port in scalar.items()
               if port.value_type.kind in {"integer", "number"}}
    filters = _object({
        operator: Port(_object(scalar if operator == "eq" else numeric), required=False)
        for operator in ("eq", "lt", "lte", "gt", "gte")
    })
    page = {"limit": Port(_INTEGER, required=False), "offset": Port(_INTEGER, required=False)}
    page_output = {"items": Port(ValueType("array", items=snapshot)),
                   "next_offset": Port(ValueType("integer", nullable=True))}
    record_input = {"ref": Port(_RECORD)}
    version_input = {**record_input, "version": Port(_INTEGER)}
    contracts = {
        "record.create": ({"fields": Port(values)}, {"record": Port(snapshot)}, _create),
        "record.read": (record_input, {"record": Port(snapshot)}, _read),
        "record.update": ({**version_input, "fields": Port(patch)}, {"record": Port(snapshot)}, _update),
        "record.delete": (version_input, {"deleted": Port(ValueType("boolean"))}, _delete),
        "record.list": ({**page, "query": Port(_object({"filter": Port(filters)}), required=False)},
                        page_output, _page),
        "record.search": ({**page, "query": Port(_object({
            "text": Port(_STRING), "filter": Port(filters, required=False),
        }))}, page_output, _page),
    }
    for pin in document["operations"]:
        operation = pin["id"]
        inputs, outputs, handler = contracts[operation]
        yield OperationContract(operation, 1, "declarative", _effect(operation), inputs, outputs,
                                _required_rights(operation), frozenset({"internal"})), handler


def _read(storage, revision, inputs):
    return {"record": storage.record(inputs["ref"]["record_id"])}


def _create(storage, revision, inputs):
    return {"record": storage.change("record.create", revision, fields=inputs["fields"])}


def _previous(storage, inputs):
    previous = storage.record(inputs["ref"]["record_id"])
    if inputs["version"] != previous["version"]:
        reject("record_revision_conflict")
    return previous


def _update(storage, revision, inputs):
    if not inputs["fields"]:
        reject("invalid_arguments")
    previous = _previous(storage, inputs)
    fields = {**previous["fields"], **inputs["fields"]}
    return {"record": storage.change("record.update", revision, fields=fields, previous=previous)}


def _delete(storage, revision, inputs):
    previous = _previous(storage, inputs)
    storage.change("record.delete", revision, fields=previous["fields"], previous=previous)
    return {"deleted": True}


def _page(storage, revision, inputs):
    limit, offset = inputs.get("limit", 25), inputs.get("offset", 0)
    if not 1 <= limit <= 100 or not 0 <= offset <= 1_000_000:
        reject("invalid_arguments")
    query = inputs.get("query", {})
    text = query.get("text")
    if text is not None and not 1 <= len(text) <= 256:
        reject("invalid_arguments")
    predicate = None
    if "filter" in query:
        filters = query["filter"]
        if len(filters) != 1:
            reject("invalid_arguments")
        operator, fields = next(iter(filters.items()))
        if len(fields) != 1:
            reject("invalid_arguments")
        field, value = next(iter(fields.items()))
        predicate = field, operator, value
    return storage.page(limit=limit, offset=offset, query=text, predicate=predicate)


class RecordPilot:
    """Use only with dedicated synthetic storage supplied by a trusted host."""

    def __init__(self, registry, connection, *, profile_id, module_id, initialize=False):
        if (type(module_id) is not str or not QUALIFIED_ID.fullmatch(module_id)
                or module_id.split(".")[0] not in {"demo", "user"}
                or type(profile_id) is not str or not profile_id):
            reject("invalid_pilot_identity")
        self._registry = registry
        self._store = DefinitionStore(registry, profile_id=profile_id)
        self._storage = RecordStorage(connection, profile_id, module_id, initialize=initialize)
        self.profile_id, self.module_id = profile_id, module_id

    def _authorize(self, authority, *rights):
        if (authority.profile_id != self.profile_id or authority.access.channel != "internal"
                or not all(authority.access.allows(self.module_id, right) is True for right in rights)):
            reject("operation_unavailable")

    def _document(self, payload):
        document = load_definition(payload)
        if document["kind"] != "module" or document["id"] != self.module_id:
            reject("invalid_pilot_identity")
        pins = document["operations"]
        if (any(pin["id"] not in _OPERATIONS or pin["contract_version"] != 1 for pin in pins)
                or len({pin["id"] for pin in pins}) != len(pins)):
            reject("operation_unavailable")
        return document

    def _active(self, expected):
        if expected is not None:
            _positive_version(expected)
        current = self._storage.active_revision()
        if current != expected:
            reject("definition_revision_conflict")
        return current

    def _proposal(self, payload, expected):
        self._active(expected)
        document = self._document(payload)
        revision = document["revision"]
        if revision != (expected or 0) + 1:
            reject("definition_revision_conflict")
        previous = self._document(self._storage.definition(expected)) if expected else None
        _check_compatible(previous, document)
        old_fields = previous["fields"] if previous else {}
        old_operations = {pin["id"] for pin in previous["operations"]} if previous else set()
        operations = {pin["id"] for pin in document["operations"]}
        fields = document["fields"]
        metadata = previous or {}
        return {
            "revision": revision, "sha256": sha256(payload).hexdigest(),
            "fields_added": {name: fields[name] for name in sorted(fields.keys() - old_fields)},
            "operations_added": sorted(operations - old_operations),
            "metadata_changed": {
                key: {"before": metadata.get(key), "after": document.get(key)}
                for key in ("name", "description", "annotations") if document.get(key) != metadata.get(key)
            },
        }

    def propose(self, payload, *, expected, authority):
        self._authorize(authority, "definition.read", "definition.edit", "effect.read")
        with self._storage.transaction():
            return self._proposal(payload, expected)

    def activate(self, payload, *, expected, authority):
        self._authorize(authority, "definition.read", "definition.edit", "definition.activate", "effect.write")
        if expected is not None:
            _positive_version(expected)
        document = self._document(payload)
        approval = Confirmation(self.profile_id, self.module_id, "definition.activate",
                                expected, sha256(payload).hexdigest())
        with self._storage.transaction(write=True):
            revision = document["revision"]
            current = self._storage.active_revision()
            repeated = (current == revision and revision == (expected or 0) + 1
                        and self._storage.definition(revision) == payload)
            if not repeated:
                self._proposal(payload, expected)
            if authority.confirms(approval) is not True:
                reject("confirmation_required")
            if repeated:
                return revision
            connection = self._storage.connection
            connection.execute("INSERT INTO definitions VALUES (?, ?)", (revision, payload))
            connection.execute(
                """INSERT INTO active VALUES (1, ?) ON CONFLICT(singleton)
                DO UPDATE SET revision = excluded.revision""", (revision,)
            )
            return revision

    def export(self, authority, *, revision=None):
        self._authorize(authority, "definition.read", "effect.read")
        if revision is not None:
            self._authorize(authority, "definition.history")
            _positive_version(revision)
        with self._storage.transaction():
            selected = revision if revision is not None else self._storage.active_revision()
            return self._storage.definition(selected)

    def revisions(self, authority):
        self._authorize(authority, "definition.read", "definition.history", "effect.read")
        with self._storage.transaction():
            return tuple(row[0] for row in self._storage.connection.execute(
                "SELECT revision FROM definitions ORDER BY revision"
            ))

    def _bind(self, revision, operation):
        payload = self._storage.definition(revision)
        if payload is None:
            reject("operation_unavailable")
        document = self._document(payload)
        module = self.module_id, revision
        if document["revision"] != revision or operation not in {pin["id"] for pin in document["operations"]}:
            reject("operation_unavailable")
        for contract, handler in self._bindings(document):
            self._registry.bind_module_contract(self.profile_id, module, contract, handler)
        self._store.register(payload, access=_CATALOG_ACCESS)
        return module

    def _bindings(self, document):
        return _contracts(document)

    def _workflow_binding(self, registry, module, operation, authority):
        """Resolve one canonical reader without activating or registering other operations."""
        name, revision = module
        if (registry is not self._registry or name != self.module_id
                or operation not in {"record.read", "record.list"}):
            reject("operation_unavailable")
        self._authorize_operation(operation, revision, authority)
        with self._storage.transaction():
            self._active(revision)
            document = self._document(self._storage.definition(revision))
            for contract, handler in self._bindings(document):
                if (document["revision"] == revision and contract.id == operation
                        and handler is (_read if operation == "record.read" else _page)):
                    return contract, handler
        reject("operation_unavailable")

    def _authorize_operation(self, operation, revision, authority):
        self._authorize(authority, "definition.read", "definition.use")
        _positive_version(revision)
        if type(operation) is not str or operation not in _OPERATIONS:
            reject("operation_unavailable")
        effect = _effect(operation)
        rights = sorted(_required_rights(operation) | {f"effect.{effect.value}"})
        self._authorize(authority, *rights)
        if not all(authority.access.allows("declarative", right) is True for right in rights):
            reject("operation_unavailable")
        return effect

    def call(self, operation, inputs, *, revision, authority, request_id=None, request_fence=None):
        effect = self._authorize_operation(operation, revision, authority)
        if effect is Effect.WRITE and (type(request_id) is not str or not _REQUEST_ID.fullmatch(request_id)):
            reject("invalid_arguments")

        with self._storage.transaction(write=effect is Effect.WRITE):
            self._active(revision)
            module = self._bind(revision, operation)

            def invoke(handler, arguments):
                return self._invoke(handler, operation, revision, arguments, authority, request_id, request_fence)

            return self._registry.execute_module_contract(
                operation, 1, profile_id=self.profile_id, module=module,
                access=authority.access, invoke=invoke, inputs=inputs,
            )

    def _invoke(self, handler, operation, revision, arguments, authority, request_id, request_fence):
        _check_storage_values(arguments)
        reference = arguments.get("ref")
        if reference is not None and reference["module_id"] != self.module_id:
            reject("record_not_found")
        if "version" in arguments:
            _positive_version(arguments["version"])
        if operation in _READ:
            return handler(self._storage, revision, arguments)
        if operation == "record.delete":
            approval = Confirmation(self.profile_id, self.module_id, operation, revision,
                                    reference["record_id"], arguments["version"])
            if authority.confirms(approval) is not True:
                reject("confirmation_required")
        encoded = encode([operation, revision, arguments])
        if len(encoded) > 65_536:
            reject("invalid_arguments")
        fingerprint = sha256(encoded.encode("ascii")).hexdigest()
        if request_fence is not None and (self.module_id, request_id) in request_fence:
            reject("request_conflict")
        connection = self._storage.connection
        previous = connection.execute(
            "SELECT fingerprint, response FROM requests WHERE request_id = ?", (request_id,)
        ).fetchone()
        if previous is not None:
            if previous[0] != fingerprint:
                reject("request_conflict")
            response = json.loads(previous[1])
            if "record" in response:
                current = self._storage.record(response["record"]["ref"]["record_id"])
                if current["version"] != response["record"]["version"]:
                    reject("record_revision_conflict")
            return response
        response = handler(self._storage, revision, arguments)
        connection.execute("INSERT INTO requests VALUES (?, ?, ?)", (request_id, fingerprint, encode(response)))
        return response

    def history(self, reference, *, revision, authority):
        self._authorize(authority, "definition.read", "definition.use", "record.read",
                        "record.history", "effect.read")
        _positive_version(revision)
        with self._storage.transaction():
            self._active(revision)
            self._bind(revision, "record.read")
            if not all(authority.access.allows("declarative", right) is True
                       for right in ("effect.read", "record.read")):
                reject("operation_unavailable")
            if not _RECORD.accepts(reference) or reference["module_id"] != self.module_id:
                reject("record_not_found")
            record_id = reference["record_id"]
            self._storage.record(record_id)
            snapshots = []
            for (raw,) in self._storage.connection.execute(
                "SELECT snapshot FROM history WHERE record_id = ? ORDER BY version", (record_id,)
            ):
                snapshot = json.loads(raw)
                document = self._document(self._storage.definition(snapshot["definition_revision"]))
                if snapshot["ref"] != reference or not _snapshot_type(document).accepts(snapshot):
                    reject("invalid_operation_output")
                snapshots.append(snapshot)
            return snapshots


def _check_compatible(previous, document):
    if previous is None:
        return
    old_fields = previous["fields"]
    fields = document["fields"]
    old_operations = {pin["id"] for pin in previous["operations"]}
    operations = {pin["id"] for pin in document["operations"]}
    if (not old_operations <= operations
            or any(fields.get(name) != spec for name, spec in old_fields.items())
            or any(fields[name].get("required", True) for name in fields.keys() - old_fields)):
        reject("incompatible_definition")


def _positive_version(value):
    if type(value) is not int or not 1 <= value < 2**63:
        reject("invalid_arguments")


def _check_storage_values(value):
    if isinstance(value, Decimal) or (type(value) is int and not -(2**63) <= value < 2**63):
        reject("invalid_arguments")
    if isinstance(value, str):
        if "\x00" in value:
            reject("invalid_arguments")
        try:
            value.encode("utf-8")
        except UnicodeError:
            reject("invalid_arguments")
    elif isinstance(value, dict):
        for item in value.values():
            _check_storage_values(item)
    elif isinstance(value, list):
        for item in value:
            _check_storage_values(item)
