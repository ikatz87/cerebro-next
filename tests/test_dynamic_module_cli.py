"""E4.1 source CLI checks in disposable workspaces with simulated owner input."""

import json
import re

import pytest

from cli_terminal import terminal_run
from typer.testing import CliRunner

from cerebro.application.definitions.record_host import RecordHost
from cerebro.application.definitions.record_storage import RecordStorage
from cerebro.core import workspaces
from cerebro.core.access import invocation_scope
from cerebro.core.main_router import app
from cerebro.core.profiles import ProfileError
from cerebro.mutation import _fingerprint
from test_declarative_definition_records_cli import _evidence, _grant
from test_declarative_definition_rights_cli import TRANSPORT
from test_declarative_definitions_cli import RIGHTS, _empty_workspace, _init, _ok, _prompt, _run, _state


FIRST, SECOND = "user.materials", "demo.materials"
DEFAULT = {"create", "read", "list"}
EXTENDED = DEFAULT | {"search", "update", "delete"}
GRANTS = RIGHTS | {"definition.use"} | {f"record.{op}" for op in EXTENDED}
CREATE = ("create", "--revision", "2", "--request-id", "mat-01", "--fields", '{"label":"Private oak"}')


@pytest.fixture
def space(tmp_path, monkeypatch):
    monkeypatch.setenv("COLUMNS", "120")
    root = _empty_workspace(tmp_path, monkeypatch)
    identity = _init(root)
    _prompt(root, "prepare-recovery")
    return root, identity


def _success(root, *args, **options):
    result = _run(root, *args, **options)
    assert result.returncode == 0, (args, result.stdout, result.stderr)
    payload = json.loads(result.stdout)
    assert payload["status"] == "success"
    return payload


def _human(root, *args):
    result = _run(root, *args, human=True)
    assert result.returncode == 0, (args, result.stdout, result.stderr)
    assert not result.stdout.startswith("{")
    return result.stdout


def _denied(root, *args, code="operation_unavailable", **options):
    result = _run(root, *args, **options)
    assert result.returncode == 1 and not result.stdout, (args, result.stdout, result.stderr)
    assert json.loads(result.stderr)["code"] == code
    for secret in ("Private oak", "Private pine", "Private draft", str(root), "checkpoint", "grant_token"):
        assert secret not in result.stderr


def _revision(path, module, revision, operations):
    document = {
        "schema_version": "1.0", "kind": "module", "id": module, "revision": revision,
        "name": "notes", "description": "Private draft", "fields": {"label": {"type": "string"}},
        "operations": [{"id": f"record.{op}", "contract_version": 1} for op in sorted(operations)],
    }
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def _inventory(root, *args, **options):
    rows = _success(root, "modules", "list", *args, **options)["modules"]
    assert len(rows) == len({row["name"] for row in rows})
    return {row["name"]: row for row in rows}


def _surface(root, module, expected):
    row = _inventory(root)[module]
    assert row["command"] == module and row["status"] == "active" and row["available"]
    assert row["management_command"] == ["definitions", "--help"]
    assert row["record_commands"] == sorted(expected)
    assert "Private" not in json.dumps(row)
    details, = _success(root, "capabilities", "--module", module)["modules"]
    assert details["record_commands"] == sorted(expected)
    operations = details["entities"]["record"]["operations"]
    assert [op["command"] for op in operations] == [[module, op] for op in sorted(expected)]
    projection, = _success(root, "capabilities", "--module", module, "--schema")["modules"]
    assert [op["command"] for op in projection["commands"]] == [op["command"] for op in operations]
    for operation, detailed in zip(operations, projection["commands"], strict=True):
        assert detailed["json"]
        assert [p["name"] for p in detailed["parameters"] if p["required"]] == [
            p["name"] for p in operation["parameters"] if p["required"]
        ]
        if operation["command"][-1] in {"create", "update"}:
            fields = next(p for p in detailed["parameters"] if p["name"] == "--fields")
            assert fields["metavar"] == "JSON" and fields["max_occurrences"] == 1
    help_text = _human(root, module, "--help")
    assert "Private" not in help_text
    assert set(re.findall(r"^│\s+([a-z]+)\s{2,}", help_text, re.MULTILINE)) == expected
    return {op["command"][-1]: {p["name"] for p in op["parameters"] if p["required"]} for op in operations}


