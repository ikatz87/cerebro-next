"""One reviewed calculation, with separate synthetic and registered hosts."""

from collections.abc import Callable
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from hashlib import sha256
import json
import os
import re
from uuid import uuid4

from cerebro.application.definitions import record_recovery
from cerebro.application.definitions.format import load_definition
from cerebro.application.definitions.record_host import RecordHost
from cerebro.application.definitions.record_pilot import PilotAuthority, _check_storage_values
from cerebro.application.definitions.record_publication import (
    RecordCheckpoint, RecordPublication, _inspect, _workflow_operation,
)
from cerebro.application.definitions.record_storage import encode
from cerebro.application.definitions.types import ValueType, ports_from_schema
from cerebro.application.definitions.workflow_history import _draft_record, _protected, evidence_parent
from cerebro.application.definitions.workflow_plan import Bindings
from cerebro.application.definitions.workflow_run import RunHost, _Run, _bounded, _links, _require
from cerebro.core import profiles
from cerebro.modules.workflows.service import linked
from cerebro.recovery_storage import RecoveryStorageError
from cerebro.workspace_recovery import _check_locked_path, _open_dir


_REQUEST = re.compile(r"wf1_([0-9a-f]{32})_[0-9a-f]{64}")


@dataclass(frozen=True)
class Proposal:
    """Immutable preview. The trusted host retains this exact value on separate confirmation."""

    request_id: str
    module_id: str
    revision: int
    fields_json: str = field(repr=False)

    @property
    def fields(self):
        return json.loads(self.fields_json)


@dataclass(frozen=True)
class WriteHost:
    """Private host callbacks, never request data. All writers share the workspace lock.

    publication reloads the trusted checkpoint under that lock. finish protects
    a changed checkpoint and returns the durable pin. confirmed looks up current
    evidence of separate review by request ID, including on restart and retry.
    A missing pin or approval must fail closed. The host exclusively controls
    workspace, journal, grants, catalog and the scoped registry throughout.
    """

    run: RunHost
    workspace_id: str
    publication: Callable[[], RecordPublication]
    finish: Callable[[RecordCheckpoint], RecordCheckpoint]
    confirmed: Callable[[str], Proposal | None]


@dataclass(frozen=True)
class RegisteredWriteHost:
    """Trusted metadata and separate proposal evidence. RecordHost owns locks, rights and protection."""

    run: RunHost
    records: RecordHost
    confirmed: Callable[[str], Proposal | None]
    locked: tuple | None = None
    evidence: dict | None = field(default=None, repr=False)


def _reviewed_parent(host, checkpoint, request_id):
    """Only a verified pair of evidence publications can bridge the original preview."""
    if host.evidence is None:
        return checkpoint.transition_digest
    _require(host.locked is not None and "decision" in host.evidence and host.evidence["reference"] == request_id)
    return evidence_parent(host.locked, checkpoint, host.evidence)


def _proposal(run, publication, snapshot, fields, nonce, *, parent=None):
    target = run.destination["module"]
    _require(ValueType("object", fields=ports_from_schema(run.destination["inputs"])).accepts(fields))
    _check_storage_values(fields)
    _bounded(["record.create", target["revision"], {"fields": fields}])
    # The nonce distinguishes deliberate repeats. Recompute the whole key
    # before D1 can replay a receipt, even for identical destination fields.
    # Pin definitions separately from images: the write changes the target image.
    approval = run.expected
    definitions = {
        entry.module_id: entry.revision_digests[-1] for entry in publication.checkpoint.inventory.databases
        if entry.module_id in (run.source["module"]["id"], target["id"])
    }
    identity = [
        "workflow.create.v1", nonce, approval.profile_id, str(approval.workspace), publication.workspace_id,
        approval.workflow_id, approval.revision, approval.fingerprint, approval.payload_sha256,
        definitions, run.inputs, snapshot, target["id"], target["revision"], fields,
    ]
    if parent is not None:
        # Reconstruct this pin from the original protected transition on retry.
        identity.append(parent)
    digest = sha256(encode(identity).encode("ascii")).hexdigest()
    return Proposal(f"wf1_{nonce}_{digest}", target["id"], target["revision"], encode(fields))


def _publication(host, run):
    publication = host.publication()
    _require(type(publication) is RecordPublication and publication.workspace_id == host.workspace_id)
    _endpoints(host, run, publication)
    return publication


