"""Exercise the agent acceptance scenarios against real disposable databases."""

import json
import os
import sqlite3
from uuid import uuid4

import pytest
from cli_terminal import local_terminal
from typer.testing import CliRunner

from cerebro.core.main_router import app
from cerebro.core.modules import install_module
from cerebro.core.profiles import ProfileError, register_profile
from cerebro.modules import contacts as c
from cerebro.modules import contacts_groups as groups


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    root = tmp_path / "workspace"
    root.mkdir(mode=0o700)
    monkeypatch.chdir(root)
    assert CliRunner().invoke(app, ["init", "--yes"]).exit_code == 0
    return root


def invoke(*args, answer=None):
    with local_terminal(answer) as question:
        result = CliRunner().invoke(app, list(args))
    if answer is not None:
        assert question.call_count == 1
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout)


def test_agent_groups_scenario_preserves_contact(workspace):
    contact = c.create_contact(workspace, "TestAna")
    identifier = str(contact["id"])
    assert invoke("contacts", "groups", "create", "TestClients")["group"]["members_count"] == 0
    assert invoke("contacts", "groups", "list")["groups"] == [{"name": "TestClients", "members_count": 0}]
    duplicate = CliRunner().invoke(app, ["contacts", "groups", "create", "testclients"])
    assert json.loads(duplicate.stderr)["code"] == "group_already_exists"
    for changed in (True, False):
        assert invoke("contacts", "groups", "add", "testclients", identifier)["added"] is changed
    assert invoke("contacts", "groups", "members", "TESTCLIENTS")["total"] == 1
    assert [row["id"] for row in c.find_contacts(workspace, group="testclients")] == [contact["id"]]
    for changed in (True, False):
        assert invoke("contacts", "groups", "remove", "TestClients", identifier, answer="yes" if changed else None)["removed"] is changed
    invoke("contacts", "groups", "add", "TestClients", identifier)
    assert invoke("contacts", "groups", "delete", "TestClients", answer="n")["status"] == "cancelled"
    assert c.get_contact(workspace, contact["id"])["groups"] == ["TestClients"]
    invoke("contacts", "groups", "delete", "TestClients", answer="yes")
    assert groups.list_groups(workspace) == []
    assert c.get_contact(workspace, contact["id"])["name"] == "TestAna"
    assert c.get_contact(workspace, contact["id"])["groups"] == []


def test_agent_bidirectional_relations_and_search(workspace):
    first = c.create_contact(workspace, "TestAna")
    second = c.create_contact(workspace, "TestBoris")
    a, b = str(first["id"]), str(second["id"])
    invoke("contacts", "update", a, "--relations", json.dumps([{"type": "friend", "target_id": second["id"]}]))
    assert invoke("contacts", "get", a)["contact"]["relations"] == [{"type": "friend", "target_id": second["id"]}]
    assert invoke("contacts", "get", b)["contact"]["relations"] == [{"type": "friend", "target_id": first["id"]}]
    assert [row["id"] for row in c.find_contacts(workspace, "TestBoris")] == [second["id"], first["id"]]
    assert [row["id"] for row in c.find_contacts(workspace, relation=second["id"], relation_type="FRIEND")] == [first["id"]]
    assert c.find_contacts(workspace, relation=second["id"], relation_type="colleague") == []
    assert invoke("contacts", "remove-relation", b, a, answer="yes")["removed"] == 1
    assert invoke("contacts", "remove-relation", a, b)["removed"] == 0
    assert c.get_contact(workspace, first["id"])["relations"] == []
    assert c.get_contact(workspace, second["id"])["relations"] == []
    with sqlite3.connect(workspace / ".cerebro/contacts/contacts.sqlite3") as connection:
        assert connection.execute("SELECT COUNT(*) FROM relations WHERE ended_at IS NULL").fetchone()[0] == 0
        assert connection.execute("SELECT type,ended_at IS NOT NULL FROM relations").fetchall() == [("friend", 1)]


