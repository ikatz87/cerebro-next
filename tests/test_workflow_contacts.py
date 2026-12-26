"""E4.3 source acceptance. Run only with fresh synthetic fixtures in the private VM lab."""

import json
from pathlib import Path

import pytest
from cli_terminal import terminal_run

from cerebro.application import operations, workflow_service
from cerebro.application.definitions import record_host, workflow_host
from cerebro.application.execution import registry
from cerebro.application.operations import ContractAccess, Effect
from cerebro.application.workflow_service import LocalWorkflows
from cerebro.core import definition_cli_actions, definitions_cli
from cerebro.core.access import invocation_scope
from cerebro.module_sdk import ModuleError
from cerebro.modules import contacts
from cerebro.modules.workflows import service
from cerebro.mutation import _fingerprint
from cerebro.recovery_storage import RecoveryStorage
from test_declarative_definition_rights_cli import TRANSPORT, _change, _grant
from test_declarative_definitions_cli import ROOT, _deny, _empty_workspace, _init, _ok, _prompt, _run, _state
from test_workflow_cli import V1, app, cli, link, ok, save_and_approve


CONTACTS = "builtin.contacts"
READ = {"definition.read", "effect.read", "record.list"}
RIGHTS = READ | {"record.history"}
PLAN = {"id": "flow.contacts", "revision": 1}
LIST = {"module": CONTACTS, "revision": 1, "operation": "record.list", "version": 1}
COUNT = {"operation": "count", "version": 1}


def definition():
    return {
        **PLAN, "name": "Active contacts",
        "trigger": {"kind": "manual", "fields": {"size": {"type": "integer"}}},
        "steps": [{"id": "rows", **LIST}, {"id": "total", **COUNT}],
        "links": [link("trigger", "size", "rows", "limit"), link("rows", "items", "total", "items")],
        "outputs": {"active": {"source": "total", "port": "count"}},
    }


def run(key, size=5):
    return {**V1, **PLAN, "request_id": key, "inputs": {"size": size}}


def public(root, *args, answer=None):
    if answer is None:
        response = _run(root, *args)
    else:
        response, prompt = terminal_run(root, *args, "--json", answer=answer)
        assert "contacts" in prompt.lower()
        assert_no_contact_data(prompt)
    assert response.returncode == 0, response.stderr
    data = json.loads(response.stdout)
    assert data["status"] == "success"
    return data


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    for module in (record_host, workflow_host, operations, workflow_service, definition_cli_actions, definitions_cli):
        assert Path(module.__file__).resolve() == ROOT / (module.__name__.replace(".", "/") + ".py")
    root = _empty_workspace(tmp_path, monkeypatch)
    scratch = tmp_path / "tmp"
    scratch.mkdir(mode=0o700)
    monkeypatch.setenv("TMPDIR", str(scratch))
    identity = _init(root)
    _prompt(root, "prepare-recovery")
    return root, identity


def selections(data):
    return [item["selection"] for item in data["operations"] if item["selection"].get("module") == CONTACTS]


def assert_no_contact_data(value):
    text = json.dumps(value)
    assert all(marker not in text for marker in ("PrivatePerson", "PrivateNote", "contacts:contact:", "entity_ref"))


def denied(root, command, request):
    error = cli(root, command, request, error="operation_unavailable")
    assert not {"data", "result", "active", "count", "reference", "execution_id"} & error.keys()
    response = LocalWorkflows.select(directory=root).call(command, request)
    assert response == {"status": "rejected", "error": {
        **V1, "code": "operation_unavailable", "message": error["message"],
    }}
    assert_no_contact_data(error)
    assert "10" not in json.dumps(error) and "11" not in json.dumps(error)