def _endpoints(host, run, publication):
    inventory = publication.checkpoint.inventory
    _require(inventory.workspace == host.run.workspace and inventory.profile_id == host.run.plan.profile_id)
    active = {entry.module_id: len(entry.revision_digests) for entry in inventory.databases if entry.enabled}
    for card in (run.source, run.destination):
        module = card["module"]
        _require(active.get(module["id"]) == module["revision"])


@contextmanager
def _scope(run, publication, authority, options, *, registered=False):
    metadata = run.host.plan
    args = metadata.registry, run.source["module"]["id"], run.destination["module"]["id"], authority
    images = (publication._workflow_images(*args, registered=True) if registered
              else publication._workflow_records(*args))
    with images as (records, documents):
        def definitions():
            for card in (run.source, run.destination):
                node, module = card["node"], card["module"]
                catalog = metadata.catalog(node["id"], node["revision"])
                expected = catalog.describe("module", module["id"], module["revision"], access=metadata.access)
                _require(expected == load_definition(documents[module["id"]]))

        definitions()
        with metadata.registry._workflow_source(
            module=options["module"], context=options["context"], access=metadata.access, records=records,
        ):
            run.authorize()
            yield records, definitions


@contextmanager
def _locked(host, run):
    """Bind E2 reads to the checked publication images, never a detached E2 snapshot."""
    root = host.run.workspace
    metadata = host.run.plan
    with _open_dir(root, noatime=True) as fd, profiles._workspace_lock(fd):
        profiles._check_directory(os.fstat(fd), private=True)
        _check_locked_path(root, fd)
        options = run.authorize(scoped=False)
        publication = _publication(host, run)
        authority = PilotAuthority(metadata.profile_id, metadata.access, lambda _: False)
        with _scope(run, publication, authority, options):
            yield publication, authority
            _check_locked_path(root, fd)


def prepare_write(payload: bytes, *, bindings: Bindings, values: dict, host: WriteHost | RegisteredWriteHost,
                  execute=False):
    """Dry run by default. Preparation alone cannot publish a record."""
    execution_id = uuid4().hex
    try:
        run = _Run(payload, bindings, values, host.run, execute=execute, create=True)
        if type(host) is RegisteredWriteHost:
            return _prepare_registered(host, run, execution_id)
        if not execute:
            run.authorize(scoped=False)
            _publication(host, run)
            return {"execution_id": execution_id, "status": "dry_run"}
        with _locked(host, run) as (publication, _):
            snapshot, output = run.calculate()
            fields = linked(output, _links(run.plan, run.destination["step"]))
            proposal = _proposal(run, publication, snapshot, fields, uuid4().hex)
            _require(_publication(host, run).checkpoint == publication.checkpoint)
            run.authorize()
            return {"execution_id": execution_id, "status": "preview", "proposal": proposal}
    except Exception:
        return {"execution_id": execution_id, "status": "rejected"}


def confirm_write(payload: bytes, *, bindings: Bindings, values: dict, host: WriteHost | RegisteredWriteHost,
                  request_id: str):
    """Use only trusted reviewed values. Never call Forge here, including on replay."""
    if type(host) is RegisteredWriteHost:
        return _registered_result(payload, bindings, values, host, request_id, history=False)
    execution_id = uuid4().hex
    failure = "conflict"
    try:
        match = _REQUEST.fullmatch(request_id)
        _require(match is not None)
        run = _Run(payload, bindings, values, host.run, execute=True, create=True)
        with _locked(host, run) as (publication, authority):
            confirmed = host.confirmed(request_id)
            _require(type(confirmed) is Proposal and type(confirmed.revision) is int
                     and confirmed.request_id == request_id and type(confirmed.fields_json) is str)
            snapshot = run.snapshot()
            proposal = _proposal(run, publication, snapshot, confirmed.fields, match[1])
            _require(confirmed == proposal)

            def authorize():
                evidence = host.confirmed(request_id)
                _require(type(evidence) is Proposal and type(evidence.revision) is int and evidence == proposal)
                run.authorize()

            def before_effect():
                nonlocal failure
                current = _publication(host, run)
                _require(current.checkpoint == publication.checkpoint and current.journal == publication.journal)
                authorize()
                # From here a failure may follow durable intent. Do not
                # promise absence of an effect or encourage a new calculation.
                failure = "outcome_unknown"
                return True

            authorize()
            result = publication.call(
                proposal.module_id, "record.create", {"fields": proposal.fields},
                revision=proposal.revision, request_id=request_id, authority=authority,
                _workflow_registry=host.run.plan.registry, _before_effect=before_effect,
            )
            if result.checkpoint != publication.checkpoint:
                _require(host.finish(result.checkpoint) == result.checkpoint)
            failure = "response_withheld"
            current = _publication(host, run)
            _require(current.checkpoint == result.checkpoint and current.journal == publication.journal)
            publication.authorize_response(result.checkpoint, proposal.module_id, "record.create",
                                           proposal.revision, authority)
            authorize()
            return {"execution_id": execution_id, "status": "ok", "record": result.response["record"]}
    except Exception:
        return {"execution_id": execution_id, "status": failure}


