"""Recoverable Contacts operations use only isolated synthetic workspaces."""

from datetime import datetime
import json
import sqlite3

import pytest
from cli_terminal import local_terminal
from typer.testing import CliRunner

from cerebro.core import main_router as cli
from cerebro.core.modules import build_module_plan, execute_module_plan, install_module
from cerebro.core.profiles import ProfileError, register_profile
from cerebro.modules import contacts as c


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    root = tmp_path / "synthetic"
    root.mkdir(mode=0o700)
    monkeypatch.chdir(root)
    assert CliRunner().invoke(cli.app, ["init", "--yes"]).exit_code == 0
    return root


def invoke(*args, input=None):
    return CliRunner().invoke(cli.app, ["modules", "contacts", *args], input=input)


def delete(root, identifier):
    return c.change_trash_state(root, identifier, delete=True, expected=c.deletion_preview(root, identifier))


def test_delete_restore_preserves_record_relations_and_integrity(workspace):
    original = c.create_contact(workspace, "Synthetic", phone="123", notes="private", tags=["VIP"])
    related = c.create_contact(workspace, "Related", relations=[{"type": "friend", "target_id": original["id"]}])
    original = c.update_contact(workspace, original["id"],
                                relations=[{"type": "colleague", "target_id": related["id"]}])
    related = c.get_contact(workspace, related["id"])
    assert related["relations"] == [{"type": "colleague", "target_id": original["id"]}]
    deleted = delete(workspace, original["id"])
    with sqlite3.connect(workspace / ".cerebro/contacts/contacts.sqlite3") as connection:
        raw = connection.execute("SELECT id, notes, deleted_at FROM contacts WHERE id = ?",
                                 (original["id"],)).fetchone()
        assert raw == (original["id"], "private", deleted["deleted_at"])
        assert connection.execute(
            "SELECT contact_id, target_id, type, ended_at IS NULL FROM relations ORDER BY id"
        ).fetchall() == [
            (original["id"], related["id"], "friend", 0),
            (original["id"], related["id"], "colleague", 1),
        ]
    with pytest.raises(ProfileError) as error:
        c.create_contact(workspace, "Synthetic", phone="123")
    assert error.value.code == "duplicate_contact"
    assert deleted["deleted_at"].endswith("Z")
    assert datetime.fromisoformat(deleted["deleted_at"]).utcoffset().total_seconds() == 0
    assert c.find_contacts(workspace, "Synthetic") == []
    assert [row["id"] for row in c.list_contacts(workspace)] == [related["id"]]
    assert [row["id"] for row in c.recent_contacts(workspace)] == [related["id"]]
    assert c.contacts_stats(workspace)["total_contacts"] == 1
    assert c.get_contact(workspace, related["id"])["resolved_relations"] == []
    assert c.get_contact(workspace, related["id"])["relations"] == related["relations"]
    c.update_contact(workspace, related["id"], city="Test")
    with pytest.raises(ProfileError, match="not found"):
        c.get_contact(workspace, original["id"])
    with pytest.raises(ProfileError, match="not found"):
        c.update_contact(workspace, original["id"], name="Changed")
    restored = c.change_trash_state(workspace, original["id"])
    for field, value in original.items():
        if field != "updated_at":
            assert restored[field] == value
    assert c.get_contact(workspace, related["id"])["resolved_relations"][0]["target_name"] == "Synthetic"
    assert c.trash_contacts(workspace) == []
    assert c.get_contact(workspace, original["id"])["id"] == original["id"]
    events = c.contacts_audit(workspace)
    assert [row["operation"] for row in events] == ["DELETE", "RESTORE"]
    assert all(row["record_id"] == original["id"] for row in events)
    assert all(row["module"] == "contacts" and row["timestamp"].endswith("Z") for row in events)
    assert all(row["record_snapshot"] == {"id": original["id"], "name": "Synthetic", "surname": None}
               for row in events)
    with sqlite3.connect(workspace / ".cerebro/contacts/contacts.sqlite3") as connection:
        assert connection.execute("SELECT COUNT(*) FROM contacts").fetchone()[0] == 2
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
        for statement in ("DELETE FROM audit_log", "UPDATE audit_log SET operation='DELETE'"):
            with pytest.raises(sqlite3.IntegrityError, match="immutable"):
                connection.execute(statement)


