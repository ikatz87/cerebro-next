"""D2d.1 source CLI acceptance. Run only in isolated synthetic VM test directories."""

from hashlib import sha256
import json
from pathlib import Path
import select
import stat
import subprocess
import sys
from uuid import uuid4

import pytest

from cerebro import recovery_snapshots
from cerebro.application.definitions import record_recovery
from cerebro.application.definitions.record_host import RecordHost
from cerebro.core import profiles
from cerebro.mutation import _fingerprint
from cerebro.recovery_storage import RecoveryStorage


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests/fixtures/definitions/record-pilot"
ENTRY = "import sys; from cerebro.next_cli import main; main(None, sys.argv[1:])"
CARS, APIARY = "demo.cars", "demo.apiary"
RIGHTS = {
    "definition.read", "definition.edit", "definition.activate", "definition.history",
    "effect.read", "effect.write", "module.lifecycle",
}


def _empty_workspace(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    monkeypatch.setenv("HOME", str(home))
    for key in ("CONFIG", "STATE", "DATA", "CACHE"):
        monkeypatch.setenv(f"XDG_{key}_HOME", str(home / key.lower()))
    monkeypatch.setenv("PYTHONPATH", str(ROOT))
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    root = tmp_path / "workspace"
    root.mkdir(mode=0o700)
    return root


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    root = _empty_workspace(tmp_path, monkeypatch)
    identity = profiles.register_profile(root)["profile_id"]
    record_recovery._initialize_record_checkpoint(RecoveryStorage(), identity, approved=True)
    return root, identity


def _run(root, *args, human=False, entry=ENTRY, stdin=""):
    command = [sys.executable, "-c", entry, *args]
    if not human:
        command.append("--json")
    return subprocess.run(command, cwd=root, input=stdin, text=True, capture_output=True, timeout=90)


def _init(root):
    result = _run(root, "init", stdin="Y\n")
    assert result.returncode == 0, (result.stdout, result.stderr)
    workspace = json.loads(result.stdout)["workspace"]
    assert workspace["root"] == str(root) and workspace["initialization"]["ready"]
    return workspace["profile_id"]


def _ok(root, *args):
    result = _run(root, "definitions", *args)
    assert result.returncode == 0, (result.stdout, result.stderr)
    response = json.loads(result.stdout)
    assert response["status"] == ("preview" if args[0] == "diff" else "success")
    return response["data"]


def _deny(root, code, *args):
    result = _run(root, "definitions", *args)
    assert result.returncode == 1 and not result.stdout, (result.stdout, result.stderr)
    assert json.loads(result.stderr)["code"] == code
    return result.stderr


def _prompt(root, *args, during=None, error=None):
    command = [sys.executable, "-c", ENTRY, "definitions", *args, "--json"]
    with subprocess.Popen(command, cwd=root, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, text=True) as process:
        try:
            assert select.select([process.stderr], [], [], 90)[0], "Missing live confirmation"
            prompt = json.loads(process.stderr.readline())
            assert prompt["status"] == "confirmation_required", prompt
            assert prompt["workspace"]["root"] == str(root)
            assert prompt["action"] == ("rights." + args[1] if args[0] == "rights" else args[0])
            assert not {"grant_token", "checkpoint", "issuer", "approval", "rights"} & prompt.keys()
            if during:
                during()
            stdout, stderr = process.communicate(prompt["response"] + "\n", timeout=90)
        finally:
            if process.poll() is None:
                process.kill()
    if error:
        assert process.returncode == 1 and not stdout, (stdout, stderr)
        assert json.loads(stderr)["code"] == error
        return prompt, None
    assert process.returncode == 0 and not stderr, (stdout, stderr)
    response = json.loads(stdout)
    assert response["status"] == "success"
    return prompt, response["data"]


def _state(identity):
    generations = recovery_snapshots.generations(identity)
    assert not generations["invalid"]
    with RecoveryStorage().workspace(identity) as catalog:
        pending, completed = catalog._operation_records()
        assert pending == completed
    return generations["valid"]


def test_prepare_recovery_requires_live_local_owner(tmp_path, monkeypatch):
    root = _empty_workspace(tmp_path, monkeypatch)
    command = ("definitions", "prepare-recovery")
    help_result = _run(root, *command, "--help", human=True)
    assert help_result.returncode == 0 and "Recovery" in help_result.stdout
    assert "--yes" not in help_result.stdout
    _deny(root, "workspace_not_registered", "prepare-recovery")
    assert not list(root.iterdir())
    identity = _init(root)
    catalog = RecoveryStorage().root / identity
    before = _fingerprint(root), _fingerprint(catalog)
    transport = ("import sys\nfrom cerebro.next_cli import main\nfrom cerebro.core.access import invocation_scope\n"
                 "with invocation_scope(None, {'read', 'write'}): main(None, sys.argv[1:])")
    denied = _run(root, *command, entry=transport)
    assert denied.returncode == 1 and json.loads(denied.stderr)["code"] == "not_authorized"
    for flag in ("--yes", "-y", "--confirm"):
        _deny(root, "invalid_arguments", "prepare-recovery", flag)
    previous = ""
    for answer in ("", "\n", "no\n", "yes\n", '{"approved":true}\n', None):
        result = _run(root, *command, stdin=previous if answer is None else answer)
        assert result.returncode == 1 and json.loads(result.stdout)["status"] == "cancelled"
        prompt = json.loads(result.stderr)
        assert prompt["status"] == "confirmation_required"
        assert prompt["workspace"] == {"root": str(root), "profile_id": identity}
        assert prompt["action"] == "prepare-recovery" and prompt["changes"]["rights_granted"] is False
        assert str(catalog) not in result.stderr
        previous = prompt["response"] + "\n"
    human = _run(tmp_path, "-d", root, *command, human=True)
    assert human.returncode == 1 and "cancelled" in human.stdout
    for text in (identity, "prepare-recovery", "Rights granted: no", "Shared snapshots", "user records"):
        assert text in human.stderr
    assert (_fingerprint(root), _fingerprint(catalog)) == before


def test_prepare_recovery_rejects_wrong_or_replaced_target(tmp_path, monkeypatch):
    root = _empty_workspace(tmp_path, monkeypatch)
    identity = _init(root)
    catalog = RecoveryStorage().root / identity
    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    wrong = _run(root, "-d", other, "definitions", "prepare-recovery")
    assert wrong.returncode == 1 and json.loads(wrong.stderr)["code"] == "workspace_not_registered"
    assert not list(other.iterdir())
    # A second local registration with a copied UUID cannot enroll the original catalog.
    registered = _run(other, "workspace", "register", "Other", stdin="Y\n")
    assert registered.returncode == 0, registered.stderr
    profile = other / ".cerebro/profile.json"
    profile.write_text(json.dumps({**json.loads(profile.read_bytes()), "profile_id": identity}))
    before = _fingerprint(root), _fingerprint(catalog)
    _deny(other, "profile_mismatch", "prepare-recovery")
    assert (_fingerprint(root), _fingerprint(catalog)) == before

    def swap_catalog():
        # Identical metadata at the same path, but a different catalog directory.
        saved = catalog.rename(tmp_path / "original-catalog")
        catalog.mkdir(mode=0o700)
        entry = catalog / "catalog.json"
        entry.write_bytes((saved / "catalog.json").read_bytes())
        entry.chmod(0o600)

    _prompt(root, "prepare-recovery", during=swap_catalog, error="confirmation_required")
    assert _fingerprint(root) == before[0]
    assert {path.name for path in catalog.iterdir()} == {"catalog.json"}
    assert _fingerprint(tmp_path / "original-catalog") == before[1]


def test_prepare_recovery_rechecks_workspace_during_confirmation(tmp_path, monkeypatch):
    root = _empty_workspace(tmp_path, monkeypatch)
    identity = _init(root)
    catalog = RecoveryStorage().root / identity
    before = _fingerprint(catalog)
    private = root / ".cerebro"

    def replace_private_directory():
        saved = private.rename(tmp_path / "original-private")
        private.mkdir(mode=0o700)
        profile = private / "profile.json"
        profile.write_bytes((saved / "profile.json").read_bytes())
        profile.chmod(0o600)

    _prompt(root, "prepare-recovery", during=replace_private_directory, error="confirmation_required")
    assert _fingerprint(catalog) == before
    assert {path.name for path in private.iterdir()} == {"profile.json"}


def test_prepare_recovery_preserves_prior_rights_but_requires_separate_consent(tmp_path, monkeypatch):
    root = _empty_workspace(tmp_path, monkeypatch)
    identity = _init(root)
    catalog = RecoveryStorage().root / identity
    module = "user.proba"
    _ok(root, "draft", module, "proba.json")
    _, grant = _prompt(root, "rights", "replace", module, "0", "definition.read", "definition.edit",
                       "definition.activate", "effect.read", "effect.write")
    policy = (catalog / "record-policy.json").read_bytes()
    before = _fingerprint(root), _fingerprint(catalog)
    _deny(root, "operation_unavailable", "activate", "proba.json")
    assert (_fingerprint(root), _fingerprint(catalog)) == before
    _prompt(root, "prepare-recovery")
    assert (catalog / "record-policy.json").read_bytes() == policy
    assert _ok(root, "rights", "show", module) == grant
    assert _fingerprint(root) == before[0]
    assert _ok(root, "diff", "proba.json")["previous_revision"] is None


@pytest.mark.parametrize(("trace", "code"), [
    ("record-journal", "declarative_publication_pending"),
    ("record-checkpoint.json", "declarative_publication_pending"),
    ("pending.json", "recovery_pending"),
    ("declarative-records", "unbound_record_storage"),
])
def test_prepare_recovery_never_repairs_or_adopts(tmp_path, monkeypatch, trace, code):
    root = _empty_workspace(tmp_path, monkeypatch)
    catalog = RecoveryStorage().root / _init(root)
    if trace == "declarative-records":
        (root / ".cerebro" / trace).mkdir(mode=0o700)
    elif trace == "record-journal":
        (catalog / trace).mkdir(mode=0o700)
    elif trace == "pending.json":
        pending = json.loads((catalog / trace).read_bytes())
        (catalog / trace).write_text(json.dumps({**pending, "operation_id": str(uuid4())}))
    else:
        (catalog / trace).write_bytes(b"partial")
    before = _fingerprint(root), _fingerprint(catalog)
    _deny(root, code, "prepare-recovery")
    assert (_fingerprint(root), _fingerprint(catalog)) == before


def test_draft_edit_help_owner_and_no_implicit_grant(workspace, tmp_path):
    root, identity = workspace
    before = _state(identity)
    help_result = _run(tmp_path, "definitions", "--help", human=True)
    assert help_result.returncode == 0 and "activate" in help_result.stdout
    assert "rights" in help_result.stdout and "grant " not in help_result.stdout
    assert "records" in help_result.stdout
    assert "Recovery" in help_result.stdout and "prepare-recovery" in help_result.stdout
    assert not (tmp_path / ".cerebro").exists()
    module = "user.vozila"
    draft = root / "vozila.json"
    result = _ok(root, "draft", module, draft, "--name", "Vozila")
    assert result["revision"] == 1 and result["module_id"] == module
    assert stat.S_IMODE(draft.stat().st_mode) == 0o600
    original = draft.read_bytes()
    assert [pin["id"] for pin in json.loads(original)["operations"]] == [
        "record.create", "record.read", "record.list",
    ]
    assert _ok(root, "validate", draft)["sha256"] == sha256(original).hexdigest()
    source = subprocess.run(
        [sys.executable, "-m", "cerebro", "-d", root, "definitions", "validate", draft, "--json"],
        cwd=tmp_path, capture_output=True, text=True, timeout=90,
    )
    assert source.returncode == 0 and json.loads(source.stdout)["data"]["module_id"] == module
    human = _run(root, "definitions", "validate", draft, human=True)
    assert human.returncode == 0 and module in human.stdout and not human.stdout.startswith("{")
    _deny(root, "destination_exists", "draft", module, draft)
    edited = root / "edited.json"
    _ok(root, "edit", draft, edited, "--name", "Moja vozila", "--add-field", "boja:string")
    assert json.loads(edited.read_bytes())["fields"]["boja"] == {"type": "string", "required": False}
    assert draft.read_bytes() == original
    for args in (("diff", edited), ("activate", edited), ("history", module), ("export", module, "denied.json"),
                 ("disable", module, "1"), ("enable", module, "1")):
        _deny(root, "operation_unavailable", *args)
    assert not (root / "denied.json").exists()
    assert RecordHost(identity).rights(module) == (0, frozenset())
    assert not (RecoveryStorage().root / identity / "record-policy.json").exists()
    assert _state(identity) == before

    transport = ("import sys\nfrom cerebro.next_cli import main\nfrom cerebro.core.access import invocation_scope\n"
                 "with invocation_scope(None, {'read', 'write'}): main(None, sys.argv[1:])")
    denied = _run(root, "definitions", "draft", module, "transport.json", entry=transport)
    assert denied.returncode == 1 and json.loads(denied.stderr)["code"] == "not_authorized"
    assert not (root / "transport.json").exists()
    unregistered = _run(tmp_path, "definitions", "draft", module, "other.json")
    assert unregistered.returncode == 1 and json.loads(unregistered.stderr)["code"] == "workspace_not_registered"
    assert not (tmp_path / "other.json").exists() and not (tmp_path / ".cerebro").exists()

    host = RecordHost(identity)
    host.set_rights(module, RIGHTS - {"definition.activate"}, expected_revision=0, approved=True)
    assert _ok(root, "diff", edited)["revision"] == 1
    _deny(root, "operation_unavailable", "activate", edited)
    assert _state(identity) == before
    host.set_rights(module, RIGHTS, expected_revision=1, approved=True)
    _prompt(root, "activate", edited)
    assert RecordHost(identity).export(module) == edited.read_bytes()
    assert host.rights(module) == (2, RIGHTS)


def test_exact_workspace_and_lifecycle_only_access(workspace, tmp_path):
    root, identity = workspace
    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    second_id = profiles.register_profile(other)["profile_id"]
    record_recovery._initialize_record_checkpoint(RecoveryStorage(), second_id, approved=True)
    host = RecordHost(identity)
    host.set_rights(CARS, RIGHTS, expected_revision=0, approved=True)
    source = FIXTURES / "cars-r1.json"
    _prompt(root, "activate", source)
    denied = _run(root, "-d", other, "definitions", "export", CARS, "wrong.json")
    assert denied.returncode == 1 and json.loads(denied.stderr)["code"] == "operation_unavailable"
    assert not (root / "wrong.json").exists() and not (other / "wrong.json").exists()
    assert RecordHost(second_id).rights(CARS) == (0, frozenset())
    limited = {"module.lifecycle", "effect.write"}
    host.set_rights(CARS, limited, expected_revision=1, approved=True)
    for action in ("disable", "enable"):
        prompt, result = _prompt(root, action, CARS, "1")
        assert result == {"module_id": CARS, "enabled": action == "enable"}
        assert "Automobili" not in json.dumps(prompt)
        _deny(root, "operation_unavailable", "history", CARS)
        _deny(root, "operation_unavailable", "export", CARS, "restricted.json")
    assert not (root / "restricted.json").exists() and RecordHost(identity).rights(CARS) == (2, limited)


def test_two_modules_edit_export_links_and_disabled_visibility(workspace):
    root, identity = workspace
    host = RecordHost(identity)
    rights = RIGHTS | {"definition.use", "record.create", "record.read", "graph.sync", "graph.link"}
    for module, filename in ((CARS, "cars-r1.json"), (APIARY, "apiary.json")):
        source = FIXTURES / filename
        _deny(root, "operation_unavailable", "activate", source)
        host.set_rights(module, rights, expected_revision=0, approved=True)
        before = _state(identity)
        diff = _ok(root, "diff", source)
        assert diff["previous_revision"] is None and diff["module_id"] == module
        assert _state(identity) == before
        prompt, active = _prompt(root, "activate", source)
        assert prompt["changes"] == diff and active["revision"] == 1
        assert RecordHost(identity).export(module) == source.read_bytes()
        after = _state(identity)
        assert len(after) == len(before) + 1 and after[1:] == before

    car_input = {"fields": {"model": "Synthetic private value"}}
    car = host.call(CARS, "record.create", car_input, revision=1, request_id="example-car")["record"]
    hive = host.call(APIARY, "record.create", {
        "fields": {"label": "Hive", "occupied": True, "inspection": "2026-12-21"},
    }, revision=1, request_id="example-hive")["record"]
    for module in (CARS, APIARY):
        host.sync_graph(module)
    edge = host.link_graph(CARS, car["entity_ref"], hive["entity_ref"], "RELATED_TO")
    hive_uid = host.resolve_graph(APIARY, hive["entity_ref"])["node_uid"]

    def links():
        return [item["relationship_uid"] for item in RecordHost(identity).traverse_graph(APIARY, hive_uid)["relationships"]]

    exported = root / "cars.json"
    _ok(root, "export", CARS, exported)
    assert exported.read_bytes() == (FIXTURES / "cars-r1.json").read_bytes()
    assert stat.S_IMODE(exported.stat().st_mode) == 0o600
    second = root / "new.json"
    _ok(root, "edit", exported, second, "--next", "--add-field", "mileage:integer")
    diff = _ok(root, "diff", second)
    assert diff["previous_revision"] == 1 and "mileage" in diff["diff"]
    assert _prompt(root, "activate", second)[1]["revision"] == 2
    assert _ok(root, "history", CARS)["revisions"] == [1, 2]
    assert _ok(root, "history", APIARY)["revisions"] == [1]
    _ok(root, "export", CARS, "first.json", "--revision", "1")
    assert (root / "first.json").read_bytes() == exported.read_bytes()
    assert RecordHost(identity).export(CARS) == second.read_bytes()
    assert host.call(CARS, "record.read", {"ref": car["ref"]}, revision=2)["record"] == car
    assert links() == [edge["relationship_uid"]]
    _deny(root, "destination_exists", "export", CARS, exported)
    assert exported.read_bytes() == (FIXTURES / "cars-r1.json").read_bytes()
    _deny(root, "definition_revision_not_found", "export", CARS, "missing.json", "--revision", "3")
    assert not (root / "missing.json").exists()

    _prompt(root, "disable", CARS, "2")
    before = _state(identity)
    assert RecordHost(identity).availability(CARS) == {"module_id": CARS, "enabled": False}
    for args in (("history", CARS), ("export", CARS, "blocked.json"),
                 ("export", CARS, "blocked.json", "--revision", "1"), ("activate", second), ("diff", exported)):
        message = _deny(root, "operation_unavailable", *args)
        assert "Synthetic private value" not in message and "Automobili" not in message
    assert not (root / "blocked.json").exists()
    discovery = _run(root, "modules", "list")
    assert discovery.returncode == 0 and CARS not in discovery.stdout
    assert _ok(root, "history", APIARY)["revisions"] == [1] and links() == []
    with pytest.raises(profiles.ProfileError) as blocked:
        RecordHost(identity).call(CARS, "record.create", car_input, revision=1, request_id="example-car")
    assert blocked.value.code == "operation_unavailable"
    _prompt(root, "enable", CARS, "1", error="module_availability_conflict")
    assert _state(identity) == before and host.availability(CARS)["enabled"] is False
    _prompt(root, "enable", CARS, "2")
    fresh = RecordHost(identity)
    assert fresh.rights(CARS) == fresh.rights(APIARY) == (1, rights)
    assert fresh.export(CARS) == second.read_bytes() and fresh.revisions(CARS) == (1, 2)
    assert fresh.call(CARS, "record.read", {"ref": car["ref"]}, revision=2)["record"] == car
    assert links() == [edge["relationship_uid"]]


def test_confirmation_is_live_and_bound_to_preview(workspace):
    root, identity = workspace
    host = RecordHost(identity)
    host.set_rights(CARS, RIGHTS, expected_revision=0, approved=True)
    source = root / "proposal.json"
    original = (FIXTURES / "cars-r1.json").read_bytes()
    source.write_bytes(original)
    before = _state(identity)
    for answer in ("", "\n", "yes\n", "NO\n"):
        declined = _run(root, "definitions", "activate", source, stdin=answer)
        assert declined.returncode == 1 and json.loads(declined.stdout)["status"] == "cancelled"
        assert json.loads(declined.stderr)["status"] == "confirmation_required"
    stale, _ = _prompt(root, "activate", source, during=lambda: source.write_bytes(original + b" "),
                       error="confirmation_required")
    replay = _run(root, "definitions", "activate", source, stdin=stale["response"] + "\n")
    assert replay.returncode == 1 and json.loads(replay.stdout)["status"] == "cancelled"
    _prompt(root, "activate", source, error="confirmation_required",
            during=lambda: host.set_rights(CARS, RIGHTS, expected_revision=1, approved=True))
    assert _state(identity) == before and host.rights(CARS) == (2, RIGHTS)
    _prompt(root, "activate", source)
    updated = FIXTURES / "cars-r2.json"
    _prompt(root, "activate", updated, during=lambda: _prompt(root, "activate", updated),
            error="confirmation_required")
    assert RecordHost(identity).revisions(CARS) == (1, 2)
    before = _state(identity)
    _deny(root, "definition_revision_conflict", "activate", updated)
    _deny(root, "definition_revision_conflict", "diff", source)
    _prompt(root, "disable", CARS, "2", error="confirmation_required",
            during=lambda: host.set_rights(CARS, RIGHTS, expected_revision=2, approved=True))
    assert _state(identity) == before and RecordHost(identity).availability(CARS)["enabled"] is True
    host.set_rights(CARS, RIGHTS - {"definition.history", "module.lifecycle"}, expected_revision=3, approved=True)
    _deny(root, "operation_unavailable", "history", CARS)
    _deny(root, "operation_unavailable", "export", CARS, "history.json", "--revision", "1")
    _deny(root, "operation_unavailable", "disable", CARS, "2")
    assert not (root / "history.json").exists() and host.export(CARS) == updated.read_bytes()
    assert _state(identity) == before


def test_invalid_and_incompatible_drafts_do_not_publish(workspace):
    root, identity = workspace
    host = RecordHost(identity)
    host.set_rights(CARS, RIGHTS, expected_revision=0, approved=True)
    _prompt(root, "activate", FIXTURES / "cars-r1.json")
    before = _state(identity)
    draft = root / "bad.json"
    for payload, code in ((b"{", "invalid_json"), (b'{"x":1,"x":2}', "duplicate_key"),
                          (b" " * 65537, "limit_exceeded"),
                          ((FIXTURES / "cars-r2.json").read_bytes().replace(b"record.read", b"secret.read"),
                           "invalid_record_operation")):
        draft.write_bytes(payload)
        assert "secret.read" not in _deny(root, code, "validate", draft)
        _deny(root, code, "activate", draft)
    document = json.loads((FIXTURES / "cars-r2.json").read_bytes())
    document["fields"]["mileage"]["required"] = True
    draft.write_text(json.dumps(document), encoding="utf-8")
    _deny(root, "incompatible_definition", "diff", draft)
    _deny(root, "incompatible_definition", "activate", draft)
    (root / "alias.json").symlink_to(draft)
    _deny(root, "destination_exists", "export", CARS, "alias.json")
    assert json.loads(draft.read_bytes()) == document
    _deny(root, "unsafe_path", "export", CARS, ".cerebro/other.json")
    assert not (root / ".cerebro/other.json").exists()
    assert _state(identity) == before and RecordHost(identity).revisions(CARS) == (1,)
