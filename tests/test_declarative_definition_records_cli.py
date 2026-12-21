"""D2d.3 CLI acceptance in fresh synthetic VM workspaces, one process per invocation."""

import json
import subprocess
import sys

import pytest

from cerebro.application.definitions import record_recovery
from cerebro.application.definitions.record_host import RecordHost
from cerebro.application.definitions.record_pilot import Confirmation
from cerebro.core import profiles, workspaces
from cerebro.mutation import _fingerprint
from cerebro.recovery_storage import RecoveryStorage
from test_declarative_definition_rights_cli import TRANSPORT
from test_declarative_definitions_cli import (
    APIARY, CARS, FIXTURES, RIGHTS, _deny, _ok, _prompt, _run, _state, workspace as workspace,
)


BASE = {"definition.read", "definition.use", "effect.read"}
READS = BASE | {"record.read", "record.list", "record.search"}
SETUP = RIGHTS | READS | {"record.create", "record.delete"}


def _grant(host, module, rights):
    host.set_rights(module, rights, expected_revision=host.rights(module)[0], approved=True)


def _prepare(workspace, module, source, rows):
    root, identity = workspace
    host = RecordHost(identity)
    _grant(host, module, SETUP)
    _prompt(root, "activate", source)
    return [host.call(module, "record.create", {"fields": fields}, revision=1,
                      request_id=f"seed-{index}")["record"] for index, fields in enumerate(rows)]


def _evidence(workspace):
    root, identity = workspace
    return _state(identity), _fingerprint(root), _fingerprint(RecoveryStorage().root / identity)


def _records(root, *args):
    return _ok(root, "records", *args)


def _unavailable(root, *args):
    error = _deny(root, "operation_unavailable", "records", *args)
    for private in ("fields", "items", "Košnica", "Private", str(root), str(RecoveryStorage().root)):
        assert private not in error


@pytest.fixture
def hives(workspace):
    return _prepare(workspace, APIARY, FIXTURES / "apiary.json", [
        {"label": "Košnica A", "inspection": "2026-01-01", "occupied": False, "honey_kg": 0},
        {"label": "Košnica B", "inspection": "2026-01-02", "occupied": True, "honey_kg": 2.5},
        {"label": "Košnica C", "inspection": "2026-01-03", "occupied": True, "honey_kg": 5},
        {"label": "Rezerva", "inspection": "2026-01-04", "occupied": False, "honey_kg": 5},
        {"label": "true", "inspection": "2026-01-05", "occupied": False, "honey_kg": None},
        {"label": "A:B", "inspection": "2026-01-06", "occupied": True},
    ])


def test_help_no_grant_or_initialization_and_nonlocal_denial(workspace, tmp_path, monkeypatch):
    root, identity = workspace
    monkeypatch.setenv("COLUMNS", "120")
    before = _evidence(workspace)
    help_result = _run(tmp_path, "definitions", "records", "--help", human=True)
    assert help_result.returncode == 0
    assert all(word in help_result.stdout for word in ("read", "list", "search", "draft"))
    assert "Recovery" in help_result.stdout
    for args in (("read", "user.vozila:abc"), ("list", "user.vozila"), ("search", "user.vozila", "X")):
        help_result = _run(tmp_path, "definitions", "records", args[0], "--help", human=True)
        assert help_result.returncode == 0 and "--revision" in help_result.stdout
        if args[0] != "read":
            assert all(option in help_result.stdout for option in ("--filter", "--limit", "--offset"))
        else:
            assert "data.record.reference" in help_result.stdout and "data.items[].reference" in help_result.stdout
        _deny(tmp_path, "workspace_not_registered", "records", *args)
        _unavailable(root, *args)
        result = _run(root, "definitions", "records", *args, entry=TRANSPORT)
        assert result.returncode == 1 and not result.stdout
        assert json.loads(result.stderr)["code"] == "not_authorized"
    assert RecordHost(identity).rights("user.vozila") == (0, frozenset())
    assert not (tmp_path / ".cerebro").exists()
    assert _evidence(workspace) == before


