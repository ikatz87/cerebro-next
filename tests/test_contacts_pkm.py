"""PKM provere koriste izolovane profile, stvarnu SQLite bazu i sintetičke podatke."""

import json
import os
import sqlite3
import time

import pytest
from typer.testing import CliRunner

from cerebro.core import main_router as cli
from cerebro.core.profiles import ProfileError, register_profile
from cerebro.modules import contacts


LEGACY_TEXT_FIELDS = (
    "nickname", "dob", "gender", "photo_path", "fixed_phone", "additional_phone",
    "business_phone", "personal_email", "business_email", "other_email", "street",
    "city", "country", "category", "notes", "tags", "company", "position",
    "middle_name", "name_day", "anniversary", "website", "social_profiles",
    "preferred_contact_method", "language", "timezone", "meeting_details",
)
V2_PROFILE_SQL = (
    "CREATE TABLE profile (singleton INTEGER PRIMARY KEY CHECK (singleton = 1), "
    "root TEXT NOT NULL, uid INTEGER NOT NULL, profile_id TEXT NOT NULL, "
    "schema_version INTEGER NOT NULL, module TEXT NOT NULL)"
)
V2_CONTACTS_SQL = (
    "CREATE TABLE contacts (id INTEGER PRIMARY KEY, name TEXT NOT NULL, "
    "surname TEXT NOT NULL, mobile_phone TEXT NOT NULL, "
    + ", ".join(f"{field} TEXT" for field in LEGACY_TEXT_FIELDS)
    + ", is_favorite BOOLEAN NOT NULL DEFAULT 0 CHECK (is_favorite IN (0, 1)), "
    "UNIQUE (name, surname, mobile_phone))"
)


@pytest.fixture
def workspace(tmp_path):
    root = tmp_path / "profile"
    root.mkdir(mode=0o700)
    register_profile(root)
    contacts.install_contacts(root)
    return root


def database(root):
    return root / ".cerebro/contacts/contacts.sqlite3"


def test_only_name_is_required_and_storage_has_no_duplicate_email_phone_columns(workspace):
    contact = contacts.create_contact(workspace, "Marija")
    assert contact["name"] == "Marija"
    assert contact["surname"] is None
    assert contact["phone"] is None and contact["email"] is None
    assert contact["mobile_phone"] is None and contact["personal_email"] is None
    assert contact["groups"] == contact["tags"] == contact["relations"] == []
    assert contact["created_at"] and contact["updated_at"]
    assert contacts.list_contacts(workspace) == [contact]
    with sqlite3.connect(database(workspace)) as connection:
        columns = {row[1]: row for row in connection.execute("PRAGMA table_info(contacts)")}
        assert "email" in columns and "phone" in columns
        assert "personal_email" not in columns and "mobile_phone" not in columns
        assert columns["groups"][2].upper() == "JSON"
        assert columns["tags"][2].upper() == "JSON"
        assert "relations" not in columns
        relation_columns = {row[1] for row in connection.execute("PRAGMA table_info(relations)")}
        assert relation_columns == {"id", "contact_id", "target_id", "type", "recorded_at",
                                    "event_date", "ended_at", "end_event_date", "replacement_id"}
        assert connection.execute("SELECT COUNT(*) FROM relation_types").fetchone() == (20,)
        assert columns["name"][3] == 1
        assert columns["phone"][3] == columns["email"][3] == 0
        sql = connection.execute("SELECT sql FROM sqlite_master WHERE name = 'contacts'").fetchone()[0]
        assert "AUTOINCREMENT" in sql


def test_canonical_and_legacy_scalar_aliases_are_consistent(workspace):
    canonical = contacts.create_contact(workspace, "Canonical", email="one@example.test", phone="123")
    legacy = contacts.create_contact(workspace, "Legacy", personal_email="two@example.test", mobile_phone="456")
    assert canonical["email"] == canonical["personal_email"] == "one@example.test"
    assert canonical["phone"] == canonical["mobile_phone"] == "123"
    assert legacy["email"] == legacy["personal_email"] == "two@example.test"
    assert legacy["phone"] == legacy["mobile_phone"] == "456"
    with pytest.raises(ProfileError):
        contacts.create_contact(workspace, "Conflict", phone="111", mobile_phone="222")
    with pytest.raises(ProfileError):
        contacts.create_contact(workspace, "Conflict", email="a@example.test", personal_email="b@example.test")
    assert len(contacts.list_contacts(workspace)) == 2


