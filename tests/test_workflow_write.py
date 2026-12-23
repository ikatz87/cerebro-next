"""E3.1 synthetic review. Hermes supplies a private --basetemp in the approved VM lab."""

from dataclasses import asdict, replace
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from uuid import UUID

import pytest

from cerebro.application.definitions import workflow_write
from cerebro.application.definitions.record_pilot import Confirmation, RecordPilot, _contracts
from cerebro.application.definitions.record_publication import RecordPublication
from cerebro.application.definitions.workflow_plan import Bindings
from cerebro.application.definitions.workflow_run import run_manual
from cerebro.application.definitions.workflow_write import Proposal, WriteHost, confirm_write, prepare_write
from cerebro.core import modules
from cerebro.modules.forge import executor, service as forge
from cerebro.modules.forge.values import ports
import test_declarative_record_publication as publication_fixture
from test_declarative_record_publication import Host, WORKSPACE_ID, _tree
from test_workflow_plan import NUMBER, PROFILE, TEXT, encode, forbidden, link, pin, ref, step, workflow
import test_workflow_run


SOURCE = "user.materials"
TARGET = "user.melts"
workflow_environment = test_workflow_run.env


class Lab(Host):
    """Use the D2b1 durable checkpoint and journal with E2's real isolated tools."""

    def __init__(self, root, environment):
        super().__init__(root)
        self.env = environment
        environment.context = replace(environment.context, root=self.workspace)
        environment.run_host = replace(environment.run_host, workspace=self.workspace)
        self.confirmations = {}
        self.host = WriteHost(environment.run_host, WORKSPACE_ID, self.coordinator,
                              self.finish, self.confirmations.get)
        self.documents = {}

    def finish(self, checkpoint):
        self.checkpoint = checkpoint
        return self.checkpoint

    def activate_document(self, document):
        module, revision = document["id"], document["revision"]
        expected = revision - 1 or None
        payload = encode(document)
        self.approvals.add(Confirmation(PROFILE, module, "definition.activate", expected, sha256(payload).hexdigest()))
        result = self.coordinator().activate(module, payload, expected=expected, authority=self.authority)
        self.finish(result.checkpoint)
        self.documents[module] = document

    def module(self, key, name, fields, *operations):
        document = {"schema_version": "1.0", "kind": "module", **ref(key), "name": name, "fields": fields,
                    "operations": [pin(operation) for operation in operations]}
        self.activate_document(document)
        metadata = self.env
        metadata.active[key] = 1
        metadata.context = replace(metadata.context, allowed_modules=metadata.context.allowed_modules | {key})
        for contract, handler in _contracts(document):
            metadata.registry.bind_module_contract(PROFILE, (key, 1), contract, handler)
        metadata.store.register(encode(document), access=metadata.access)
        for operation in operations:
            node = key + "." + operation.split(".")[1]
            metadata.active[node] = 1
            metadata.store.register(encode({
                "schema_version": "1.0", "kind": "node", **ref(node), "name": name, "mode": "operation",
                "module": ref(key), "operation": pin(operation),
            }), access=metadata.access)

    def seed(self, module, key, fields, previous=None):
        operation = "record.create" if previous is None else "record.update"
        arguments = {"fields": fields}
        if previous is not None:
            arguments.update(ref=previous["ref"], version=previous["version"])
        result = self.coordinator().call(module, operation, arguments, revision=1, request_id=key,
                                         authority=self.authority)
        self.finish(result.checkpoint)
        return result.response["record"]

    def rows(self, module=TARGET):
        with self.view() as view:
            return view.call(module, "record.list", {}, revision=1, authority=self.authority)["items"]

    def prepare(self, **options):
        return prepare_write(encode(self.plan), bindings=self.bindings, values=self.values, host=self.host, **options)

    def preview(self):
        self.env.approve(self.plan, self.bindings)
        result = self.prepare(execute=True)
        assert result["status"] == "preview"
        return result["proposal"]

    def approve_write(self):
        proposal = self.preview()
        self.confirmations[proposal.request_id] = proposal
        return proposal.request_id

    def confirm(self, key):
        return confirm_write(encode(self.plan), bindings=self.bindings, values=self.values,
                             host=self.host, request_id=key)


