"""Shared manual processing and the read-only E2 entry point."""

from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass
from hashlib import sha256
import operator
from pathlib import Path
from time import monotonic
from uuid import uuid4

from cerebro.application.definitions.record_storage import encode
from cerebro.application.definitions.types import ValueType, ports_from_schema
from cerebro.application.definitions.workflow_plan import Bindings, PlanError, PlanHost, check_plan
from cerebro.application.operations import Effect, WorkspaceContext
from cerebro.modules.workflows import runner
from cerebro.modules.workflows.service import linked


_MAX_BYTES = 65_536
_MAX_PAGE_BYTES = 2 * 1024 * 1024
_MAX_ROWS = 5_000
_MAX_PAGES = 256
_MAX_SECONDS = 30
_PAGE_SIZE = 25
_COMPARE = {"eq": operator.eq, "lt": operator.lt, "lte": operator.le, "gt": operator.gt, "gte": operator.ge}


@dataclass(frozen=True)
class Approval:
    profile_id: str
    workspace: Path
    workflow_id: str
    revision: int
    fingerprint: str
    payload_sha256: str


@dataclass(frozen=True)
class RunHost:
    """Trusted composition for one workspace, never supplied by the manual request.

    context revalidates live identity and grants. approval looks up the current
    evidence for a workflow, including revocation. active_revision covers the
    workflow, nodes and source module. The registry owns the scoped read
    bindings for this workspace. tool must resolve current Forge details
    with the existing Forge approval check, never a caller's tool description.
    """

    plan: PlanHost
    workspace: Path
    context: Callable[[], WorkspaceContext]
    approval: Callable[[str], Approval | None]
    progress: Callable[[str], None] | None = None


class _Rejected(Exception):
    pass


def _require(condition):
    if not condition:
        raise _Rejected


def _bounded(value, maximum=_MAX_BYTES):
    _require(len(encode(value)) <= maximum)


def _links(plan, step):
    return {link["to"]["port"]: link["from"]["port"] for link in plan["links"] if link["to"]["step"] == step}


def _context(host):
    context = host.context()
    _require(context.root == host.workspace and context.expected_profile_id == host.plan.profile_id
             and context.allowed_modules is not None and "workflows" in context.allowed_modules
             and host.plan.enabled("workflows") is True)
    return context


def check_sequence(plan, *, create=False):
    """The same supported E2/E3 shapes apply to the editor and to execution."""
    cards = plan["cards"]
    kinds = [card["kind"] for card in cards]
    processing = kinds[1:-1] if create else kinds[1:]
    valid = kinds[0] == "record.read" and bool(processing) and all(kind == "forge" for kind in processing)
    if create:
        valid = valid and kinds[-1] == "record.create"
        if valid:
            endpoints = {cards[0]["module"]["id"], cards[-1]["module"]["id"]}
            valid = len(endpoints) == 2 and all(name.startswith(("user.", "demo.")) for name in endpoints)
    else:
        valid = valid or kinds == ["record.list", "count"]
        if len(plan["outputs"]) != 1:
            raise PlanError("invalid_result", cards[-1]["step"], "outputs")
    if not valid:
        raise PlanError("invalid_sequence", cards[-1]["step"], "node")
    if set(plan["trigger"]["fields"]) != set(_links(plan, cards[0]["step"]).values()):
        raise PlanError("unused_input", "trigger", "fields")


def _arguments(plan, values, *, create=False):
    check_sequence(plan, create=create)
    source = plan["cards"][0]
    links = _links(plan, source["step"])
    fields = plan["trigger"]["fields"]
    _require(ValueType("object", fields=ports_from_schema(fields)).accepts(values))
    _bounded(values)
    inputs = linked(values, links)
    if source["kind"] == "record.list":
        _require(set(links) <= {"limit", "offset"} and inputs.get("offset", 0) == 0)
        _require(1 <= inputs.get("limit", _PAGE_SIZE) <= 100)
    elif source["module"]["id"] == "builtin.contacts":
        _require(1 <= inputs["contact_id"] < 2**63)
    else:
        _require(inputs["ref"]["module_id"] == source["module"]["id"])
    return inputs


def _record_id(record, module, query):
    if module["id"] == "builtin.contacts":
        _require(record["id"] > 0 and record["entity_ref"] == f"contacts:contact:{record['id']}")
        return record["id"]
    _require(record["ref"]["module_id"] == module["id"] and record["state"] == "active"
             and record["version"] > 0 and 1 <= record["definition_revision"] <= module["revision"])
    if query:
        (comparison, terms), = query["filter"].items()
        (field, expected), = terms.items()
        _require(_COMPARE[comparison](record["fields"][field], expected))
    return record["ref"]["record_id"]