def test_contacts_count_public_cli_and_json_history(workspace, monkeypatch):
    root, identity = workspace
    created = public(root, "notes", "create", "--title", "Control", "--content", "Unrelated")["data"]
    assert created["title"] == "Control" and created["content_preview"] == "Unrelated"
    assert created["content_truncated"] is False and "content" not in created
    control_before = public(root, "notes", "get", created["id"])["data"]
    shared = {key: value for key, value in created.items() if key not in {"content_preview", "content_truncated"}}
    assert control_before == {**shared, "content": "Unrelated"}
    client = LocalWorkflows.select(directory=root)
    assert selections(cli(root, "plan-operations", V1)) == []
    check = {**V1, "definition": definition()}
    denied(root, "plan-check", check)
    _change(workspace, CONTACTS, 0, RIGHTS)
    choices = cli(root, "plan-operations", V1)
    assert choices == ok(root, "plan-operations") and selections(choices) == [LIST]
    source, = [item for item in choices["operations"] if item["selection"] == LIST]
    assert source["effect"] == "read" and set(source["inputs"]) == {"limit", "offset"}
    assert source["constraints"] == {"limit": {"minimum": 1, "maximum": 100}, "offset": {"const": 0}}
    assert COUNT in [item["selection"] for item in choices["operations"]]
    checked = cli(root, "plan-check", check)
    assert checked == ok(root, "plan-check", definition=definition())
    assert checked["structurally_valid"] and not checked["saved"]
    saved = cli(root, "plan-save", check)
    assert saved["fingerprint"] == checked["fingerprint"]
    cli(root, "plan-run", run("empty"), error="approval_required")
    approval = {**V1, **PLAN, "fingerprint": saved["fingerprint"]}
    cli(root, "plan-approve", approval, error="confirmation_required")
    assert cli(root, "plan-approve", approval, direct=True)["approved"]
    assert cli(root, "plan-run", run("empty"))["result"] == {"active": 0}

    for number in range(1, 11):
        public(root, "contacts", "create", "--name", f"PrivatePerson{number}", "--notes", "PrivateNote")
    first = cli(root, "plan-run", run("first"))
    assert first["result"] == {"active": 10}
    public(root, "contacts", "create", "--name", "PrivatePerson11", "--notes", "PrivateNote")
    before = public(root, "contacts", "list", "full")["contacts"]
    assert len(before) == 11
    second = cli(root, "plan-run", run("second"))
    assert second["result"] == {"active": 11}
    assert first["execution_id"] != second["execution_id"] and first["reference"] != second["reference"]
    assert ok(root, "plan-show", **PLAN)["fingerprint"] == saved["fingerprint"]
    for result in (first, second):
        assert result["workspace"] == identity and not result["written"] and "effect" not in result
        assert all(step["intermediate_output"] == "unavailable" for step in result["steps"])
        stored = service.plan_run(root, reference=result["reference"])
        assert stored["result"] == result["result"] and not {"inputs", "items", "fields"} & stored.keys()
        assert_no_contact_data([result, stored])

    pages = []
    original = contacts.page_contacts

    def observe(root, **options):
        pages.append(options)
        return original(root, **options)

    monkeypatch.setattr(contacts, "page_contacts", observe)
    assert client.call("plan-run", json.loads(json.dumps(run("client"))))["data"]["result"] == {"active": 11}
    assert pages == [{"limit": 5, "offset": offset} for offset in (0, 5, 10)]
    pages.clear()
    for key, result in (("first", first), ("second", second)):
        lookup = {**V1, "reference": result["reference"]}
        assert cli(root, "plan-outcome", lookup) == cli(root, "plan-run", run(key)) == result
        assert client.call("plan-outcome", lookup) == client.call("plan-run", run(key)) == {
            "status": "ok", "data": result,
        }
    cli(root, "plan-run", run("first", 6), error="request_conflict")
    assert not pages
    _change(workspace, CONTACTS, 1, READ)
    denied(root, "plan-run", run("first"))
    denied(root, "plan-outcome", {**V1, "reference": second["reference"]})
    assert selections(ok(root, "plan-operations")) == [LIST]
    prompt = _change(workspace, CONTACTS, 2, set())
    assert "Workflow loses contact counts" in prompt and "Contacts remain unchanged" in prompt
    assert_no_contact_data(prompt)
    assert _ok(root, "rights", "show", CONTACTS) == _grant(CONTACTS, 3, set())
    assert not selections(cli(root, "plan-operations", V1))
    assert not ok(root, "plan-list")["items"]
    denied(root, "plan-run", run("new"))
    for key, result in (("first", first), ("second", second)):
        lookup = {**V1, "reference": result["reference"]}
        denied(root, "plan-run", run(key))
        denied(root, "plan-outcome", lookup)
        assert client.call("plan-outcome", lookup)["status"] == "rejected"
    assert not pages and service.plan_run(root, request_id="new") is None
    assert public(root, "contacts", "list", "full")["contacts"] == before
    assert public(root, "notes", "get", created["id"])["data"] == control_before


