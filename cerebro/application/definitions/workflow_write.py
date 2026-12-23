"""E3.1: one reviewed calculation in a private, unregistered synthetic workspace."""

from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass, field
from hashlib import sha256
import json
import os
import re
from uuid import uuid4

from cerebro.application.definitions.format import load_definition
from cerebro.application.definitions.record_pilot import PilotAuthority, _check_storage_values
from cerebro.application.definitions.record_publication import RecordCheckpoint, RecordPublication
from cerebro.application.definitions.record_storage import encode
from cerebro.application.definitions.types import ValueType, ports_from_schema
from cerebro.application.definitions.workflow_plan import Bindings
from cerebro.application.definitions.workflow_run import RunHost, _Run, _bounded, _links, _require
from cerebro.core import profiles
from cerebro.modules.workflows.service import linked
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


def _proposal(run, publication, snapshot, fields, nonce):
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
    digest = sha256(encode(identity).encode("ascii")).hexdigest()
    return Proposal(f"wf1_{nonce}_{digest}", target["id"], target["revision"], encode(fields))


def _publication(host, run):
    publication = host.publication()
    _require(type(publication) is RecordPublication and publication.workspace_id == host.workspace_id)
    inventory = publication.checkpoint.inventory
    _require(inventory.workspace == host.run.workspace and inventory.profile_id == host.run.plan.profile_id)
    active = {entry.module_id: len(entry.revision_digests) for entry in inventory.databases if entry.enabled}
    for card in (run.source, run.destination):
        module = card["module"]
        _require(active.get(module["id"]) == module["revision"])
    return publication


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
        source, destination = run.source["module"], run.destination["module"]
        with publication._workflow_records(
            metadata.registry, source["id"], destination["id"], authority,
        ) as (records, documents):
            for card in (run.source, run.destination):
                node, module = card["node"], card["module"]
                catalog = metadata.catalog(node["id"], node["revision"])
                expected = catalog.describe("module", module["id"], module["revision"], access=metadata.access)
                _require(expected == load_definition(documents[module["id"]]))
            with metadata.registry._workflow_source(
                module=options["module"], context=options["context"], access=metadata.access, records=records,
            ):
                run.authorize()
                yield publication, authority
                _check_locked_path(root, fd)


def prepare_write(payload: bytes, *, bindings: Bindings, values: dict, host: WriteHost, execute=False):
    """Dry run by default. Preparation alone cannot publish a record."""
    execution_id = uuid4().hex
    try:
        run = _Run(payload, bindings, values, host.run, execute=execute, create=True)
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


def confirm_write(payload: bytes, *, bindings: Bindings, values: dict, host: WriteHost, request_id: str):
    """Use only trusted reviewed values. Never call Forge here, including on replay."""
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