def test_references_and_guide_pages_in_both_formats(workspace, hives, monkeypatch):
    root, _ = workspace
    monkeypatch.setenv("COLUMNS", "100")
    before = _evidence(workspace)
    search = ("search", APIARY, "Košnica", "--filter", "honey_kg:gte:2.5")
    for args, expected in ((("list", APIARY), hives), (search, hives[1:3])):
        seen = []
        for index, original in enumerate(sorted(expected, key=lambda row: row["ref"]["record_id"])):
            page = _records(root, *args, "--limit", "1", "--offset", str(index), "--revision", "1")
            assert page["revision"] == 1 and page["module_id"] == APIARY
            assert page["next_offset"] == (index + 1 if index + 1 < len(expected) else None)
            item, = page["items"]
            reference = item["reference"]
            assert reference == f'{APIARY}:{original["ref"]["record_id"]}'
            assert item == {**original, "reference": reference}
            seen.append(reference)
        assert len(set(seen)) == len(expected)
        assert _records(root, "read", reference)["record"] == item

        human = _run(root, "definitions", "records", *args, "--limit", "1", human=True)
        assert human.returncode == 0 and "Next offset: 1" in human.stdout
        copied, = [line.strip().removeprefix("Reference: ") for line in human.stdout.splitlines()
                   if line.strip().startswith("Reference: ")]
        assert copied == seen[0]
        opened = _run(root, "definitions", "records", "read", copied, human=True)
        assert opened.returncode == 0 and copied in opened.stdout and "Fields:" in opened.stdout
        assert _records(root, "read", copied)["record"]["reference"] == copied
    last = _run(root, "definitions", "records", *search, "--offset", "1", human=True)
    assert last.returncode == 0 and "End of results." in last.stdout
    empty = _run(root, "definitions", "records", "search", APIARY, "absent", human=True)
    assert empty.returncode == 0 and "No results." in empty.stdout and "End of results." in empty.stdout
    result = _run(root, "--json", "definitions", "records", "search", APIARY, "absent", human=True)
    assert result.returncode == 0
    assert json.loads(result.stdout) == {
        "status": "success", "operation": "definitions.records.search",
        "data": {"module_id": APIARY, "revision": 1, "items": [], "next_offset": None},
    }
    assert _evidence(workspace) == before


def test_search_does_not_imply_list_or_read(workspace, monkeypatch):
    root, _ = workspace
    module = "user.field_notes"
    source = root / "notes.json"
    document = json.loads((FIXTURES / "cars-r1.json").read_bytes())
    document["id"] = module
    document["fields"] = {
        "items": {"type": "string"}, "tags": {"type": "array", "items": {"type": "string"}},
    }
    document["operations"] = [pin for pin in document["operations"]
                              if pin["id"] in {"record.create", "record.search"}]
    source.write_text(json.dumps(document), encoding="utf-8")
    _prepare(workspace, module, source, [{"items": "Private\nReference: spoof", "tags": ["A"]}])
    before = _evidence(workspace)
    item, = _records(root, "search", module, "Private")["items"]
    monkeypatch.setenv("COLUMNS", "32")
    human = _run(root, "definitions", "records", "search", module, "Private", human=True)
    assert human.returncode == 0 and f'Reference: {item["reference"]}' in human.stdout.splitlines()
    assert "Reference: spoof" not in human.stdout.splitlines()
    _deny(root, "invalid_arguments", "records", "search", module, "Private", "--filter", 'tags:eq:["A"]')
    _unavailable(root, "list", module)
    _unavailable(root, "read", item["reference"])
    assert _evidence(workspace) == before


def test_authorized_module_still_requires_local_owner_and_existing_catalog(workspace, hives, tmp_path, monkeypatch):
    root, identity = workspace
    reference = _records(root, "list", APIARY)["items"][0]["reference"]
    before = _evidence(workspace)
    calls = (("read", reference), ("list", APIARY), ("search", APIARY, "Košnica"))
    for args in calls:
        denied = _run(root, "definitions", "records", *args, entry=TRANSPORT)
        assert denied.returncode == 1 and not denied.stdout
        assert json.loads(denied.stderr)["code"] == "not_authorized"
    assert _evidence(workspace) == before
    home = tmp_path / "empty-home"
    home.mkdir(mode=0o700)
    monkeypatch.setenv("HOME", str(home))
    for key in ("CONFIG", "STATE", "DATA", "CACHE"):
        monkeypatch.setenv(f"XDG_{key}_HOME", str(home / key.lower()))
    for args in calls:
        denied = _run(root, "definitions", "records", *args)
        assert denied.returncode == 1 and not denied.stdout
        assert json.loads(denied.stderr)["status"] == "error"
        for private in (identity, reference, str(root), str(home), ".cerebro", "record-policy.json", "Košnica"):
            assert private not in denied.stderr
    assert not list(home.iterdir())