def _recovery(host, locked, mode="write", **options):
    return record_recovery._publication_host(
        host.records._storage, host.run.plan.profile_id, mode=mode, locked_host=locked, **options,
    )


@contextmanager
def _registered_scope(host, run, resource, publication, *, history=False):
    _, authority, check = resource
    _endpoints(host, run, publication)
    check(history=history)
    options = run.authorize(scoped=False)
    with _scope(run, publication, authority, options, registered=True) as (records, definitions):
        def authorize(proposal=None):
            if proposal is not None:
                evidence = host.confirmed(proposal.request_id)
                _require(type(evidence) is Proposal and type(evidence.revision) is int and evidence == proposal)
            run.authorize()
            definitions()
            check(history=history)
            return True

        authorize()
        yield records, authorize


def _prepare_registered(host, run, execution_id):
    with host.records._workflow(run, locked=host.locked) as resource:
        locked, _, check = resource
        with _recovery(host, locked) as (publication, _):
            _endpoints(host, run, publication)
            if not run.execute:
                run.authorize(scoped=False)
                check()
                return {"execution_id": execution_id, "status": "dry_run"}
            with _registered_scope(host, run, resource, publication) as (_, authorize):
                snapshot, output = run.calculate()
                if host.run.progress:
                    host.run.progress(run.destination["step"])
                fields = linked(output, _links(run.plan, run.destination["step"]))
                proposal = _proposal(run, publication, snapshot, fields, execution_id,
                                     parent=publication.checkpoint.transition_digest)
                authorize()
                _inspect(publication.checkpoint.inventory)
                return {"execution_id": execution_id, "status": "preview", "proposal": proposal}


def _receipt(records, module, authority, request_id):
    storage = records._module(module, authority)._storage
    with storage.transaction():
        return storage.create_receipt(request_id)


def _details(run, proposal, intent, record, *, protected):
    return {
        "status": "ok" if protected else "protection_pending",
        "execution_id": _REQUEST.fullmatch(proposal.request_id)[1],
        "request_id": proposal.request_id, "workflow_id": run.expected.workflow_id,
        "revision": run.expected.revision, "fingerprint": run.expected.fingerprint,
        "operation_id": intent.operation_id, "generation_id": intent.generation_id,
        "protected": protected, "record": record,
    }


def _pending(host, run, resource, request_id, nonce, history):
    locked, authority, _ = resource
    operation = _workflow_operation(run.expected.profile_id, request_id)
    with _recovery(host, locked, "inspect", workflow_operation=operation) as (head, published):
        _require(head.module_id == run.destination["module"]["id"])
        checkpoint = head.checkpoint() if published else head.before
        publication = RecordPublication(locked[2] / record_recovery._RECORD_JOURNAL, head.workspace_id,
                                        checkpoint, guard=None, locked_host=locked)
        with _registered_scope(host, run, resource, publication, history=True) as (records, authorize):
            record = _draft_record(publication, head, request_id)
            receipt = _receipt(records, head.module_id, authority, request_id)
            _require(encode(receipt) == encode(record if published else None))
            proposal = _proposal(run, publication, run.snapshot(), record["fields"], nonce,
                                 parent=_reviewed_parent(host, head.before, request_id))
            _require(proposal.request_id == request_id and record["definition_revision"] == proposal.revision)
            if history:
                authorize()
                _inspect(checkpoint.inventory)
                if not published:
                    return {"status": "publication_pending", "protected": False}
                return _details(run, proposal, head, record, protected=False)

            authorize(proposal)
            with _recovery(host, locked, "complete", workflow_operation=operation,
                           before_effect=lambda: authorize(proposal)) as completed:
                _require(completed == head.checkpoint())
            authorize(proposal)
            _inspect(completed.inventory)
            return _details(run, proposal, head, record, protected=True)


