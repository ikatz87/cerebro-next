"""UX009 on the public CLI, using only disposable source workspaces."""

import json
import sqlite3

import pytest
from cli_terminal import local_terminal
from rich.cells import cell_len
from test_next_cli import invoke, success, workspace as workspace

from cerebro.mutation import _fingerprint


def result(root, *args):
    value = json.loads(success(root, *args, "--json"))
    assert value["status"] == "success"
    return value


def rejected(root, reason, *args):
    code, out, err = invoke(root, *args, "--json")
    assert code != 0 and not out
    value = json.loads(err)
    assert value["status"] == "error" and value["code"] == reason


def relations(root, *args):
    return result(root, "contacts", "relations", *args)


def pair(root):
    result(root, "init", "--yes")
    return tuple(str(result(root, "contacts", "create", "--name", name)["contact"]["id"])
                 for name in ("Ari", "Bo"))


def test_help_and_discovery_are_static_and_private(workspace, monkeypatch):
    assert "Usage:" in success(workspace, "contacts", "relations", "replace", "--help")
    assert not list(workspace.iterdir())
    first, second = pair(workspace)
    relations(workspace, "register", "private_fixture", "Private fixture")
    relations(workspace, "add", first, second, "private_fixture")
    before = _fingerprint(workspace)

    def forbidden(*args, **kwargs):
        pytest.fail("Relationship discovery opened a database")

    with monkeypatch.context() as patch:
        patch.setattr(sqlite3, "connect", forbidden)
        help_text = success(workspace, "contacts", "relations", "--help")
        compact, = result(workspace, "capabilities", "--module", "contacts")["modules"]
        schema, = result(workspace, "capabilities", "--module", "contacts", "--schema")["modules"]
    assert _fingerprint(workspace) == before
    discovery = help_text + json.dumps([compact, schema])
    assert "private_fixture" not in discovery and "Private fixture" not in discovery
    commands = {item["command"][-1]: item for item in schema["commands"]
                if item["command"][:2] == ["contacts", "relations"]}
    assert set(commands) == {
        "types", "register", "rename", "alias", "retire", "list", "history",
        "add", "replace", "end", "propose", "preview", "activate",
    }
    assert {tuple(item["command"]) for item in compact["entities"]["relationship"]["operations"]} == {
        tuple(item["command"]) for item in commands.values()
    }
    for name, flag in (("end", "--expected-id"), ("replace", "--expected-id"), ("activate", "--revision")):
        options = {item["name"]: item for item in commands[name]["parameters"]}
        assert options[flag]["required"] and options[flag]["min"] == 1
        assert commands[name]["json"]
    assert len(relations(workspace, "types")["types"]) == 21


def test_directions_aliases_search_and_narrow_output(workspace, monkeypatch):
    first, second = pair(workspace)
    monkeypatch.setenv("COLUMNS", "36")
    relations(workspace, "add", second, first, "parent")
    vocabulary = success(workspace, "contacts", "relations", "types")
    assert "Parent" in vocabulary and "Child" in vocabulary and "good friends" in " ".join(vocabulary.split())
    assert all(cell_len(line) <= 36 for line in vocabulary.splitlines())
    row, = relations(workspace, "list", first, "--target-id", second)["relationships"]
    assert (row["type"], row["display_name"], row["direction"]) == ("inverse:parent", "Child", "inverse")
    assert row["target_id"] == int(second)
    for kind, target, expected in (("Child", second, first), ("parent", first, second)):
        found = result(workspace, "contacts", "search", "--relation", target, "--relation-type", kind)
        assert [contact["id"] for contact in found["contacts"]] == [int(expected)]
    human = success(workspace, "contacts", "relations", "list", first)
    assert "Child" in human and "inverse:parent" in human and f"ID: {row['id']}" in human
    assert all(cell_len(line) <= 36 for line in human.splitlines())
    listing = success(workspace, "contacts", "list")
    assert [line.split() for line in listing.splitlines()[-3:]] == [
        ["ID", "Name", "Surname"], [first, "Ari", "—"], [second, "Bo", "—"],
    ]
    rejected(workspace, "ambiguous_relation", "contacts", "relations", "add", first, second, "student")
    rejected(workspace, "invalid_relation", "contacts", "create", "--name", "Uncommitted",
             "--relations", json.dumps([{"type": "not_registered", "target_id": int(first)}]))
    assert len(result(workspace, "contacts", "list")["contacts"]) == 2