@pytest.mark.parametrize("answer", ["n\n", "\n", "yes\n", "yes please\n", " y\n", "DELETE\n"])
def test_nonterminal_answers_never_modify_or_disclose_data(workspace, answer):
    contact = c.create_contact(workspace, "Exact", phone="123")
    before = (workspace / ".cerebro/contacts/contacts.sqlite3").read_bytes()
    result = invoke("delete", str(contact["id"]), input=answer)
    assert result.exit_code == 1 and not result.stdout
    assert json.loads(result.stderr)["code"] == "confirmation_required"
    assert "Exact" not in result.stderr and "123" not in result.stderr
    assert (workspace / ".cerebro/contacts/contacts.sqlite3").read_bytes() == before


def test_eof_repeated_operations_nonexistent_and_cli_restore(workspace):
    c.create_contact(workspace, "Exact")
    result = invoke("delete", "1")
    assert result.exit_code == 1 and "confirmation_required" in result.stderr
    with local_terminal():
        assert invoke("delete", "1").exit_code == 0
    assert json.loads(invoke("trash", "list").stdout)["contacts"][0]["id"] == 1
    assert invoke("delete", "1", input="y\n").exit_code == 1
    assert len(c.contacts_audit(workspace)) == 1
    assert invoke("restore", "1").exit_code == 0
    assert invoke("restore", "1").exit_code == 1
    for command in ("delete", "restore", "get"):
        result = invoke(command, "99999", input="y\n")
        assert result.exit_code == 1 and "contact_not_found" in result.stderr
    assert len(json.loads(invoke("audit").stdout)["events"]) == 2


def test_ambiguous_names_no_name_or_yes_bypass_or_purge(workspace):
    c.create_contact(workspace, "Duplicate", phone="111")
    c.create_contact(workspace, "Duplicate", phone="222")
    assert len(c.find_contacts(workspace, name="Duplicate")) == 2
    for arguments in (("delete", "Duplicate"), ("delete", "1", "--yes"), ("purge", "1"), ("purge", "--all")):
        assert invoke(*arguments, input="y\n").exit_code != 0
    assert len(c.list_contacts(workspace)) == 2 and c.contacts_audit(workspace) == []


def test_preview_change_rejected_and_no_approval_rejected(workspace):
    c.create_contact(workspace, "Before")
    preview = c.deletion_preview(workspace, 1)
    c.update_contact(workspace, 1, name="After")
    with pytest.raises(ProfileError) as error:
        c.change_trash_state(workspace, 1, delete=True, expected=preview)
    assert error.value.code == "contact_changed"
    with pytest.raises(ProfileError):
        c.change_trash_state(workspace, 1, delete=True)
    assert c.contacts_audit(workspace) == []


