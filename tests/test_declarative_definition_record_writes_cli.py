"""D2d.4 CLI acceptance in isolated synthetic VM workspaces, one process per command."""

import json
import os
import re
import select
import signal
import subprocess
import sys

import pytest

from cerebro.application.definitions import record_recovery
from cerebro.application.definitions.record_host import RecordHost
from cerebro.core import profiles, workspaces
from cerebro.recovery_storage import RecoveryStorage
from test_declarative_definition_records_cli import SETUP, _evidence, _grant, _prepare, _records, _unavailable
from test_declarative_definition_rights_cli import TRANSPORT
from test_declarative_definitions_cli import (
    APIARY, CARS, ENTRY, FIXTURES, _deny, _ok, _prompt, _run, _state, workspace as workspace,
)
from test_declarative_record_recovery import _restore, _restore_selection


ALL = SETUP | {"record.update"}
WRITE = {"definition.read", "definition.use", "effect.write"}
RETURN_RECORD = WRITE | {"effect.read", "record.read"}
CREATE = ("create", CARS, "--revision", "2", "--request-id", "car-1", "--fields", '{"model":"Private","mileage":0}')


def _update(ref, fields='{"mileage":5}', *, revision="2", version="1", request="update-1"):
    return ("update", ref, "--revision", revision, "--version", version, "--request-id", request, "--fields", fields)


def _delete(ref, *, revision="2", version="1", request="trash-1"):
    return ("delete", ref, "--revision", revision, "--version", version, "--request-id", request)


@pytest.fixture
def cars(workspace):
    root, identity = workspace
    host = RecordHost(identity)
    _grant(host, CARS, ALL)
    for name in ("cars-r1.json", "cars-r2.json"):
        _prompt(root, "activate", FIXTURES / name)
    return host


def _trash(workspace, args, *, during=None, error=None, interrupt=False):
    root, identity = workspace
    command = [sys.executable, "-c", ENTRY, "definitions", "records", *args, "--json"]
    with subprocess.Popen(command, cwd=root, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, text=True) as child:
        try:
            assert select.select([child.stderr], [], [], 90)[0], "Missing live Trash prompt"
            prompt = json.loads(child.stderr.readline())
            assert prompt["status"] == "confirmation_required" and prompt["action"] == "record.delete"
            assert prompt["workspace"] == {"root": str(root), "profile_id": identity}
            assert prompt["changes"] == {
                "module_id": args[1].partition(":")[0], "reference": args[1], "destination": "Trash",
                "revision": int(args[3]), "version": int(args[5]), "request_id": args[7],
            }
            assert set(prompt) == {"status", "message", "action", "workspace", "changes", "response"}
            assert "Private" not in json.dumps(prompt)
            if during:
                during()
            if interrupt:
                child.send_signal(signal.SIGINT)
                child.wait(timeout=90)
            stdout, stderr = child.communicate(None if interrupt else prompt["response"] + "\n", timeout=90)
        finally:
            if child.poll() is None:
                child.kill()
    assert "Private" not in stdout + stderr
    if error:
        assert child.returncode == 1 and not stdout and json.loads(stderr)["code"] == error, (stdout, stderr)
    elif interrupt:
        assert child.returncode == 1 and not stderr and json.loads(stdout)["status"] == "cancelled"
    else:
        assert child.returncode == 0 and not stderr, (stdout, stderr)
        assert json.loads(stdout) == {
            "status": "success", "operation": "definitions.records.delete",
            "data": {"module_id": args[1].partition(":")[0], "revision": int(args[3]), "request_id": args[7],
                     "reference": args[1], "expected_version": int(args[5]), "destination": "Trash", "deleted": True},
        }
    return prompt["response"]


def _successor(identity, prior):
    current = _state(identity)
    assert len(current) == len(prior) + 1 and current[1:] == prior
    with RecoveryStorage().workspace(identity) as catalog:
        pending, completed = catalog._operation_records()
        assert pending == completed and current[0]["manifest"]["generation_id"] == completed.generation_id
    return current


