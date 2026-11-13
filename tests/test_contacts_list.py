"""Contacts list projections use synthetic data in isolated SQLite workspaces."""

import json

import pytest
from typer.testing import CliRunner

from cerebro.core import main_router as cli
from cerebro.core.profiles import register_profile
from cerebro.modules import contacts


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    root = tmp_path / "workspace"
    root.mkdir(mode=0o700)
    register_profile(root)
    contacts.install_contacts(root)
    monkeypatch.chdir(root)
    return root


def invoke(*args):
    result = CliRunner().invoke(cli.app, ["modules", "contacts", "list", *args])
    assert result.exit_code == 0, result.output
    assert result.stderr == ""
    payload = json.loads(result.stdout)
    assert set(payload) == {"status", "contacts"}
    assert payload["status"] == "success"
    assert isinstance(payload["contacts"], list)
    return payload["contacts"]


@pytest.mark.parametrize("level", [(), ("short",), ("standard",), ("full",)])
def test_empty_database(workspace, level):
    assert invoke(*level) == []


@pytest.mark.parametrize("level", [(), ("short",), ("standard",), ("full",)])
def test_minimal_contact_omits_null_and_empty_fields(workspace, level):
    contact = contacts.create_contact(workspace, "Ilija")
    expected = {"id": contact["id"], "name": "Ilija"}
    if level in (("standard",), ("full",)):
        expected["is_favorite"] = False
    if level == ("full",):
        expected.update(created_at=contact["created_at"], updated_at=contact["updated_at"])
    assert invoke(*level) == [expected]
    assert contacts.list_contacts(workspace) == [contact]


@pytest.mark.parametrize("level", [(), ("short",), ("standard",), ("full",)])
def test_detail_levels_preserve_structured_data_and_database(workspace, level):
    target = contacts.create_contact(workspace, "Ilija")
    common = {
        "name": "Marko", "surname": "Petrović", "middle_name": "Milan", "nickname": "Maki",
        "phone": "+381601234567", "fixed_phone": "011123456", "additional_phone": "061123456",
        "business_phone": "062123456", "email": "marko@example.test",
        "business_email": "marko@company.test", "other_email": "other@example.test",
        "company": "Example", "position": "Engineer", "is_favorite": False,
        "groups": ["Work"], "tags": ["VIP"], "relations": [{"type": "friend", "target_id": target["id"]}],
    }
    extra = {
        "notes": "Large notes " * 100, "dob": "1990-01-01", "city": "Belgrade",
        "social_profiles": '{"example":"https://example.test/marko"}',
    }
    contact = contacts.create_contact(workspace, **common, **extra)
    database = workspace / ".cerebro/contacts/contacts.sqlite3"
    before = database.read_bytes()
    original = contacts.list_contacts(workspace)
    expected = {"id": contact["id"], "name": common["name"], "surname": common["surname"],
                "relations": common["relations"]}
    if level in (("standard",), ("full",)):
        expected.update(common)
    if level == ("full",):
        expected.update(extra, mobile_phone=common["phone"], personal_email=common["email"],
                        created_at=contact["created_at"], updated_at=contact["updated_at"])
    assert invoke(*level)[1] == expected
    assert database.read_bytes() == before
    assert contacts.list_contacts(workspace) == original


@pytest.mark.parametrize("invalid", ["4", "abc", "1", "2", "3", "SHORT", "", "--unknown"])
def test_invalid_details_return_json_errors_without_changes(workspace, invalid):
    database = workspace / ".cerebro/contacts/contacts.sqlite3"
    before = database.read_bytes()
    result = CliRunner().invoke(cli.app, ["modules", "contacts", "list", invalid])
    assert result.exit_code != 0
    assert result.stdout == ""
    error = json.loads(result.stderr)
    assert error["status"] == "error"
    assert error["code"] == "invalid_arguments"
    if invalid != "--unknown":
        assert all(value in error["error"] for value in ("short", "standard", "full"))
    assert database.read_bytes() == before


def test_list_help_explains_levels(workspace):
    result = CliRunner().invoke(cli.app, ["modules", "contacts", "list", "--help"], color=False)
    assert result.exit_code == 0
    for text in ("short", "standard", "full", "default", "notes", "timestamps"):
        assert text in result.stdout


def test_projection_preserves_zero_false_and_input():
    record = {"id": 0, "name": "Synthetic", "is_favorite": False, "notes": None,
              "relations": [], "metadata": {}, "count": 0}
    assert cli.contact_list_record(record, cli.ContactListDetail.full) == {
        "id": 0, "name": "Synthetic", "is_favorite": False, "count": 0,
    }
    assert record["notes"] is None and record["relations"] == [] and record["metadata"] == {}
