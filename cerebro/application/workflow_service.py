"""Local-owner application boundary, JSON representation 1.

Use LocalWorkflows.select(directory=absolute_path) or select(workspace=name)
once per client binding. call("plan-show", {"representation_version": 1,
"id": "flow.melt", "revision": 1}) returns {status: "ok", data: {...}} or
{status: "rejected", error: {code, message, representation_version, ...}}.
The registered operation schemas define the top-level requests. The definition
contains id, revision, name, optional description, manual trigger, steps (id
plus one plan-operations selection), links, outputs, and optional filters by
step. See tests/test_workflow_cli.py for complete serializable examples.

Operation version selects a contract. Revision identifies immutable content.
request_id deduplicates a calculation. execution_id is server-generated and
survives retries. reference identifies its result or one exact proposed write.
The separate trusted decision callback receives only a detached review, outside
all locks. No request field supplies authority. Transport scopes cannot open
this client. A future server must provide independently authorized composition.
"""

from dataclasses import dataclass
import json
from pathlib import Path
import re

from cerebro.application import workflow_views as views
from cerebro.application.definitions.format import DefinitionError
from cerebro.application.definitions.record_storage import encode, reject
from cerebro.application.definitions.workflow_history import evidence_parent, write_history
from cerebro.application.definitions.workflow_host import session
from cerebro.application.definitions.workflow_plan import PlanError
from cerebro.application.definitions.workflow_run import _Rejected, _require, run_manual
from cerebro.application.definitions.workflow_write import confirm_write, prepare_write
from cerebro.application.execution import registry
from cerebro.core import profiles, workspaces
from cerebro.core.access import require_local_owner
from cerebro.module_sdk import ModuleError
from cerebro.modules.forge.service import digest
from cerebro.modules.workflows import service


_ERRORS = {
    "confirmation_required": "Review and confirm this exact action at the owner's terminal.",
    "invalid_arguments": "Supply a version 1 request matching the operation schema.",
    "revision_conflict": "Refresh the plan and use its next revision.",
    "approval_required": "Review and approve this exact plan revision first.",
    "request_conflict": "This request ID is already bound to another calculation.",
    "execution_rejected": "The calculation failed. No destination write was requested.",
    "operation_unavailable": "Access or current evidence is unavailable. An earlier write may have succeeded.",
    "not_authorized": "This action requires local owner authority.",
}


def _error(code, **location):
    return {"status": "rejected", "error": {"representation_version": 1, "code": code,
            "message": _ERRORS.get(code, "Check the definition and its named ports."), **location}}


@dataclass(frozen=True)
class LocalWorkflows:
    root: Path
    profile: str

    @classmethod
    def select(cls, *, directory=None, workspace=None):
        require_local_owner()
        if (workspace is None) == (directory is None) or directory is not None and not Path(directory).is_absolute():
            reject("invalid_arguments")
        root = workspaces.select(workspace, directory)
        return cls(root, profiles.require_registration(root)["profile_id"])

    def call(self, command, request, *, decide=None):
        try:
            require_local_owner()
            if not self.root.is_absolute() or profiles.require_registration(self.root)["profile_id"] != self.profile:
                reject("operation_unavailable")
            operation = registry.get("workflows_" + command.replace("-", "_"))
            if (operation is None or not operation.local_owner or type(request) is not dict
                    or type(request.get("representation_version")) is not int
                    or "revision" in request and type(request["revision"]) is not int
                    or operation.validate(request) or len(encode(request)) > 131072):
                reject("invalid_arguments")
            arguments = json.loads(encode(request))
            del arguments["representation_version"]
            data = operation.handler(self, arguments, decide)
            return {"status": "ok", "data": json.loads(encode({
                **data, "representation_version": 1, "workspace": self.profile,
            }))}
        except PlanError as error:
            return _error(error.code, step=error.step, port=error.port)
        except DefinitionError as error:
            return _error(error.code, location=error.location)
        except ModuleError as error:
            code = error.code if error.code in _ERRORS else "operation_unavailable"
            return _error(code, **(error.details if code == "execution_rejected" and error.details else {}))
        except Exception:
            return _error("operation_unavailable")


def _open(host, identity, revision):
    record, _ = service.saved_plan(host.root, identity, revision)
    compiled = host.compile(record["definition"])
    _require(compiled.saved == record and compiled.identity == identity and compiled.revision == revision)
    return compiled


def _view(compiled, layout=None):
    return views.describe(compiled, saved=True, active=compiled.host.active(compiled.identity) == compiled.revision,
                          approved=compiled.approval(compiled.identity) is not None, appearance=layout)


def _decision(client, command, review, decide):
    question = {"workspace": client.profile, "action": "plan-" + command, **review}
    if not callable(decide) or decide(json.loads(encode(question))) is not True:
        reject("confirmation_required")


def _manage(client, command, args, decide):
    identity, revision = args["id"], args["revision"]
    with session(client.root, client.profile) as host:
        saved, approved = service.saved_plan(host.root, identity)
        _require(saved["version"] == revision and saved["workspace"] == client.profile)
        if command == "approve":
            _require(args["fingerprint"] == saved["fingerprint"] and not approved)
            review = _view(_open(host, identity, revision))
        else:
            # Revocation must remain possible after losing a dependency.
            _require(approved)
            review = {"id": identity, "revision": revision, "fingerprint": saved["fingerprint"]}
    _decision(client, command, review, decide)
    with session(client.root, client.profile, write=True) as host:
        _require(service.saved_plan(host.root, identity) == (saved, approved))
        if command == "approve":
            _require(_view(_open(host, identity, revision)) == review)
        service.decide_plan(host.root, saved, grant=command == "approve")
    return {"id": identity, "revision": revision, "approved": command == "approve"}