def _count(source, inputs, read):
    """Count strict ID-ordered pages. Neither reader promises a cross-page snapshot."""
    limit = inputs.get("limit", _PAGE_SIZE)
    parameters = source["parameters"]
    contacts = source["module"]["id"] == "builtin.contacts"
    offset, previous, total = 0, None, None
    for index in range(_MAX_PAGES):
        page, reported = read({**parameters, "limit": limit, "offset": offset})
        _bounded(page, _MAX_PAGE_BYTES)
        items, following = page["items"], page["next_offset"]
        end = offset + len(items)
        _require(len(items) <= limit and end <= _MAX_ROWS and (items or not offset))
        if contacts:
            _require(type(reported) is int and end <= reported <= _MAX_ROWS)
            _require(total is None or total == reported)
            total = reported
            _require(page["has_more"] is (end < total) and (following is not None) == page["has_more"])
        for record in items:
            identity = _record_id(record, source["module"], parameters.get("query"))
            _require(previous is None or previous < identity)
            previous = identity
        if following is None:
            # The pilot has no total. Check the end with the same predicate
            # so a truncated terminal page cannot silently become a total.
            if not contacts:
                _require(index + 1 < _MAX_PAGES)
                tail, _ = read({**parameters, "limit": 1, "offset": end})
                _require(tail == {"items": [], "next_offset": None})
            return end
        _require(type(following) is int and following == end and len(items) == limit and end < _MAX_ROWS)
        offset = end
    raise _Rejected


class _Run:
    """One checked E1 plan. A new execution always gets a new processing deadline."""

    def __init__(self, payload, bindings, values, host, *, execute, create=False):
        self.deadline = monotonic() + _MAX_SECONDS
        _require(type(execute) is bool and type(bindings) is Bindings and type(values) is dict)
        self.host, self.payload, self.bindings, self.execute = host, payload, bindings, execute
        metadata = host.plan
        _context(host)
        self.plan = plan = check_plan(payload, host=metadata, bindings=bindings)
        self.inputs = deepcopy(_arguments(plan, values, create=create))
        self.source, *self.steps = plan["cards"]
        self.destination = self.steps.pop() if create else None
        self.expected = Approval(metadata.profile_id, host.workspace, plan["id"], plan["revision"],
                                 plan["fingerprint"], sha256(payload).hexdigest())

    def authorize(self, *, scoped=True):
        _require(monotonic() < self.deadline)
        host, plan, metadata = self.host, self.plan, self.host.plan
        context = _context(host)
        current = check_plan(self.payload, host=metadata, bindings=self.bindings)
        _require(current["fingerprint"] == self.expected.fingerprint)
        for definition in (plan, *(card["node"] for card in plan["cards"] if card["kind"] != "count")):
            active = metadata.active_revision(definition["id"])
            _require(type(active) is int and active == definition["revision"])
        if self.source["kind"] == "record.read":
            _require("forge" in context.allowed_modules and Effect.WRITE in context.allowed_effects)
        module, pin = self.source["module"], self.source["operation"]
        options = dict(module=(module["id"], module["revision"]), profile_id=metadata.profile_id,
                       access=metadata.access, context=context)
        if self.execute:
            evidence = host.approval(plan["id"])
            _require(type(evidence) is Approval and type(evidence.revision) is int and evidence == self.expected)
        if self.destination:
            target = self.destination["module"]
            _require(target["id"] in context.allowed_modules and module["id"] in context.allowed_modules
                     and Effect.READ in context.allowed_effects)
            metadata.registry._workflow_endpoints(metadata.profile_id, options["module"],
                                                  (target["id"], target["revision"]))
        if scoped:
            metadata.registry._workflow_read(pin["id"], pin["contract_version"], dry_run=not self.execute, **options)
        _require(monotonic() < self.deadline)
        return options

    def read(self, arguments):
        pin = self.source["operation"]
        response = self.host.plan.registry._workflow_read(
            pin["id"], pin["contract_version"], inputs=arguments, **self.authorize(),
        )
        self.authorize()
        return response

    def snapshot(self):
        if self.host.progress:
            self.host.progress(self.source["step"])
        data, _ = self.read(self.inputs)
        _bounded(data, _MAX_PAGE_BYTES)
        module = self.source["module"]
        if module["id"] == "builtin.contacts":
            _require(_record_id(data["contact"], module, None) == self.inputs["contact_id"])
        else:
            _require(_record_id(data["record"], module, None) == self.inputs["ref"]["record_id"])
        return data

    def calculate(self):
        tool = self.host.plan.tool
        for step in self.steps:
            _require(monotonic() < self.deadline)
            runner.check_executor(step, tool)
        data = output = self.snapshot()
        for key in self.source["output_path"]:
            output = output[key]
        for step in self.steps:
            if self.host.progress:
                self.host.progress(step["step"])
            self.authorize()
            arguments = linked(output, _links(self.plan, step["step"]))
            _bounded(arguments)
            output = runner.run_step(step, arguments, tool, self.authorize)
            _bounded(output)
        return data, output


def run_manual(payload: bytes, *, bindings: Bindings, values: dict, host: RunHost, execute=False):
    """Recompile from the definition. Neither a preview nor a request flag conveys authority."""
    execution_id = uuid4().hex
    try:
        run = _Run(payload, bindings, values, host, execute=execute)
        status = {"execution_id": execution_id, "steps": [card["step"] for card in run.plan["cards"]]}
        run.authorize()
        if not execute:
            return {**status, "status": "dry_run"}
        if run.source["kind"] == "record.list":
            if host.progress:
                host.progress(run.source["step"])
            output = {"count": _count(run.source, run.inputs, run.read)}
        else:
            _, output = run.calculate()
        (name, endpoint), = run.plan["outputs"].items()
        result = {name: output[endpoint["port"]]}
        _bounded(result)
        run.authorize()
        return {**status, "status": "ok", "result": result}
    except Exception:
        # Never propagate reader, authorization, validation or script diagnostics.
        return {"execution_id": execution_id, "status": "rejected"}