def test_json_arrays_roundtrip_and_notes_allow_multiline(workspace):
    tags = ["VIP", 'Client "Special"', "Porodica"]
    groups = ["Work", "Family"]
    contact = contacts.create_contact(
        workspace, "Marija", groups=json.dumps(groups), tags=tags,
        notes="Met at conference.\nFollow up next week.",
    )
    assert contact["groups"] == groups and contact["tags"] == tags
    assert "\n" in contact["notes"]
    assert contacts.list_contacts(workspace) == [contact]
    with sqlite3.connect(database(workspace)) as connection:
        row = connection.execute('SELECT "groups", tags FROM contacts').fetchone()
        assert [json.loads(value) for value in row] == [groups, tags]
        assert connection.execute("SELECT COUNT(*) FROM relations").fetchone()[0] == 0


@pytest.mark.parametrize("field,value", [
    ("groups", "not-json"), ("groups", '{}'), ("groups", '[1]'),
    ("groups", '["Work", null]'), ("tags", '{"VIP":true}'),
    ("tags", '[true]'), ("tags", '[""]'), ("tags", '["bad\\u0000tag"]'),
    ("relations", '{}'), ("relations", '["spouse"]'),
    ("relations", '[{"type":"spouse","target_id":true}]'),
    ("relations", '[{"type":"spouse","target_id":-1}]'),
    ("relations", '[{"type":"spouse"}]'),
    ("relations", '[{"type":"","target_id":1}]'),
])
def test_invalid_json_fields_do_not_create_records(workspace, field, value):
    with pytest.raises(ProfileError):
        contacts.create_contact(workspace, "Invalid", **{field: value})
    assert contacts.list_contacts(workspace) == []


def test_get_resolves_ids_to_current_names_without_storing_names(workspace):
    target = contacts.create_contact(workspace, "Ilija", surname="Pavlovic")
    relation = {"type": "spouse", "target_id": target["id"]}
    source = contacts.create_contact(workspace, "Marija", relations=[relation])
    result = contacts.get_contact(workspace, source["id"])
    assert result["relations"] == [relation]
    resolved = result["resolved_relations"]
    assert len(resolved) == 1
    assert resolved[0]["target_id"] == target["id"]
    assert resolved[0]["type"] == "spouse"
    assert resolved[0]["target_name"] == "Ilija Pavlovic"
    assert resolved[0]["display"] == f"Spouse: Ilija Pavlovic (ID: {target['id']})"
    assert resolved[0]["direction"] == "symmetric"
    contacts.update_contact(workspace, target["id"], name="Updated")
    assert contacts.get_contact(workspace, source["id"])["resolved_relations"][0]["target_name"] == "Updated Pavlovic"
    with sqlite3.connect(database(workspace)) as connection:
        rows = connection.execute("SELECT contact_id, target_id, type FROM relations").fetchall()
        assert rows == [(target["id"], source["id"], "spouse")]
        raw = json.dumps(rows)
        assert "Ilija" not in raw and "Updated" not in raw


def test_missing_self_and_foreign_profile_relations_are_rejected_atomically(workspace, tmp_path):
    original = contacts.create_contact(workspace, "Local")
    with pytest.raises(ProfileError):
        contacts.update_contact(workspace, original["id"], relations=[{"type": "self", "target_id": original["id"]}])
    foreign = tmp_path / "foreign"
    foreign.mkdir(mode=0o700)
    register_profile(foreign)
    contacts.install_contacts(foreign)
    for index in range(3):
        target = contacts.create_contact(foreign, f"Foreign {index}")
    with pytest.raises(ProfileError):
        contacts.create_contact(workspace, "Not local", relations=[{"type": "friend", "target_id": target["id"]}])
    with pytest.raises(ProfileError):
        contacts.update_contact(workspace, original["id"], name="Should rollback", relations=[{"type": "friend", "target_id": 999}])
    assert contacts.list_contacts(workspace) == [original]


