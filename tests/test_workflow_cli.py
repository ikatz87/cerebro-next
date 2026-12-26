"""E4.2 public CLI and independent JSON client. Only for a fresh private VM lab."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from threading import Barrier, Event

import pytest

from cli_terminal import terminal_run

from cerebro import recovery_snapshots
from cerebro.application import workflow_service
from cerebro.application.definitions.record_host import RecordHost
from cerebro.application.definitions.record_pilot import Confirmation
from cerebro.application.execution import registry
from cerebro.application.operations import Effect, WorkspaceContext, execute
from cerebro.application.workflow_service import LocalWorkflows
from cerebro.core import modules
from cerebro.core.access import invocation_scope
from cerebro.modules.forge import service as forge
from cerebro.modules.workflows import service
from cerebro.mutation import _fingerprint
from test_declarative_definitions_cli import ENTRY, ROOT, _empty_workspace, _init, _prompt
from test_declarative_record_recovery import _host_availability

V1 = {"representation_version": 1}
SOURCE, TARGET = "user.materials", "user.melts"
PLAN = {"id": "flow.melt", "revision": 1}
RIGHTS = {"definition.read", "definition.edit", "definition.activate", "definition.use", "record.history",
          "record.create", "record.read", "record.list", "record.update", "effect.read", "effect.write",
          "module.lifecycle"}


def cli(root, command, request, *, answer=None, direct=False, error=None, group="workflows"):
    argv = [sys.executable, "-c", ENTRY, group, command, "--request", json.dumps(request), "--json"]
    if answer is None and not direct:
        proc = subprocess.run(argv, cwd=root, capture_output=True, stdin=subprocess.DEVNULL, timeout=180)
        code, out, err = proc.returncode, proc.stdout, proc.stderr
    else:
        proc, prompt = terminal_run(root, *argv[3:], answer=answer)
        code, out, err = proc.returncode, proc.stdout, proc.stderr
        if direct:
            assert not prompt
        else:
            assert str(root) in prompt and "def run(" not in prompt
            if command == "plan-confirm":
                assert request["reference"] in prompt
    if error:
        assert code == 1 and not out, (out, err)
        message = json.loads(err.splitlines()[-1])
        assert message["code"] == error, message
        return message
    assert code == 0, (out, err)
    result = json.loads(out)
    assert result["status"] == "success"
    return result["data"]


def app(root, command, *, decide=None, **fields):
    client = LocalWorkflows.select(directory=root)
    response = client.call(command, {**V1, **fields}, decide=decide)
    return json.loads(json.dumps(response, allow_nan=False))


def ok(root, command, **fields):
    response = app(root, command, **fields)
    assert response["status"] == "ok", response
    return response["data"]


def yes(review):
    assert review["workspace"] and review["action"] in {"plan-approve", "plan-revoke", "plan-confirm"}
    return True


def link(source, output, target, port):
    return {"from": {"source": source, "port": output}, "to": {"step": target, "port": port}}


def record(step, operation, module):
    return {"id": step, "operation": operation, "version": 1, "module": module, "revision": 1}


def count():
    return {**PLAN, "name": "Heavy materials", "trigger": {"kind": "manual", "fields": {}},
            "steps": [record("rows", "record.list", SOURCE), {"id": "total", "operation": "count", "version": 1}],
            "filters": {"rows": {"operator": "gte", "field": "mass", "value": 10}},
            "links": [link("rows", "items", "total", "items")],
            "outputs": {"matches": {"source": "total", "port": "count"}}}


def melt(choices):
    tools = {row["name"]: row["selection"] for row in choices if row["selection"]["operation"] == "forge.run"}
    return {
        **PLAN, "name": "Melt", "description": "Calculate the price before saving",
        "trigger": {"kind": "manual", "fields": {"selected": {"type": "record"}}},
        "steps": [record("read", "record.read", SOURCE), {"id": "double", **tools["Double"]},
                  {"id": "loss", **tools["Loss"]}, {"id": "price", **tools["Price"]},
                  record("save", "record.create", TARGET)],
        "links": [link("trigger", "selected", "read", "ref"), link("read", "mass", "double", "x"),
                  link("double", "y", "loss", "x"), link("loss", "y", "price", "x"),
                  link("price", "y", "save", "cost")],
        "outputs": {"price": {"source": "price", "port": "y"}},
    }


@pytest.fixture
def lab(tmp_path, monkeypatch):
    assert Path(workflow_service.__file__).resolve() == ROOT / "cerebro/application/workflow_service.py"
    root = _empty_workspace(tmp_path, monkeypatch)
    identity = _init(root)
    _prompt(root, "prepare-recovery")
    owner = RecordHost(identity)
    for name, fields in ((SOURCE, ("mass", "control")), (TARGET, ("cost",))):
        document = {
            "schema_version": "1.0", "kind": "module", "name": name, "id": name, "revision": 1,
            "fields": {key: {"type": "number"} for key in fields},
            "operations": [{"id": "record." + operation, "contract_version": 1}
                           for operation in ("create", "read", "list", "update")],
        }
        payload = json.dumps(document).encode()
        owner.set_rights(name, RIGHTS, expected_revision=0, approved=True)
        request = Confirmation(identity, name, "definition.activate", None, sha256(payload).hexdigest())
        owner.activate(name, payload, expected=None, approval=owner.confirm(request, approved=True))
    selected = owner.call(SOURCE, "record.create", {"fields": {"mass": 10, "control": 4}},
                          revision=1, request_id="selected")["record"]
    owner.call(SOURCE, "record.create", {"fields": {"mass": 5, "control": 2}},
               revision=1, request_id="control")
    return root, owner, selected


def install_tools(root):
    port = {"type": "Number", "required": True}
    for name, expression in (("Double", "* 2"), ("Loss", "- 1"), ("Price", "* 3")):
        request = {"name": name, "description": name, "inputs": {"x": port}, "outputs": {"y": port},
                   "source": "def run(inputs):\n    return {'y': inputs['x'] " + expression + "}"}
        tool = cli(root, "create", request, group="forge")
        approved = cli(root, "approve", {"target": tool["id"], "version": 1, "fingerprint": tool["fingerprint"]},
                       group="forge", answer="yes")
        assert approved["approved"]
    choices = cli(root, "plan-operations", V1)["operations"]
    assert "def run(" not in json.dumps(choices) and "executor" not in json.dumps(choices)
    return melt(choices)


def save_and_approve(root, definition):
    target = {"id": definition["id"], "revision": definition["revision"]}
    saved = ok(root, "plan-save", definition=definition)
    assert not saved["approved"] and saved["blockers"] == [{"code": "approval_required"}]
    assert ok(root, "plan-approve", **target, fingerprint=saved["fingerprint"], decide=yes)["approved"]
    return saved


def request(selected, key="example"):
    return {**PLAN, "request_id": key, "inputs": {"selected": selected["ref"]}}


def rows(owner, module=TARGET):
    return owner.call(module, "record.list", {}, revision=1)["items"]


def test_public_cli_and_serialized_dashboard(lab):
    root, owner, selected = lab
    definition = install_tools(root)
    before = _fingerprint(root)
    checked = cli(root, "plan-check", {**V1, "definition": definition})
    assert _fingerprint(root) == before and checked["structurally_valid"] and not checked["saved"]
    saved = cli(root, "plan-save", {**V1, "definition": definition})
    args = {**V1, **request(selected)}
    cli(root, "plan-preview", args, error="approval_required")
    approve = {**V1, **PLAN, "fingerprint": saved["fingerprint"]}
    cli(root, "plan-approve", approve, error="confirmation_required")
    cli(root, "plan-approve", approve, answer="", error="confirmation_required")
    cli(root, "plan-approve", approve, answer="yes")
    assert cli(root, "plan-list", V1)["items"] == [{**PLAN, "name": "Melt", "approved": True}]
    view = ok(root, "plan-show", **PLAN)
    assert view == cli(root, "plan-show", {**V1, **PLAN})
    assert view["actions"] == ["plan-check", "plan-revoke", "plan-preview"]
    cards = {card["step"]: card for card in view["cards"]}
    assert len(cards) == 5 and cards["save"]["inputs"]["cost"]["required"]
    assert view["trigger"]["record_inputs"]["selected"] == [SOURCE, 1]
    for edge in view["links"]:
        start, end = edge["from"], edge["to"]
        outputs = view["trigger"]["fields"] if start["source"] == "trigger" else cards[start["source"]]["outputs"]
        assert outputs[start["port"]]["type"] == cards[end["step"]]["inputs"][end["port"]]["type"]
    assert all(private not in json.dumps(view) for private in ("def run(", "executor", str(root), "grant_token"))
    layout = {"positions": {"loss": {"x": 0, "y": 3}}, "zoom": 2, "appearance": "dark"}
    assert ok(root, "plan-show", **PLAN, layout=layout) == {**view, "layout": layout}
    assert app(root, "plan-show", **PLAN, layout={"outputs": {"x": 1}})["status"] == "rejected"
    before = rows(owner, SOURCE)
    preview = cli(root, "plan-preview", args)
    assert rows(owner) == [] and preview["effect"]["fields"] == {"cost": 57}
    assert preview["result"] == {"price": 57} and preview["unavailable_outputs"] == []
    assert preview["status"] == "preview" and not preview["written"]
    lookup = {**V1, "reference": preview["reference"]}
    assert cli(root, "plan-preview", args) == preview
    cli(root, "plan-confirm", lookup, error="confirmation_required")
    cli(root, "plan-confirm", lookup, answer="n", error="confirmation_required")
    assert rows(owner) == []
    written = cli(root, "plan-confirm", lookup, answer="yes")
    assert written["protected"] and written["written"] and written["execution_id"] == preview["execution_id"]
    assert [item["step"] for item in written["steps"]] == list(cards)
    assert written["steps"][-1]["status"] == "written"
    assert rows(owner) == [written["record"]] and rows(owner, SOURCE) == before
    assert cli(root, "plan-outcome", lookup) == written == ok(root, "plan-outcome", reference=preview["reference"])
    assert cli(root, "plan-confirm", lookup, answer="yes") == written and len(rows(owner)) == 1
    cli(root, "execution", {"run_id": "plan:" + preview["reference"]}, error="execution_not_found")
    cli(root, "show", {"target": PLAN["id"]}, error="definition_not_found")
    cli(root, "plan-revoke", {**V1, **PLAN}, answer="yes")
    cli(root, "plan-outcome", lookup, error="operation_unavailable")
    assert "data" not in app(root, "plan-outcome", reference=preview["reference"])


def test_count_revision_and_access(lab, monkeypatch):
    root, owner, _ = lab
    modules.set_module_enabled(root, "forge", False)
    monkeypatch.setattr(forge, "tool_result", lambda *_: pytest.fail("Count ran Forge"))
    definition = count()
    broken = deepcopy(definition)
    broken["links"][0]["to"]["port"] = "bad"
    error = app(root, "plan-check", definition=broken)["error"]
    assert (error["code"], error["step"], error["port"]) == ("unknown_port", "total", "bad")
    denied = cli(root, "plan-check", {**V1, "definition": broken}, error="unknown_port")
    assert all(denied[key] == value for key, value in error.items())
    assert app(root, "plan-save", definition={**definition, "approved": True})["status"] == "rejected"
    assert app(root, "plan-save", definition=definition, permissions=["*"])["status"] == "rejected"
    save_and_approve(root, definition)
    run = ok(root, "plan-run", **PLAN, inputs={}, request_id="count")
    assert run["result"] == {"matches": 1}
    assert cli(root, "plan-outcome", {**V1, "reference": run["reference"]}) == run
    owner.set_rights(SOURCE, RIGHTS - {"record.history"}, expected_revision=1, approved=True)
    assert "data" not in app(root, "plan-outcome", reference=run["reference"])
    cli(root, "plan-outcome", {**V1, "reference": run["reference"]}, error="operation_unavailable")
    owner.set_rights(SOURCE, RIGHTS, expected_revision=2, approved=True)
    _host_availability(owner, owner._workspace_id, SOURCE, 1, False)
    assert "data" not in app(root, "plan-outcome", reference=run["reference"])
    _host_availability(owner, owner._workspace_id, SOURCE, 1, True)
    renamed = {**definition, "revision": 2, "name": "New name"}
    save_and_approve(root, renamed)
    save_and_approve(root, {**renamed, "revision": 3, "description": "New description"})
    reverted = ok(root, "plan-save", definition={**definition, "revision": 4})
    assert not reverted["approved"] and not ok(root, "plan-show", **PLAN)["active"]
    assert "data" not in app(root, "plan-outcome", reference=run["reference"])
    client = LocalWorkflows.select(directory=root)
    with invocation_scope(None, frozenset(Effect)):
        assert client.call("plan-list", V1)["error"]["code"] == "not_authorized"
    assert execute(WorkspaceContext(root, frozenset(Effect)), registry.get("workflows_plan_list"), V1)[
        "error"]["code"] == "not_authorized"


@pytest.fixture
def proposed(lab):
    root, owner, selected = lab
    definition = install_tools(root)
    save_and_approve(root, definition)
    preview = ok(root, "plan-preview", **request(selected))
    return root, owner, selected, definition, preview["reference"]


@pytest.mark.parametrize("change", ["source", "target", "plan", "tool", "rights", "other"])
def test_change_during_review_fails_closed(proposed, change):
    root, owner, selected, definition, reference = proposed

    def change_state(_review):
        if change == "source":
            owner.call(SOURCE, "record.update", {"ref": selected["ref"], "version": 1, "fields": {"mass": 11}},
                       revision=1, request_id="edit")
        elif change == "target":
            owner.call(TARGET, "record.create", {"fields": {"cost": 0}}, revision=1, request_id="control")
        elif change == "plan":
            ok(root, "plan-save", definition={**definition, "revision": 2})
        elif change == "tool":
            tool = forge.details(root, target="Price")
            forge.create(root, name="Price", revise=tool["id"], description="changed", source=tool["source"],
                         inputs=tool["operations"][0]["inputs"], outputs=tool["operations"][0]["outputs"])
        elif change == "rights":
            owner.set_rights(SOURCE, set(), expected_revision=1, approved=True)
        else:
            service.create_trigger(root, name="Unrelated", fields={})
        return True

    response = app(root, "plan-confirm", reference=reference, decide=change_state)
    assert response["status"] == "rejected" and "57" not in json.dumps(response)
    assert [row["fields"] for row in rows(owner)] == ([{"cost": 0}] if change == "target" else [])


def test_concurrent_confirmation_and_fresh_retry(proposed, monkeypatch):
    root, owner, _, _, reference = proposed
    monkeypatch.setattr(forge, "tool_result", lambda *_: pytest.fail("Confirmation repeated a calculation"))
    barrier = Barrier(2, timeout=90)
    first_review = Event()

    def confirm(index):
        def review(_data):
            first_review.set()
            barrier.wait()
            return True

        if index:
            assert first_review.wait(timeout=90)
        return app(root, "plan-confirm", reference=reference, decide=review)

    with ThreadPoolExecutor(2) as pool:
        responses = list(pool.map(confirm, range(2)))
    assert not barrier.broken and first_review.is_set()
    result = ok(root, "plan-confirm", reference=reference, decide=yes)
    assert result["protected"] and rows(owner) == [result["record"]]
    for response in responses:
        if response["status"] == "ok":
            assert response["data"] == result


def test_compatible_rewire_and_repeated_instance(proposed):
    root, owner, selected, definition, original = proposed
    changed = deepcopy(definition)
    changed["revision"] = 2
    changed["links"][1]["from"]["port"] = "control"
    save_and_approve(root, changed)
    assert app(root, "plan-confirm", reference=original, decide=yes)["status"] == "rejected"
    result = ok(root, "plan-preview", **{**request(selected, "rewired"), "revision": 2})
    assert result["effect"]["fields"] == {"cost": 21} and not rows(owner)
    changed["revision"] = 3
    changed["steps"][2] = {**changed["steps"][1], "id": "loss"}
    view = save_and_approve(root, changed)
    assert view["cards"][1]["tool"] == view["cards"][2]["tool"]
    assert view["cards"][1]["step"] != view["cards"][2]["step"]


def test_lost_decision_response_and_pending_protection(proposed, monkeypatch):
    root, owner, _, _, reference = proposed
    original = workflow_service._outcome

    def interrupt(*args, **kwargs):
        if kwargs.get("confirm"):
            raise OSError("after decision protection")
        return original(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(workflow_service, "_outcome", interrupt)
        assert app(root, "plan-confirm", reference=reference, decide=yes)["status"] == "rejected"
    assert not rows(owner) and ok(root, "plan-outcome", reference=reference)["status"] == "confirmed"
    monkeypatch.setattr(forge, "tool_result", lambda *_: pytest.fail("Execution repeated"))

    def fail(*args, **kwargs):
        raise OSError("synthetic capture interruption")

    with monkeypatch.context() as patch:
        patch.setattr(recovery_snapshots, "_snapshot_locked", fail)
        result = ok(root, "plan-confirm", reference=reference, decide=yes)
        assert result["written"] and not result["protected"] and result["status"] == "protection_pending"
    assert ok(root, "plan-outcome", reference=reference) == result
    complete = ok(root, "plan-confirm", reference=reference, decide=yes)
    assert complete["protected"] and rows(owner) == [result["record"]]


@pytest.mark.parametrize("boundary", ["before_preview", "after_preview", "before_decision", "after_decision"])
def test_interruption_at_evidence_boundaries(lab, monkeypatch, boundary):
    root, owner, selected = lab
    save_and_approve(root, install_tools(root))
    original = service.persist_run
    arguments = request(selected)
    calls = []
    invoke = forge.tool_result

    def observe(*args, **kwargs):
        calls.append(args[0]["id"])
        return invoke(*args, **kwargs)

    def interrupt(*args, **kwargs):
        if boundary.startswith("after"):
            original(*args, **kwargs)
        raise OSError("synthetic interruption")

    monkeypatch.setattr(forge, "tool_result", observe)
    if boundary.endswith("preview"):
        with monkeypatch.context() as patch:
            patch.setattr(service, "persist_run", interrupt)
            assert app(root, "plan-preview", **arguments)["status"] == "rejected"
        assert not rows(owner)
    view = ok(root, "plan-preview", **arguments)
    assert len(calls) == (6 if boundary == "before_preview" else 3)
    reference = view["reference"]
    if boundary.endswith("decision"):
        with monkeypatch.context() as patch:
            patch.setattr(service, "persist_run", interrupt)
            assert app(root, "plan-confirm", reference=reference, decide=yes)["status"] == "rejected"
        status = ok(root, "plan-outcome", reference=reference)["status"]
        assert status == ("confirmed" if boundary.startswith("after") else "preview")
    assert not rows(owner)
    result = ok(root, "plan-confirm", reference=reference, decide=yes)
    assert len(calls) == (6 if boundary == "before_preview" else 3)
    assert rows(owner) == [result["record"]] and result["execution_id"] == view["execution_id"]


def test_wrong_workspace_missing_evidence_and_legacy_separation(proposed, monkeypatch):
    root, owner, _, _, reference = proposed
    other = root.parent / "other"
    other.mkdir(mode=0o700)
    _init(other)
    _prompt(other, "prepare-recovery")
    cli(other, "plan-confirm", {**V1, "reference": reference}, direct=True, error="operation_unavailable")
    assert "data" not in LocalWorkflows(other, owner._workspace_id).call("plan-list", V1)
    with monkeypatch.context() as patch:
        patch.setattr(workflow_service, "evidence_parent", lambda *_: (_ for _ in ()).throw(ValueError()))
        assert "data" not in app(root, "plan-confirm", reference=reference, decide=yes)
    assert not rows(owner)
    cli(root, "trigger-create", {"name": "Start", "fields": {"x": {"type": "Number"}}})
    legacy = cli(root, "save", {"name": "Melt", "trigger_target": "Start",
                                "steps": [{"target": "Double", "links": {"x": "x"}}]})
    assert cli(root, "show", {"target": legacy["id"]}) == legacy
    assert ok(root, "plan-show", **PLAN)["id"] == "flow.melt"
    assert "data" not in app(root, "plan-show", id=legacy["id"], revision=1)
    assert "data" not in app(root, "plan-confirm", reference=reference, decide=yes)
    assert not rows(owner)