def test_manual_approval_is_exact_and_never_inherited(workspace):
    root, _ = workspace
    _change(workspace, CONTACTS, 0, RIGHTS)
    saved = cli(root, "plan-save", {**V1, "definition": definition()}, direct=True)
    assert saved["approved"] is False
    approval = {**V1, **PLAN, "fingerprint": saved["fingerprint"]}
    cli(root, "plan-approve", {**approval, "fingerprint": "0" * 64}, direct=True, error="operation_unavailable")
    cli(root, "plan-run", run("early"), direct=True, error="approval_required")
    assert cli(root, "plan-approve", approval, direct=True)["approved"]
    old = cli(root, "plan-run", run("approved"), direct=True)
    cli(root, "plan-revoke", {**V1, **PLAN}, error="confirmation_required")
    assert cli(root, "plan-revoke", {**V1, **PLAN}, direct=True)["approved"] is False
    cli(root, "plan-run", run("late"), error="approval_required")
    cli(root, "plan-outcome", {**V1, "reference": old["reference"]}, error="operation_unavailable")
    assert cli(root, "plan-approve", approval, direct=True)["approved"]
    assert cli(root, "plan-outcome", {**V1, "reference": old["reference"]}, direct=True) == old
    updated = {**definition(), "revision": 2, "name": "New contacts count"}
    new = cli(root, "plan-save", {**V1, "definition": updated}, direct=True)
    assert not new["approved"] and new["fingerprint"] != saved["fingerprint"]
    cli(root, "plan-approve", approval, direct=True, error="operation_unavailable")
    cli(root, "plan-run", {**run("revised"), "revision": 2}, error="approval_required")


def test_contacts_live_rights_workspace_and_availability(workspace):
    root, identity = workspace
    _change(workspace, CONTACTS, 0, READ)
    save_and_approve(root, definition())
    result = cli(root, "plan-run", run("initial"))
    assert result["actions"] == [] and result["result"] == {"active": 0}
    lookup = {**V1, "reference": result["reference"]}
    denied(root, "plan-run", run("initial"))
    denied(root, "plan-outcome", lookup)
    for revision, missing in enumerate(sorted(READ), 1):
        _change(workspace, CONTACTS, revision, RIGHTS - {missing})
        assert not selections(ok(root, "plan-operations"))
        denied(root, "plan-run", run("blocked"))
        denied(root, "plan-outcome", lookup)
    _change(workspace, CONTACTS, 4, RIGHTS)
    assert cli(root, "plan-outcome", lookup)["result"] == result["result"]
    public(root, "modules", "disable", "contacts", answer="yes")
    assert not selections(ok(root, "plan-operations"))
    denied(root, "plan-run", run("blocked"))
    denied(root, "plan-run", run("initial"))
    denied(root, "plan-outcome", lookup)
    public(root, "modules", "enable", "contacts", answer="yes")
    assert cli(root, "plan-outcome", lookup)["execution_id"] == result["execution_id"]
    other = root.parent / "other"
    other.mkdir(mode=0o700)
    other_id = _init(other)
    _prompt(other, "prepare-recovery")
    assert other_id != identity and not selections(ok(other, "plan-operations"))
    _change((other, other_id), CONTACTS, 0, RIGHTS)
    denied(other, "plan-run", run("initial"))
    denied(other, "plan-outcome", lookup)
    assert LocalWorkflows(other, identity).call("plan-outcome", lookup)["status"] == "rejected"
    client = LocalWorkflows.select(directory=root)
    with invocation_scope(None, frozenset(Effect)):
        assert client.call("plan-run", run("transport"))["error"]["code"] == "not_authorized"
        assert client.call("plan-outcome", lookup)["error"]["code"] == "not_authorized"