def _create_registered(host, run, resource, publication, finish, authorize, proposal):
    locked, authority, check = resource
    target, request_id = proposal.module_id, proposal.request_id
    operation = _workflow_operation(publication.workspace_id, request_id)
    authorize(proposal)
    result = publication.call(
        target, "record.create", {"fields": proposal.fields}, revision=proposal.revision,
        request_id=request_id, authority=authority, _workflow_registry=host.run.plan.registry,
        _before_effect=lambda: authorize(proposal),
    )
    _require(result.checkpoint != publication.checkpoint)
    try:
        protected = finish()
    except Exception:
        # Only report an observed live effect. Do not repair, rerun or infer
        # absence from an exception (including a lost completion response).
        with _recovery(host, locked, "inspect", workflow_operation=operation) as (head, published):
            _require(published and head.checkpoint() == result.checkpoint)
            check(history=True)
            authorize(proposal)
            return _details(run, proposal, head, result.response["record"], protected=False)
    _require(protected == result.checkpoint)
    publication.authorize_response(protected, target, "record.create", proposal.revision, authority)
    authorize(proposal)
    pending, completed = locked[0]._operation_records()
    _require(pending == completed and completed.transition_digest == protected.transition_digest
             and completed.operation_id == operation)
    return _details(run, proposal, completed, result.response["record"], protected=True)


def _registered_result(payload, bindings, values, host, request_id, *, history):
    """Inspect or confirm one request. Failures disclose neither existence nor the phase of a denied write."""
    try:
        _require(type(host) is RegisteredWriteHost and type(request_id) is str)
        match = _REQUEST.fullmatch(request_id)
        _require(match is not None)
        nonce = match[1]
        run = _Run(payload, bindings, values, host.run, execute=not history, create=True)
        with ExitStack() as stack:
            try:
                resource = stack.enter_context(host.records._workflow(run, locked=host.locked))
            except RecoveryStorageError as error:
                if (history or error.code != "recovery_busy"
                        or error.details.get("domain_changes_may_be_committed") is not False):
                    raise
                # The first lock wait unwound before entry. Allow one more
                # normal wait, retaining the original run deadline and inputs.
                # All grant, confirmation and receipt checks follow acquisition.
                resource = stack.enter_context(host.records._workflow(run, locked=host.locked))
            locked, authority, check = resource
            catalog = locked[0]
            if not history:
                evidence = host.confirmed(request_id)
                _require(type(evidence) is Proposal and type(evidence.fields_json) is str
                         and type(evidence.revision) is int and evidence.request_id == request_id)
            else:
                check(history=True)
            if catalog.pending() is not None:
                return _pending(host, run, resource, request_id, nonce, history)
            with _recovery(host, locked) as (publication, finish):
                with _registered_scope(host, run, resource, publication, history=history) as (records, authorize):
                    target = run.destination["module"]["id"]
                    receipt = _receipt(records, target, authority, request_id)
                    if receipt is not None:
                        check(history=True)
                        head, original = _protected(locked, publication, run, request_id, receipt)
                        proposal = _proposal(run, publication, original, receipt["fields"], nonce,
                                             parent=_reviewed_parent(host, head.before, request_id))
                        _require(proposal.request_id == request_id and receipt["definition_revision"] == proposal.revision)
                        if not history:
                            _require(encode(run.snapshot()) == encode(original))
                        authorize(None if history else proposal)
                        check(history=True)
                        _inspect(publication.checkpoint.inventory)
                        return _details(run, proposal, head, receipt, protected=True)

                    _require(not history)
                    proposal = _proposal(run, publication, run.snapshot(), evidence.fields, nonce,
                                         parent=_reviewed_parent(host, publication.checkpoint, request_id))
                    _require(proposal.request_id == request_id and proposal == evidence)
                    return _create_registered(host, run, resource, publication, finish, authorize, proposal)
    except Exception:
        return {"status": "unavailable"}