def _hidden(root, module):
    assert module not in _inventory(root)
    assert module not in _human(root, "modules", "list")
    assert module not in json.dumps(_success(root, "capabilities"))
    _denied(root, "capabilities", "--module", module, code="unknown_module")
    _denied(root, "capabilities", "--module", module, "--schema", code="unknown_module")
    _denied(root, module, "--help")
    _denied(root, module, "create", "--help")
    _denied(root, module, *CREATE)


def test_outside_workspace_does_not_enroll_or_disclose(tmp_path, monkeypatch):
    root = _empty_workspace(tmp_path, monkeypatch)
    before = _fingerprint(root)
    _hidden(root, FIRST)
    assert _fingerprint(root) == before and not (root / ".cerebro").exists()
    assert FIRST not in _human(root, "--help")


def test_live_catalog_permissions_and_guide_journey(space, tmp_path, monkeypatch):
    root, identity = space
    host = RecordHost(identity)
    initial = _inventory(root)
    global_help = _human(root, "--help")
    assert "cerebro modules list" in " ".join(global_help.split())
    assert initial["notes"]["status"] == "installed"
    _grant(host, FIRST, GRANTS)
    draft = tmp_path / "draft.json"
    _ok(root, "draft", FIRST, draft, "--name", "notes")
    before = _evidence(space)
    _hidden(root, FIRST)
    assert _evidence(space) == before
    _prompt(root, "activate", draft)
    _surface(root, FIRST, DEFAULT)
    _denied(root, FIRST, "update", "--help")

    # Same suffix and display name as another binding. Only exact IDs are commands.
    _grant(host, SECOND, GRANTS - {"record.create"})
    _prompt(root, "activate", _revision(tmp_path / "second.json", SECOND, 1, DEFAULT))
    second = {"list", "read"}
    _surface(root, SECOND, second)
    _prompt(root, "activate", _revision(tmp_path / "next.json", FIRST, 2, EXTENDED))
    before = _evidence(space)
    assert _surface(root, FIRST, EXTENDED) == {
        "create": {"--fields", "--revision", "--request-id"}, "read": {"record_id"}, "list": set(),
        "search": {"text"}, "update": {"record_id", "--fields", "--revision", "--version", "--request-id"},
        "delete": {"record_id", "--revision", "--version", "--request-id"},
    }
    for operation in EXTENDED:
        help_text = _human(root, FIRST, operation, "--help")
        assert "--revision" in help_text and "MODULE:" not in help_text
        assert ("RECORD_ID" in help_text) == (operation in {"read", "update", "delete"})
    assert _human(root, "--help") == global_help
    with monkeypatch.context() as narrow:
        narrow.setenv("COLUMNS", "54")
        listing = _human(root, "modules", "list")
        assert "Private" not in listing
        for name, commands in ((FIRST, EXTENDED), (SECOND, second)):
            assert f"cerebro {name} <operation>" in listing
            assert f"cerebro {name} --help" in listing
            assert "Records: " + ", ".join(sorted(commands)) in listing
    assert _evidence(space) == before

    prior = _state(identity)
    created = _success(root, FIRST, *CREATE)
    assert created["operation"] == "definitions.records.create"
    record = created["data"]["record"]
    local = record["ref"]["record_id"]
    assert record["version"] == 1 and record["reference"] == f"{FIRST}:{local}"
    assert record["fields"] == {"label": "Private oak"}
    assert _state(identity)[1:] == prior
    assert _success(root, FIRST, "read", local)["data"]["record"] == record
    assert _success(root, FIRST, *CREATE) == created
    assert record["reference"] in _human(root, FIRST, "read", local)
    assert _success(root, SECOND, "list")["data"]["items"] == []
    _denied(root, SECOND, "read", record["reference"], code="invalid_arguments")
    _denied(root, SECOND, "read", local, code="record_not_found")

    _grant(host, FIRST, GRANTS - {"record.create"})
    before = _evidence(space)
    _surface(root, FIRST, EXTENDED - {"create"})
    _surface(root, SECOND, second)
    _denied(root, FIRST, "create", "--help")
    _denied(root, FIRST, *CREATE)
    _denied(root, FIRST, *CREATE[:4], "mat-new", *CREATE[5:])
    _denied(root, "definitions", "records", "create", FIRST, *CREATE[1:])
    assert _evidence(space) == before
    _grant(host, FIRST, GRANTS)
    _surface(root, FIRST, EXTENDED)
    assert _success(root, FIRST, *CREATE) == created
    prior = _state(identity)
    updated = _success(root, FIRST, "update", local, "--revision", "2", "--version", "1",
                       "--request-id", "mat-02", "--fields", '{"label":"Private pine"}')["data"]["record"]
    assert updated["version"] == 2 and updated["fields"] == {"label": "Private pine"}
    assert _state(identity)[1:] == prior
    assert _ok(root, "records", "read", record["reference"])["record"] == updated
    assert _success(root, FIRST, "search", "pine", "--filter", 'label:eq:"Private pine"',
                    "--limit", "1")["data"]["items"] == [updated]
    assert _success(root, "--json", FIRST, "list", human=True)["data"]["items"] == [updated]
    assert _success(root, FIRST, "--json", "list", human=True)["data"]["items"] == [updated]

    grants = host.rights(FIRST)
    _prompt(root, "disable", FIRST, "2")
    before = _evidence(space)
    _hidden(root, FIRST)
    _denied(root, FIRST, "read", local)
    _surface(root, SECOND, second)
    assert _evidence(space) == before
    _prompt(root, "enable", FIRST, "2")
    assert host.rights(FIRST) == grants
    _surface(root, FIRST, EXTENDED)
    assert _success(root, FIRST, "read", local)["data"]["record"] == updated
    assert _success(root, SECOND, "list")["data"]["items"] == []
    assert {name: row for name, row in _inventory(root).items() if name not in {FIRST, SECOND}} == initial
    assert _success(root, "notes", "list")["data"]["items"] == []