@pytest.fixture
def lab(tmp_path, monkeypatch, workflow_environment):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(publication_fixture, "PROFILE", PROFILE)
    root = Path(__file__).resolve().parents[1]
    assert Path(workflow_write.__file__).resolve() == root / "cerebro/application/definitions/workflow_write.py"
    return Lab(tmp_path / "synthetic", workflow_environment)


@pytest.fixture
def melting(lab):
    lab.module(SOURCE, "Materijali", {"mass": NUMBER, "secret": TEXT},
               "record.create", "record.read", "record.list", "record.update")
    lab.module(TARGET, "Topljenja", {"cost": NUMBER, "note": {**TEXT, "required": False}},
               "record.create", "record.read", "record.list")
    lab.source = lab.seed(SOURCE, "selected", {"mass": 10, "secret": "PRIVATE"})
    lab.control = lab.seed(TARGET, "control", {"cost": -1})
    lab.values = {"selected": lab.source["ref"]}
    tools = {
        "alloy": lab.env.tool("alloy", "grams", "weight", "return {'weight': inputs['grams'] * 2}"),
        "loss": lab.env.tool("loss", "gross", "net", "return {'net': inputs['gross'] - 1}"),
        "cost": lab.env.tool("cost", "amount", "price", "return {'price': inputs['amount'] * 3}"),
    }
    lab.plan = workflow(
        {"selected": {"type": "record"}},
        [step("read", SOURCE + ".read"), step("alloy", "user.alloy"), step("loss", "user.loss"),
         step("cost", "user.cost"), step("save", TARGET + ".create")],
        [link("trigger", "selected", "read", "ref"), link("read", "mass", "alloy", "grams"),
         link("alloy", "weight", "loss", "gross"), link("loss", "net", "cost", "amount"),
         link("cost", "price", "save", "cost")],
        "cost", "price",
    )
    lab.bindings = Bindings(record_inputs={"selected": (SOURCE, 1)}, tools=tools)
    return lab


def denied(result, status="conflict"):
    assert result == {"status": status, "execution_id": result["execution_id"]}
    assert UUID(result["execution_id"]).version == 4


def independent_read(lab, key, record):
    # Fresh interpreter, no Cerebro imports or inherited SQLite connections.
    script = """
import json, pathlib, sqlite3, sys
source, target = sys.argv[1:]
def read(path):
    return sqlite3.connect(pathlib.Path(path).as_uri() + '?mode=ro&immutable=1', uri=True)
request, original, control, created = json.load(sys.stdin)
with read(source) as db:
    assert db.execute('SELECT id, version, fields FROM records').fetchall() == [
        (original['ref']['record_id'], 1, json.dumps(original['fields'], sort_keys=True, separators=(',', ':')))]
with read(target) as db:
    actual = {key: (version, json.loads(fields)) for key, version, fields in db.execute(
        'SELECT id, version, fields FROM records')}
    assert actual == {row['ref']['record_id']: (1, row['fields']) for row in (control, created)}
    receipt, = db.execute('SELECT response FROM requests WHERE request_id=?', (request,)).fetchall()
    assert json.loads(receipt[0]) == {'record': created}
    for table in ('requests', 'outbox', 'history'):
        assert db.execute('SELECT count(*) FROM ' + table).fetchone() == (2,)
"""
    read_fd, write_fd = os.pipe()
    pid = os.fork()
    if pid == 0:
        try:
            os.close(write_fd)
            os.dup2(read_fd, 0)
            os.execv(sys.executable, [sys.executable, "-I", "-B", "-c", script,
                                      str(lab.member(SOURCE)), str(lab.member(TARGET))])
        except BaseException:
            os._exit(1)
    os.close(read_fd)
    with os.fdopen(write_fd, "w") as stream:
        json.dump([key, lab.source, lab.control, record], stream)
    assert os.waitpid(pid, 0)[1] == 0


