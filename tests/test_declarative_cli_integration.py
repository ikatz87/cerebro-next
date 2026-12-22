"""Public first enrollment and cross-module confirmation in synthetic VM workspaces."""

import json

from cerebro.mutation import _fingerprint
from cerebro.recovery_storage import RecoveryStorage
from test_declarative_definition_record_writes_cli import RETURN_RECORD, _delete, _successor, _trash, _update
from test_declarative_definition_records_cli import _records
from test_declarative_definition_rights_cli import ACTIVATE, _change
from test_declarative_definitions_cli import (
    APIARY, CARS, FIXTURES, _deny, _empty_workspace, _init, _ok, _prompt, _run, _state, workspace as workspace,
)


def _public(root, *args):
    result = _run(root, *args)
    assert result.returncode == 0, (result.stdout, result.stderr)
    response = json.loads(result.stdout)
    assert response["status"] == "success"
    return response


def _snapshot(root, identity, expected):
    previous = _state(identity)
    snapshot = _public(root, "recovery", "snapshot", "--workspace", str(root))
    history = _public(root, "recovery", "list", "--workspace-id", identity)
    assert not history["invalid"] and history["valid"][1:] == previous
    latest = history["valid"][0]
    assert snapshot["generation_id"] == latest["manifest"]["generation_id"]
    assert latest["manifest"]["workspace_id"] == identity
    assert {"notes", "graph"} <= latest["state"]["databases"].keys()
    if expected is not None:
        assert [item["module_id"] for item in latest["state"]["record_inventory"]] == expected
        assert latest["state"]["covered_intent"]["generation_id"] == snapshot["generation_id"]


def test_public_first_enrollment_to_exact_record(tmp_path, monkeypatch):
    """Replay the guide in separate processes. Only observe storage from this process."""
    root = _empty_workspace(tmp_path, monkeypatch)
    identity = _init(root)
    note = _public(root, "notes", "create", "--title", "Proba", "--content", "Pre pripreme")["data"]["id"]
    assert _public(root, "notes", "get", note)["data"]["content"] == "Pre pripreme"
    _snapshot(root, identity, None)
    module, draft = "user.proba", "proba.json"
    catalog = RecoveryStorage().root / identity
    initial = set(catalog.iterdir())
    assert not any(path.name.startswith("record-") for path in initial)
    _ok(root, "draft", module, draft)
    before = _fingerprint(root), _fingerprint(catalog)
    _deny(root, "operation_unavailable", "activate", draft)
    assert (_fingerprint(root), _fingerprint(catalog)) == before

    prompt, result = _prompt(root, "prepare-recovery")
    selected = {"root": str(root), "profile_id": identity}
    assert prompt["workspace"] == selected and prompt["changes"]["rights_granted"] is False
    assert result == {"workspace": selected, "recovery_prepared": True,
                      "rights_granted": False, "modules_activated": False}
    assert set(catalog.iterdir()) == initial | {catalog / "record-checkpoint.json", catalog / "record-journal"}
    assert not list((catalog / "record-journal").iterdir())
    assert _fingerprint(root) == before[0]
    enrolled = _fingerprint(catalog)
    assert _ok(root, "rights", "show", module) == {"module_id": module, "rights_revision": 0, "rights": []}
    _deny(root, "operation_unavailable", "activate", draft)
    _deny(root, "declarative_publication_pending", "prepare-recovery")
    assert (_fingerprint(root), _fingerprint(catalog)) == (before[0], enrolled)

    _public(root, "notes", "update", note, "--content", "Posle pripreme")
    assert _public(root, "notes", "get", note)["data"]["content"] == "Posle pripreme"
    _snapshot(root, identity, [])
    assert _ok(root, "rights", "show", module)["rights"] == []
    proposal = json.loads((root / draft).read_bytes())
    proposal["operations"].append({"id": "record.update", "contract_version": 1})
    (root / draft).write_text(json.dumps(proposal))
    _prompt(root, "rights", "replace", module, "0", "definition.read", "definition.edit",
            "definition.activate", "effect.read", "effect.write")
    assert _prompt(root, "activate", draft)[1]["revision"] == 1
    _prompt(root, "rights", "replace", module, "1", "definition.read", "definition.use",
            "effect.read", "effect.write", "record.read", "record.create", "record.update")
    created = _records(root, "create", module, "--revision", "1", "--request-id", "proba-01",
                       "--fields", '{"label":"Prvi zapis"}')["record"]
    assert created["reference"].startswith(module + ":") and created["version"] == 1
    assert created["fields"] == {"label": "Prvi zapis"}
    saved = _fingerprint(root), _fingerprint(catalog)
    _deny(root, "declarative_publication_pending", "prepare-recovery")
    assert _records(root, "read", created["reference"])["record"] == created
    assert (_fingerprint(root), _fingerprint(catalog)) == saved
    prior = _state(identity)
    _public(root, "notes", "update", note, "--content", "Uz zapis")
    changed = _successor(identity, prior)
    assert changed[0]["state"]["record_inventory"] == prior[0]["state"]["record_inventory"]
    assert _records(root, "read", created["reference"])["record"] == created
    update = _update(created["reference"], '{"label":"Drugi unos"}', revision="1", request="proba-02")
    updated = _records(root, *update)["record"]
    assert updated["version"] == 2 and updated["reference"] == created["reference"]
    assert updated["fields"] == {"label": "Drugi unos"}
    _successor(identity, changed)
    _snapshot(root, identity, [module])
    assert _public(root, "notes", "get", note)["data"]["content"] == "Uz zapis"
    assert _records(root, "read", created["reference"])["record"] == updated
    human = _run(root, "notes", "get", note, human=True)
    assert human.returncode == 0 and "Uz zapis" in human.stdout


