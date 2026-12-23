"""Registered E3.2 source checks for Hermes in a fresh, private VM lab."""

from contextlib import ExitStack
from dataclasses import replace
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from uuid import uuid4

import pytest

from cerebro import recovery_snapshots
from cerebro.application.definitions import workflow_history, workflow_write
from cerebro.application.definitions.record_host import RecordHost
from cerebro.application.definitions.record_pilot import Confirmation
from cerebro.application.definitions.workflow_plan import Bindings
from cerebro.application.definitions.workflow_write import RegisteredWriteHost
from cerebro.module_sdk import ModuleError
from cerebro.modules.notes import service
from cerebro.modules.notes.queries import get_note
from cerebro.mutation import _fingerprint
from cerebro.recovery_storage import RecoveryStorage
from test_declarative_definitions_cli import _empty_workspace, _init, _prompt
from test_declarative_record_recovery import _GRAPH_RIGHTS, _host_availability, _settled_generation
import test_workflow_plan
from test_workflow_plan import NUMBER, TEXT, encode, link, step, workflow
import test_workflow_run
import test_workflow_write
from test_workflow_write import Lab, SOURCE, TARGET


ROOT = Path(__file__).resolve().parents[1]
RIGHTS = _GRAPH_RIGHTS | {"record.history"}
DENIED = {"status": "unavailable"}
workflow_environment = test_workflow_run.env


class RegisteredLab(Lab):
    def __init__(self, enrolled, env, *, selector=None, pair=(SOURCE, TARGET)):
        self.enrolled = enrolled
        self.workspace, self.identity, self.storage = enrolled
        self.env = env
        self.documents = {}
        self.confirmations = {}
        self.owner = RecordHost(self.identity)
        env.context = replace(env.context, root=self.workspace)
        env.run_host = replace(env.run_host, workspace=self.workspace)
        self.host = RegisteredWriteHost(env.run_host, self.owner, self.confirmations.get)
        self.existing = selector is not None
        source, target = pair
        self.module(source, "Materijali" if source == SOURCE else "Sensors",
                    {"mass": NUMBER, "secret": TEXT}, "record.read", "record.create", "record.list", "record.update")
        self.module(target, "Topljenja" if target == TARGET else "Samples",
                    {"cost": NUMBER}, "record.create", "record.read", "record.list", "record.update")
        if not self.existing:
            self.source = self.owner.call(source, "record.create", {"fields": {"mass": 10, "secret": "PRIVATE"}},
                                          revision=1, request_id="selected")["record"]
            selector = self.source["ref"]
        self.values = {"selected": selector}
        tools = {
            "alloy": env.tool("alloy", "grams", "weight", "return {'weight': inputs['grams'] * 2}"),
            "loss": env.tool("loss", "gross", "net", "return {'net': inputs['gross'] - 1}"),
            "cost": env.tool("cost", "amount", "price", "return {'price': inputs['amount'] * 3}"),
        }
        self.plan = workflow(
            {"selected": {"type": "record"}},
            [step("read", source + ".read"), step("alloy", "user.alloy"), step("loss", "user.loss"),
             step("cost", "user.cost"), step("save", target + ".create")],
            [link("trigger", "selected", "read", "ref"), link("read", "mass", "alloy", "grams"),
             link("alloy", "weight", "loss", "gross"), link("loss", "net", "cost", "amount"),
             link("cost", "price", "save", "cost")], "cost", "price",
        )
        self.bindings = Bindings(record_inputs={"selected": (source, 1)}, tools=tools)

    def activate_document(self, document):
        module = document["id"]
        payload = encode(document)
        if not self.existing:
            expected = document["revision"] - 1 or None
            if expected is None:
                self.owner.set_rights(module, RIGHTS, expected_revision=0, approved=True)
            request = Confirmation(self.identity, module, "definition.activate", expected, sha256(payload).hexdigest())
            self.owner.activate(module, payload, expected=expected, approval=self.owner.confirm(request, approved=True))
        self.documents[module] = document

    def rows(self, module=TARGET, *, revision=1):
        return self.owner.call(module, "record.list", {}, revision=revision)["items"]

    def member(self, module):
        return self.workspace / ".cerebro/declarative-records" / (sha256(module.encode()).hexdigest() + ".sqlite3")

    def history(self, key):
        return workflow_history.write_history(encode(self.plan), bindings=self.bindings, values=self.values,
                                              host=self.host, request_id=key)

    def edit(self, record, **fields):
        return self.owner.call(record["ref"]["module_id"], "record.update", {
            "ref": record["ref"], "version": record["version"], "fields": fields,
        }, revision=1, request_id=uuid4().hex)["record"]

    def rights(self, module, rights):
        version, _ = self.owner.rights(module)
        self.owner.set_rights(module, rights, expected_revision=version, approved=True)