@pytest.mark.parametrize("restoring", [False, True])
def test_audit_failure_rolls_back_mutation(workspace, monkeypatch, restoring):
    c.create_contact(workspace, "Atomic")
    if restoring:
        delete(workspace, 1)
    path = workspace / ".cerebro/contacts/contacts.sqlite3"
    before = path.read_bytes()
    from cerebro import mutation_sqlite

    class FailingConnection(mutation_sqlite.Connection):
        def execute(self, statement, *args, **kwargs):
            if statement.startswith("INSERT INTO audit_log"):
                raise sqlite3.OperationalError("Simulated audit failure")
            return super().execute(statement, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(mutation_sqlite, "Connection", FailingConnection)
        with pytest.raises(ProfileError):
            c.change_trash_state(workspace, 1) if restoring else delete(workspace, 1)
    assert path.read_bytes() == before


def test_uninstall_reinstall_keeps_trash_audit_and_ids(workspace):
    c.create_contact(workspace, "Retained")
    delete(workspace, 1)
    before = (workspace / ".cerebro/contacts/contacts.sqlite3").read_bytes()
    execute_module_plan(workspace, "contacts", build_module_plan(workspace, "contacts"))
    install_module(workspace, "contacts")
    assert (workspace / ".cerebro/contacts/contacts.sqlite3").read_bytes() == before
    assert c.trash_contacts(workspace)[0]["id"] == 1
    assert len(c.contacts_audit(workspace)) == 1
    assert c.change_trash_state(workspace, 1)["id"] == 1


@pytest.mark.parametrize("fail_validation", [False, True])
def test_v3_migration_preserves_ids_profile_and_relationships(workspace, monkeypatch, fail_validation):
    path = workspace / ".cerebro/contacts/contacts.sqlite3"
    # Use a separately created exact historical schema, never production data.
    legacy = workspace.parent / "legacy"
    legacy.mkdir(mode=0o700)
    register_profile(legacy)
    path = legacy / ".cerebro/contacts/contacts.sqlite3"
    path.parent.mkdir(mode=0o700)
    with sqlite3.connect(path) as connection:
        for statement in c.SCHEMA_V3.values():
            connection.execute(statement)
        import os
        connection.execute("INSERT INTO profile VALUES (1, ?, ?, ?, 3, 'contacts')",
                           (str(legacy), os.getuid(), "091ec5a1-80d9-438f-8380-0d172101f143"))
        connection.execute("INSERT INTO contacts (id,name) VALUES (41,'Legacy')")
        connection.execute('INSERT INTO contacts (id,name,relations) VALUES (42,?,?)',
                           ("Related", '[{"type":"friend","target_id":41}]'))
    path.chmod(0o600)
    if fail_validation:
        before = path.read_bytes()
        validate = c._validate_profile

        def fail_final(connection, canonical, schema, version):
            result = validate(connection, canonical, schema, version)
            if version == 9:
                raise ProfileError("Synthetic final migration failure", "database_error")
            return result

        with monkeypatch.context() as patch:
            patch.setattr(c, "_validate_profile", fail_final)
            with pytest.raises(ProfileError):
                c.install_contacts(legacy)
        assert path.read_bytes() == before
    c.install_contacts(legacy)
    assert c.get_contact(legacy, 42)["relations"] == [{"type": "friend", "target_id": 41}]
    assert c.create_contact(legacy, "Next")["id"] == 43
    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT profile_id,schema_version FROM profile").fetchone() == (
            "091ec5a1-80d9-438f-8380-0d172101f143", 9)
        assert not connection.execute("SELECT 1 FROM sqlite_master WHERE name='relation_types'").fetchone()
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


@pytest.mark.parametrize("content,expected", [(b"y", ""), (b"y\n", "y\n"), (b"", ""), (b"x" * 300, "invalid confirmation")])
def test_real_pipe_confirmation_does_not_wait_for_open_writer(monkeypatch, content, expected):
    import os
    import time

    reader, writer = os.pipe()
    try:
        if content:
            os.write(writer, content)
        with os.fdopen(reader) as stream:
            monkeypatch.setattr(cli.sys, "stdin", stream)
            started = time.monotonic()
            assert cli.confirmation_line() == expected
            assert time.monotonic() - started < 1
    finally:
        os.close(writer)


def test_cli_target_change_after_confirmation_is_rejected(workspace, monkeypatch):
    c.create_contact(workspace, "Before")

    def changed_target(*args, **kwargs):
        c.update_contact(workspace, 1, name="After")
        return True

    monkeypatch.setattr(cli, "decide", changed_target)
    result = invoke("delete", "1")
    assert result.exit_code == 1 and "contact_changed" in result.stderr
    assert c.get_contact(workspace, 1)["name"] == "After"
    assert c.contacts_audit(workspace) == []