def _calculate(client, command, args):
    key = args["request_id"]
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,96}", key):
        reject("invalid_arguments")
    with session(client.root, client.profile, write=True) as host:
        flow = _open(host, args["id"], args["revision"])
        if not flow.approval(flow.identity):
            reject("approval_required")
        if flow.write != (command == "preview"):
            reject("invalid_arguments")
        flow.authorize()
        request_digest = digest([client.profile, flow.saved["fingerprint"], command, args])
        prior = service.plan_run(client.root, request_id=key)
        if prior is not None:
            flow.authorize(history=True)
            _require(prior["id"] == flow.identity and prior["plan_revision"] == flow.revision)
            if prior["request_digest"] != request_digest:
                reject("request_conflict")
            reference = prior["reference"]
        else:
            invoke = prepare_write if flow.write else run_manual
            output = invoke(flow.payload, bindings=flow.bindings, values=args["inputs"],
                            host=flow.writer() if flow.write else flow.reader(), execute=True)
            flow.authorize()
            if output["status"] != ("preview" if flow.write else "ok"):
                raise ModuleError("Calculation rejected.", "execution_rejected", details={
                    "execution_id": output["execution_id"], "step": flow.trace[-1] if flow.trace else "trigger",
                })
            body = {
                "format": service.PLAN_KIND, "workspace": client.profile, "request_id": key,
                "request_digest": request_digest, "execution_id": output["execution_id"],
                "id": flow.identity, "plan_revision": flow.revision, "fingerprint": flow.saved["fingerprint"],
            }
            if flow.write:
                proposal = output["proposal"]
                reference = proposal.request_id
                body.update(parent=host.checkpoint.transition_digest, inputs=args["inputs"],
                            module_id=proposal.module_id, revision=proposal.revision, fields=proposal.fields,
                            policy=host.policy)
            else:
                reference = "calc_" + output["execution_id"]
                body.update(result=output["result"])
            service.persist_run(client.root, {**body, "reference": reference})
    return _outcome(client, reference, history=prior is not None)


def _load_run(host, reference, *, history):
    body = service.plan_run(host.root, reference=reference)
    _require(body is not None and body["workspace"] == host.profile)
    flow = _open(host, body["id"], body["plan_revision"])
    _require(flow.saved["fingerprint"] == body["fingerprint"])
    flow.authorize(history=history)
    execution = body["execution_id"]
    _require(re.fullmatch("[0-9a-f]{32}", execution))
    if flow.write:
        _require(re.fullmatch(f"wf1_{execution}_[0-9a-f]{{64}}", reference))
    else:
        _require(reference == "calc_" + execution)
    return flow, body


def _outcome(client, reference, *, history=True, confirm=False):
    with session(client.root, client.profile, reference=reference) as host:
        flow, body = _load_run(host, reference, history=history)
        effect = None
        if confirm:
            _require(flow.write and "decision" in body)
        if flow.write:
            if "decision" in body:
                lookup = confirm_write if confirm else write_history
                effect = lookup(flow.payload, bindings=flow.bindings, values=body["inputs"],
                                host=flow.writer(body), request_id=reference)
                if effect["status"] == "unavailable":
                    _require(not confirm and host.locked[0].pending() is None)
                    # An interrupted decision publication may precede E3.2 intent.
                    # Only report that state at its exact verified checkpoint.
                    effect = None
            if effect is None:
                _require(host.policy == body["policy"])
                evidence_parent(host.locked, host.checkpoint, body)
        flow.authorize(history=history)
        return views.result(flow, body, effect)


def _confirm(client, reference, decide):
    review = _outcome(client, reference, history=False)
    _require("effect" in review)
    _decision(client, "confirm", review, decide)
    if review["status"] == "preview":
        with session(client.root, client.profile, write=True) as host:
            flow, body = _load_run(host, reference, history=False)
            if "decision" not in body:
                _require(views.result(flow, body) == review and host.policy == body["policy"])
                evidence_parent(host.locked, host.checkpoint, body)
                flow.authorize()
                service.persist_run(host.root, body, decision=True)
    return _outcome(client, reference, history=False, confirm=True)


def dispatch_owner(client, command, args, decide):
    require_local_owner()
    if command in ("approve", "revoke"):
        return _manage(client, command, args, decide)
    if command in ("preview", "run"):
        return _calculate(client, command, args)
    if command == "confirm":
        return _confirm(client, args["reference"], decide)
    if command == "outcome":
        return _outcome(client, args["reference"])
    with session(client.root, client.profile, write=command == "save") as host:
        if command == "operations":
            return {"operations": host.choices()}
        if command == "list":
            items = []
            for identity in service.plan_ids(client.root):
                try:
                    saved, approved = service.saved_plan(client.root, identity)
                    flow = _open(host, identity, saved["version"])
                    items.append({"id": identity, "revision": flow.revision, "name": flow.plan["name"],
                                  "approved": approved})
                except (ModuleError, DefinitionError, _Rejected):
                    continue
            return {"items": items}
        if command in ("save", "check") and set(args) == {"definition"}:
            flow = host.compile(args["definition"])
            if command == "check":
                return views.describe(flow, saved=False, active=False, approved=False)
            if flow.revision > 1:
                prior, _ = service.saved_plan(client.root, flow.identity)
                _require(prior["workspace"] == client.profile)
            service.store_plan(client.root, flow.saved)
            return _view(flow)
        if command in ("show", "check") and set(args) - {"layout"} == {"id", "revision"}:
            return _view(_open(host, args["id"], args["revision"]), args.get("layout"))
        reject("invalid_arguments")
