"""Check the protected Contacts database and its published synthetic generations."""

import sqlite3

import pytest

from cerebro import workspace_recovery
from cerebro.core import modules, profiles
from cerebro.modules import contacts, contacts_relations as roles
from cerebro.recovery_snapshots import generations
from cerebro.recovery_storage import RecoveryStorage


DB = ".cerebro/contacts/contacts.sqlite3"


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    root = tmp_path / "workspace"
    root.mkdir(mode=0o700)
    profiles.register_profile(root)
    modules.install_module(root, "contacts")
    contacts.create_contact(root, "First")
    contacts.create_contact(root, "Second")
    return root


def test_confirmed_generations_include_intervals_rules_and_vocabulary(workspace, tmp_path):
    identity = profiles.require_registration(workspace)["profile_id"]
    storage = RecoveryStorage()

    def published():
        report = generations(identity, storage=storage)
        assert not report["invalid"]
        return {row["manifest"]["generation_id"]: row["state"] for row in report["valid"]}

    def changed(operation, *args):
        before = published()
        result = operation(workspace, *args)
        after = published()
        new, = after.keys() - before.keys()
        assert after[new]["state"] == "synchronized"
        assert after[new]["databases"]["contacts"]["schema_version"] == 10
        return result, new

    changed(roles.register_type, "coach", "Coach", "Trainee")
    changed(roles.add_alias, "coach", "Trainer")
    coach, _ = changed(roles.add_relation, 2, 1, "Trainer")
    changed(roles.replace_relation, 2, 1, "coach", "mentor", coach["id"], "2025-01-02")
    changed(roles.retire_type, "coach")
    proposal, _ = changed(roles.propose_exclusion, "coach", "colleague")
    before = published()
    preview = roles.preview_exclusion(workspace, proposal["proposal_id"])
    assert not preview["conflicts"]
    assert not roles.add_relation(workspace, 1, 2, "inverse:mentor")["changed"]
    assert published() == before
    _, last = changed(roles.activate_exclusion, proposal["proposal_id"], preview["revision"])

    # Inspect the sealed generation via private staging. Do not restore over a workspace.
    stage = tmp_path / "inspection"
    stage.mkdir(mode=0o700)
    generation = storage.root / identity / "generations" / last
    copied = workspace_recovery._stage_backup(generation, stage)[0]
    with sqlite3.connect(copied / DB) as db, sqlite3.connect(workspace / DB) as live:
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        assert list(db.iterdump()) == list(live.iterdump())
        assert db.execute("SELECT name FROM contacts ORDER BY id").fetchall() == [("First",), ("Second",)]
        assert db.execute("SELECT active,revision FROM relation_types WHERE type_id='coach'").fetchone() == (0, 3)
        assert db.execute("SELECT alias FROM relation_aliases WHERE type_id='coach'").fetchone() == ("Trainer",)
        assert db.execute("SELECT type,ended_at IS NULL,event_date,end_event_date FROM relations ORDER BY id").fetchall() == [
            ("coach", 0, None, "2025-01-02"), ("mentor", 1, "2025-01-02", None),
        ]
        assert db.execute("SELECT activated FROM relation_proposals").fetchall() == [(1,)]
        assert db.execute("SELECT * FROM relation_exclusions WHERE first_type='coach'").fetchall() == [
            ("coach", "colleague"),
        ]
        assert not db.execute("SELECT 1 FROM graph_outbox").fetchall()
    with sqlite3.connect(copied / ".cerebro/graph.sqlite3") as graph:
        assert graph.execute("SELECT COUNT(*) FROM graph_relationships").fetchone() == (0,)
    assert contacts.install_contacts(workspace)["status"] == "already_installed"
    history = roles.relationships(workspace, 1, 2, history=True)["relationships"]
    assert [(link["display_name"], link["active"]) for link in history] == [
        ("Trainee", False), ("Mentee / student", True),
    ]


@pytest.mark.parametrize("damage", [
    "UPDATE relation_types SET name='Child' WHERE type_id='friend'",
    "UPDATE relations SET event_date='2026-02-29'",
    "UPDATE relations SET contact_id=2,target_id=1 WHERE type='friend'",
    "UPDATE relations SET type=CASE type WHEN 'friend' THEN 'spouse' ELSE 'romantic_partner' END",
    "DELETE FROM relation_state",
    "INSERT INTO relation_exclusions VALUES ('colleague','friend')",
])
def test_invalid_synthetic_storage_fails_closed_in_live_and_recovery_validation(workspace, damage):
    roles.add_relation(workspace, 1, 2, "friend")
    roles.add_relation(workspace, 1, 2, "colleague")
    path = workspace / DB
    with sqlite3.connect(path) as db:
        db.execute(damage)
    before = path.read_bytes()
    with pytest.raises(profiles.ProfileError, match="failed validation"):
        roles.vocabulary(workspace)
    with sqlite3.connect(path) as db:
        db.row_factory = sqlite3.Row
        with pytest.raises(profiles.ProfileError, match="failed validation"):
            workspace_recovery._check_contacts(db, workspace)
    assert path.read_bytes() == before