def test_find_searches_name_email_tags_with_substring_unicode_and_fuzzy_matching(workspace):
    marija = contacts.create_contact(workspace, "Marija", email="marija@example.test", tags=["VIP"])
    other = contacts.create_contact(workspace, "Other", email="support@company.test", tags=["Client"])
    unicode_contact = contacts.create_contact(workspace, "Željko")
    assert marija["id"] in [row["id"] for row in contacts.find_contacts(workspace, "Mari")]
    assert marija["id"] in [row["id"] for row in contacts.find_contacts(workspace, "Marjia")]
    assert marija["id"] in [row["id"] for row in contacts.find_contacts(workspace, "vip")]
    assert other["id"] in [row["id"] for row in contacts.find_contacts(workspace, "support@")]
    assert unicode_contact["id"] in [row["id"] for row in contacts.find_contacts(workspace, "ŽELJ")]
    assert contacts.find_contacts(workspace, "'; DROP TABLE contacts;--") == []
    assert contacts.find_contacts(workspace, "%") == []
    assert len(contacts.find_contacts(workspace, "a", limit=1)) <= 1
    assert len(contacts.list_contacts(workspace)) == 3


def test_partial_update_preserves_other_fields_and_allows_explicit_null(workspace):
    original = contacts.create_contact(workspace, "Original", email="mail@example.test", tags=["VIP"], notes="Old notes")
    changed = contacts.update_contact(workspace, original["id"], company="Example", notes=None, tags=[])
    assert changed["name"] == original["name"]
    assert changed["email"] == original["email"]
    assert changed["company"] == "Example" and changed["notes"] is None
    assert changed["tags"] == [] and changed["groups"] == []
    assert changed["created_at"] == original["created_at"]
    assert changed["updated_at"] >= original["updated_at"]
    with pytest.raises(ProfileError):
        contacts.update_contact(workspace, original["id"], name=None)
    with pytest.raises(ProfileError):
        contacts.update_contact(workspace, original["id"], id=100)
    with pytest.raises(ProfileError):
        contacts.update_contact(workspace, original["id"])


def test_updated_at_tracks_api_and_sql_modifications_and_recent_uses_latest_change(workspace):
    first = contacts.create_contact(workspace, "First")
    second = contacts.create_contact(workspace, "Second")
    time.sleep(0.02)
    updated = contacts.update_contact(workspace, first["id"], notes="Most recently changed")
    assert updated["updated_at"] > first["updated_at"]
    assert updated["created_at"] == first["created_at"]
    assert contacts.recent_contacts(workspace, limit=1)[0]["id"] == first["id"]
    time.sleep(0.02)
    with sqlite3.connect(database(workspace)) as connection:
        connection.execute("UPDATE contacts SET notes = ? WHERE id = ?", ("Direct SQL change", second["id"]))
    direct = contacts.get_contact(workspace, second["id"])
    assert direct["updated_at"] > second["updated_at"]
    assert contacts.recent_contacts(workspace, limit=1)[0]["id"] == second["id"]
    assert len(contacts.recent_contacts(workspace, limit=50)) == 2


def test_recent_order_is_deterministic_for_timestamp_ties(workspace):
    records = [contacts.create_contact(workspace, f"Contact {index}") for index in range(4)]
    recent = contacts.recent_contacts(workspace, limit=4)
    assert [row["id"] for row in recent] == [row["id"] for row in reversed(records)]


@pytest.mark.parametrize("contact_id", [0, -1, True, "1"])
def test_invalid_api_contact_ids_are_rejected(workspace, contact_id):
    contacts.create_contact(workspace, "Existing")
    for operation in (contacts.get_contact, contacts.update_contact):
        with pytest.raises(ProfileError):
            operation(workspace, contact_id)


def test_missing_contact_returns_domain_error(workspace):
    with pytest.raises(ProfileError) as failure:
        contacts.get_contact(workspace, 999)
    assert failure.value.code == "contact_not_found"
    with pytest.raises(ProfileError):
        contacts.update_contact(workspace, 999, notes="Missing")


@pytest.mark.parametrize("limit", [0, -1, True, "10"])
def test_invalid_limits_are_rejected(workspace, limit):
    with pytest.raises(ProfileError):
        contacts.recent_contacts(workspace, limit=limit)
    with pytest.raises(ProfileError):
        contacts.find_contacts(workspace, "query", limit=limit)