def test_contacts_rights_are_exact_and_rejections_preserve_state(workspace):
    root, identity = workspace
    host = record_host.RecordHost(identity)
    policy = RecoveryStorage().root / identity / "record-policy.json"
    empty = root.parent / "unregistered"
    empty.mkdir(mode=0o700)
    help_text = _run(empty, "definitions", "rights", "--help", human=True)
    assert help_text.returncode == 0 and CONTACTS in help_text.stdout
    assert all(right in help_text.stdout for right in RIGHTS)
    _deny(empty, "workspace_not_registered", "rights", "show", CONTACTS)
    with pytest.raises(ModuleError):
        LocalWorkflows.select(directory=empty)
    assert not list(empty.iterdir())
    assert _ok(root, "rights", "show", CONTACTS) == _grant(CONTACTS, 0, set())
    cancelled = _run(root, "definitions", "rights", "replace", CONTACTS, "0", "record.list", stdin="yes\n")
    assert cancelled.returncode == 1 and json.loads(cancelled.stdout)["status"] == "cancelled"
    assert not policy.exists()
    _change(workspace, CONTACTS, 0, RIGHTS)
    before = _fingerprint(root), _state(identity), policy.stat().st_ino, policy.read_bytes()
    for right in sorted((record_host._RIGHTS - RIGHTS) | {"*", "record.*", "unknown"}):
        with pytest.raises(ModuleError) as failure:
            host.set_rights(CONTACTS, RIGHTS | {right}, expected_revision=1, approved=True)
        assert failure.value.code == "invalid_arguments"
        evidence = {"revision": 1, "token": "0" * 32, "rights": sorted(RIGHTS | {right})}
        with pytest.raises(ModuleError) as failure:
            record_host._validate_grants({CONTACTS: evidence})
        assert failure.value.code == "invalid_declarative_policy"
    for right in ("record.read", "record.search", "record.create", "effect.write", "definition.use", "module.lifecycle"):
        _deny(root, "invalid_arguments", "rights", "replace", CONTACTS, "1", "record.list", right)
    for module in ("builtin.tasks", "builtin.contacts_list", "builtin.contacts.other", "contacts", "Builtin.contacts"):
        with pytest.raises(ModuleError) as failure:
            record_host._validate_grants({module: {"revision": 1, "token": "0" * 32, "rights": ["record.list"]}})
        assert failure.value.code == "invalid_declarative_policy"
        _deny(root, "invalid_module_identity", "rights", "show", module)
        _deny(root, "invalid_module_identity", "rights", "replace", module, "0", "record.list")
        _deny(root, "invalid_module_identity", "rights", "revoke", module, "0")
    _deny(root, "declarative_policy_conflict", "rights", "revoke", CONTACTS, "0")
    transport = _run(root, "definitions", "rights", "revoke", CONTACTS, "1", entry=TRANSPORT)
    assert transport.returncode == 1 and json.loads(transport.stderr)["code"] == "not_authorized"
    _deny(root, "invalid_module_identity", "draft", CONTACTS, str(root.parent / "forbidden.json"))
    assert not (root.parent / "forbidden.json").exists()
    with pytest.raises(ModuleError):
        host.call(CONTACTS, "record.list", {}, revision=1)
    assert host.rights(CONTACTS) == (1, RIGHTS)
    assert before == (_fingerprint(root), _state(identity), policy.stat().st_ino, policy.read_bytes())


def test_contacts_only_list_to_count_and_safe_errors(workspace, monkeypatch):
    root, _ = workspace
    _change(workspace, CONTACTS, 0, RIGHTS)
    visible, cursor = registry.list_contracts(access=ContractAccess("internal", lambda *_: True), area="contacts")
    assert cursor is None and [item.id for item in visible] == ["record.list"]
    for operation in ("record.read", "record.search", "record.create", "record.update", "record.delete"):
        invalid = definition()
        invalid["steps"][0]["operation"] = operation
        assert app(root, "plan-save", definition=invalid)["status"] == "rejected"
    invalid = definition()
    invalid["outputs"]["active"] = {"source": "rows", "port": "items"}
    assert app(root, "plan-save", definition=invalid)["status"] == "rejected"
    invalid = definition()
    invalid["filters"] = {"rows": {"operator": "eq", "field": "name", "value": "PrivatePerson"}}
    rejected = app(root, "plan-check", definition=invalid)
    assert rejected["error"]["code"] == "invalid_filter"
    assert_no_contact_data(rejected)
    assert not ok(root, "plan-list")["items"]
    save_and_approve(root, definition())
    client = LocalWorkflows.select(directory=root)
    for extra in ({"permissions": sorted(RIGHTS)}, {"approved": True}, {"result": {"active": 11}}):
        assert client.call("plan-run", {**run("forged"), **extra})["status"] == "rejected"
    for inputs in ({"items": ["PrivatePerson"], "size": 5}, {"size": 0}, {"size": 101}, {"size": True}):
        response = client.call("plan-run", {**run("invalid"), "inputs": inputs})
        assert response["status"] == "rejected" and "data" not in response
        assert_no_contact_data(response)

    def broken_reader(*args, **kwargs):
        raise ValueError("PrivatePerson PrivateNote contacts:contact:123")

    monkeypatch.setattr(contacts, "page_contacts", broken_reader)
    error = client.call("plan-run", run("failed"))
    assert error["error"]["code"] == "execution_rejected" and "data" not in error
    assert_no_contact_data(error)
    assert service.plan_run(root, request_id="failed") is None
