"""UX009 domain invariants. All workspaces and relationship data are synthetic."""

from datetime import datetime
import json
import os
import sqlite3
from uuid import uuid4

import pytest

from cerebro.core import modules, profiles
from cerebro.core.access import invocation_scope
from cerebro.modules import contacts as c, contacts_relations as roles
from cerebro.modules.contacts_transfer import export_contacts, import_contacts


DEFAULT_IDS = {
    "friend", "acquaintance", "romantic_partner", "spouse", "former_romantic_partner",
    "parent", "sibling", "grandparent", "relative", "guardian", "colleague", "business_partner",
    "supervisor", "mentor", "teacher", "service_provider", "neighbor", "roommate", "schoolmate", "teammate",
}


def fresh(root):
    root.mkdir(mode=0o700)
    profiles.register_profile(root)
    modules.install_module(root, "contacts")
    return root


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    root = fresh(tmp_path / "workspace")
    for name in ("First", "Second", "Third"):
        c.create_contact(root, name, notes="Preserved")
    return root


def snapshot(root):
    return {path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()}


def pair(root, first=1, second=2, *, history=False):
    return roles.relationships(root, first, second, history=history)["relationships"]


def rejected(code, operation, *args, **kwargs):
    with pytest.raises(profiles.ProfileError) as caught:
        operation(*args, **kwargs)
    assert caught.value.code == code, caught.value


def test_new_vocabulary_persists_independently_and_unknown_writes_are_atomic(workspace, tmp_path):
    first = roles.vocabulary(workspace)
    assert len(first["types"]) == 20
    assert {t["type_id"] for t in first["types"]} == DEFAULT_IDS
    assert {t["type_id"] for t in first["types"] if not t["symmetric"]} == {
        "parent", "grandparent", "guardian", "supervisor", "mentor", "teacher", "service_provider",
    }
    assert all(t["active"] and t["revision"] == 1 for t in first["types"])
    assert first["exclusions"] == [
        {"first_type": "friend", "second_type": "romantic_partner"},
        {"first_type": "friend", "second_type": "spouse"},
    ]
    before = snapshot(workspace)
    items = [{"type": "friend", "target_id": 2}, {"type": "chess_opponent", "target_id": 3}]
    rejected("invalid_relation", c.create_contact, workspace, "Unknown", groups=["Not created"], relations=items)
    rejected("invalid_relation", c.create_contact, workspace, "Unknown", request_id="synthetic", relations=items)
    rejected("invalid_relation", c.prepare_contact_request, workspace, "synthetic", name="Unknown", relations=items)
    rejected("invalid_relation", c.update_contact, workspace, 1, name="Rollback", tags=["Lost"], relations=items)
    rejected("invalid_relation", roles.add_relation, workspace, 1, 2, "chess_opponent")
    assert snapshot(workspace) == before
    custom = roles.register_type(workspace, "chess_opponent", "Chess opponent")
    assert custom["revision"] == 1 and custom["symmetric"]
    changed = roles.add_alias(workspace, "chess_opponent", "Šahovski  protivnik")
    link = roles.add_relation(workspace, 1, 2, "  s\u030cahovski\u00a0protivnik ")
    renamed = roles.rename_type(workspace, "chess_opponent", "Rival ♟")
    assert renamed["type_id"] == link["type_id"] == "chess_opponent"
    assert renamed["revision"] == changed["revision"] + 1 == 3
    assert renamed["aliases"] == ["Šahovski  protivnik"]
    retired = roles.retire_type(workspace, "chess_opponent")
    assert not retired["active"] and retired["revision"] == 4
    after = roles.vocabulary(workspace)
    assert c.install_contacts(workspace)["status"] == "already_installed"
    assert roles.vocabulary(workspace) == after
    assert pair(workspace, 2, 1)[0]["display_name"] == "Rival ♟"
    assert [item["id"] for item in c.find_contacts(workspace, relation=2, relation_type="Rival ♟")] == [1]
    rejected("invalid_relation", roles.add_relation, workspace, 1, 3, "chess_opponent")
    rejected("invalid_relation_type", roles.register_type, workspace, "chess_opponent", "Reused")
    assert roles.vocabulary(fresh(tmp_path / "other")) == first
    roles.end_relation(workspace, 2, 1, "chess_opponent", link["id"])
    assert not pair(workspace) and not pair(workspace, history=True)[0]["active"]


