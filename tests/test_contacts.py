"""Profile-bound Contacts behavior uses only disposable workspaces and data."""

import json
import os
import shutil
import sqlite3
import stat
import sys
from unittest.mock import Mock

import pytest
from typer.testing import CliRunner

from cerebro.core import main_router as cli
from cerebro.core.profiles import ProfileError, register_profile
from cerebro.modules.contacts import SCHEMA_VERSION, create_contact, install_contacts, list_contacts


@pytest.fixture
def workspace(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir(mode=0o700)
    return root


def database(root):
    return root / ".cerebro" / "contacts" / "contacts.sqlite3"


def test_declined_installation_creates_nothing(workspace, monkeypatch):
    monkeypatch.chdir(workspace)
    result = CliRunner().invoke(cli.app, ["modules", "install", "contacts"], input="n\n")
    assert result.exit_code == 0, result.output
    assert "cancelled" in result.output
    assert list(workspace.iterdir()) == []


def test_unknown_module_creates_nothing(workspace, monkeypatch):
    monkeypatch.chdir(workspace)
    result = CliRunner().invoke(cli.app, ["modules", "install", "unknown", "--yes"])
    assert result.exit_code == 1, result.output
    assert json.loads(result.stderr)["status"] == "error"
    assert list(workspace.iterdir()) == []


@pytest.mark.parametrize("args", [
    ["modules", "contacts", "list"],
    ["modules", "contacts", "create", "-n", "Marija", "-s", "Pavlovic", "--phone", "+381601234567"],
])
def test_uninstalled_workspace_rejects_operations_without_writes(workspace, monkeypatch, args):
    monkeypatch.chdir(workspace)
    result = CliRunner().invoke(cli.app, args)
    assert result.exit_code == 1, result.output
    assert json.loads(result.stderr)["status"] == "error"
    assert list(workspace.iterdir()) == []


def test_cli_create_short_options_and_readback_are_json(workspace, monkeypatch):
    register_profile(workspace)
    monkeypatch.chdir(workspace)
    runner = CliRunner()
    installed = runner.invoke(cli.app, ["modules", "install", "contacts", "--yes"])
    assert installed.exit_code == 0, installed.output
    assert json.loads(installed.stdout)["module"] == "contacts"
    created = runner.invoke(cli.app, [
        "modules", "contacts", "create", "-n", "Marija", "-s", "Pavlović", "--phone", "+381 60 123-4567",
    ])
    assert created.exit_code == 0, created.output
    contact = json.loads(created.stdout)["contact"]
    assert contact["id"]
    assert contact["name"] == "Marija"
    assert contact["surname"] == "Pavlović"
    assert contact["phone"] == "+381 60 123-4567"
    listed = runner.invoke(cli.app, ["modules", "contacts", "list"])
    assert listed.exit_code == 0, listed.output
    assert json.loads(listed.stdout)["contacts"] == [
        {"id": contact["id"], "name": "Marija", "surname": "Pavlović"}
    ]


def test_install_is_idempotent_and_preserves_profile_and_contacts(workspace):
    register_profile(workspace)
    installed = install_contacts(workspace)
    contact = create_contact(workspace, "Marija", "Pavlovic", "+381601234567")
    reinstalled = install_contacts(workspace)
    assert reinstalled["profile_id"] == installed["profile_id"]
    assert reinstalled["status"] == "already_installed"
    assert list_contacts(workspace) == [contact]
    assert stat.S_IMODE((workspace / ".cerebro").stat().st_mode) == 0o700
    assert stat.S_IMODE(database(workspace).stat().st_mode) == 0o600


def test_profiles_keep_separate_databases_without_fallback(workspace, tmp_path):
    register_profile(workspace)
    other = tmp_path / "second"
    other.mkdir(mode=0o700)
    first = install_contacts(workspace)
    contact = create_contact(workspace, "Marija", "Pavlovic", "+381601234567")
    with pytest.raises(ProfileError):
        list_contacts(other)
    assert not (other / ".cerebro").exists()
    register_profile(other)
    second = install_contacts(other)
    assert first["profile_id"] != second["profile_id"]
    assert list_contacts(other) == []
    create_contact(other, "Petar", "Petrovic", "+381601111111")
    assert list_contacts(workspace) == [contact]


def test_subdirectory_does_not_inherit_parent_contacts(workspace):
    register_profile(workspace)
    install_contacts(workspace)
    create_contact(workspace, "Marija", "Pavlovic", "+381601234567")
    child = workspace / "child"
    child.mkdir(mode=0o700)
    with pytest.raises(ProfileError):
        list_contacts(child)
    assert not (child / ".cerebro").exists()


def test_copied_profile_cannot_access_original_binding(workspace, tmp_path):
    register_profile(workspace)
    install_contacts(workspace)
    original = create_contact(workspace, "Marija", "Pavlovic", "+381601234567")
    other = tmp_path / "copied-profile"
    shutil.copytree(workspace, other)
    with pytest.raises(ProfileError):
        list_contacts(other)
    with pytest.raises(ProfileError):
        install_contacts(other)
    assert list_contacts(workspace) == [original]


def test_sql_metacharacters_are_contact_data(workspace):
    register_profile(workspace)
    install_contacts(workspace)
    name = "Robert'); DROP TABLE contacts;--"
    contact = create_contact(workspace, name, "O'Connor", "+381601234567")
    assert contact["name"] == name
    assert list_contacts(workspace) == [contact]
    assert create_contact(workspace, "Marija", "Pavlovic", "+381601111111")["id"] != contact["id"]


@pytest.mark.parametrize("name,surname,phone", [
    ("", "Pavlovic", "+381601234567"),
    ("   ", "Pavlovic", "+381601234567"),
    ("Marija", "", "+381601234567"),
    ("Marija\n", "Pavlovic", "+381601234567"),
    ("M" * 10000, "Pavlovic", "+381601234567"),
    ("Marija", "Pavlovic", ""),
    ("Marija", "Pavlovic", "not-a-phone"),
    ("Marija", "Pavlovic", "+381\n601234567"),
])
def test_invalid_contact_does_not_write(workspace, name, surname, phone):
    register_profile(workspace)
    install_contacts(workspace)
    with pytest.raises(ProfileError):
        create_contact(workspace, name, surname, phone)
    assert list_contacts(workspace) == []


def test_exact_duplicate_is_rejected_without_extra_record(workspace):
    register_profile(workspace)
    install_contacts(workspace)
    contact = create_contact(workspace, "Marija", "Pavlovic", "+381601234567")
    with pytest.raises(ProfileError) as failure:
        create_contact(workspace, "Marija", "Pavlovic", "+381601234567")
    assert failure.value.code == "duplicate_contact"
    assert list_contacts(workspace) == [contact]


@pytest.mark.parametrize("operation", [install_contacts, list_contacts])
def test_corrupt_database_is_not_reinitialized(workspace, operation):
    register_profile(workspace)
    install_contacts(workspace)
    original = b"deliberately invalid sqlite database"
    database(workspace).write_bytes(original)
    with pytest.raises(ProfileError):
        operation(workspace)
    assert database(workspace).read_bytes() == original


def test_missing_contacts_schema_is_not_silently_repaired(workspace):
    register_profile(workspace)
    install_contacts(workspace)
    with sqlite3.connect(database(workspace)) as connection:
        connection.execute("DROP TABLE contacts")
    with pytest.raises(ProfileError):
        install_contacts(workspace)
    with pytest.raises(ProfileError):
        list_contacts(workspace)
    with sqlite3.connect(database(workspace)) as connection:
        assert connection.execute("SELECT name FROM sqlite_master WHERE name = 'contacts'").fetchall() == []


@pytest.mark.parametrize("link_type", ["symlink", "hardlink"])
def test_linked_database_is_rejected_without_modifying_target(workspace, tmp_path, link_type):
    register_profile(workspace)
    install_contacts(workspace)
    target = tmp_path / "original-database"
    database(workspace).rename(target)
    if link_type == "symlink":
        database(workspace).symlink_to(target)
    else:
        os.link(target, database(workspace))
    before = target.read_bytes()
    with pytest.raises(ProfileError):
        create_contact(workspace, "Marija", "Pavlovic", "+381601234567")
    with pytest.raises(ProfileError):
        install_contacts(workspace)
    assert target.read_bytes() == before


def test_symlinked_managed_directory_is_rejected(workspace, tmp_path):
    target = tmp_path / "other-data"
    target.mkdir(mode=0o700)
    (workspace / ".cerebro").symlink_to(target, target_is_directory=True)
    with pytest.raises(ProfileError):
        install_contacts(workspace)
    assert list(target.iterdir()) == []


@pytest.mark.parametrize("suffix", ["-journal", "-wal", "-shm"])
def test_linked_sqlite_sidecar_is_rejected_without_touching_target(workspace, tmp_path, suffix):
    register_profile(workspace)
    install_contacts(workspace)
    target = tmp_path / "unrelated-file"
    target.write_text("preserve")
    sidecar = database(workspace).with_name("contacts.sqlite3" + suffix)
    sidecar.symlink_to(target)
    before = database(workspace).read_bytes()
    with pytest.raises(ProfileError):
        create_contact(workspace, "Marija", "Pavlovic", "+381601234567")
    assert database(workspace).read_bytes() == before
    assert target.read_text() == "preserve"


def test_unsupported_schema_version_fails_without_repair(workspace):
    register_profile(workspace)
    install_contacts(workspace)
    with sqlite3.connect(database(workspace)) as connection:
        connection.execute("UPDATE profile SET schema_version = 999")
    with pytest.raises(ProfileError):
        install_contacts(workspace)
    with pytest.raises(ProfileError):
        list_contacts(workspace)
    with sqlite3.connect(database(workspace)) as connection:
        assert connection.execute("SELECT schema_version FROM profile").fetchone()[0] == 999


@pytest.mark.parametrize("relative", [".", ".cerebro", ".cerebro/contacts/contacts.sqlite3"])
def test_group_writable_profile_resources_are_rejected(workspace, relative):
    register_profile(workspace)
    install_contacts(workspace)
    resource = workspace / relative
    resource.chmod(stat.S_IMODE(resource.stat().st_mode) | 0o020)
    with pytest.raises(ProfileError):
        list_contacts(workspace)


def test_root_cannot_initialize_module(workspace, monkeypatch):
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    with pytest.raises(ProfileError):
        install_contacts(workspace)
    assert list(workspace.iterdir()) == []


@pytest.mark.parametrize("args", [["modules", "install", "contacts", "--help"], ["modules", "contacts", "list"]])
def test_new_commands_never_discover_legacy_skills(monkeypatch, args):
    discover = Mock()
    monkeypatch.setenv("CEREBRO_SKILLS_DIR", "/untrusted/skills")
    monkeypatch.setattr(sys, "argv", ["cerebro", *args])
    monkeypatch.setattr(cli, "discover_modules", discover)
    monkeypatch.setattr(cli, "app", Mock())
    cli.main()
    discover.assert_not_called()


def test_separator_invocation_never_executes_environment_skill(workspace, tmp_path, monkeypatch, capsys):
    register_profile(workspace)
    install_contacts(workspace)
    skill_directory = tmp_path / "skills" / "untrusted"
    skill_directory.mkdir(parents=True)
    marker = tmp_path / "skill-executed"
    (skill_directory / "payload.py").write_text(
        f"from pathlib import Path\nPath({str(marker)!r}).write_text('executed')\n",
    )
    monkeypatch.chdir(workspace)
    monkeypatch.setenv("CEREBRO_SKILLS_DIR", str(skill_directory.parent))
    monkeypatch.setattr(sys, "argv", ["cerebro", "--", "modules", "contacts", "list"])
    with pytest.raises(SystemExit) as result:
        cli.main()
    assert result.value.code == 0
    assert json.loads(capsys.readouterr().out)["contacts"] == []
    assert not marker.exists()


def test_unexpected_sqlite_prefixed_trigger_is_rejected_before_writes(workspace):
    register_profile(workspace)
    install_contacts(workspace)
    contact = create_contact(workspace, "Marija", "Pavlovic", "+381601234567")
    with sqlite3.connect(database(workspace)) as connection:
        connection.execute(
            "CREATE TRIGGER sqliteXevil AFTER INSERT ON contacts "
            "BEGIN DELETE FROM contacts; END",
        )
    before = database(workspace).read_bytes()
    with pytest.raises(ProfileError):
        create_contact(workspace, "Petar", "Petrovic", "+381601111111")
    with pytest.raises(ProfileError):
        install_contacts(workspace)
    assert database(workspace).read_bytes() == before
    with sqlite3.connect(database(workspace)) as connection:
        connection.row_factory = sqlite3.Row
        assert [decoded_stored_contact(row, connection) for row in connection.execute("SELECT * FROM contacts")] == [
            stored_contact(contact)
        ]


CONTACT_FIELDS = {
    "id", "name", "surname", "nickname", "dob", "gender", "photo_path", "mobile_phone",
    "fixed_phone", "additional_phone", "business_phone", "personal_email", "business_email",
    "other_email", "street", "city", "country", "category", "is_favorite", "notes", "tags",
    "company", "position", "middle_name", "name_day", "anniversary", "website",
    "social_profiles", "preferred_contact_method", "language", "timezone", "meeting_details", "phone",
    "email", "groups", "relations", "created_at", "updated_at", "deleted_at",
}


def stored_contact(contact):
    """Convert output aliases and JSON arrays to their stored representation."""
    return {key: value for key, value in contact.items() if key not in {"mobile_phone", "personal_email"}}


def decoded_stored_contact(row, connection):
    """Compare JSON column semantics independently of encoder whitespace."""
    stored = dict(row)
    stored.pop("entity_uid", None)
    for field in ("groups", "tags"):
        stored[field] = json.loads(stored[field])
    stored["relations"] = [
        {"type": edge["type"], "target_id": edge["target_id"] if edge["contact_id"] == row["id"] else edge["contact_id"]}
        for edge in connection.execute(
            "SELECT contact_id, target_id, type FROM relations WHERE contact_id = ? OR target_id = ? ORDER BY id",
            (row["id"], row["id"]),
        )
    ]
    return stored


def legacy_database(root):
    """Prepare the actual legacy schema with two synthetic contacts."""
    register_profile(root)
    database(root).parent.mkdir(mode=0o700, exist_ok=True)
    with sqlite3.connect(database(root)) as connection:
        connection.execute(
            "CREATE TABLE profile (singleton INTEGER PRIMARY KEY CHECK (singleton = 1), "
            "root TEXT NOT NULL, uid INTEGER NOT NULL, profile_id TEXT NOT NULL, "
            "schema_version INTEGER NOT NULL, module TEXT NOT NULL)"
        )
        connection.execute(
            "CREATE TABLE contacts (id INTEGER PRIMARY KEY, name TEXT NOT NULL, "
            "surname TEXT NOT NULL, phone TEXT NOT NULL, UNIQUE (name, surname, phone))"
        )
        connection.execute(
            "INSERT INTO profile VALUES (1, ?, ?, ?, 1, 'contacts')",
            (str(root.resolve()), os.getuid(), "58e94ec0-066b-4d57-b05b-2a71337df900"),
        )
        connection.executemany(
            "INSERT INTO contacts VALUES (?, ?, ?, ?)",
            [(3, "Ana", "Jović", "+381 60 111-222"), (41, "Robert');--", "O'Connor", "011 123-456")],
        )
    database(root).chmod(0o600)


def test_cli_all_contact_fields_persist_and_list_as_complete_json(workspace, monkeypatch):
    register_profile(workspace)
    install_contacts(workspace)
    monkeypatch.chdir(workspace)
    fields = {
        "nickname": "Maki", "dob": "1990-02-03", "gender": "female", "photo_path": "/images/test.png",
        "fixed_phone": "011 123-456", "additional_phone": "+381601234568", "business_phone": "+381601234569",
        "personal_email": "marija@example.test", "business_email": "marija@business.test",
        "other_email": "other@example.test", "street": "Test Street 5", "city": "Belgrade", "country": "Serbia",
        "category": "friends", "notes": "Robert'); DROP TABLE contacts;--", "tags": ["friend", "work"],
        "company": "Example", "position": "Engineer", "middle_name": "Ana", "name_day": "05-06",
        "anniversary": "2015-07-08", "website": "https://example.test",
        "social_profiles": '{"mastodon":"https://example.test/@marija"}',
        "preferred_contact_method": "email", "language": "sr", "timezone": "Europe/Belgrade",
        "meeting_details": "Met at a test conference",
    }
    args = ["modules", "contacts", "create", "-n", "Marija", "-s", "Pavlović", "-p", "+381601234567", "-f"]
    for field, value in fields.items():
        args.extend(["--" + field.replace("_", "-"), json.dumps(value) if field == "tags" else value])
    runner = CliRunner()
    result = runner.invoke(cli.app, args)
    assert result.exit_code == 0, result.output
    assert result.stderr == ""
    contact = json.loads(result.stdout)["contact"]
    assert set(contact) == CONTACT_FIELDS
    assert all(contact[key] == value for key, value in fields.items())
    assert contact["is_favorite"] is True
    assert contact["mobile_phone"] == contact["phone"] == "+381601234567"
    listed = runner.invoke(cli.app, ["modules", "contacts", "list", "full"])
    assert listed.exit_code == 0, listed.output
    assert listed.stderr == ""
    expected = {key: value for key, value in contact.items() if value is not None and value != []}
    assert json.loads(listed.stdout) == {"status": "success", "contacts": [expected]}
    with sqlite3.connect(database(workspace)) as connection:
        connection.row_factory = sqlite3.Row
        stored = decoded_stored_contact(connection.execute("SELECT * FROM contacts").fetchone(), connection)
        assert set(stored) == CONTACT_FIELDS - {"mobile_phone", "personal_email"}
        assert all(stored[key] == value for key, value in stored_contact(contact).items())
        assert stored["is_favorite"] == 1
        column_types = {row[1]: row[2] for row in connection.execute("PRAGMA table_info(contacts)")}
        assert column_types["is_favorite"] == "BOOLEAN"
        assert column_types["dob"] == "TEXT"


@pytest.mark.parametrize("phone_flag", ["-p", "--phone", "--mobile-phone", "--mobile_phone"])
@pytest.mark.parametrize("email_flag", ["-e", "--email", "--personal-email", "--personal_email"])
def test_cli_phone_email_aliases_and_minimal_defaults(workspace, monkeypatch, phone_flag, email_flag):
    register_profile(workspace)
    install_contacts(workspace)
    monkeypatch.chdir(workspace)
    result = CliRunner().invoke(cli.app, [
        "modules", "contacts", "create", "-n", "Ana", "-s", "Jović", phone_flag, "+381601234567",
        email_flag, "ana@example.test", "--nickname", "Anči",
    ])
    assert result.exit_code == 0, result.output
    contact = json.loads(result.stdout)["contact"]
    assert set(contact) == CONTACT_FIELDS
    assert contact["personal_email"] == "ana@example.test"
    assert contact["nickname"] == "Anči"
    assert contact["is_favorite"] is False
    assert all(value is None for key, value in contact.items() if key not in {
        "id", "name", "surname", "phone", "mobile_phone", "personal_email", "nickname", "is_favorite", "email", "groups", "tags", "relations", "created_at", "updated_at",
    })


def test_cli_only_required_fields_have_complete_json_defaults(workspace, monkeypatch):
    register_profile(workspace)
    install_contacts(workspace)
    monkeypatch.chdir(workspace)
    result = CliRunner().invoke(cli.app, ["modules", "contacts", "create", "-n", "Ana", "-s", "Jović", "-p", "123"])
    assert result.exit_code == 0, result.output
    contact = json.loads(result.stdout)["contact"]
    assert set(contact) == CONTACT_FIELDS
    assert contact["is_favorite"] is False
    assert all(value is None for key, value in contact.items() if key not in {
        "id", "name", "surname", "phone", "mobile_phone", "is_favorite", "groups", "tags", "relations", "created_at", "updated_at",
    })


@pytest.mark.parametrize("args", [
    ["modules", "contacts", "create"],
    ["modules", "contacts", "create", "-s", "Jović"],
    ["modules", "contacts", "create", "-n", "Ana", "-s", "Jović", "-p", "123", "--unknown"],
    ["modules", "contacts", "create", "-n", "Ana", "-s", "Jović", "-p", "123", "--nickname"],
    ["modules", "contacts", "list", "--unknown"],
])
def test_cli_argument_errors_are_json_without_writes(workspace, monkeypatch, args):
    register_profile(workspace)
    install_contacts(workspace)
    monkeypatch.chdir(workspace)
    result = CliRunner().invoke(cli.app, args)
    assert result.exit_code != 0
    assert result.stdout == ""
    error = json.loads(result.stderr)
    assert error["status"] == "error"
    assert error["code"] == "invalid_arguments"
    assert list_contacts(workspace) == []


@pytest.mark.parametrize("fields", [
    {"fixed_phone": "not a phone"}, {"business_phone": "12\n3"}, {"additional_phone": "+++"},
    {"social_profiles": "{"}, {"social_profiles": '"not an object"'}, {"social_profiles": "null"},
    {"nickname": "bad\x00name"}, {"is_favorite": "true"}, {"unknown_column": "value"},
])
def test_invalid_expanded_fields_rejected_without_writes(workspace, fields):
    register_profile(workspace)
    install_contacts(workspace)
    with pytest.raises(ProfileError) as error:
        create_contact(workspace, "Ana", "Jović", "123", **fields)
    assert error.value.code == "invalid_contact"
    assert list_contacts(workspace) == []


@pytest.mark.parametrize("operation", ["install", "list", "create"])
def test_legacy_migration_preserves_ids_metadata_and_records(workspace, operation):
    legacy_database(workspace)
    original_registration = (workspace / ".cerebro/profile.json").read_bytes()
    with sqlite3.connect(database(workspace)) as connection:
        original_profile = connection.execute("SELECT * FROM profile").fetchone()
    if operation == "install":
        assert install_contacts(workspace)["status"] == "already_installed"
    elif operation == "list":
        assert len(list_contacts(workspace)) == 2
    else:
        assert create_contact(workspace, "Milan", "Novi", "456")["id"] == 42
    contacts = list_contacts(workspace)
    assert [(row["id"], row["name"], row["surname"], row["mobile_phone"]) for row in contacts[:2]] == [
        (3, "Ana", "Jović", "+381 60 111-222"), (41, "Robert');--", "O'Connor", "011 123-456"),
    ]
    assert set(contacts[0]) == CONTACT_FIELDS
    assert contacts[0]["nickname"] is None
    assert contacts[0]["is_favorite"] is False
    assert contacts[0]["phone"] == contacts[0]["mobile_phone"]
    with sqlite3.connect(database(workspace)) as connection:
        current_profile = connection.execute("SELECT * FROM profile").fetchone()
        # Historical compatibility stops before the new workspace vocabulary.
        assert current_profile == (*original_profile[:4], 9, original_profile[5])
        assert current_profile[4] < SCHEMA_VERSION
        assert not connection.execute("SELECT 1 FROM sqlite_master WHERE name='relation_types'").fetchone()
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert (workspace / ".cerebro/profile.json").read_bytes() == original_registration
    assert install_contacts(workspace)["profile_id"] == original_profile[3]
    assert list_contacts(workspace) == contacts


@pytest.mark.parametrize("tampering", ["root", "uid", "version", "trigger", "column"])
@pytest.mark.parametrize("operation", [install_contacts, list_contacts])
def test_legacy_migration_rejects_unrecognized_profile_without_changes(workspace, tampering, operation):
    legacy_database(workspace)
    with sqlite3.connect(database(workspace)) as connection:
        if tampering == "root":
            connection.execute("UPDATE profile SET root = '/unrelated/workspace'")
        elif tampering == "uid":
            connection.execute("UPDATE profile SET uid = ?", (os.getuid() + 1,))
        elif tampering == "version":
            connection.execute("UPDATE profile SET schema_version = 999")
        elif tampering == "trigger":
            connection.execute("CREATE TRIGGER evil AFTER INSERT ON contacts BEGIN DELETE FROM contacts; END")
        else:
            connection.execute("ALTER TABLE contacts ADD COLUMN surprise TEXT")
    before = database(workspace).read_bytes()
    with pytest.raises(ProfileError):
        operation(workspace)
    assert database(workspace).read_bytes() == before


def test_migration_failure_rolls_back_original_schema_and_records(workspace, monkeypatch):
    from cerebro.modules import contacts

    legacy_database(workspace)
    before = database(workspace).read_bytes()
    validate = contacts._validate_profile

    def fail_final_validation(connection, root, schema, version):
        result = validate(connection, root, schema, version)
        if version == 4:
            raise ProfileError("Simulated migration validation failure.", "database_error")
        return result

    monkeypatch.setattr(contacts, "_validate_profile", fail_final_validation)
    with pytest.raises(ProfileError):
        list_contacts(workspace)
    assert database(workspace).read_bytes() == before
    monkeypatch.setattr(contacts, "_validate_profile", validate)
    assert [contact["id"] for contact in list_contacts(workspace)] == [3, 41]


def test_json_recursion_error_returns_profile_error_without_writes(workspace, monkeypatch):
    from cerebro.modules import contacts

    register_profile(workspace)
    install_contacts(workspace)

    def recursive_json(value, **kwargs):
        raise RecursionError("Simulated JSON decoder recursion limit")

    with monkeypatch.context() as patch:
        from types import SimpleNamespace
        patch.setattr(contacts, "json", SimpleNamespace(loads=recursive_json, dumps=contacts.json.dumps))
        with pytest.raises(ProfileError) as error:
            create_contact(workspace, "Ana", "Jović", "123", social_profiles="[]")
        assert error.value.code == "invalid_contact"
    assert list_contacts(workspace) == []