def test_help_registration_local_owner_and_no_defaults(workspace, tmp_path, monkeypatch):
    root, identity = workspace
    monkeypatch.setenv("COLUMNS", "120")
    before = _evidence(workspace)
    ref = CARS + ":" + "a" * 32
    group = _run(tmp_path, "definitions", "records", "--help", human=True)
    assert group.returncode == 0 and "Trash" in group.stdout
    for args in (CREATE, _update(ref), _delete(ref)):
        assert args[0] in group.stdout
        help_result = _run(tmp_path, "definitions", "records", args[0], "--help", human=True)
        assert help_result.returncode == 0
        for flag in ("--request-id", "--revision", "--json"):
            assert flag in help_result.stdout
        assert ("--version" in help_result.stdout) == (args[0] != "create")
        assert ("--fields" in help_result.stdout) == (args[0] != "delete")
        if args[0] != "delete":
            assert "record.read" in help_result.stdout and "effect.read" in help_result.stdout
        _deny(tmp_path, "workspace_not_registered", "records", *args)
        _unavailable(root, *args)
        denied = _run(root, "definitions", "records", *args, entry=TRANSPORT)
        assert denied.returncode == 1 and not denied.stdout
        assert json.loads(denied.stderr)["code"] == "not_authorized"
    assert not (tmp_path / ".cerebro").exists()
    assert RecordHost(identity).rights(CARS) == (0, frozenset())
    assert _evidence(workspace) == before

    source = root / "draft.json"
    _ok(root, "draft", "user.vozila", source)
    _prepare(workspace, "user.vozila", source, [])
    _grant(RecordHost(identity), "user.vozila", ALL)
    row = _records(root, "create", "user.vozila", "--fields", '{"label":"Private"}',
                   "--revision", "1", "--request-id", "draft")["record"]
    before = _evidence(workspace)
    _unavailable(root, *_update(row["reference"], '{"label":"Other"}', revision="1"))
    _unavailable(root, *_delete(row["reference"], revision="1"))
    assert _evidence(workspace) == before


def test_protected_versions_replay_conflicts_and_trash_visibility(workspace, cars):
    root, identity = workspace
    before = _state(identity)
    data = _records(root, *CREATE)
    assert data["request_id"] == "car-1" and data["revision"] == 2 and data["module_id"] == CARS
    car = data["record"]
    ref = car["reference"]
    assert ref == f'{CARS}:{car["ref"]["record_id"]}' and car["version"] == 1
    assert car["fields"] == {"model": "Private", "mileage": 0}
    after_create = _successor(identity, before)
    assert _records(root, *CREATE) == data
    _deny(root, "request_conflict", "records", *CREATE[:-1], '{"model":"Other"}')
    _deny(root, "request_conflict", "records", *_update(ref, request="car-1"))
    assert _state(identity) == after_create
    assert _records(root, "search", CARS, "Private")["items"] == [car]

    changed = _records(root, *_update(ref))
    current = changed["record"]
    assert current["version"] == 2 and current["reference"] == ref
    assert current["fields"] == {"model": "Private", "mileage": 5}
    assert current["created_at"] == car["created_at"] and current["entity_ref"] == car["entity_ref"]
    after_update = _successor(identity, after_create)
    assert _records(root, *_update(ref)) == changed
    assert _records(root, "read", ref)["record"] == current
    _deny(root, "request_conflict", "records", *_update(ref, '{"mileage":6}'))
    for args in (CREATE, _update(ref, request="stale")):
        assert "Private" not in _deny(root, "record_revision_conflict", "records", *args)
    _trash(workspace, _delete(ref), error="record_revision_conflict")
    _trash(workspace, _delete(ref, version="2", request="car-1"), error="request_conflict")
    assert _state(identity) == after_update

    delete = _delete(ref, version="2")
    first = _trash(workspace, delete)
    after_delete = _successor(identity, after_update)
    assert _trash(workspace, delete) != first
    _trash(workspace, _delete(ref), error="request_conflict")
    _trash(workspace, _delete(ref, version="2", request="again"), error="record_not_found")
    for args in (("read", ref), CREATE, _update(ref)):
        assert "Private" not in _deny(root, "record_not_found", "records", *args)
    assert _records(root, "list", CARS)["items"] == _records(root, "search", CARS, "Private")["items"] == []
    assert _state(identity) == after_delete