def test_typed_filters_and_literal_search(workspace, hives):
    root, _ = workspace
    before = _evidence(workspace)
    for condition, indices in (
        ("honey_kg:eq:2.5", [1]), ("honey_kg:lt:2.5", [0]), ("honey_kg:lte:2.5", [0, 1]),
        ("honey_kg:gt:2.5", [2, 3]), ("honey_kg:gte:2.5", [1, 2, 3]), ("honey_kg:eq:null", [4]),
        ("occupied:eq:false", [0, 3, 4]), ("occupied:eq:true", [1, 2, 5]), ('label:eq:"Košnica B"', [1]),
        ('label:eq:"true"', [4]), ('label:eq:"A:B"', [5]),
        ('inspection:eq:"2026-01-02"', [1]),
    ):
        page = _records(root, "list", APIARY, "--filter", condition)
        expected = sorted(hives[index]["ref"]["record_id"] for index in indices)
        assert [item["ref"]["record_id"] for item in page["items"]] == expected
        assert page["next_offset"] is None
    assert _records(root, "search", APIARY, "%")["items"] == []
    assert _records(root, "search", APIARY, "Košnica", "--filter", 'label:eq:"Rezerva"')["items"] == []
    for args in (("list", APIARY), ("search", APIARY, "Košnica")):
        for condition in ("", "label", "occupied:eq:", "label:eq:word", 'missing:eq:"A"', "occupied:gt:true",
                          "honey_kg:eq:false", 'honey_kg:eq:"5"', "occupied:eq:1", 'occupied:eq:"true"',
                          "label:eq:true", "label:eq:1", 'label:lt:"K"', 'inspection:eq:"2026-02-29"',
                          "honey_kg:gt:null", "honey_kg:ne:5", "honey_kg:eq:NaN", "honey_kg:eq:1e999",
                          "honey_kg:eq:{}", "honey_kg:eq:[5]", "honey_kg:eq:5:6"):
            _deny(root, "invalid_arguments", "records", *args, "--filter", condition)
        for second in ("occupied:eq:true", "honey_kg:gte:0"):
            _deny(root, "invalid_arguments", "records", *args, "--filter", "occupied:eq:true", "--filter", second)
    assert _evidence(workspace) == before


def test_default_and_boundary_pages_and_search_length(workspace):
    root, _ = workspace
    text = "Š" * 256
    rows = _prepare(workspace, CARS, FIXTURES / "cars-r1.json", [{"model": text + str(n)} for n in range(26)])
    expected = sorted(row["ref"]["record_id"] for row in rows)
    for args in (("list", CARS), ("search", CARS, text)):
        first = _records(root, *args)
        assert first["next_offset"] == 25 and len(first["items"]) == 25
        last = _records(root, *args, "--offset", str(first["next_offset"]), "--limit", "100")
        assert last["next_offset"] is None
        assert [row["ref"]["record_id"] for row in first["items"] + last["items"]] == expected
        end = _records(root, *args, "--offset", "1000000")
        assert end["items"] == [] and end["next_offset"] is None
        for flag, value in (("--limit", "0"), ("--limit", "101"), ("--limit", "1.5"),
                            ("--offset", "-1"), ("--offset", "1000001"), ("--revision", "0")):
            _deny(root, "invalid_arguments", "records", *args, flag, value)
    assert len(_records(root, "search", CARS, "Š", "--limit", "100")["items"]) == 26
    for invalid in ("", text + "Š"):
        _deny(root, "invalid_arguments", "records", "search", CARS, invalid)


def test_exact_rights_per_operation_and_revocation_between_pages(workspace, hives):
    root, identity = workspace
    host = RecordHost(identity)
    page = _records(root, "list", APIARY, "--limit", "1")
    reference = page["items"][0]["reference"]
    for args in (("read", reference), ("list", APIARY), ("search", APIARY, "Košnica")):
        required = BASE | {f"record.{args[0]}"}
        _grant(host, APIARY, required)
        assert _records(root, *args).get("record" if args[0] == "read" else "items")
        for missing in sorted(required):
            _grant(host, APIARY, required - {missing})
            _unavailable(root, *args)
    _grant(host, APIARY, READS)
    first = _records(root, "search", APIARY, "Košnica", "--limit", "1")
    _prompt(root, "rights", "revoke", APIARY, str(host.rights(APIARY)[0]))
    before = _evidence(workspace)
    _unavailable(root, "read", reference)
    _unavailable(root, "list", APIARY, "--offset", str(page["next_offset"]))
    _unavailable(root, "search", APIARY, "Košnica", "--offset", str(first["next_offset"]))
    _unavailable(root, "search", APIARY, "absent")
    denied = _run(root, "definitions", "records", "read", reference, human=True)
    assert denied.returncode == 1 and not denied.stdout and "operation_unavailable" in denied.stderr
    assert reference not in denied.stderr and "Košnica" not in denied.stderr
    assert _evidence(workspace) == before


