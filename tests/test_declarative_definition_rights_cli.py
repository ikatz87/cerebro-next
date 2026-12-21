"""D2d.2 source CLI acceptance in disposable synthetic VM workspaces."""

from hashlib import sha256
import json
import select
import signal
import subprocess
import sys

import pytest

from cerebro.application.definitions import record_recovery
from cerebro.application.definitions.record_host import RecordHost, _RIGHTS
from cerebro.application.definitions.record_pilot import Confirmation
from cerebro.core import profiles, workspaces
from cerebro.recovery_storage import RecoveryStorage
from test_declarative_definitions_cli import (
    CARS, ENTRY, FIXTURES, _deny, _ok, _prompt, _run, _state, workspace as workspace,
)


VEHICLES = "user.vozila"
READ = {"definition.read", "effect.read"}
PREVIEW = READ | {"definition.edit"}
ACTIVATE = PREVIEW | {"definition.activate", "effect.write"}
LIFECYCLE = {"module.lifecycle", "effect.write"}
TRANSPORT = """import sys
from cerebro.next_cli import main
from cerebro.core.access import invocation_scope
with invocation_scope(None, {"read", "write"}):
    main(None, sys.argv[1:])
"""


def _grant(module, revision, rights):
    return {"module_id": module, "rights_revision": revision, "rights": sorted(rights)}


def _change(workspace, module, revision, proposed, *, during=None, error=None):
    root, identity = workspace
    current, old = RecordHost(identity).rights(module)
    assert current == revision
    action = "replace" if proposed else "revoke"
    prompt, data = _prompt(root, "rights", action, module, str(revision), *sorted(proposed),
                           during=during, error=error)
    assert prompt["workspace"] == {"root": str(root), "profile_id": identity}
    assert prompt["changes"] == {
        "module_id": module, "rights_revision": revision,
        "old_rights": sorted(old), "new_rights": sorted(proposed),
        "additions": sorted(proposed - old), "removals": sorted(old - proposed),
    }
    assert set(prompt) == {"status", "message", "workspace", "action", "changes", "response"}
    assert str(RecoveryStorage().root) not in json.dumps(prompt)
    if not error:
        assert data == _grant(module, revision + 1, proposed)
        assert RecordHost(identity).rights(module) == (revision + 1, proposed)
    return prompt


def test_help_read_only_empty_state_and_owner_boundary(workspace, tmp_path):
    root, identity = workspace
    before = _state(identity)
    catalog = RecoveryStorage().root / identity
    entries = set(catalog.iterdir())
    help_result = _run(tmp_path, "definitions", "rights", "--help", human=True)
    assert help_result.returncode == 0
    for name in ("list", "show", "replace", "revoke"):
        assert name in help_result.stdout
    assert _ok(root, "rights", "list") == {"supported_rights": sorted(_RIGHTS)}
    assert _ok(root, "rights", "show", VEHICLES) == _grant(VEHICLES, 0, set())
    human = _run(root, "definitions", "rights", "show", VEHICLES, human=True)
    assert human.returncode == 0 and VEHICLES in human.stdout and "Rights revision: 0" in human.stdout
    assert not human.stdout.startswith("{") and str(catalog) not in human.stdout
    for args in (("list",), ("show", VEHICLES), ("replace", VEHICLES, "0", "effect.read"),
                 ("revoke", VEHICLES, "0")):
        denied = _run(root, "definitions", "rights", *args, entry=TRANSPORT)
        assert denied.returncode == 1 and not denied.stdout
        assert json.loads(denied.stderr)["code"] == "not_authorized"
        _deny(tmp_path, "workspace_not_registered", "rights", *args)
    assert not (tmp_path / ".cerebro").exists()
    assert not (catalog / "record-policy.json").exists() and set(catalog.iterdir()) == entries
    assert _state(identity) == before