def test_typed_patch_null_and_module_isolation(workspace, cars):
    root, identity = workspace
    _prepare(workspace, APIARY, FIXTURES / "apiary.json", [])
    _grant(cars, APIARY, ALL)
    vehicle = _records(root, *CREATE)["record"]
    values = {"label": "Košnica A", "inspection": "2026-12-21", "occupied": False}
    create = ("create", APIARY, "--revision", "1", "--request-id", "car-1", "--fields")
    hive = _records(root, *create, json.dumps(values))["record"]
    assert hive["fields"] == values
    ref = hive["reference"]
    patch = _update(ref, '{"occupied":true,"honey_kg":2.5}', revision="1")
    changed = _records(root, *patch)["record"]
    assert changed["fields"] == {**values, "occupied": True, "honey_kg": 2.5}
    cleared = _update(ref, '{"honey_kg":null}', revision="1", version="2", request="clear")
    assert _records(root, *cleared)["record"]["fields"] == {**values, "occupied": True, "honey_kg": None}
    assert _records(root, "read", ref)["record"]["version"] == 3
    assert _records(root, "read", vehicle["reference"])["record"] == vehicle
    before = _evidence(workspace)
    _unavailable(root, *_delete(ref, revision="1", version="3"))
    wrong = f'{CARS}:{hive["ref"]["record_id"]}'
    _deny(root, "record_not_found", "records", *_update(wrong))
    _trash(workspace, _delete(wrong), error="record_not_found")
    for fields in ('{}', '{"inspection":"2026-02-29"}', '{"occupied":1}', '{"occupied":"true"}',
                   '{"label":null}', '{"honey_kg":"2.5"}', '{"missing":false}', '{"honey_kg":true}',
                   '{"honey_kg":NaN}', '{"honey_kg":1e999}', '{"honey_kg":1e-999}'):
        invalid = _update(ref, fields, revision="1", version="3", request="invalid-patch")
        _deny(root, "invalid_arguments", "records", *invalid)
    _deny(root, "invalid_arguments", "records", *create, '{"label":"Košnica"}')
    assert _evidence(workspace) == before

    for module in (CARS, APIARY):
        _grant(cars, module, ALL | {"graph.sync", "graph.link"})
        cars.sync_graph(module)
    edge = cars.link_graph(CARS, vehicle["entity_ref"], hive["entity_ref"], "RELATED_TO")
    hive_uid = cars.resolve_graph(APIARY, hive["entity_ref"])["node_uid"]
    _records(root, *_update(vehicle["reference"]))
    cars.sync_graph(CARS)
    link, = RecordHost(identity).traverse_graph(APIARY, hive_uid)["relationships"]
    assert link["relationship_uid"] == edge["relationship_uid"]
    _trash(workspace, _delete(vehicle["reference"], version="2"))
    assert RecordHost(identity).traverse_graph(APIARY, hive_uid)["relationships"] == []
    assert _records(root, "read", ref)["record"]["version"] == 3


def test_active_revision_is_distinct_from_last_saved_revision(workspace):
    root, identity = workspace
    _grant(RecordHost(identity), CARS, ALL)
    _prompt(root, "activate", FIXTURES / "cars-r1.json")
    create = ("create", CARS, "--revision", "1", "--request-id", "first", "--fields", '{"model":"Private"}')
    ref = _records(root, *create)["record"]["reference"]
    _prompt(root, "activate", FIXTURES / "cars-r2.json")
    reopened = _records(root, "read", ref)
    assert reopened["revision"] == 2 and reopened["record"]["definition_revision"] == 1
    assert "Private" not in _deny(root, "definition_revision_conflict", "records", *create)
    result = _run(root, "--json", "definitions", "records", *_update(ref), human=True)
    assert result.returncode == 0, result.stderr
    row = json.loads(result.stdout)["data"]["record"]
    assert row["definition_revision"] == row["version"] == 2 and row["fields"]["model"] == "Private"