def test_rejection_and_workspace_isolation(space, tmp_path):
    root, identity = space
    host = RecordHost(identity)
    _grant(host, FIRST, GRANTS)
    for revision in (1, 2):
        _prompt(root, "activate", _revision(tmp_path / f"r{revision}.json", FIRST, revision, EXTENDED))
    record = _success(root, FIRST, *CREATE)["data"]["record"]
    local = record["ref"]["record_id"]
    workspaces.register("Selected", root)
    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    other_id = _init(other)
    _prompt(other, "prepare-recovery")
    # Simulate an absent binding in isolation, with a prospective grant. No removal.
    _grant(RecordHost(other_id), FIRST, GRANTS)
    before = _evidence(space), _evidence((other, other_id))
    _hidden(other, FIRST)
    _denied(root, "-d", str(other), FIRST, "read", local)
    assert FIRST not in _inventory(root, "-d", str(other))
    assert FIRST in _inventory(other, "--directory", str(root))
    assert _success(other, "-w", "Selected", FIRST, "read", local)["data"]["record"] == record
    assert FIRST not in _inventory(root, entry=TRANSPORT)
    _denied(root, "capabilities", "--module", FIRST, entry=TRANSPORT, code="unknown_module")
    _denied(root, FIRST, "--help", entry=TRANSPORT)
    _denied(root, FIRST, "read", local, entry=TRANSPORT)
    _denied(root, FIRST, *CREATE, entry=TRANSPORT)
    _denied(root, FIRST, *CREATE[:-1], '{"secret":"Private oak"}', code="invalid_arguments")
    _denied(root, FIRST, *CREATE, "--revision", "2", code="invalid_arguments")
    _denied(root, FIRST, "create", "--revision", "1", *CREATE[3:], code="definition_revision_conflict")
    _denied(root, FIRST, "update", local, "--version", "2", "--revision", "2", "--request-id", "stale",
            "--fields", '{"label":"Private pine"}', code="record_revision_conflict")
    # EOF never approves a move to Trash.
    cancelled = _run(root, FIRST, "delete", local, "--version", "1", "--revision", "2", "--request-id", "cancel")
    assert cancelled.returncode == 1 and json.loads(cancelled.stdout)["status"] == "cancelled"
    assert not cancelled.stderr
    assert "Private oak" not in cancelled.stdout + cancelled.stderr
    assert (_evidence(space), _evidence((other, other_id))) == before
    assert _success(root, FIRST, "read", local)["data"]["record"] == record
    args = ("delete", local, "--version", "1", "--revision", "2", "--request-id", "trash")
    direct, prompt = terminal_run(root, FIRST, *args, "--json")
    assert not prompt and not direct.stderr and direct.returncode == 0
    assert json.loads(direct.stdout)["data"]["deleted"]
    replay, prompt = terminal_run(root, "definitions", "records", "delete", record["reference"], *args[2:], "--json")
    assert not prompt and replay.stdout == direct.stdout
    assert _success(root, FIRST, "list")["data"]["items"] == []