def _profile(monkeypatch, identity):
    for fixture in (test_workflow_plan, test_workflow_run, test_workflow_write):
        monkeypatch.setattr(fixture, "PROFILE", identity)


@pytest.fixture
def registered_lab(tmp_path, monkeypatch, request):
    assert Path(workflow_history.__file__).resolve() == ROOT / "cerebro/application/definitions/workflow_history.py"
    assert Path(workflow_write.__file__).resolve() == ROOT / "cerebro/application/definitions/workflow_write.py"
    root = _empty_workspace(tmp_path, monkeypatch)
    identity = _init(root)
    _prompt(root, "prepare-recovery")
    _profile(monkeypatch, identity)
    # Only now let the E2 fixture restrict Popen to the pinned isolated worker.
    environment = request.getfixturevalue("workflow_environment")
    pair = getattr(request, "param", (SOURCE, TARGET))
    return RegisteredLab((root, identity, RecoveryStorage()), environment, pair=pair)


def _fresh_history():
    root, identity, selector, key = json.load(sys.stdin)
    with pytest.MonkeyPatch.context() as patch, ExitStack() as stack:
        _profile(patch, identity)
        env = test_workflow_run.Environment(stack, Path(root))
        lab = RegisteredLab((Path(root), identity, RecoveryStorage()), env, selector=selector)
        assert not lab.confirmations and not env.evidence
        print(json.dumps(lab.history(key)))


def fresh_history(lab, key):
    # No inherited application state, tool outputs, proposal, approvals or result record.
    program = """
import sys
sys.path[:0] = sys.argv[1:]
from test_workflow_history import _fresh_history
_fresh_history()
"""
    input_read, input_write = os.pipe()
    output_read, output_write = os.pipe()
    pid = os.fork()
    if pid == 0:
        try:
            os.dup2(input_read, 0)
            os.dup2(output_write, 1)
            os.execv(sys.executable, [sys.executable, "-I", "-B", "-c", program, str(ROOT), str(ROOT / "tests")])
        except BaseException:
            os._exit(70)
    os.close(input_read)
    os.close(output_write)
    with os.fdopen(input_write, "w") as stream:
        json.dump([str(lab.workspace), lab.identity, lab.values["selected"], key], stream)
    with os.fdopen(output_read) as stream:
        output = stream.read()
    assert os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]) == 0
    return json.loads(output)


def test_registered_preview_confirmation_history_and_separate_intent(registered_lab):
    lab = registered_lab
    note = service.create_note(lab.workspace, title="Control", content="Unchanged")
    previous = _settled_generation(lab.enrolled)
    before = _fingerprint(lab.workspace)
    assert lab.rows() == [] and lab.rows(SOURCE) == [lab.source]
    assert lab.prepare()["status"] == "dry_run"
    assert lab.prepare(execute=True)["status"] == "rejected"
    assert not lab.env.workers
    checked = lab.env.approve(lab.plan, lab.bindings)
    preview = lab.prepare(execute=True)
    proposal = preview["proposal"]
    key = proposal.request_id
    assert proposal.fields == {"cost": 57} and len(lab.env.workers) == 3
    assert all(worker.returncode == 0 for worker in lab.env.workers)
    assert lab.history(key) == lab.confirm(key) == DENIED
    lab.confirmations[key] = replace(proposal, fields_json='{"cost":99}')
    assert lab.confirm(key) == DENIED
    assert _fingerprint(lab.workspace) == before and _settled_generation(lab.enrolled) == previous
    lab.confirmations[key] = proposal
    saved = lab.confirm(key)
    assert saved["status"] == "ok" and saved["protected"] is True
    assert saved["execution_id"] == preview["execution_id"] and saved["request_id"] == key
    assert saved["workflow_id"] == "user.plan" and saved["revision"] == 1
    assert saved["fingerprint"] == checked["fingerprint"]
    assert saved["generation_id"] == _settled_generation(lab.enrolled) != previous
    assert saved["record"]["fields"] == {"cost": 57} and saved["record"]["version"] == 1
    assert lab.rows()[0]["ref"] == saved["record"]["ref"] != lab.source["ref"]
    assert len(lab.rows()) == 1 and lab.rows(SOURCE) == [lab.source]
    assert lab.confirm(key) == lab.history(key) == fresh_history(lab, key) == saved
    assert "PRIVATE" not in json.dumps(saved)
    assert len(lab.env.workers) == 3 and _settled_generation(lab.enrolled) == saved["generation_id"]
    assert get_note(lab.workspace, note["id"])["content"] == "Unchanged"
    other = lab.approve_write()
    second = lab.confirm(other)
    assert other != key and second["record"]["ref"] != saved["record"]["ref"]
    assert len(lab.rows()) == 2 and lab.history(key) == saved and len(lab.env.workers) == 6