def test_two_approvals_exact_record_retry_and_fresh_intent(melting, monkeypatch):
    lab = melting
    before = _tree(lab.workspace.parent)
    with monkeypatch.context() as patch:
        patch.setattr(RecordPublication, "_workflow_records", forbidden)
        patch.setattr(executor.PythonExecutor, "check", forbidden)
        assert lab.prepare()["status"] == "dry_run"
        denied(lab.prepare(execute=True), "rejected")
        denied(lab.prepare(execute=1), "rejected")
        assert not lab.env.reads and not lab.env.workers
    assert _tree(lab.workspace.parent) == before
    proposal = lab.preview()
    assert proposal.module_id == TARGET and proposal.revision == 1 and proposal.fields == {"cost": 57}
    proposal.fields["cost"] = 999
    assert proposal.fields == {"cost": 57}
    assert len(lab.env.workers) == 3 and all(worker.returncode == 0 for worker in lab.env.workers)
    assert lab.env.calls == [("alloy", {"grams": 10}, {"weight": 20}),
                             ("loss", {"gross": 20}, {"net": 19}), ("cost", {"amount": 19}, {"price": 57})]
    assert _tree(lab.workspace.parent) == before
    key = proposal.request_id
    denied(lab.confirm(key))
    for evidence in (True, asdict(proposal), replace(proposal, fields_json='{"cost":999}')):
        lab.confirmations[key] = evidence
        denied(lab.confirm(key))
    lab.confirmations[key] = proposal
    denied(run_manual(encode(lab.plan), bindings=lab.bindings, values=lab.values, host=lab.host.run,
                      execute=True), "rejected")
    assert _tree(lab.workspace.parent) == before
    with monkeypatch.context() as patch:
        patch.setattr(forge, "tool_result", forbidden)
        first = lab.confirm(key)
        assert first["status"] == "ok"
        record = first["record"]
        assert record["fields"] == {"cost": 57} and record["ref"]["module_id"] == TARGET
        assert record["ref"] != lab.control["ref"] and record["version"] == 1
        independent_read(lab, key, record)
        settled = _tree(lab.workspace.parent)
        again = lab.confirm(key)
        assert again["execution_id"] != first["execution_id"] and again["record"] == record
        assert _tree(lab.workspace.parent) == settled
    other = lab.approve_write()
    assert other != key
    second = lab.confirm(other)["record"]
    assert second["ref"] != record["ref"] and second["fields"] == record["fields"]
    assert lab.confirm(key)["record"] == record
    assert len(lab.rows()) == 3 and lab.rows(SOURCE) == [lab.source]


def test_different_modules_multiple_named_outputs_and_omission(lab):
    source, target = "demo.sensors", "demo.samples"
    fields = {"reading": NUMBER, "ready": {"type": "boolean"}, "label": TEXT, "note": {**TEXT, "required": False}}
    lab.module(source, "Sensors", {"value": NUMBER}, "record.create", "record.read")
    lab.module(target, "Samples", fields, "record.create", "record.read", "record.list")
    lab.values = {"selected": lab.seed(source, "sensor", {"value": 0})["ref"]}
    outputs = {"zero": NUMBER, "flag": {"type": "boolean"}, "empty": TEXT, "absent": fields["note"]}
    tool = {
        "format": 1, "version": 1, "id": str(UUID(int=7, version=4)), "name": "sample",
        "description": "Synthetic", "implementation": "Script", "executor": executor.default_executor().definition(),
        "source": "def run(inputs):\n    return {'zero': inputs['n'], 'flag': False, 'empty': ''}",
        "operations": [{"name": "run", "role": "Node", "inputs": ports({"n": {"type": "Number", "required": True}}),
                        "outputs": ports({"zero": {"type": "Number", "required": True},
                                          "flag": {"type": "Boolean", "required": True},
                                          "empty": {"type": "Text", "required": True}, "absent": {"type": "Text"}})}],
    }
    lab.env.tools["scripts.sample", 1] = tool
    lab.env.active["demo.sample"] = 1
    lab.env.store.register(encode({
        "schema_version": "1.0", "kind": "node", "mode": "forge", **ref("demo.sample"),
        "name": "Sample", "script": {"resource_id": "scripts.sample", "version": 1},
        "inputs": {"n": NUMBER}, "outputs": outputs,
    }), access=lab.env.access)
    lab.plan = workflow(
        {"selected": {"type": "record"}},
        [step("read", source + ".read"), step("sample", "demo.sample"), step("save", target + ".create")],
        [link("trigger", "selected", "read", "ref"), link("read", "value", "sample", "n"),
         *(link("sample", port, "save", name) for port, name in zip(outputs, fields, strict=True))],
        "sample", "zero",
    )
    lab.bindings = Bindings(record_inputs={"selected": (source, 1)}, tools={"sample": lab.env.publish_tool(tool)})
    key = lab.approve_write()
    assert lab.rows(target) == []
    result = lab.confirm(key)["record"]
    assert lab.rows(target) == [result]
    assert result["fields"] == {"reading": 0, "ready": False, "label": ""}
    assert type(result["fields"]["reading"]) is int and result["fields"]["ready"] is False