def prepare_v2_database(root, tags):
    """Pravi zamrznutu prethodnu šemu nezavisno od produkcionih konstanti."""
    root.mkdir(mode=0o700)
    register_profile(root)
    database(root).parent.mkdir(mode=0o700)
    values = {field: f"legacy {field}" for field in LEGACY_TEXT_FIELDS}
    values.update(tags=tags, social_profiles='{"legacy":"https://example.test"}')
    with sqlite3.connect(database(root)) as connection:
        connection.execute(V2_PROFILE_SQL)
        connection.execute(V2_CONTACTS_SQL)
        connection.execute("INSERT INTO profile VALUES (1, ?, ?, ?, 2, 'contacts')", (
            str(root), os.getuid(), "091ec5a1-80d9-438f-8380-0d172101f143",
        ))
        columns = ["id", "name", "surname", "mobile_phone", *values, "is_favorite"]
        connection.execute(
            f"INSERT INTO contacts ({', '.join(columns)}) VALUES ({', '.join('?' for _ in columns)})",
            (41, "Legacy", "Preserved", "+381 60 123", *values.values(), 1),
        )
    database(root).chmod(0o600)
    return values


@pytest.mark.parametrize("legacy_tags,expected_tags", [
    ("friend,work", ["friend,work"]), ('["VIP", "Client"]', ["VIP", "Client"]), (None, []),
    (r'["\ud800"]', [r'["\ud800"]']),
])
def test_v2_migration_preserves_all_fields_ids_and_profile_identity(tmp_path, legacy_tags, expected_tags):
    root = tmp_path / "legacy"
    values = prepare_v2_database(root, legacy_tags)
    marker = (root / ".cerebro/profile.json").read_bytes()
    result = contacts.list_contacts(root)
    assert len(result) == 1
    contact = result[0]
    assert contact["id"] == 41 and contact["name"] == "Legacy" and contact["surname"] == "Preserved"
    assert contact["phone"] == contact["mobile_phone"] == "+381 60 123"
    assert contact["email"] == contact["personal_email"] == values["personal_email"]
    assert contact["tags"] == expected_tags and contact["groups"] == contact["relations"] == []
    assert contact["is_favorite"] is True
    for field, value in values.items():
        if field not in {"tags", "personal_email"}:
            assert contact[field] == value
    assert (root / ".cerebro/profile.json").read_bytes() == marker
    with sqlite3.connect(database(root)) as connection:
        profile = connection.execute("SELECT profile_id, schema_version FROM profile").fetchone()
        assert profile == ("091ec5a1-80d9-438f-8380-0d172101f143", 9)
        assert not connection.execute("SELECT 1 FROM sqlite_master WHERE name='relation_types'").fetchone()
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert contacts.create_contact(root, "Next")["id"] == 42


def test_v2_migration_rolls_back_on_final_validation_failure(tmp_path, monkeypatch):
    root = tmp_path / "legacy"
    prepare_v2_database(root, "legacy,tags")
    before = database(root).read_bytes()
    validate = contacts._validate_profile

    def fail_final_validation(connection, canonical, schema, version):
        result = validate(connection, canonical, schema, version)
        if version == 9:
            raise ProfileError("Simulated validation failure", "database_error")
        return result

    monkeypatch.setattr(contacts, "_validate_profile", fail_final_validation)
    with pytest.raises(ProfileError):
        contacts.list_contacts(root)
    assert database(root).read_bytes() == before


def test_sql_json_constraints_reject_non_arrays(workspace):
    with sqlite3.connect(database(workspace)) as connection:
        for value in ("invalid", "{}", "null", '"scalar"'):
            with pytest.raises(sqlite3.IntegrityError):
                connection.execute("INSERT INTO contacts (name, groups) VALUES (?, ?)", ("Invalid SQL", value))
    assert contacts.list_contacts(workspace) == []


def invoke_json(runner, arguments):
    result = runner.invoke(cli.app, arguments)
    assert result.exit_code == 0, result.output
    assert result.stderr == ""
    payload = json.loads(result.stdout)
    assert payload["status"] == "success"
    return payload