def test_alias_bulk_round_trip_and_typed_transition(workspace):
    first, second = pair(workspace)
    original = relations(workspace, "add", first, second, "good friends")
    existing = json.dumps([{"type": "prijatelj", "target_id": int(first)}])
    updated = result(workspace, "contacts", "update", second, "--relations", existing)
    assert updated["contact"]["relations"] == [{"type": "friend", "target_id": int(first)}]
    relations(workspace, "add", first, second, "colleague")
    rejected(workspace, "invalid_relation", "contacts", "relations", "add", second, first, "spouse")
    args = ("replace", second, first, "friend", "romantic_partner", "--expected-id", str(original["id"]))
    change = relations(workspace, *args, "--event-date", "2024-02-29")
    assert change["changed"] and change["event_date"] == "2024-02-29"
    assert not relations(workspace, *args, "--event-date", "2024-02-29")["changed"]
    rejected(workspace, "relation_conflict", "contacts", "relations", "replace", second, first,
             "friend", "spouse", "--expected-id", str(original["id"]))
    spouse = relations(workspace, "replace", first, second, "romantic_partner", "spouse",
                       "--expected-id", str(change["id"]))
    found = result(workspace, "contacts", "find", "--relation", second, "--relation-type", "romantic_partner")
    assert [contact["id"] for contact in found["contacts"]] == [int(first)]
    relations(workspace, "end", first, second, "spouse", "--expected-id", str(spouse["id"]))
    remaining, = relations(workspace, "list", first)["relationships"]
    assert remaining["type_id"] == "colleague"
    ended = [row for row in relations(workspace, "history", second, "--target-id", first)["relationships"]
             if not row["active"]]
    assert {row["id"] for row in ended} == {original["id"], change["id"], spouse["id"]}
    assert next(row for row in ended if row["id"] == original["id"])["end_event_date"] == "2024-02-29"


@pytest.mark.parametrize("current,other,alias", [
    ("spouse", "romantic_partner", "romantični partner"),
    ("romantic_partner", "spouse", "supružnik"),
])
def test_cli_partnership_requires_explicit_transition(workspace, current, other, alias):
    first, second = pair(workspace)
    original = relations(workspace, "add", first, second, current, "--event-date", "2025-01-02")
    colleague = relations(workspace, "add", second, first, "colleague")
    history = relations(workspace, "history", first, "--target-id", second)["relationships"]
    assert [row["id"] for row in history] == [original["id"], colleague["id"]]
    before = _fingerprint(workspace)
    rejected(workspace, "invalid_relation", "contacts", "relations", "add", second, first, alias)
    both = json.dumps([{"target_id": int(first), "type": role}
                       for role in (current, "colleague", f"symmetric:{other}")])
    rejected(workspace, "invalid_relation", "contacts", "update", second, "--relations", both)
    rejected(workspace, "invalid_relation", "contacts", "create", "--name", "Uncommitted", "--relations", both)
    assert _fingerprint(workspace) == before
    assert relations(workspace, "history", first, "--target-id", second)["relationships"] == history
    replacement = relations(workspace, "replace", second, first, current, alias, "--expected-id", str(original["id"]))
    assert replacement["changed"] and replacement["type"] == other
    active = relations(workspace, "list", first, "--target-id", second)["relationships"]
    assert [(row["type"], row["id"]) for row in active] == [
        ("colleague", colleague["id"]), (other, replacement["id"]),
    ]
    found = result(workspace, "contacts", "find", "--relation", second, "--relation-type", "romantic_partner")
    assert [row["id"] for row in found["contacts"]] == [int(first)]


def test_vocabulary_edit_and_exclusion_lifecycle(workspace):
    first, second = pair(workspace)
    relations(workspace, "register", "sponsor", "Sponsor", "--inverse", "Beneficiary")
    relations(workspace, "alias", "sponsor", "Recipient", "--inverse")
    role = relations(workspace, "add", second, first, "recipient")
    relations(workspace, "rename", "sponsor", "Patron", "--inverse", "Grantee")
    current, = relations(workspace, "list", first)["relationships"]
    assert current["id"] == role["id"] and current["display_name"] == "Patron"
    colleague = relations(workspace, "add", first, second, "colleague")
    proposal = str(relations(workspace, "propose", "sponsor", "colleague")["proposal_id"])
    preview = relations(workspace, "preview", proposal)
    assert preview["conflicts"]
    rejected(workspace, "exclusion_conflict", "contacts", "relations", "activate", proposal,
             "--revision", str(preview["revision"]))
    relations(workspace, "end", first, second, "colleague", "--expected-id", str(colleague["id"]))
    clear = relations(workspace, "preview", proposal)
    assert clear["conflicts"] == []
    assert relations(workspace, "activate", proposal, "--revision", str(clear["revision"]))["activated"]
    rejected(workspace, "invalid_relation", "contacts", "relations", "add", second, first, "colleague")
    relations(workspace, "retire", "sponsor")
    current, = relations(workspace, "list", second)["relationships"]
    assert current["id"] == role["id"] and current["display_name"] == "Grantee"


def test_explicit_workspace_and_disabled_module_do_not_fall_back(workspace, tmp_path):
    first, second = pair(workspace)
    relations(workspace, "add", first, second, "friend")
    other = tmp_path / "unregistered"
    other.mkdir(mode=0o700)
    before = _fingerprint(workspace)
    for args in (("history", first), ("add", first, second, "colleague")):
        rejected(workspace, "workspace_not_registered", "contacts", "-d", str(other), "relations", *args)
    assert not list(other.iterdir()) and _fingerprint(workspace) == before
    with local_terminal("yes"):
        result(workspace, "modules", "disable", "contacts")
    before = _fingerprint(workspace)
    for args in (("types",), ("history", first), ("add", first, second, "colleague")):
        rejected(workspace, "module_disabled", "contacts", "relations", *args)
    assert _fingerprint(workspace) == before