def test_no_record_calls_and_exact_response_rights(space, tmp_path, monkeypatch):
    from test_next_cli import invoke

    root, identity = space
    host = RecordHost(identity)
    _grant(host, FIRST, GRANTS)
    _prompt(root, "activate", _revision(tmp_path / "module.json", FIRST, 1, EXTENDED))

    def unexpected(*args, **kwargs):
        pytest.fail("Discovery must not invoke a record operation")

    for method in ("record", "page", "change", "create_receipt"):
        monkeypatch.setattr(RecordStorage, method, unexpected)
    monkeypatch.setattr(RecordHost, "call", unexpected)
    with invocation_scope(None, {"read", "write"}), pytest.raises(ProfileError, match="local owner"):
        host.discover_modules(root)
    with pytest.raises(ProfileError) as error:
        host.discover_modules(tmp_path)
    assert error.value.code == "profile_mismatch"
    for missing, expected in (
        ("record.read", {"list", "search", "delete"}), ("effect.read", {"delete"}),
        ("effect.write", {"read", "list", "search"}), ("definition.read", set()), ("definition.use", set()),
    ):
        _grant(host, FIRST, GRANTS - {missing})
        operations = tuple(sorted(f"record.{name}" for name in expected))
        assert host.discover_modules(root) == ({FIRST: operations} if expected else {})
        before = _evidence(space)
        code, out, err = invoke(root, "-d", str(root), "capabilities", "--module", FIRST, "--schema", "--json")
        assert _evidence(space) == before
        if not expected:
            assert code == 1 and not out and json.loads(err)["code"] == "unknown_module"
            continue
        assert code == 0 and not err and "Private draft" not in out
        entry, = json.loads(out)["modules"]
        assert entry["record_commands"] == sorted(expected)
        assert [op["command"] for op in entry["commands"]] == [[FIRST, op] for op in sorted(expected)]
        assert ("retrieval" in entry) == ("read" in expected)
        for op in entry["commands"]:
            assert op["json"] and "MODULE:" not in op["usage"]
            assert all(p["name"] not in {"module", "reference"} for p in op["parameters"])
            if op["command"][-1] == "delete":
                assert {p["name"] for p in op["parameters"] if p["required"]} == {
                    "record_id", "--revision", "--version", "--request-id",
                }
                assert "RECORD_ID" in op["usage"]
    _grant(host, FIRST, set())
    _hidden(root, FIRST)


def test_conflicts_and_revocation_after_resolution(space, tmp_path, monkeypatch):
    root, identity = space
    host = RecordHost(identity)
    _grant(host, FIRST, GRANTS)
    _prompt(root, "activate", _revision(tmp_path / "module.json", FIRST, 1, DEFAULT))
    monkeypatch.chdir(root)
    original = RecordHost.discover_modules
    runner = CliRunner()

    def conflicting(self, workspace):
        return {**original(self, workspace), "notes": ("record.create",), "companies": ("record.list",),
                "organizations": ("record.read",), "definitions": ("record.update",),
                SECOND: ("record.read", "record.read")}

    monkeypatch.setattr(RecordHost, "discover_modules", conflicting)
    result = runner.invoke(app, ["modules", "list", "--json"])
    assert result.exit_code == 0, result.output
    rows = json.loads(result.stdout)["modules"]
    assert [row["name"] for row in rows if "record_commands" in row] == [FIRST]
    assert runner.invoke(app, [SECOND, "read", "--help"]).exit_code == 1
    for builtin in ("notes", "organizations", "companies", "definitions"):
        assert runner.invoke(app, [builtin, "--help"]).exit_code == 0

    def revoke(self, workspace):
        commands = original(self, workspace)
        _grant(self, FIRST, GRANTS - {"record.create"})
        return commands

    monkeypatch.setattr(RecordHost, "discover_modules", revoke)
    before = _state(identity), _fingerprint(root)
    result = runner.invoke(app, [FIRST, "create", "--revision", "1", *CREATE[3:], "--json"])
    assert result.exit_code == 1 and not result.stdout
    assert json.loads(result.stderr)["code"] == "operation_unavailable"
    assert "Private oak" not in result.stderr
    assert (_state(identity), _fingerprint(root)) == before
