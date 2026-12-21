"""Cross-module CLI confirmation in a fresh synthetic VM workspace."""

from test_declarative_definition_record_writes_cli import RETURN_RECORD, _delete, _successor, _trash, _update
from test_declarative_definition_records_cli import _records
from test_declarative_definition_rights_cli import ACTIVATE, _change
from test_declarative_definitions_cli import APIARY, CARS, FIXTURES, _deny, _prompt, _state, workspace as workspace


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