def test_strict_inputs_and_definition_revision(workspace, cars):
    root, _ = workspace
    ref = _records(root, *CREATE)["record"]["reference"]
    before = _evidence(workspace)
    for fields in ("", "{", "null", "[]", '"model"', '{}', '{"model":"Private","model":"B"}',
                   r'{"model":"Private","\u006dodel":"B"}', '{"model":"A","mileage":true}',
                   '{"model":"A","mileage":1.5}', '{"model":"A","mileage":9223372036854775808}',
                   r'{"model":"\u0000"}', r'{"model":"\ud800"}', '{"model":{"x":1,"x":2}}'):
        assert "Private" not in _deny(root, "invalid_arguments", "records", *CREATE[:-1], fields)
    for invalid in (CARS, CARS + ":", ref[:-1], ref + ":extra", ref + " ", CARS + ":bad/id"):
        for args in (_update(invalid), _delete(invalid)):
            _deny(root, "invalid_arguments", "records", *args)
    _unavailable(root, "create", "demo.car", *CREATE[2:])
    for args in (CREATE, _update(ref), _delete(ref)):
        _deny(root, "definition_revision_conflict", "records", *args[:3], "1", *args[4:])
        for flag in ("--request-id", "--revision", "--version", "--fields"):
            if flag in args:
                index = args.index(flag)
                _deny(root, "invalid_arguments", "records", *args[:index], *args[index + 2:])
                _deny(root, "invalid_arguments", "records", *args, flag, args[index + 1])
    for value in ("", "a b", "a/b", "x" * 129):
        _deny(root, "invalid_arguments", "records", *_delete(ref, request=value))
    for version in ("0", "-1", "1.5", str(2**63)):
        _deny(root, "invalid_arguments", "records", *_delete(ref, version=version))
    for flag in ("--yes", "-y", "--force", "--hard"):
        _deny(root, "invalid_arguments", "records", *_delete(ref), flag)
    assert _evidence(workspace) == before


def test_current_rights_required_even_for_replay_and_after_disable(workspace, cars):
    root, identity = workspace
    _grant(cars, CARS, RETURN_RECORD | {"record.create"})
    ref = _records(root, *CREATE)["record"]["reference"]
    _grant(cars, CARS, RETURN_RECORD | {"record.update"})
    update = _update(ref)
    assert _records(root, *update)["record"]["version"] == 2
    delete = _delete(ref, version="2")
    before = _state(identity)
    for args, required in ((CREATE, RETURN_RECORD | {"record.create"}), (update, RETURN_RECORD | {"record.update"}),
                           (delete, WRITE | {"record.delete"})):
        for missing in sorted(required):
            _grant(cars, CARS, required - {missing})
            _unavailable(root, *args)
    _grant(cars, CARS, set())
    for args in (CREATE, update, delete):
        _unavailable(root, *args)
    assert _state(identity) == before
    _grant(cars, CARS, ALL)
    _prompt(root, "disable", CARS, "2")
    frozen = _evidence(workspace)
    for args in (CREATE, update, delete):
        _unavailable(root, *args)
    assert _evidence(workspace) == frozen
    _prompt(root, "enable", CARS, "2")
    assert _records(root, *update)["record"]["reference"] == ref
    _grant(cars, CARS, WRITE | {"record.delete"})
    _unavailable(root, "read", ref)
    _trash(workspace, delete)
    _grant(cars, CARS, ALL - {"record.delete"})
    _unavailable(root, *delete)


def test_cancel_interrupt_old_response_and_changed_state(workspace, cars):
    root, identity = workspace
    ref = _records(root, *CREATE)["record"]["reference"]
    delete = _delete(ref)
    before = _evidence(workspace)
    old = _trash(workspace, delete, interrupt=True)
    for answer in ("", "\n", "yes\n", "no\n", old + "\n"):
        result = _run(root, "definitions", "records", *delete, stdin=answer)
        assert result.returncode == 1 and json.loads(result.stdout)["status"] == "cancelled"
        assert json.loads(result.stderr)["response"] != old
    assert _evidence(workspace) == before

    def revoke_and_restore():
        _grant(cars, CARS, set())
        _grant(cars, CARS, ALL)

    _trash(workspace, delete, during=revoke_and_restore, error="confirmation_required")
    _trash(workspace, delete, during=lambda: _grant(cars, CARS, ALL - {"record.delete"}),
           error="confirmation_required")
    assert _state(identity) == before[0]
    _grant(cars, CARS, ALL)
    _trash(workspace, delete, during=lambda: _prompt(root, "disable", CARS, "2"), error="confirmation_required")
    _unavailable(root, *delete)
    _prompt(root, "enable", CARS, "2")
    _trash(workspace, delete, during=lambda: _records(root, *_update(ref)), error="confirmation_required")
    assert _records(root, "read", ref)["record"]["version"] == 2