def test_alias_identity_ambiguity_and_reserved_tokens(workspace):
    original = roles.add_relation(workspace, 1, 2, "friend")
    before = snapshot(workspace)
    for alias in ("FRIEND", "ＧＯＯＤ  friend", " good friends ", "prijatelj", "Dobri prijatelji"):
        retry = roles.add_relation(workspace, 2, 1, alias)
        assert not retry["changed"] and retry["id"] == original["id"]
    c.update_contact(workspace, 2, relations=[
        {"target_id": 1, "type": name} for name in ("friend", "good friends", "good friend")
    ])
    assert len(pair(workspace, history=True)) == 1
    for value in ("partner", " Student ", "učENIK", "uc\u030cenik"):
        rejected("ambiguous_relation", roles.add_relation, workspace, 1, 2, value)
        rejected("ambiguous_relation", c.find_contacts, workspace, relation_type=value)
    for value in ("CHILD", "good   Friend", "teacher", "Student", "partner", "INVERSE:teacher"):
        rejected("invalid_relation_type", roles.add_alias, workspace, "relative", value)
    rejected("invalid_relation_type", roles.add_alias, workspace, "parent", "Parent", inverse=True)
    rejected("invalid_relation_type", roles.add_alias, workspace, "friend", "Another", inverse=True)
    rejected("invalid_relation_type", roles.rename_type, workspace, "parent", "Child")
    rejected("invalid_relation_type", roles.register_type, workspace, "child", "Unrelated")
    rejected("invalid_relation_type", roles.register_type, workspace, "role", "Role", inverse="ROLE")
    rejected("invalid_relation", roles.add_relation, workspace, 1, 1, "friend")
    rejected("invalid_relation", roles.add_relation, workspace, 1, 2, "frend")
    assert snapshot(workspace) == before
    for kind in ("teacher", "mentor"):
        added = roles.add_relation(workspace, 1, 3, f"inverse:{kind}")
        assert added["direction"] == "inverse" and added["type_id"] == kind
    assert {row["type"] for row in pair(workspace, 3, 1)} == {"mentor", "teacher"}


def test_higher_parent_id_inverse_bulk_and_candidate_role_filter(workspace):
    created = c.create_contact(workspace, "Parent", relations=[{"type": "parent", "target_id": 1}])
    parent = created["id"]
    assert parent > 1
    direct, = pair(workspace, parent, 1)
    inverse, = pair(workspace, 1, parent)
    assert direct["id"] == inverse["id"]
    assert direct["display_name"] == "Parent" and direct["direction"] == "forward"
    assert inverse["display_name"] == "Child" and inverse["type"] == "inverse:parent"
    assert not roles.add_relation(workspace, 1, parent, "child")["changed"]
    contact = c.get_contact(workspace, 1)
    assert contact["resolved_relations"][0]["display_name"] == "Child"
    c.update_contact(workspace, 1, relations=contact["relations"])
    assert len(pair(workspace, 1, parent, history=True)) == 1
    assert [r["id"] for r in c.find_contacts(workspace, relation=1, relation_type="roditelj")] == [parent]
    assert [r["id"] for r in c.find_contacts(workspace, relation=parent, relation_type="Child")] == [1]
    assert not c.find_contacts(workspace, relation=parent, relation_type="parent")
    roles.add_relation(workspace, 1, parent, "parent")
    assert {row["direction"] for row in pair(workspace, 1, parent)} == {"forward", "inverse"}
    roles.end_relation(workspace, 1, parent, "inverse:parent", direct["id"])
    assert [row["type"] for row in pair(workspace, 1, parent)] == ["parent"]


