"""Proverava doslovne filtere i kompatibilnost postojeće pretrage kontakata."""

import json

import pytest
from typer.testing import CliRunner

from cerebro.core import main_router as cli
from cerebro.core.profiles import ProfileError, register_profile
from cerebro.modules import contacts


NEW_TEXT_FILTERS = (
    ("first_name", "First name"), ("surname", "Surname"), ("email", "Email"),
    ("phone", "Phone"), ("company", "Company"), ("group", "Group"),
    ("country", "Country"), ("category", "Category"),
)


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    register_profile(tmp_path)
    contacts.install_contacts(tmp_path)
    monkeypatch.chdir(tmp_path)
    contacts.create_contact(
        tmp_path, "Ilija", surname="ŽIVKOVIĆ", city="Požarevac", tags=["Posao", "VIP", "Druženje"],
        phone="+381 (64) 123-456", email="owner@primer.test", company="Žito Trade", country="Srbija",
        groups=["Posao", "Druženje"], category="Partneri", is_favorite=True,
    )
    contacts.create_contact(tmp_path, "Marija", city="Požarevac", tags=["Porodica"])
    contacts.create_contact(
        tmp_path, "Ilija", city="Beograd", tags=["Posao"], phone="+38164123456",
        business_email="owner@primer.test", business_phone="555-123", company="Other",
        country="Srbija", groups=["Posao dodatno"], category="Partneri dodatno",
    )
    contacts.create_contact(tmp_path, "Other", email="ilija@example.test", city="Ilija", tags=["Ilija"])
    return tmp_path


@pytest.mark.parametrize("arguments,expected", [
    (["Ilija"], [1, 3, 4]),
    (["Iljia"], [1, 3, 4]),
    (["ilija@"], [4, 1, 3]),
    (["porodica"], [2]),
    (["--name", "ILIJA"], [1, 3]),
    (["-n", "živković"], [1]),
    (["--city", "POŽAREVAC"], [1, 2]),
    (["-c", "beograd"], [3]),
    (["--tag", "posao"], [1, 3]),
    (["-t", "vip"], [1]),
    (["--tag", "DRUŽENJE"], [1]),
    (["--city", "Požarevac", "--name", "Ilija"], [1]),
    (["--city", "Požarevac", "--tag", "posao"], [1]),
    (["Ilija", "--city", "Požarevac"], [1]),
    (["--name", "Ilija", "--city", "Požarevac", "--tag", "posao"], [1]),
    (["živković", "--name", "Ilija"], [1]),
    (["Marija", "--name", "Ilija"], []),
    (["--name", "Iljia"], []),
    (["--tag", "Požarevac"], []),
    (["--city", "posao"], []),
    (["--tag", '["Posao"]'], []),
    (["--tag", "sao"], [1, 3]),
    (["--city", "Požarevac", "--limit", "1"], [1]),
    (["--first-name", "ILIJA"], [1, 3]),
    (["--first-name", "živković"], []),
    (["--surname", "živković"], [1]),
    (["--surname", "Ilija"], []),
    (["--email", "OWNER@PRIMER"], [1]),
    (["--phone", "38164123456"], [1, 3]),
    (["--phone", "+381 (64) 123-456"], [1, 3]),
    (["--phone", "123-456"], [1, 3]),
    (["--phone", "555123"], []),
    (["--company", "ŽITO"], [1]),
    (["--country", "SRB"], [1, 3]),
    (["--group", "POSAO"], [1]),
    (["--group", "DRUŽENJE"], [1]),
    (["--group", "Pos"], []),
    (["--group", '["Posao"]'], []),
    (["--category", "PARTNERI"], [1]),
    (["--category", "Partner"], []),
    (["--favorite"], [1]),
    (["--no-favorite"], [2, 3, 4]),
    (["--no-favorite", "--name", "Ilija"], [3]),
    (["--favorite", "--city", "Beograd"], []),
    (["živković", "--first-name", "Ilija", "--group", "Posao"], [1]),
    (["--name", "Ilija", "--first-name", "Marija"], []),
    (["--first-name", "Iljia"], []),
    (["--name", "Ilija", "--city", "Požarevac", "--tag", "Posao", "--first-name", "Ilija",
      "--surname", "živković", "--email", "OWNER@", "--phone", "123456", "--company", "Žito",
      "--group", "Posao", "--country", "Srbija", "--category", "Partneri", "--favorite"], [1]),
])
def test_find_filters_and_legacy_json(workspace, arguments, expected):
    result = CliRunner().invoke(cli.app, ["modules", "contacts", "find", *arguments])
    assert result.exit_code == 0, result.output
    assert result.stderr == ""
    payload = json.loads(result.stdout)
    assert set(payload) == {"status", "contacts"}
    assert payload["status"] == "success"
    assert [contact["id"] for contact in payload["contacts"]] == expected
    assert all(isinstance(contact["tags"], list) for contact in payload["contacts"])