def test_selected_workspace_module_and_default_draft(workspace, hives, tmp_path):
    root, identity = workspace
    module = "user.vozila"
    path = root / "vozila.json"
    _ok(root, "draft", module, path)
    vehicle, = _prepare(workspace, module, path, [{"label": "Private car"}])
    reference = _records(root, "list", module)["items"][0]["reference"]
    assert _records(root, "read", reference)["record"]["ref"] == vehicle["ref"]
    _unavailable(root, "search", module, "Private")
    _unavailable(root, "list", "vozila")
    _unavailable(root, "list", "user.voz")
    _grant(RecordHost(identity), "user.unactivated", READS)
    before = _evidence(workspace)
    _unavailable(root, "list", "user.unactivated")
    _deny(root, "record_not_found", "records", "read", f'{module}:{hives[0]["ref"]["record_id"]}')
    for invalid in (module, module + ":", module + ":bad/id", reference + ":extra"):
        _deny(root, "invalid_arguments", "records", "read", invalid)
    assert _evidence(workspace) == before

    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    workspaces.register("Other", other)
    other_id = profiles.require_registration(other)["profile_id"]
    record_recovery._initialize_record_checkpoint(RecoveryStorage(), other_id, approved=True)
    other_car, = _prepare((other, other_id), module, path, [{"label": "Other car"}])
    for flag, value in (("-d", other), ("--workspace", "Other"), ("-w", other_id)):
        result = _run(root, flag, value, "definitions", "records", "list", module)
        assert result.returncode == 0 and "Private" not in result.stdout
        item, = json.loads(result.stdout)["data"]["items"]
        assert item["ref"] == other_car["ref"]
        denied = _run(root, flag, value, "definitions", "records", "read", reference)
        assert denied.returncode == 1 and not denied.stdout and "Private" not in denied.stderr
        assert json.loads(denied.stderr)["code"] == "record_not_found"
    _unavailable(other, "list", APIARY)
    assert _evidence(workspace) == before


def test_active_revision_disabled_module_and_stale_reference(workspace, tmp_path):
    root, identity = workspace
    host = RecordHost(identity)
    car, = _prepare(workspace, CARS, FIXTURES / "cars-r1.json", [{"model": "Private car"}])
    reference = _records(root, "search", CARS, "Private")["items"][0]["reference"]
    _prompt(root, "activate", FIXTURES / "cars-r2.json")
    calls = (("read", reference), ("list", CARS), ("search", CARS, "Private"))
    for args in calls:
        _deny(root, "definition_revision_conflict", "records", *args, "--revision", "1")
    _deny(root, "invalid_arguments", "records", "list", CARS, "--filter", "mileage:lte:1.5")
    assert _records(root, "list", CARS, "--filter", "mileage:lte:1")["items"] == []
    _prompt(root, "disable", CARS, "2")
    before = _evidence(workspace)
    for args in calls:
        _unavailable(root, *args)
        _unavailable(root, *args, "--revision", "2")
    assert _evidence(workspace) == before
    _prompt(root, "enable", CARS, "2")
    reopened = _records(root, "read", reference, "--revision", "2")
    assert reopened["revision"] == 2 and reopened["record"] == {**car, "reference": reference}
    source = subprocess.run(
        [sys.executable, "-m", "cerebro", "-d", root, "definitions", "records", "read", reference, "--json"],
        cwd=tmp_path, text=True, capture_output=True, timeout=90,
    )
    assert source.returncode == 0 and json.loads(source.stdout)["data"] == reopened

    request = Confirmation(identity, CARS, "record.delete", 2, car["ref"]["record_id"], car["version"])
    host.call(CARS, "record.delete", {"ref": car["ref"], "version": car["version"]}, revision=2,
              request_id="trash", approval=host.confirm(request, approved=True))
    before = _evidence(workspace)
    _deny(root, "record_not_found", "records", "read", reference)
    assert _records(root, "list", CARS)["items"] == []
    assert _records(root, "search", CARS, "Private")["items"] == []
    assert _evidence(workspace) == before