def test_cli_pkm_create_find_get_update_and_recent(workspace, monkeypatch):
    monkeypatch.chdir(workspace)
    runner = CliRunner()
    target = invoke_json(runner, ["modules", "contacts", "create", "-n", "Ilija", "-s", "Pavlovic"])["contact"]
    relation = [{"type": "spouse", "target_id": target["id"]}]
    source = invoke_json(runner, [
        "modules", "contacts", "create", "-n", "Marija", "--email", "marija@example.test",
        "--groups", '["Family"]', "--tags", '["VIP"]', "--relations", json.dumps(relation),
        "--notes", "Remember this",
    ])["contact"]
    fetched = invoke_json(runner, ["modules", "contacts", "get", str(source["id"])])["contact"]
    assert fetched["resolved_relations"][0]["target_name"] == "Ilija Pavlovic"
    found = invoke_json(runner, ["modules", "contacts", "find", "Mari"])["contacts"]
    assert source["id"] in [record["id"] for record in found]
    changed = invoke_json(runner, [
        "modules", "contacts", "update", str(source["id"]), "--company", "Example", "--clear-field", "notes", "--favorite",
    ])["contact"]
    assert changed["notes"] is None and changed["company"] == "Example" and changed["is_favorite"] is True
    unfavorite = invoke_json(runner, ["modules", "contacts", "update", str(source["id"]), "--no-favorite"])["contact"]
    assert unfavorite["is_favorite"] is False
    recent = invoke_json(runner, ["modules", "contacts", "recent", "--limit", "1"])["contacts"]
    assert len(recent) == 1 and recent[0]["id"] == source["id"]


@pytest.mark.parametrize("arguments", [
    ["modules", "contacts", "get", "0"], ["modules", "contacts", "get", "999"],
    ["modules", "contacts", "get", "not-an-id"], ["modules", "contacts", "find", ""],
    ["modules", "contacts", "update", "1"], ["modules", "contacts", "recent", "--limit", "0"],
    ["modules", "contacts", "create", "-n", "Bad", "--tags", '{"not":"array"}'],
])
def test_new_cli_errors_are_json(workspace, monkeypatch, arguments):
    monkeypatch.chdir(workspace)
    result = CliRunner().invoke(cli.app, arguments)
    assert result.exit_code != 0
    assert result.stdout == ""
    assert json.loads(result.stderr)["status"] == "error"


def test_stats_include_empty_state_and_deterministic_group_tag_counts(workspace):
    assert contacts.contacts_stats(workspace) == {
        "total_contacts": 0, "groups": [], "tags": [], "last_updated": None,
    }
    first = contacts.create_contact(workspace, "First", groups=["Work", "Family"], tags=["VIP", "Client"])
    second = contacts.create_contact(workspace, "Second", groups=["Work"], tags=["VIP", "Friend"])
    third = contacts.create_contact(workspace, "Third", groups=["Family"], tags=["Client"])
    stats = contacts.contacts_stats(workspace)
    assert stats["total_contacts"] == 3
    assert stats["groups"] == [{"name": "Family", "count": 2}, {"name": "Work", "count": 2}]
    assert stats["tags"] == [
        {"name": "Client", "count": 2}, {"name": "VIP", "count": 2}, {"name": "Friend", "count": 1},
    ]
    assert stats["last_updated"] == max(row["updated_at"] for row in (first, second, third))
    contacts.update_contact(workspace, first["id"], groups=[], tags=[])
    updated = contacts.contacts_stats(workspace)
    assert updated["groups"] == [{"name": "Family", "count": 1}, {"name": "Work", "count": 1}]
    assert updated["tags"] == [
        {"name": "Client", "count": 1}, {"name": "Friend", "count": 1}, {"name": "VIP", "count": 1},
    ]


def test_cli_stats_are_machine_readable(workspace, monkeypatch):
    contacts.create_contact(workspace, "Tagged", groups=["Work"], tags=["VIP"])
    monkeypatch.chdir(workspace)
    payload = invoke_json(CliRunner(), ["modules", "contacts", "stats"])
    assert payload["stats"]["total_contacts"] == 1
    assert payload["stats"]["groups"] == [{"name": "Work", "count": 1}]
    assert payload["stats"]["tags"] == [{"name": "VIP", "count": 1}]