def test_missing_catalog_does_not_disclose_or_create_storage(workspace, tmp_path, monkeypatch):
    root, identity = workspace
    home = tmp_path / "different-home"
    home.mkdir(mode=0o700)
    monkeypatch.setenv("HOME", str(home))
    for key in ("CONFIG", "STATE", "DATA", "CACHE"):
        monkeypatch.setenv(f"XDG_{key}_HOME", str(home / key.lower()))
    for args in (("show", VEHICLES), ("replace", VEHICLES, "0", "effect.read")):
        result = _run(root, "definitions", "rights", *args)
        assert result.returncode == 1 and not result.stdout
        assert json.loads(result.stderr)["status"] == "error"
        for private in (str(home), identity, ".cerebro", "record-policy.json"):
            assert private not in result.stderr
    assert not list(home.iterdir())


def test_invalid_ids_sets_and_no_implicit_approval(workspace):
    root, identity = workspace
    for module in ("vozila", "user", "user.", "user.*", "user.vozila.*", "User.vozila",
                   "user.vozila ", "built_in.tasks", "contacts", "demo..cars"):
        _deny(root, "invalid_module_identity", "rights", "show", module)
        _deny(root, "invalid_module_identity", "rights", "replace", module, "0", "effect.read")
    for names in ((), ("",), ("*",), ("record.*",), ("all",), ("definition.read", "unknown"),
                  ("effect.read", "effect.read"), ("definition.read", "--yes"), ("effect.read", "-y")):
        _deny(root, "invalid_arguments", "rights", "replace", VEHICLES, "0", *names)
    _deny(root, "invalid_arguments", "rights", "replace", VEHICLES, "-1", "effect.read")
    _deny(root, "invalid_arguments", "rights", "revoke", VEHICLES, "0", "effect.read")
    _deny(root, "rights_already_empty", "rights", "revoke", VEHICLES, "0")
    assert not (RecoveryStorage().root / identity / "record-policy.json").exists()
    _change(workspace, VEHICLES, 0, READ)
    _deny(root, "invalid_arguments", "rights", "replace", VEHICLES, "1")
    _deny(root, "invalid_arguments", "rights", "replace", VEHICLES, "1", "")
    assert _ok(root, "rights", "show", VEHICLES) == _grant(VEHICLES, 1, READ)