def test_changed_reference_same_result_cannot_reuse_receipt(melting):
    lab = melting
    other = lab.seed(SOURCE, "other", {"mass": 10, "secret": "OTHER"})
    key = lab.approve_write()
    reviewed = lab.confirmations[key]
    first = lab.confirm(key)["record"]
    lab.values = {"selected": other["ref"]}
    denied(lab.confirm(key))
    second = lab.preview()
    assert second.fields == first["fields"] and second.request_id != key
    lab.confirmations[key] = replace(second, request_id=key)
    denied(lab.confirm(key))
    assert len(lab.rows()) == 2
    lab.values = {"selected": lab.source["ref"]}
    lab.confirmations[key] = reviewed
    assert lab.confirm(key)["record"] == first


@pytest.mark.parametrize("change", [
    "profile", "workspace", "identity", "source", "destination", "tool", "workflow", "node",
    "approval", "confirmation", "disabled", "read", "create", "grant", "json", "reentered",
])
def test_stale_review_or_missing_authority_never_writes(melting, change):
    lab = melting
    key = lab.approve_write()
    metadata = lab.env
    before = lab.member(TARGET).read_bytes()
    match change:
        case "profile":
            metadata.context = replace(metadata.context, expected_profile_id="other")
        case "workspace":
            metadata.context = replace(metadata.context, root=lab.workspace.parent)
        case "identity":
            lab.host = replace(lab.host, workspace_id=str(UUID(int=2)))
        case "source":
            changed = lab.seed(SOURCE, "update", {"mass": 42}, lab.source)
            lab.seed(SOURCE, "revert", {"mass": 10}, changed)
        case "destination":
            original = lab.documents[TARGET]
            lab.activate_document({**original, "name": "Changed", "revision": 2})
            lab.activate_document({**original, "revision": 3})
            # Even stale metadata reporting revision 1 must not authorize the current image.
        case "tool":
            metadata.forge.execute("UPDATE approvals SET fingerprint=? WHERE id=?",
                                   ("0" * 64, lab.bindings.tools["cost"].tool_id))
        case "workflow":
            lab.plan["revision"] = metadata.active["user.plan"] = 3
            metadata.approve(lab.plan, lab.bindings)
        case "node":
            metadata.active["user.loss"] = 3
        case "approval":
            metadata.evidence.clear()
        case "confirmation":
            lab.confirmations.clear()
        case "disabled":
            metadata.disabled.add(TARGET)
        case "read":
            metadata.denied.add((TARGET, "record.read"))
        case "create":
            metadata.denied.add(("declarative", "record.create"))
        case "grant":
            metadata.context = replace(metadata.context, allowed_modules=metadata.context.allowed_modules - {TARGET})
        case "json":
            lab.plan["confirmed"] = True
        case "reentered":
            lab.values["fields"] = {"cost": 57}
    settled = _tree(lab.workspace.parent)
    denied(lab.confirm(key))
    assert _tree(lab.workspace.parent) == settled and len(metadata.workers) == 3
    if change != "destination":
        assert lab.member(TARGET).read_bytes() == before
    else:
        with lab.view() as view:
            assert view.call(TARGET, "record.list", {}, revision=3, authority=lab.authority)["items"] == [lab.control]