def test_collections_are_deduplicated_without_counting_membership_twice(workspace):
    contact = contacts.create_contact(workspace, "Repeated", groups=["Work", "Work"], tags=["VIP", "VIP"])
    assert contact["groups"] == ["Work"] and contact["tags"] == ["VIP"]
    stats = contacts.contacts_stats(workspace)
    assert stats["groups"] == [{"name": "Work", "count": 1}]
    assert stats["tags"] == [{"name": "VIP", "count": 1}]


def test_noop_update_preserves_updated_at_and_immutable_timestamps(workspace):
    contact = contacts.create_contact(workspace, "Original")
    time.sleep(0.02)
    assert contacts.update_contact(workspace, contact["id"], name="Original") == contact
    for field in ("created_at", "updated_at"):
        with pytest.raises(ProfileError):
            contacts.update_contact(workspace, contact["id"], **{field: "2000-01-01T00:00:00.000Z"})


def test_autoincrement_does_not_reuse_deleted_highest_id(workspace):
    first = contacts.create_contact(workspace, "First")
    second = contacts.create_contact(workspace, "Second")
    with sqlite3.connect(database(workspace)) as connection:
        connection.execute("DELETE FROM contacts WHERE id = ?", (second["id"],))
    assert contacts.create_contact(workspace, "Third")["id"] > second["id"] > first["id"]


@pytest.mark.parametrize("operation", [
    lambda root: contacts.get_contact(root, 1),
    lambda root: contacts.find_contacts(root, "Existing"),
    lambda root: contacts.update_contact(root, 1, notes="Blocked"),
    lambda root: contacts.contacts_stats(root),
    lambda root: contacts.recent_contacts(root),
])
def test_uninstalled_module_blocks_all_pkm_operations(tmp_path, operation):
    from cerebro.core.modules import build_module_plan, execute_module_plan, install_module

    root = tmp_path / "disabled-profile"
    root.mkdir(mode=0o700)
    register_profile(root)
    install_module(root, "contacts")
    contacts.create_contact(root, "Existing")
    execute_module_plan(root, "contacts", build_module_plan(root, "contacts"))
    original = database(root).read_bytes()
    with pytest.raises(ProfileError) as failure:
        operation(root)
    assert failure.value.code == "module_not_installed"
    assert database(root).read_bytes() == original


@pytest.mark.parametrize("field,value", [
    ("tags", '[true]'), ("groups", '[{"bad":"shape"}]'),
    ("relations", "bad\x00type"),
    ("tags", r'["\ud800"]'), ("groups", r'["\udfff"]'),
    ("relations", " noncanonical "),
])
def test_invalid_stored_collection_shapes_return_domain_errors(workspace, field, value):
    contact = contacts.create_contact(workspace, "Existing")
    if field == "relations":
        target = contacts.create_contact(workspace, "Target")
    with sqlite3.connect(database(workspace)) as connection:
        if field == "relations":
            connection.execute("INSERT INTO relations (contact_id, target_id, type) VALUES (?, ?, ?)",
                               (contact["id"], target["id"], value))
        else:
            connection.execute(f'UPDATE contacts SET "{field}" = ? WHERE id = ?', (value, contact["id"]))
    operations = [
        lambda: contacts.list_contacts(workspace),
        lambda: contacts.get_contact(workspace, contact["id"]),
        lambda: contacts.find_contacts(workspace, "Existing"),
        lambda: contacts.recent_contacts(workspace),
    ]
    if field in {"tags", "groups"}:
        operations.append(lambda: contacts.contacts_stats(workspace))
    for operation in operations:
        with pytest.raises(ProfileError) as failure:
            operation()
        assert failure.value.code == "database_error"


def test_cli_set_and_clear_alias_conflict_does_not_modify_contact(workspace, monkeypatch):
    contact = contacts.create_contact(workspace, "Existing", phone="123", notes="Preserved")
    monkeypatch.chdir(workspace)
    result = CliRunner().invoke(cli.app, [
        "modules", "contacts", "update", str(contact["id"]), "--phone", "456", "--clear-field", "mobile-phone",
    ])
    assert result.exit_code != 0
    assert json.loads(result.stderr)["status"] == "error"
    assert contacts.list_contacts(workspace) == [contact]