def _assert_generation(identity, prior, changed_module):
    """Check the complete inventory across one new, settled Recovery generation."""
    current = _successor(identity, prior)
    inventories = []
    for generation in (prior[0], current[0]):
        entries = generation["state"]["record_inventory"]
        assert len(entries) == 2 and {entry["module_id"] for entry in entries} == {CARS, APIARY}
        inventories.append({entry["module_id"]: entry["database_digest"] for entry in entries})
    before, after = inventories
    assert {module for module in before if before[module] != after[module]} == {changed_module}
    return current


def test_other_module_write_invalidates_open_trash_review(workspace):
    root, identity = workspace
    for module, source in ((CARS, "cars-r1.json"), (APIARY, "apiary.json")):
        _change(workspace, module, 0, ACTIVATE)
        _prompt(root, "activate", FIXTURES / source)
    _prompt(root, "activate", FIXTURES / "cars-r2.json")
    _change(workspace, CARS, 1, RETURN_RECORD | {"record.create", "record.delete", "record.list"})
    _change(workspace, APIARY, 1, RETURN_RECORD | {"record.create", "record.update", "record.search"})

    active = _state(identity)
    car = _records(root, "create", CARS, "--revision", "2", "--request-id", "van",
                   "--fields", '{"model":"Van"}')["record"]
    created = _assert_generation(identity, active, CARS)
    hive = _records(root, "create", APIARY, "--revision", "1", "--request-id", "hive",
                    "--fields", '{"label":"Hive","inspection":"2026-12-21","occupied":false}')["record"]
    before = _assert_generation(identity, created, APIARY)
    delete = _delete(car["reference"])

    def occupy_hive():
        update = _update(hive["reference"], '{"occupied":true}', revision="1")
        assert _records(root, *update)["record"]["version"] == 2

    # The car version is unchanged, but the reviewed workspace checkpoint has advanced.
    stale = _trash(workspace, delete, during=occupy_hive, error="confirmation_required")
    updated = _assert_generation(identity, before, APIARY)
    assert _records(root, "read", car["reference"])["record"] == car

    assert _trash(workspace, delete) != stale
    trashed = _assert_generation(identity, updated, CARS)
    _deny(root, "record_not_found", "records", "read", car["reference"])
    assert _records(root, "list", CARS)["items"] == []
    match, = _records(root, "search", APIARY, "Hive", "--filter", "occupied:eq:true")["items"]
    assert match["reference"] == hive["reference"] and match["version"] == 2
    assert _state(identity) == trashed