@pytest.mark.parametrize("invalid", [
    "wrong_type", "unknown", "system", "required", "multiple", "update", "delete", "builtin", "same", "no_tool",
])
def test_bad_destination_or_route_stops_before_processing(melting, invalid):
    lab = melting
    plan = lab.plan
    match invalid:
        case "wrong_type" | "system" | "required":
            fields = {"cost": TEXT if invalid == "wrong_type" else NUMBER}
            if invalid != "wrong_type":
                fields["version" if invalid == "system" else "missing"] = NUMBER
            lab.module("user.invalid", "Invalid", fields, "record.create")
            plan["steps"][-1] = step("save", "user.invalid.create")
        case "unknown":
            plan["links"][-1]["to"]["port"] = "unknown"
        case "multiple":
            plan["steps"].append(step("more", TARGET + ".create"))
            plan["links"].append(link("cost", "price", "more", "cost"))
        case "update" | "delete":
            lab.module("user.invalid", "Invalid", {"cost": NUMBER}, "record." + invalid)
            plan["steps"][-1] = step("save", "user.invalid." + invalid)
        case "builtin":
            plan["steps"][-1] = step("save", "builtin.contacts_create")
        case "same":
            lab.module("user.self", "Self", {"mass": NUMBER}, "record.read", "record.create")
            plan["steps"][0] = step("read", "user.self.read")
            plan["steps"][-1] = step("save", "user.self.create")
            plan["links"][-1]["to"]["port"] = "mass"
            lab.bindings = replace(lab.bindings, record_inputs={"selected": ("user.self", 1)})
            lab.values = {"selected": {"module_id": "user.self", "record_id": "example"}}
        case "no_tool":
            plan["steps"] = [plan["steps"][0], plan["steps"][-1]]
            plan["links"] = [plan["links"][0], link("read", "mass", "save", "cost")]
            plan["outputs"]["result"] = {"source": "read", "port": "mass"}
            lab.bindings = replace(lab.bindings, tools={})
    before = _tree(lab.workspace.parent)
    denied(lab.prepare(), "rejected")
    denied(lab.prepare(execute=True), "rejected")
    assert _tree(lab.workspace.parent) == before and not lab.env.reads and not lab.env.workers


@pytest.mark.parametrize("failure", ["script", "output", "revoked"])
def test_processing_failure_is_private(melting, failure, monkeypatch, caplog, capsys):
    lab = melting
    if failure == "revoked":
        actual = forge.tool_result

        def revoke(*args, **kwargs):
            result = actual(*args, **kwargs)
            lab.env.denied.add((TARGET, "record.create"))
            return result

        monkeypatch.setattr(forge, "tool_result", revoke)
    else:
        body = "raise ValueError('PRIVATE')" if failure == "script" else "return {'weight': False}"
        lab.plan["steps"][1] = step("alloy", "user.broken")
        lab.bindings.tools["alloy"] = lab.env.tool("broken", "grams", "weight", body)
    lab.env.approve(lab.plan, lab.bindings)
    before = _tree(lab.workspace.parent)
    denied(lab.prepare(execute=True), "rejected")
    assert len(lab.env.workers) == 1 and _tree(lab.workspace.parent) == before
    assert "PRIVATE" not in caplog.text + "".join(capsys.readouterr())


@pytest.mark.parametrize("revoke", ["read", "confirmation", "plan"])
def test_revoked_after_preparation_before_recoverable_intent(melting, revoke):
    lab = melting
    key = lab.approve_write()
    previous = lab.checkpoint
    head = lab.journal / "transition.json"
    original = head.read_bytes()
    reached = []

    def prepare(intent):
        reached.append(intent)
        if revoke == "read":
            lab.env.denied.add((TARGET, "record.read"))
        elif revoke == "confirmation":
            lab.confirmations.clear()
        else:
            lab.env.evidence.clear()
        return True

    def publication():
        coordinator = lab.coordinator()
        coordinator.prepare = prepare
        return coordinator

    lab.host = replace(lab.host, publication=publication)
    denied(lab.confirm(key))
    assert reached and head.read_bytes() == original and lab.coordinator().recover() == previous
    assert lab.rows() == [lab.control]


def test_source_changed_during_publication_cannot_commit_stale_image(melting):
    lab = melting
    key = lab.approve_write()
    before = lab.member(TARGET).read_bytes()
    changes = []

    def change_source(intent):
        # Deliberately violate host exclusivity inside preparation. The new
        # checkpoint must prevent the stale destination intent from winning.
        changes.append(lab.seed(SOURCE, "changed", {"mass": 11}, lab.source))
        return True

    def publication():
        coordinator = lab.coordinator()
        coordinator.prepare = change_source
        return coordinator

    lab.host = replace(lab.host, publication=publication)
    denied(lab.confirm(key))
    assert len(changes) == 1 and lab.rows(SOURCE) == changes
    assert lab.coordinator().recover() == lab.checkpoint and lab.member(TARGET).read_bytes() == before


