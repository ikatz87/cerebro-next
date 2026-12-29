"""Exercise the UX009 guide on a new source workspace, without running Markdown as code."""

from importlib.resources import files
import json
from pathlib import Path
import shlex

from test_next_cli import success, workspace as workspace


def test_relationship_instructions_reach_both_public_skills(workspace):
    success(workspace, "init", "--yes")
    application = success(workspace, "skill")
    contacts = success(workspace, "contacts", "skill")
    assert application == files("cerebro").joinpath("skills/application.md").read_text(encoding="utf-8")
    seed = files("cerebro.modules").joinpath("catalog/contacts/skillInit.md").read_text(encoding="utf-8")
    assert contacts.strip() == seed.strip()
    for guide in (application, contacts):
        normalized = " ".join(guide.split()).casefold()
        for phrase in (
            "contacts relations types --json", "contacts relations list", "both directions",
            "ask for a decision before registering", "contacts relations replace",
            "--expected-id", "same question again", "whole collection", "contacts relations history",
        ):
            assert phrase in normalized
        assert "free-text" not in normalized and "same type and the other contact" not in normalized


def test_manual_commands_in_sequence(workspace):
    guide = Path(__file__).resolve().parents[1] / "docs/user-guide/CONTACT_RELATIONS.sr.md"
    examples = iter(line for line in guide.read_text(encoding="utf-8").splitlines() if line.startswith("cerebro "))
    success(workspace, "init", "--yes")

    def command(arguments, *, revision=None):
        # Only fixed, reviewed arguments below reach the CLI. Never run commands from a file.
        assert next(examples) == f"cerebro contacts {arguments} --json"
        if revision is not None:
            arguments = arguments.replace("REVISION", str(revision))
        reply = json.loads(success(workspace, "contacts", *shlex.split(arguments), "--json"))
        assert reply["status"] == "success"
        return reply

    def pair(first, second):
        return command(f"relations list {first} --target-id {second}")["relationships"]

    assert len(command("relations types")["types"]) == 20
    assert command("create --name Ari --surname Example")["contact"]["id"] == 1
    assert command("create --name Morgan --surname Sample")["contact"]["id"] == 2
    assert next(examples) == "cerebro contacts list"
    assert "ID Name Surname" in " ".join(success(workspace, "contacts", "list").split())
    assert pair(1, 2) == [] and pair(2, 1) == []
    assert command('relations add 1 2 "good friends"')["id"] == 1
    assert not command("relations add 2 1 prijatelj")["changed"]
    assert command("relations add 1 2 colleague")["id"] == 2
    for rows in (pair(1, 2), pair(2, 1)):
        assert sorted(row["type"] for row in rows) == ["colleague", "friend"]
    transition = command("relations replace 1 2 friend romantic_partner --expected-id 1")
    assert transition["id"] == 3 and transition["event_date"] is None
    assert sorted(row["type"] for row in pair(1, 2)) == ["colleague", "romantic_partner"]
    command("relations replace 1 2 romantic_partner spouse --expected-id 3 --event-date 2025-06-17")
    assert sorted(row["type"] for row in pair(2, 1)) == ["colleague", "spouse"]
    match, = command("find --relation 1 --relation-type romantic_partner")["contacts"]
    assert match["id"] == 2
    history = command("relations history 1 --target-id 2")["relationships"]
    closed = {row["type"]: row for row in history if not row["active"]}
    assert set(closed) == {"friend", "romantic_partner"}
    assert closed["romantic_partner"]["end_event_date"] == "2025-06-17"
    assert command("create --name Sky --surname Sample")["contact"]["id"] == 3
    assert command("create --name Robin --surname Sample")["contact"]["id"] == 4
    command("relations add 4 3 parent")
    assert pair(4, 3)[0]["type"] == "parent"
    assert pair(3, 4)[0]["type"] == "inverse:parent"
    match, = command("find --relation 3 --relation-type parent")["contacts"]
    assert match["id"] == 4
    command('relations register book_club "Book club member"')
    command('relations alias book_club "Reading companion"')
    command('relations add 1 3 "Reading companion"')
    command('relations rename book_club "Čitalački klub"')
    command("relations retire book_club")
    retained, = pair(1, 3)
    assert retained["type_id"] == "book_club" and retained["display_name"] == "Čitalački klub"
    assert len(command("relations types")["types"]) == 21
    assert command("relations propose colleague spouse")["proposal_id"] == 1
    assert command("relations preview 1")["conflicts"]
    assert any(row["type"] == "colleague" and row["id"] == 2 for row in pair(1, 2))
    command("relations end 1 2 colleague --expected-id 2")
    preview = command("relations preview 1")
    assert preview["conflicts"] == []
    assert command("relations activate 1 --revision REVISION", revision=preview["revision"])["activated"]
    assert {"first_type": "colleague", "second_type": "spouse"} in command("relations types")["exclusions"]
    assert next(examples, None) is None