def test_workspace_selection_and_reused_id_are_local(workspace, cars, tmp_path):
    root, _ = workspace
    car = _records(root, *CREATE)["record"]
    before = _evidence(workspace)
    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    workspaces.register("Other", other)
    identity = profiles.require_registration(other)["profile_id"]
    record_recovery._initialize_record_checkpoint(RecoveryStorage(), identity, approved=True)
    _grant(RecordHost(identity), CARS, ALL)
    for name in ("cars-r1.json", "cars-r2.json"):
        _prompt(other, "activate", FIXTURES / name)
    create = (*CREATE[:-1], '{"model":"Other"}')
    for flag, value in (("--workspace", "Other"), ("-w", identity), ("-d", other)):
        result = _run(root, flag, value, "definitions", "records", *create)
        assert result.returncode == 0 and "Private" not in result.stdout
        row = json.loads(result.stdout)["data"]["record"]
        assert row["reference"] != car["reference"] and row["fields"] == {"model": "Other"}
    assert _records(other, "list", CARS)["items"] == [row]
    _deny(other, "record_not_found", "records", *_update(car["reference"]))
    _trash((other, identity), _delete(car["reference"]), error="record_not_found")
    assert _evidence(workspace) == before


def test_guide_commands_human_and_json(workspace, tmp_path, monkeypatch):
    root, identity = workspace
    monkeypatch.setenv("COLUMNS", "120")
    module = "user.garaza"
    source = root / "garaza.json"
    _ok(root, "draft", module, source)
    draft = json.loads(source.read_bytes())
    draft["fields"]["boja"] = {"type": "string", "required": False, "nullable": True}
    for operation in ("record.update", "record.delete"):
        draft["operations"].append({"id": operation, "contract_version": 1})
    source.write_text(json.dumps(draft), encoding="utf-8")
    _ok(root, "validate", source)
    _prompt(root, "rights", "replace", module, "0", "definition.read", "definition.edit",
            "definition.activate", "effect.read", "effect.write")
    _prompt(root, "activate", source)
    _prompt(root, "rights", "replace", module, "1", "definition.read", "definition.use", "effect.read",
            "effect.write", "record.read", "record.create", "record.update")
    create = ("create", module, "--revision", "1", "--request-id", "garaza-01",
              "--fields", '{"label":"Kombi","boja":"bela"}')
    human = _run(root, "definitions", "records", *create, human=True)
    assert human.returncode == 0 and "Version: 1" in human.stdout and "garaza-01" in human.stdout
    ref, = [line.removeprefix("Reference: ") for line in human.stdout.splitlines() if line.startswith("Reference: ")]
    assert _records(root, "read", ref)["record"]["fields"] == {"label": "Kombi", "boja": "bela"}
    update = _update(ref, '{"boja":null}', revision="1", request="garaza-02")
    source_call = subprocess.run(
        [sys.executable, "-m", "cerebro", "-d", root, "definitions", "records", *update, "--json"],
        cwd=tmp_path, text=True, capture_output=True, timeout=90,
    )
    assert source_call.returncode == 0, source_call.stderr
    changed = json.loads(source_call.stdout)["data"]["record"]
    assert changed["fields"] == {"label": "Kombi", "boja": None} and changed["version"] == 2
    human = _run(root, "definitions", "records", *update, human=True)
    assert human.returncode == 0 and ref in human.stdout and "Version: 2" in human.stdout and "Kombi" in human.stdout
    delete = _delete(ref, revision="1", version="2", request="garaza-03")
    _unavailable(root, *delete)
    _prompt(root, "rights", "replace", module, "2", "definition.read", "definition.use", "effect.write",
            "record.delete")
    human = _run(root, "definitions", "records", *delete, human=True)
    assert human.returncode == 1 and "cancelled" in human.stdout
    for word in (identity, ref, "Trash", "Revision: 1", "Version: 2", "garaza-03"):
        assert word in human.stderr
    assert "Kombi" not in human.stderr
    _trash(workspace, delete)
    before = _state(identity)
    command = [sys.executable, "-c", ENTRY, "definitions", "records", *delete]
    with subprocess.Popen(command, cwd=root, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE) as child:
        try:
            preview = b""
            while not (match := re.search(rb"Response: (RECORD\.DELETE [0-9a-f]{12})", preview)):
                assert select.select([child.stderr], [], [], 90)[0], preview
                chunk = os.read(child.stderr.fileno(), 4096)
                assert chunk, preview
                preview += chunk
            assert ref.encode() in preview and b"Trash" in preview and b"Kombi" not in preview
            stdout, stderr = child.communicate(match[1] + b"\n", timeout=90)
        finally:
            if child.poll() is None:
                child.kill()
    assert child.returncode == 0 and ref.encode() in stdout and b"Moved version 2 to Trash." in stdout
    assert b"Kombi" not in stdout + stderr and _state(identity) == before
    _prompt(root, "rights", "replace", module, "3", "definition.read", "definition.use", "effect.read", "record.read")
    _deny(root, "record_not_found", "records", "read", ref)