@pytest.mark.parametrize("registered_lab", [("demo.sensors", "demo.samples")], indirect=True)
def test_other_pair(registered_lab):
    lab = registered_lab
    key = lab.approve_write()
    result = lab.confirm(key)
    assert lab.history(key) == result and result["record"]["fields"] == {"cost": 57}
    assert lab.rows("demo.samples")[0]["ref"] == result["record"]["ref"]


def test_history_returns_original_and_never_authorizes_changed_request(registered_lab):
    lab = registered_lab
    key = lab.approve_write()
    saved = lab.confirm(key)
    changed = lab.edit(saved["record"], cost=100)
    assert changed["version"] == 2 and changed["fields"] == {"cost": 100}
    assert lab.history(key) == lab.confirm(key) == saved
    lab.edit(lab.source, mass=13)
    assert lab.confirm(key) == DENIED
    assert lab.history(key) == fresh_history(lab, key) == saved
    lab.values = {"selected": {"module_id": SOURCE, "record_id": uuid4().hex}}
    assert lab.history(key) == lab.confirm(key) == DENIED
    assert lab.rows() == [changed] and len(lab.env.workers) == 3


@pytest.mark.parametrize("module", [SOURCE, TARGET])
def test_revocation_masks_saved_unknown_and_retry(registered_lab, module):
    lab = registered_lab
    key = lab.approve_write()
    saved = lab.confirm(key)
    unknown = key[:-1] + ("0" if key[-1] != "0" else "1")
    assert lab.history(key) == saved and saved["protected"]
    for rights in (RIGHTS - {"record.history"}, RIGHTS - {"record.read"}, set()):
        lab.rights(module, rights)
        assert lab.history(key) == lab.history(unknown) == lab.confirm(key) == lab.confirm(unknown) == DENIED
    if module == SOURCE:
        with pytest.raises(ModuleError):
            lab.owner.call(TARGET, "record.create", {"fields": {"cost": 57}}, revision=1, request_id=key)
    lab.rights(module, RIGHTS)
    assert lab.history(key) == saved
    _host_availability(lab.owner, lab.identity, module, 1, False)
    assert lab.history(key) == lab.confirm(key) == DENIED


@pytest.mark.parametrize("change", ["source", "target", "plan", "tool", "root", "approval", "grant", "disabled"])
def test_stale_proposal_or_revoked_grant(registered_lab, change):
    lab = registered_lab
    key = lab.approve_write()
    match change:
        case "source":
            lab.edit(lab.source, mass=11)
        case "target":
            lab.activate_document({**lab.documents[TARGET], "revision": 2, "name": "Changed"})
        case "plan":
            lab.plan["revision"] = lab.env.active["user.plan"] = 2
            lab.env.approve(lab.plan, lab.bindings)
        case "tool":
            lab.env.forge.execute("UPDATE approvals SET fingerprint = ?", ("0" * 64,))
        case "root":
            lab.host = replace(lab.host, run=replace(lab.host.run, workspace=lab.workspace.parent))
            lab.env.context = replace(lab.env.context, root=lab.workspace.parent)
        case "approval":
            lab.env.evidence.clear()
        case "grant":
            lab.rights(TARGET, RIGHTS - {"record.create"})
        case "disabled":
            _host_availability(lab.owner, lab.identity, SOURCE, 1, False)
    before = _fingerprint(lab.workspace), _settled_generation(lab.enrolled)
    assert lab.confirm(key) == DENIED
    assert (_fingerprint(lab.workspace), _settled_generation(lab.enrolled)) == before
    assert lab.rows(revision=2 if change == "target" else 1) == [] and len(lab.env.workers) == 3


def test_plain_d1_request_is_never_a_workflow_receipt(registered_lab):
    lab = registered_lab
    key = lab.approve_write()
    row = lab.owner.call(TARGET, "record.create", {"fields": {"cost": 57}}, revision=1, request_id=key)
    assert lab.confirm(key) == lab.history(key) == DENIED
    assert lab.owner.call(TARGET, "record.create", {"fields": {"cost": 57}}, revision=1, request_id=key) == row
    assert len(lab.rows()) == 1


def test_missing_historical_seal_is_not_a_cached_success(registered_lab):
    lab = registered_lab
    key = lab.approve_write()
    saved = lab.confirm(key)
    assert lab.history(key) == saved
    catalog = lab.storage.root / lab.identity
    digest = json.loads((catalog / "completion.json").read_bytes())["transition_digest"]
    for _ in range(2):
        recovery_snapshots.snapshot(lab.workspace)
    (catalog / f"record-generation-{digest}.json").rename(catalog / "preserved-seal")
    before = _fingerprint(lab.workspace)
    assert lab.history(key) == lab.confirm(key) == DENIED
    assert _fingerprint(lab.workspace) == before