@pytest.mark.parametrize("arguments,code,message", [
    ([], "invalid_contact", "Provide a query"),
    ([""], "invalid_contact", "Query must contain"),
    ([" ", "--city", "Požarevac"], "invalid_contact", "Query must contain"),
    *[([flag], "invalid_arguments", "requires an argument") for flag in ("--name", "--city", "--tag")],
    *[([flag, value], "invalid_contact", f"{label} must contain")
      for flag, label in (("--name", "Name"), ("--city", "City"), ("--tag", "Tag"))
      for value in ("", "  ", "x" * 201)],
    (["--city", "X", "--limit", "0"], "invalid_arguments", "0"),
    *[(["--" + field.replace("_", "-")], "invalid_arguments", "requires an argument")
      for field, label in NEW_TEXT_FILTERS],
    *[(["--" + field.replace("_", "-"), value], "invalid_contact", f"{label} must contain")
      for field, label in NEW_TEXT_FILTERS for value in ("", "  ", "x" * 201)],
    *[(["--phone", value], "invalid_contact", "Phone must contain digits")
      for value in ("+", "() -", "abc123", "12%", "12+34", "１２３")],
])
def test_find_invalid_arguments_are_json(workspace, arguments, code, message):
    result = CliRunner().invoke(cli.app, ["modules", "contacts", "find", *arguments])
    assert result.exit_code != 0
    assert result.stdout == ""
    payload = json.loads(result.stderr)
    assert payload["status"] == "error"
    assert payload["code"] == code
    assert message in payload["error"]


@pytest.mark.parametrize("field", ["name", "city", "tag", "first_name", "surname", "email",
                                   "company", "group", "country", "category"])
@pytest.mark.parametrize("value", ["%", "_", "'; DROP TABLE contacts;--"])
def test_filter_metacharacters_are_literal_text(workspace, field, value):
    assert contacts.find_contacts(workspace, **{field: value}) == []
    contact = contacts.create_contact(
        workspace, value, surname=value, city=value, tags=[value], email=value,
        company=value, groups=[value], country=value, category=value,
    )
    assert contacts.find_contacts(workspace, **{field: value}) == [contact]
    assert len(contacts.list_contacts(workspace)) == 5


@pytest.mark.parametrize("field", ["name", "city", "tag", *(field for field, label in NEW_TEXT_FILTERS)])
def test_filter_api_rejects_invalid_text(workspace, field):
    with pytest.raises(ProfileError, match="must be text"):
        contacts.find_contacts(workspace, **{field: ["Posao"]})


@pytest.mark.parametrize("value", [0, 1, "false", [], ""])
def test_favorite_api_requires_boolean(workspace, value):
    with pytest.raises(ProfileError, match="Favorite must be a boolean"):
        contacts.find_contacts(workspace, favorite=value)


@pytest.mark.parametrize("field,value", [
    ("name", "Marija"), ("city", "Beograd"), ("tag", "Porodica"),
    ("first_name", "Marija"), ("surname", "Other"), ("email", "missing@"),
    ("phone", "000"), ("company", "Other"), ("group", "Pos"),
    ("country", "Other"), ("category", "Partner"), ("favorite", False),
])
def test_each_filter_must_match_when_combined(workspace, field, value):
    filters = dict(name="Ilija", city="Požarevac", tag="Posao", first_name="Ilija", surname="živković",
                   email="owner@", phone="123456", company="Žito", group="Posao", country="Srbija",
                   category="Partneri", favorite=True)
    filters[field] = value
    assert contacts.find_contacts(workspace, **filters) == []


def test_find_help_explains_filter_contract(workspace):
    result = CliRunner().invoke(cli.app, ["modules", "contacts", "find", "--help"], color=False)
    assert result.exit_code == 0
    help_text = " ".join(result.stdout.replace("│", " ").split())
    for description in ("Without filters", "fuzzy matching", "literal substrings", "AND",
                        "positional query", "name/surname filter", "first name or surname",
                        "Search city", "plain text", "--name", "--city", "--tag",
                        "--first-name", "--surname", "--email", "--phone", "--company", "--group",
                        "--country", "--category", "--favorite", "--no-favorite", "Examples:",
                        "exact matching", "phones match digits"):
        assert description in help_text