def test_interrupted_protection_and_lost_response_never_duplicate(workspace, cars):
    root, identity = workspace
    before = _state(identity)
    interrupt = """
from cerebro.application.definitions.record_host import RecordHost
from cerebro.workspace_recovery import RecoveryError
def interrupt(publication, finish, result):
    raise RecoveryError("Private simulated interruption before capture")
RecordHost._finish = staticmethod(interrupt)
"""
    result = _run(root, "definitions", "records", *CREATE, entry=interrupt + ENTRY)
    assert result.returncode == 1 and not result.stdout and "Private" not in result.stderr
    assert json.loads(result.stderr)["code"] == "operation_failed"
    with RecoveryStorage().workspace(identity) as catalog:
        assert catalog.pending() is not None
    _deny(root, "invalid_declarative_publication", "records", *CREATE)
    record_recovery._complete_record_publication(RecoveryStorage(), identity)
    after = _successor(identity, before)
    row = _records(root, *CREATE)["record"]
    assert _records(root, "list", CARS)["items"] == [row] and _state(identity) == after
    lose_reply = """
import os
from cerebro.application.definitions.record_host import RecordHost
original = RecordHost.call
def lose_reply(*args, **kwargs):
    original(*args, **kwargs)
    os._exit(71)
RecordHost.call = lose_reply
"""
    update = _update(row["reference"])
    result = _run(root, "definitions", "records", *update, entry=lose_reply + ENTRY)
    assert result.returncode == 71 and not result.stdout
    protected = _successor(identity, after)
    assert _records(root, *update)["record"]["version"] == 2
    assert _state(identity) == protected


def test_restore_fences_discarded_requests(workspace, cars, tmp_path):
    root, identity = workspace
    row = _records(root, *CREATE)["record"]
    selected = _state(identity)[0]["manifest"]["generation_id"]
    update = _update(row["reference"])
    _records(root, *update)
    current = _state(identity)[0]["manifest"]["generation_id"]
    registered = root, identity, RecoveryStorage()
    selection = _restore_selection(registered, selected, current)
    root.rename(tmp_path / "preserved-synthetic-workspace")
    assert _restore(registered, selection)["status"] == "restored"
    before = _evidence(workspace)
    assert _records(root, *CREATE)["record"] == row
    for fields in ('{"mileage":5}', '{"mileage":6}'):
        _deny(root, "request_conflict", "records", *update[:-1], fields)
    assert _records(root, "read", row["reference"])["record"] == row
    assert _evidence(workspace) == before