def test_atomic_replacement_replay_history_dates_and_stale_expectations(workspace, monkeypatch):
    friend = roles.add_relation(workspace, 1, 2, "friend")
    colleague = roles.add_relation(workspace, 2, 1, "colleague", event_date="2024-02-29")
    before = snapshot(workspace)
    for kind in ("romantic_partner", "spouse"):
        for a, b in ((1, 2), (2, 1)):
            rejected("invalid_relation", roles.add_relation, workspace, a, b, kind)
    for invalid in ("2023-02-29", "20240229", "today", 1, "2024-01-01T00:00:00Z"):
        rejected("invalid_relation", roles.end_relation, workspace, 1, 2, "friend", friend["id"], invalid)

    def fail_after_end(db, *_args):
        assert db.execute("SELECT ended_at FROM relations WHERE id=?", (friend["id"],)).fetchone()[0]
        raise RuntimeError("Synthetic interruption")

    args = (workspace, 2, 1, "good friend", "romantic_partner", friend["id"])
    with monkeypatch.context() as patch:
        patch.setattr(roles, "_start", fail_after_end)
        with pytest.raises(RuntimeError, match="Synthetic interruption"):
            roles.replace_relation(*args)
    assert snapshot(workspace) == before
    partner = roles.replace_relation(*args)
    before = snapshot(workspace)
    assert not roles.replace_relation(*args)["changed"]
    rejected("relation_conflict", roles.replace_relation, *args, event_date="2025-01-01")
    rejected("relation_conflict", roles.replace_relation, workspace, 1, 2, "friend", "spouse", friend["id"])
    assert snapshot(workspace) == before
    spouse = roles.replace_relation(workspace, 1, 2, "romantic_partner", "spouse", partner["id"], "2025-03-04")
    rejected("relation_conflict", roles.replace_relation, *args)
    assert {row["id"] for row in pair(workspace)} == {spouse["id"], colleague["id"]}
    history = pair(workspace, history=True)
    assert len(history) == 4 and [row["active"] for row in history] == [False, True, False, True]
    assert history[0]["event_date"] is history[0]["end_event_date"] is history[2]["event_date"] is None
    assert history[1]["event_date"] == "2024-02-29"
    assert history[2]["end_event_date"] == history[3]["event_date"] == "2025-03-04"
    assert history[2]["ended_at"] == history[3]["recorded_at"]
    assert all(datetime.fromisoformat(row["recorded_at"]).tzinfo for row in history)
    assert not c.find_contacts(workspace, relation_type="friend")
    assert c.get_contact(workspace, 1)["notes"] == "Preserved"
    assert {row["type"] for row in c.get_contact(workspace, 2)["relations"]} == {"spouse", "colleague"}
    rejected("invalid_relation", roles.add_relation, workspace, 1, 2, "friend")
    assert [item["id"] for item in c.find_contacts(workspace, relation=2, relation_type="romantic_partner")] == [1]
    rejected("invalid_relation", roles.add_relation, workspace, 1, 2, "romantic_partner")
    assert pair(workspace, history=True) == history
    assert c.remove_relation(workspace, 1, 2)["removed"] == 2
    assert not pair(workspace)
    ended = pair(workspace, history=True)
    assert [row["id"] for row in ended] == [row["id"] for row in history]
    assert all(not row["active"] for row in ended)
    roles.add_relation(workspace, 1, 2, "friend")
    rejected("relation_conflict", roles.end_relation, workspace, 1, 2, "friend", friend["id"])


@pytest.mark.parametrize("current,other", [("spouse", "romantic_partner"), ("romantic_partner", "spouse")])
def test_partnership_specificity_is_fixed_for_each_pair(workspace, current, other):
    roles.add_alias(workspace, other, "Other partnership")
    original = roles.add_relation(workspace, 1, 2, current, event_date="2025-01-01")
    before = snapshot(workspace)
    for selector in (other, " OTHER  partnership ", f"symmetric:{other}"):
        rejected("invalid_relation", roles.add_relation, workspace, 2, 1, selector)
    for allow in (False, True):
        rejected("invalid_relation", roles.propose_exclusion, workspace, "Other partnership", current, allow=allow)
    both = [{"target_id": 1, "type": kind} for kind in (current, "Other partnership")]
    rejected("invalid_relation", c.prepare_contact_request, workspace, "both", name="Invalid", relations=both)
    rejected("invalid_relation", c.create_contact, workspace, "Invalid", relations=both)
    rejected("invalid_relation", c.update_contact, workspace, 2, name="Rollback", relations=both)
    assert snapshot(workspace) == before
    link, = pair(workspace, history=True)
    assert link["id"] == original["id"] and link["type"] == current and link["active"]
    assert link["event_date"] == "2025-01-01" and link["ended_at"] is None
    assert roles.add_relation(workspace, 1, 3, other)["changed"]
    assert [r["id"] for r in c.find_contacts(workspace, relation=1, relation_type="romantic_partner")] == [2, 3]
    changed = roles.replace_relation(workspace, 2, 1, current, other, original["id"])
    assert changed["changed"] and changed["type"] == other
    assert not roles.replace_relation(workspace, 1, 2, current, other, original["id"])["changed"]
    assert [(row["type"], row["active"]) for row in pair(workspace, history=True)] == [
        (current, False), (other, True),
    ]


def test_pending_generic_proposal_cannot_disable_partnership_specificity(workspace):
    # Simulate a pending proposal saved before the specificity rule was enforced.
    with sqlite3.connect(workspace / ".cerebro/contacts/contacts.sqlite3") as db:
        db.execute("INSERT INTO relation_exclusions VALUES ('romantic_partner','spouse')")
        proposal = db.execute(
            "INSERT INTO relation_proposals (first_type,second_type,allow) VALUES ('romantic_partner','spouse',1)"
        ).lastrowid
    preview = roles.preview_exclusion(workspace, proposal)
    assert preview["allow"] and not preview["conflicts"]
    before = snapshot(workspace)
    rejected("invalid_relation", roles.activate_exclusion, workspace, proposal, preview["revision"])
    assert snapshot(workspace) == before