def test_cancellation_interrupt_and_replay_write_nothing(workspace):
    root, identity = workspace
    args = ("definitions", "rights", "replace", VEHICLES, "0", "effect.read")
    replay = ""
    for answer in ("", "\n", "yes\n", "no\n", None):
        result = _run(root, *args, stdin=replay if answer is None else answer)
        assert result.returncode == 1 and json.loads(result.stdout)["status"] == "cancelled"
        prompt = json.loads(result.stderr)
        assert prompt["status"] == "confirmation_required"
        assert prompt["response"] + "\n" != replay
        replay = prompt["response"] + "\n"
    with subprocess.Popen([sys.executable, "-c", ENTRY, *args, "--json"], cwd=root,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as child:
        try:
            assert select.select([child.stderr], [], [], 90)[0]
            assert json.loads(child.stderr.readline())["status"] == "confirmation_required"
            child.send_signal(signal.SIGINT)
            child.wait(timeout=90)
            stdout, stderr = child.communicate(timeout=90)
            assert child.returncode == 1 and not stderr and json.loads(stdout)["status"] == "cancelled"
        finally:
            if child.poll() is None:
                child.kill()
    assert not (RecoveryStorage().root / identity / "record-policy.json").exists()
    approved = _change(workspace, VEHICLES, 0, READ)
    policy = RecoveryStorage().root / identity / "record-policy.json"
    before = policy.stat()
    revoke = ("definitions", "rights", "revoke", VEHICLES, "1")
    result = _run(root, *revoke, stdin=approved["response"] + "\n")
    assert result.returncode == 1 and json.loads(result.stdout)["status"] == "cancelled"
    human = _run(root, *revoke, human=True)
    assert human.returncode == 1 and "cancelled" in human.stdout
    for text in (VEHICLES, "Rights revision: 1", "Old rights", "New rights", "Additions", "Removals", "effect.read"):
        assert text in human.stderr
    assert policy.stat().st_ino == before.st_ino and policy.stat().st_mtime_ns == before.st_mtime_ns
    assert RecordHost(identity).rights(VEHICLES) == (1, READ)


def test_each_required_right_is_necessary(workspace):
    root, identity = workspace
    before = _state(identity)
    source = FIXTURES / "cars-r1.json"
    for revision, missing in enumerate(sorted(ACTIVATE)):
        _change(workspace, CARS, revision, ACTIVATE - {missing})
        if missing in PREVIEW:
            _deny(root, "operation_unavailable", "diff", source)
        _deny(root, "operation_unavailable", "activate", source)
    assert _state(identity) == before


def test_minimum_rights_activation_narrow_and_revoke(workspace):
    root, identity = workspace
    draft, proposal = root / "vozila.json", root / "predlog.json"
    _ok(root, "draft", VEHICLES, draft, "--name", "Vozila")
    _ok(root, "edit", draft, proposal, "--add-field", "boja:string")
    _ok(root, "validate", proposal)
    before = _state(identity)
    _deny(root, "operation_unavailable", "diff", proposal)
    _change(workspace, VEHICLES, 0, PREVIEW)
    assert _ok(root, "diff", proposal)["previous_revision"] is None
    _deny(root, "operation_unavailable", "activate", proposal)
    _change(workspace, VEHICLES, 1, ACTIVATE)
    assert _state(identity) == before
    assert _prompt(root, "activate", proposal)[1]["revision"] == 1
    assert _ok(root, "rights", "show", VEHICLES) == _grant(VEHICLES, 2, ACTIVATE)
    _deny(root, "operation_unavailable", "history", VEHICLES)
    _deny(root, "operation_unavailable", "disable", VEHICLES, "1")
    active = _state(identity)
    _change(workspace, VEHICLES, 2, READ)
    _ok(root, "export", VEHICLES, "aktivna.json")
    assert (root / "aktivna.json").read_bytes() == proposal.read_bytes()
    _deny(root, "operation_unavailable", "diff", proposal)
    _change(workspace, VEHICLES, 3, set())
    assert _ok(root, "rights", "show", VEHICLES) == _grant(VEHICLES, 4, set())
    _deny(root, "operation_unavailable", "export", VEHICLES, "denied.json")
    assert not (root / "denied.json").exists() and _state(identity) == active
    _ok(root, "edit", "aktivna.json", "sledeca.json", "--next", "--add-field", "kilometraza:integer")
    _ok(root, "validate", "sledeca.json")
    _change(workspace, VEHICLES, 4, ACTIVATE)
    assert RecordHost(identity).export(VEHICLES) == proposal.read_bytes()
    assert _ok(root, "diff", "sledeca.json")["previous_revision"] == 1
    assert _prompt(root, "activate", "sledeca.json")[1]["revision"] == 2
    _change(workspace, VEHICLES, 5, READ | {"definition.history"})
    assert _ok(root, "history", VEHICLES)["revisions"] == [1, 2]
    _ok(root, "export", VEHICLES, "prva.json", "--revision", "1")
    assert (root / "prva.json").read_bytes() == proposal.read_bytes()
    _change(workspace, VEHICLES, 6, LIFECYCLE)
    for action in ("disable", "enable"):
        assert _prompt(root, action, VEHICLES, "2")[1]["enabled"] is (action == "enable")
    _change(workspace, VEHICLES, 7, set())
    assert _ok(root, "rights", "show", VEHICLES) == _grant(VEHICLES, 8, set())


def test_exact_id_and_selected_workspace_are_isolated(workspace, tmp_path):
    root, identity = workspace
    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    workspaces.register("Other", other)
    other_id = profiles.require_registration(other)["profile_id"]
    record_recovery._initialize_record_checkpoint(RecoveryStorage(), other_id, approved=True)
    _change(workspace, VEHICLES, 0, READ)
    _change(workspace, CARS, 0, {"definition.edit"})
    _change((other, other_id), VEHICLES, 0, {"effect.write"})
    for option, value in (("-d", other), ("--workspace", "Other"), ("-w", other_id)):
        result = _run(root, option, value, "definitions", "rights", "show", VEHICLES)
        assert result.returncode == 0 and CARS not in result.stdout
        assert json.loads(result.stdout)["data"] == _grant(VEHICLES, 1, {"effect.write"})
    assert _ok(root, "rights", "show", "user.voz") == _grant("user.voz", 0, set())
    _change(workspace, VEHICLES, 1, set())
    assert _ok(root, "rights", "show", CARS) == _grant(CARS, 1, {"definition.edit"})
    assert _ok(other, "rights", "show", CARS) == _grant(CARS, 0, set())
    assert RecordHost(other_id).rights(VEHICLES) == (1, {"effect.write"})
    assert RecordHost(identity).rights(VEHICLES) == (2, set())


def test_conflicting_writes_never_retry_or_redirect(workspace, tmp_path):
    root, identity = workspace
    conflict = "declarative_policy_conflict"
    _change(workspace, VEHICLES, 0, ACTIVATE, error=conflict,
            during=lambda: _change(workspace, VEHICLES, 0, READ))
    _deny(root, conflict, "rights", "replace", VEHICLES, "0", "effect.write")
    _deny(root, conflict, "rights", "revoke", VEHICLES, "0")
    _change(workspace, VEHICLES, 1, set(), error=conflict,
            during=lambda: _change(workspace, VEHICLES, 1, PREVIEW))
    assert RecordHost(identity).rights(VEHICLES) == (2, PREVIEW)

    moved = tmp_path / "moved"
    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    second = profiles.register_profile(other)["profile_id"]

    def swap():
        root.rename(moved)
        other.rename(root)

    try:
        _change(workspace, VEHICLES, 2, ACTIVATE, during=swap, error="profile_mismatch")
    finally:
        if moved.exists():
            if root.exists():
                root.rename(other)
            moved.rename(root)
    assert RecordHost(identity).rights(VEHICLES) == (2, PREVIEW)
    assert RecordHost(second).rights(VEHICLES) == (0, set())


def test_revocation_during_activation_and_stale_effect_approval(workspace):
    root, identity = workspace
    source = FIXTURES / "cars-r1.json"
    _change(workspace, CARS, 0, ACTIVATE)
    host = RecordHost(identity)
    payload = source.read_bytes()
    request = Confirmation(identity, CARS, "definition.activate", None, sha256(payload).hexdigest())
    approval = host.confirm(request, approved=True)
    before = _state(identity)
    _prompt(root, "activate", source, during=lambda: _change(workspace, CARS, 1, set()),
            error="confirmation_required")
    assert _ok(root, "rights", "show", CARS) == _grant(CARS, 2, set())
    _change(workspace, CARS, 2, ACTIVATE)
    with pytest.raises(profiles.ProfileError) as stale:
        host.activate(CARS, payload, expected=None, approval=approval)
    assert stale.value.code == "confirmation_required" and _state(identity) == before
    assert _prompt(root, "activate", source)[1]["revision"] == 1


def test_rights_changes_do_not_enable_or_delete_records(workspace):
    root, identity = workspace
    source = FIXTURES / "cars-r1.json"
    _change(workspace, CARS, 0, ACTIVATE)
    _prompt(root, "activate", source)
    records = READ | {"definition.use", "record.read", "record.create", "effect.write"}
    _change(workspace, CARS, 1, records)
    fields = {"fields": {"model": "Private synthetic car"}}
    car = RecordHost(identity).call(CARS, "record.create", fields, revision=1, request_id="synthetic")["record"]
    _change(workspace, CARS, 2, LIFECYCLE)
    _prompt(root, "disable", CARS, "1")
    before = _state(identity)
    _change(workspace, CARS, 3, set())
    prompt = _change(workspace, CARS, 4, records | LIFECYCLE)
    assert "Private synthetic car" not in json.dumps(prompt)
    assert RecordHost(identity).availability(CARS)["enabled"] is False
    _deny(root, "operation_unavailable", "export", CARS, "disabled.json")
    with pytest.raises(profiles.ProfileError) as disabled:
        RecordHost(identity).call(CARS, "record.read", {"ref": car["ref"]}, revision=1)
    assert disabled.value.code == "operation_unavailable" and _state(identity) == before
    _prompt(root, "enable", CARS, "1")
    reopened = RecordHost(identity)
    assert reopened.export(CARS) == source.read_bytes()
    assert reopened.call(CARS, "record.read", {"ref": car["ref"]}, revision=1)["record"] == car