def test_unsettled_intent_needs_recovery_and_current_rights(melting):
    lab = melting
    key = lab.approve_write()
    previous = lab.checkpoint
    intents = []

    def pending(intent):
        intents.append(intent)
        return False

    lab.host = replace(lab.host, publication=lambda: lab.coordinator(guard=pending))
    denied(lab.confirm(key), "outcome_unknown")
    assert len(intents) == 1 and lab.checkpoint == previous and lab.rows() == [lab.control]
    denied(lab.confirm(key))
    assert len(intents) == 1
    lab.finish(lab.coordinator(guard=lambda intent: intent == intents[0]).recover())
    lab.env.denied.add((SOURCE, "record.read"))
    denied(lab.confirm(key))
    lab.env.denied.clear()
    independent_read(lab, key, lab.confirm(key)["record"])


@pytest.mark.parametrize("replay", [False, True])
def test_response_authorization_after_effect_and_on_replay(melting, monkeypatch, replay):
    lab = melting
    key = lab.approve_write()
    if replay:
        assert lab.confirm(key)["status"] == "ok"
    actual = RecordPublication.authorize_response
    checked = []

    def revoke(publication, *args):
        actual(publication, *args)
        checked.append(True)
        lab.env.denied.add((TARGET, "record.read"))

    with monkeypatch.context() as patch:
        patch.setattr(RecordPublication, "authorize_response", revoke)
        denied(lab.confirm(key), "response_withheld")
    assert checked and len(lab.rows()) == 2
    denied(lab.confirm(key))
    lab.env.denied.clear()
    record = lab.confirm(key)["record"]
    independent_read(lab, key, record)


def test_lost_response_and_competing_processes_use_one_receipt(melting):
    lab = melting
    key = lab.approve_write()
    read_fd, write_fd = os.pipe()
    children = []
    for _ in range(2):
        pid = os.fork()
        if pid == 0:
            try:
                os.close(write_fd)
                assert os.read(read_fd, 1) == b"x"
                result = lab.confirm(key)
                assert result["status"] == "ok"
                # The caller receives neither child's response.
                os._exit(0)
            except BaseException:
                os._exit(1)
        children.append(pid)
    os.close(read_fd)
    os.write(write_fd, b"xx")
    os.close(write_fd)
    assert [os.waitpid(pid, 0)[1] for pid in children] == [0, 0]
    # The parent has no in-memory state from either writer.
    lab.host = replace(lab.host, confirmed={key: Proposal(**asdict(lab.confirmations[key]))}.get)
    settled = _tree(lab.workspace.parent)
    record = lab.confirm(key)["record"]
    assert _tree(lab.workspace.parent) == settled
    independent_read(lab, key, record)


@pytest.mark.parametrize("cut", ["before_head", "after_head", "after_image"])
def test_restart_recovers_intent_without_replaying_the_operation(melting, cut, monkeypatch):
    lab = melting
    key = lab.approve_write()
    previous = lab.checkpoint
    pid = os.fork()
    if pid == 0:
        try:
            publish = modules._publish_file

            def interrupt(directory, name, payload, **options):
                if name == "transition.json" and cut == "before_head":
                    os._exit(71)
                publish(directory, name, payload, **options)
                if name == "transition.json" and cut == "after_head":
                    os._exit(71)

            def interrupt_finish(checkpoint):
                os._exit(71)

            monkeypatch.setattr(modules, "_publish_file", interrupt)
            if cut == "after_image":
                lab.host = replace(lab.host, finish=interrupt_finish)
            lab.confirm(key)
        except BaseException:
            os._exit(72)
        os._exit(73)
    assert os.waitpid(pid, 0)[1] == 71 << 8
    assert lab.checkpoint == previous
    with monkeypatch.context() as patch:
        patch.setattr(RecordPilot, "call", forbidden)
        patch.setattr(forge, "tool_result", forbidden)
        recovered = lab.coordinator().recover()
        lab.finish(recovered)
        assert lab.coordinator().recover() == recovered
    if cut == "before_head":
        assert recovered == previous and lab.rows() == [lab.control]
    else:
        assert recovered != previous and len(lab.rows()) == 2
    record = lab.confirm(key)["record"]
    assert lab.confirm(key)["record"] == record
    independent_read(lab, key, record)