def test_tentative_exclusions_recheck_state_and_active_rules(workspace):
    friend = roles.add_relation(workspace, 1, 2, "friend")
    parent = roles.add_relation(workspace, 2, 1, "parent")
    old = roles.vocabulary(workspace)
    proposal = roles.propose_exclusion(workspace, "parent", "friend")["proposal_id"]
    preview = roles.preview_exclusion(workspace, proposal)
    assert preview["conflicts"] == [
        {"contact_id": 1, "target_id": 2, "first_id": friend["id"], "second_id": parent["id"]}
    ]
    before = snapshot(workspace)
    rejected("exclusion_conflict", roles.activate_exclusion, workspace, proposal, preview["revision"])
    rejected("invalid_relation", roles.add_relation, workspace, 2, 1, "spouse")
    assert snapshot(workspace) == before and roles.vocabulary(workspace) == old
    roles.end_relation(workspace, 1, 2, "child", parent["id"])
    rejected("exclusion_conflict", roles.activate_exclusion, workspace, proposal, preview["revision"])
    clear = roles.preview_exclusion(workspace, proposal)
    assert not clear["conflicts"]
    roles.add_alias(workspace, "parent", "Primary parent")
    rejected("exclusion_conflict", roles.activate_exclusion, workspace, proposal, clear["revision"])
    clear = roles.preview_exclusion(workspace, proposal)
    roles.activate_exclusion(workspace, proposal, clear["revision"])
    assert roles.vocabulary(workspace)["rules_revision"] == old["rules_revision"] + 1
    rejected("invalid_relation", roles.add_relation, workspace, 2, 1, "parent")
    remove = roles.propose_exclusion(workspace, "friend", "parent", allow=True)["proposal_id"]
    roles.activate_exclusion(workspace, remove, roles.preview_exclusion(workspace, remove)["revision"])
    assert roles.add_relation(workspace, 1, 2, "child")["changed"]


def test_restricted_domain_scope_has_no_relationship_access(workspace):
    proposal = roles.propose_exclusion(workspace, "friend", "colleague")["proposal_id"]
    before = snapshot(workspace)
    with invocation_scope({"notes"}, {"read", "write"}):
        rejected("module_not_authorized", roles.relationships, workspace, 1, history=True)
        rejected("module_not_authorized", roles.preview_exclusion, workspace, proposal)
        rejected("module_not_authorized", roles.add_relation, workspace, 1, 2, "friend")
    with invocation_scope({"contacts"}, {"read"}):
        rejected("not_authorized", roles.retire_type, workspace, "friend")
        rejected("not_authorized", c.update_contact, workspace, 1, relations=[])
    assert snapshot(workspace) == before


@pytest.mark.parametrize("version", [4, 9])
def test_synthetic_old_storage_is_never_prepared_by_relationship_operations(tmp_path, version):
    root = tmp_path / "synthetic-old"
    root.mkdir(mode=0o700)
    profiles.register_profile(root)
    directory = root / ".cerebro/contacts"
    directory.mkdir(mode=0o700)
    path = directory / "contacts.sqlite3"
    with sqlite3.connect(path) as db:
        for statement in (c.SCHEMA_V4 if version == 4 else c.SCHEMA_V9).values():
            db.execute(statement)
        db.execute("INSERT INTO profile VALUES (1,?,?,?,?, 'contacts')",
                   (str(root), os.getuid(), str(uuid4()), version))
        db.executemany("INSERT INTO contacts (name) VALUES (?)", [("One",), ("Two",)])
        if version == 4:
            db.execute("UPDATE contacts SET relations=? WHERE id=1", ('[{"type":"good friends","target_id":2}]',))
        else:
            db.execute("INSERT INTO relations (contact_id,target_id,type) VALUES (1,2,'good friends')")
    path.chmod(0o600)
    source = tmp_path / "source.json"
    source.write_text(json.dumps({"format_version": 1, "contacts": [{"name": "Blocked"}]}))
    output = tmp_path / "export.json"
    before = snapshot(root)
    operations = [
        (roles.vocabulary, (), {}), (roles.register_type, ("custom", "Custom"), {}),
        (roles.add_relation, (1, 2, "parent"), {}), (roles.relationships, (1,), {"history": True}),
        (c.create_contact, ("Third",), {"relations": [{"type": "friend", "target_id": 1}]}),
        (c.update_contact, (1,), {"relations": [], "name": "Rollback"}), (c.remove_relation, (1, 2), {}),
        (c.find_contacts, (), {"relation_type": "friend"}), (import_contacts, (source,), {}),
        (export_contacts, (output,), {}),
    ]
    for operation, args, fields in operations:
        rejected("contacts_preparation_required", operation, root, *args, **fields)
        assert snapshot(root) == before and not output.exists()