def test_relation_filters_match_same_edge_and_search_is_one_hop(workspace):
    first = c.create_contact(workspace, "Alexandra")
    middle = c.create_contact(workspace, "Boris")
    last = c.create_contact(workspace, "Christopher")
    c.update_contact(workspace, middle["id"], relations=[{"type": "friend", "target_id": first["id"]},
                                                     {"type": "colleague", "target_id": last["id"]}])
    assert c.find_contacts(workspace, relation=first["id"], relation_type="colleague") == []
    assert last["id"] not in {row["id"] for row in c.find_contacts(workspace, "Alexandra")}
    c.update_contact(workspace, middle["id"], relations=[])
    assert c.get_contact(workspace, first["id"])["relations"] == []
    assert c.get_contact(workspace, last["id"])["relations"] == []


def test_group_deletion_preserves_trash_audit_and_rejects_stale_preview(workspace):
    contact = c.create_contact(workspace, "Trash member", groups=["Clients"])
    preview = groups.group_deletion_preview(workspace, "Clients")
    c.change_trash_state(workspace, contact["id"], delete=True,
                         expected=c.deletion_preview(workspace, contact["id"]))
    # Trash status alone does not change group membership. A changed membership does.
    c.create_contact(workspace, "New member", groups=["Clients"])
    with pytest.raises(ProfileError, match="Group changed"):
        groups.delete_group(workspace, "Clients", expected=preview)
    audit = c.contacts_audit(workspace)
    assert groups.list_groups(workspace) == [{"name": "Clients", "members_count": 1}]
    groups.delete_group(workspace, "Clients", expected=groups.group_deletion_preview(workspace, "Clients"))
    assert c.contacts_audit(workspace) == audit
    c.change_trash_state(workspace, contact["id"])
    assert c.get_contact(workspace, contact["id"])["groups"] == []


def test_new_features_keep_identical_ids_in_separate_workspaces(workspace, tmp_path):
    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    register_profile(other)
    install_module(other, "contacts")
    for root in (workspace, other):
        c.create_contact(root, "First")
        c.create_contact(root, "Second")
    foreign = other / ".cerebro/contacts/contacts.sqlite3"
    before = foreign.read_bytes()
    c.update_contact(workspace, 1, relations=[{"type": "friend", "target_id": 2}])
    groups.create_group(workspace, "Local")
    groups.change_membership(workspace, "Local", 1)
    assert foreign.read_bytes() == before
    assert c.get_contact(other, 1)["relations"] == []
    assert groups.list_groups(other) == []


@pytest.mark.parametrize("invalid_relation", [False, True])
def test_v4_migration_preserves_data_or_rolls_back(tmp_path, invalid_relation):
    root = tmp_path / "legacy"
    root.mkdir(mode=0o700)
    register_profile(root)
    directory = root / ".cerebro/contacts"
    directory.mkdir(mode=0o700)
    database = directory / "contacts.sqlite3"
    identity = str(uuid4())
    with sqlite3.connect(database) as connection:
        for statement in c.SCHEMA_V4.values():
            connection.execute(statement)
        connection.execute("INSERT INTO profile VALUES (1, ?, ?, ?, 4, 'contacts')",
                           (str(root), os.getuid(), identity))
        connection.execute('INSERT INTO contacts (id, name, "groups", relations) VALUES (5, ?, ?, ?)',
                           ("Legacy A", '["Clients"]', json.dumps([{"type": "friend", "target_id": 99 if invalid_relation else 9}])))
        connection.execute('INSERT INTO contacts (id, name, "groups") VALUES (9, ?, ?)',
                           ("Legacy B", '["clients"]'))
        original = connection.execute("SELECT id, name, created_at, updated_at FROM contacts ORDER BY id").fetchall()
    database.chmod(0o600)
    registration = (root / ".cerebro/profile.json").read_bytes()
    before = database.read_bytes()
    if invalid_relation:
        with pytest.raises(ProfileError):
            c.install_contacts(root)
        assert database.read_bytes() == before
        return
    assert c.install_contacts(root)["profile_id"] == identity
    install_module(root, "contacts")
    assert (root / ".cerebro/profile.json").read_bytes() == registration
    assert c.get_contact(root, 9)["relations"] == [{"type": "friend", "target_id": 5}]
    assert groups.list_groups(root) == [{"name": "Clients", "members_count": 2}]
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT id, name, created_at, updated_at FROM contacts ORDER BY id").fetchall() == original
        assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
