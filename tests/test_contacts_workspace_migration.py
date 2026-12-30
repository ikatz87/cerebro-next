"""Public Contacts migration on disposable historical storage."""

from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import termios
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import cli_terminal
from cli_terminal import local_terminal
import pytest
from rich.cells import cell_len
from test_next_cli import invoke, success

from cerebro import mutation_sqlite, recovery_snapshots, workspace_recovery
from cerebro.core import workspace_cli, workspaces
from cerebro.core.access import invocation_scope
from cerebro.core.profiles import ProfileError, require_registration
from cerebro.modules import contacts, contacts_migration, graph_adapters
from cerebro.modules.contacts import SCHEMA_V9
from cerebro.modules.contacts_transfer import MAX_SIZE
from cerebro.mutation import _fingerprint, current_scope
from cerebro.recovery_storage import RecoveryStorage


def _initialized_workspace(tmp_path, monkeypatch):
    root = tmp_path / "workspace"
    root.mkdir(mode=0o700)
    monkeypatch.chdir(root)
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    workspace = json.loads(success(None, "init", "--yes", "--json"))["workspace"]
    return root, workspace


def _schema9_workspace(tmp_path, monkeypatch):
    root, workspace = _initialized_workspace(tmp_path, monkeypatch)
    legacy = tmp_path / "contacts-v9.sqlite3"
    with closing(sqlite3.connect(legacy)) as db, db:
        for statement in SCHEMA_V9.values():
            db.execute(statement)
        db.execute("INSERT INTO profile VALUES (1, ?, ?, ?, 9, 'contacts')",
                   (str(root), os.getuid(), str(uuid4())))
        db.execute("INSERT INTO contacts (id, name) VALUES (7, 'First'), (19, 'Second')")
        db.execute("INSERT INTO relations (contact_id, target_id, type) VALUES (7, 19, 'Unmapped role')")
    legacy.chmod(0o600)
    legacy.replace(root / ".cerebro/contacts/contacts.sqlite3")
    return root, workspace


def test_schema9_workspace_migration_preview_is_read_only(tmp_path, monkeypatch):
    root, workspace = _schema9_workspace(tmp_path, monkeypatch)
    selected = ("-d", str(root), "workspace")
    status = json.loads(success(None, *selected, "status", "--json"))["workspace"]
    assert status["initialization"]["module_errors"]["contacts"] == "migration_required"
    before = _fingerprint(root), _fingerprint(Path.home())
    result = json.loads(success(None, *selected, "migrate", "--module", "contacts", "--preview", "--json"))
    assert (_fingerprint(root), _fingerprint(Path.home())) == before
    assert result["status"] == "success"
    preview = result["preview"]
    assert (preview["root"], preview["profile_id"]) == (str(root), workspace["profile_id"])
    assert (preview["module"], preview["source_schema"], preview["target_schema"]) == ("contacts", 9, 10)
    assert preview["fingerprint"]
    assert preview["unresolved_count"] == 1
    assert preview["complete"] is False


def _preview_coach_mapping(tmp_path, root, workspace):
    selected = ("-d", str(root), "workspace")
    migrate = (*selected, "migrate", "--module", "contacts")
    source = json.loads(success(None, *migrate, "--preview", "--json"))["preview"]
    relation, = source["unresolved"]
    assert relation["endpoints"] == [7, 19]

    proposal = {
        "root": str(root),
        "profile_id": workspace["profile_id"],
        "source_fingerprint": source["fingerprint"],
        "new_types": [{"type_id": "coach", "name": "Coach", "inverse": "Trainee"}],
        "relationships": [{"id": relation["id"], "type_id": "coach", "source_id": 19, "target_id": 7}],
    }
    mapping = tmp_path / "proposal.json"
    mapping.write_text(json.dumps(proposal), encoding="utf-8")
    mapping.chmod(0o600)
    before = _fingerprint(root), _fingerprint(Path.home()), mapping.read_bytes(), mapping.stat().st_mode
    result = json.loads(success(None, *migrate, "--mapping", str(mapping), "--preview", "--json"))
    assert (_fingerprint(root), _fingerprint(Path.home()), mapping.read_bytes(), mapping.stat().st_mode) == before
    assert result["status"] == "success"
    preview = result["preview"]
    assert (preview["root"], preview["profile_id"]) == (str(root), workspace["profile_id"])
    assert preview["source_fingerprint"] == source["fingerprint"]
    assert preview["complete"] is True
    assert preview["unresolved_count"] == 0 and preview["unresolved"] == []
    assert preview["new_types"] == proposal["new_types"]
    assert preview["mapped"] == proposal["relationships"]
    assert preview["local_owner_confirmation_required"] is True
    return mapping, preview


def test_schema9_complete_mapping_preview_is_read_only(tmp_path, monkeypatch):
    root, workspace = _schema9_workspace(tmp_path, monkeypatch)
    _preview_coach_mapping(tmp_path, root, workspace)
    selected = ("-d", str(root), "workspace")
    status = json.loads(success(None, *selected, "status", "--json"))["workspace"]["initialization"]
    assert status["ready"] is False
    assert status["module_errors"]["contacts"] == "migration_required"
    database = root / ".cerebro/contacts/contacts.sqlite3"
    with closing(sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True)) as db:
        assert db.execute("SELECT schema_version FROM profile").fetchone() == (9,)


def _stored_rows(root):
    database = root / ".cerebro/contacts/contacts.sqlite3"
    with closing(sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        profile = dict(db.execute("SELECT * FROM profile").fetchone())
        contacts = [dict(row) for row in db.execute("SELECT * FROM contacts ORDER BY id")]
        relations = [dict(row) for row in db.execute("SELECT * FROM relations ORDER BY id")]
        return profile, contacts, relations


def test_owner_confirmed_schema9_migration_preserves_contacts_and_relationship(tmp_path, monkeypatch):
    root, workspace = _schema9_workspace(tmp_path, monkeypatch)
    with closing(sqlite3.connect(root / ".cerebro/contacts/contacts.sqlite3")) as db, db:
        db.execute("UPDATE contacts SET notes = 'Čuvaj 東京', is_favorite = 1 WHERE id = 19")
        # A fresh auto-increment ID must not pass for a preserved relationship.
        db.execute("UPDATE relations SET id = 41")
    original = _stored_rows(root)
    profile, contacts, (legacy,) = original
    mapping, plan = _preview_coach_mapping(tmp_path, root, workspace)
    assert plan["mapped"][0]["id"] == legacy["id"]
    identity = workspace["profile_id"]
    directory = RecoveryStorage().root / identity / "generations"
    before_write = []
    prepare = mutation_sqlite.before_change

    def observe_protection():
        prepare()
        if not before_write:
            # The authorizer has not allowed the first write yet. Reuse the held UUID lock.
            question.assert_called_once()
            with workspace_recovery._open_dir(directory) as fd:
                before_write.append(recovery_snapshots._generations(fd, current_scope().catalog))

    selected = ("-d", str(root))
    with monkeypatch.context() as patch, local_terminal("yes") as question:
        patch.setattr(mutation_sqlite, "before_change", observe_protection)
        output = success(None, *selected, "workspace", "migrate", "--module", "contacts",
                         "--mapping", str(mapping), "--details")
    prompt = question.call_args.args[1]
    assert str(root) in prompt and identity in prompt and plan["fingerprint"] in prompt
    assert "migrate contacts" in prompt.lower() and "9 to 10" in prompt.lower()

    report, = before_write
    assert not report["invalid"]
    backup, = [entry["manifest"] for entry in report["valid"]
               if entry["state"]["databases"].get("contacts", {}).get("schema_version") == 9]
    assert (backup["workspace_id"], backup["workspace_path"]) == (identity, str(root))
    stage = tmp_path / "inspection"
    stage.mkdir(mode=0o700)
    saved, digest = workspace_recovery._stage_backup(directory / backup["generation_id"], stage)
    assert digest == backup["archive_sha256"] and _stored_rows(saved) == original
    receipt = "".join(output.split())
    assert backup["generation_id"] in receipt and digest in receipt

    def read(*args):
        return json.loads(success(None, *selected, *args, "--json"))

    status = read("workspace", "status")["workspace"]
    assert (status["root"], status["profile_id"]) == (str(root), identity)
    assert status["initialization"]["ready"] is True
    current, rows, (edge,) = _stored_rows(root)
    assert current == {**profile, "schema_version": 10}
    assert rows == contacts
    assert (edge["id"], edge["contact_id"], edge["target_id"], edge["type"]) == (
        legacy["id"], legacy["target_id"], legacy["contact_id"], "coach")
    assert edge["recorded_at"] and edge["event_date"] is None and edge["ended_at"] is None

    listed = read("contacts", "list", "full")["contacts"]
    assert [(row["id"], row["name"]) for row in listed] == [(row["id"], row["name"]) for row in contacts]
    contact = read("contacts", "get", "19")["contact"]
    assert contact["notes"] == contacts[1]["notes"] and contact["relations"] == [{"target_id": 7, "type": "coach"}]
    for source, target, direction, label in ((19, 7, "forward", "Coach"), (7, 19, "inverse", "Trainee")):
        link, = read("contacts", "relations", "list", str(source))["relationships"]
        assert (link["id"], link["contact_id"], link["target_id"]) == (legacy["id"], source, target)
        assert (link["type_id"], link["direction"], link["display_name"]) == ("coach", direction, label)
        assert link["event_date"] is None and link["recorded_at"] == edge["recorded_at"]


def test_schema10_workspace_migration_is_an_unchanged_noop(tmp_path, monkeypatch):
    root, workspace = _initialized_workspace(tmp_path, monkeypatch)
    selected = ("-d", str(root))
    created = json.loads(success(None, *selected, "contacts", "create", "--name", "Control",
                                 "--notes", "Čuvaj 東京", "--json"))["contact"]
    status = json.loads(success(None, *selected, "workspace", "status", "--json"))["workspace"]
    assert status["initialization"]["ready"] is True
    saved = _stored_rows(root)
    profile, (control,), _ = saved
    assert profile["schema_version"] == 10
    assert (control["id"], control["notes"]) == (created["id"], "Čuvaj 東京")

    before = _fingerprint(root), _fingerprint(Path.home())
    write = Mock(wraps=mutation_sqlite.before_change)
    with monkeypatch.context() as patch, local_terminal() as question:
        patch.setattr(mutation_sqlite, "before_change", write)
        result = json.loads(success(None, *selected, "workspace", "migrate", "--module", "contacts", "--json"))
    question.assert_not_called()
    write.assert_not_called()
    assert (_fingerprint(root), _fingerprint(Path.home())) == before
    assert _stored_rows(root) == saved
    assert result["status"] == "success"
    assert "backup" not in result and "recovery" not in result
    migration = result["migration"]
    assert (migration["root"], migration["profile_id"]) == (str(root), workspace["profile_id"])
    assert (migration["module"], migration["source_schema"], migration["target_schema"]) == ("contacts", 10, 10)
    assert migration["changed"] is False


def test_schema9_migration_rejects_piped_yes(tmp_path, monkeypatch):
    root, workspace = _schema9_workspace(tmp_path, monkeypatch)
    mapping, _ = _preview_coach_mapping(tmp_path, root, workspace)
    original = _stored_rows(root)
    assert original[0]["schema_version"] == 9
    assert RecoveryStorage().root.is_relative_to(Path.home())
    before = _fingerprint(root), _fingerprint(Path.home()), mapping.read_bytes()

    code, stdout, stderr = invoke(None, "-d", str(root), "workspace", "migrate", "--module", "contacts",
                                  "--mapping", str(mapping), "--json", stdin="yes\n")

    assert code == 1 and stdout == ""
    error = json.loads(stderr)
    assert (error["status"], error["code"], error["workspace"]["root"]) == (
        "error", "confirmation_required", str(root))
    assert (_fingerprint(root), _fingerprint(Path.home()), mapping.read_bytes()) == before
    assert _stored_rows(root) == original


def test_schema9_migration_rejects_orientation_changed_during_confirmation(tmp_path, monkeypatch):
    root, workspace = _schema9_workspace(tmp_path, monkeypatch)
    mapping, plan = _preview_coach_mapping(tmp_path, root, workspace)
    original = _stored_rows(root)
    assert original[0]["schema_version"] == 9
    assert RecoveryStorage().root.is_relative_to(Path.home())
    before = _fingerprint(root), _fingerprint(Path.home())

    proposal = json.loads(mapping.read_bytes())
    edge, = proposal["relationships"]
    assert (edge["source_id"], edge["target_id"]) == (19, 7)
    edge["source_id"], edge["target_id"] = edge["target_id"], edge["source_id"]
    edited = json.dumps(proposal).encode("utf-8")

    def reverse_during_confirmation(_fd, message):
        assert str(root) in message and workspace["profile_id"] in message
        assert plan["fingerprint"] in message
        mapping.write_bytes(edited)
        return True

    backup = Mock(wraps=recovery_snapshots._snapshot_locked)
    prepare = Mock(wraps=contacts_migration.before_change)
    write = Mock(wraps=mutation_sqlite.before_change)
    with monkeypatch.context() as patch, local_terminal("yes") as question:
        patch.setattr(recovery_snapshots, "_snapshot_locked", backup)
        patch.setattr(contacts_migration, "before_change", prepare)
        patch.setattr(mutation_sqlite, "before_change", write)
        question.side_effect = reverse_during_confirmation
        code, stdout, stderr = invoke(None, "-d", str(root), "workspace", "migrate", "--module", "contacts",
                                      "--mapping", str(mapping))

    question.assert_called_once()
    assert code == 1 and stdout == "" and "Error [stale_mapping]" in stderr
    backup.assert_not_called()
    prepare.assert_not_called()
    write.assert_not_called()
    assert (_fingerprint(root), _fingerprint(Path.home())) == before
    assert _stored_rows(root) == original
    assert mapping.read_bytes() == edited


def _stored_groups(root):
    database = root / ".cerebro/contacts/contacts.sqlite3"
    with closing(sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True)) as db:
        return db.execute("SELECT key, name, token FROM contact_groups ORDER BY key").fetchall()


def _load_grouped_schema9(tmp_path, root):
    database = root / ".cerebro/contacts/contacts.sqlite3"
    legacy = tmp_path / "contacts-v9.sqlite3"
    with closing(sqlite3.connect(legacy, uri=True)) as db, db:
        db.execute("ATTACH DATABASE ? AS original", (f"{database.as_uri()}?mode=ro",))
        # Restore the public fixture's identities and timestamps before installing the historical touch triggers.
        for statement in SCHEMA_V9.values():
            if not statement.startswith("CREATE TRIGGER"):
                db.execute(statement)
        db.execute("INSERT INTO profile SELECT singleton, root, uid, profile_id, 9, module FROM original.profile")
        db.execute("INSERT INTO contacts SELECT * FROM original.contacts")
        db.execute("INSERT INTO contact_groups SELECT * FROM original.contact_groups")
        db.execute("INSERT INTO relations (id, contact_id, target_id, type) VALUES "
                   "(23, 1, 2, 'good friends'), (41, 1, 2, 'Unmapped role')")
        for statement in SCHEMA_V9.values():
            if statement.startswith("CREATE TRIGGER"):
                db.execute(statement)
    legacy.chmod(0o600)
    legacy.replace(database)


def test_schema9_migration_preserves_group_native_roles_and_explicit_graph_link(tmp_path, monkeypatch):
    root, workspace = _initialized_workspace(tmp_path, monkeypatch)
    selected = ("-d", str(root))

    def cli(*args):
        return json.loads(success(None, *selected, *args, "--json"))

    for name in ("First", "Second"):
        cli("contacts", "create", "--name", name, "--groups", '["Team"]', "--notes", "Čuvaj 東京")
    cli("contacts", "create", "--name", "Control")
    members = cli("contacts", "groups", "members", "Team")
    assert [row["id"] for row in members["members"]] == [1, 2]
    control = cli("contacts", "get", "3")["contact"]
    assert control["relations"] == [] and control["groups"] == []
    defaults = cli("contacts", "relations", "types")["types"]
    refs = ("contacts:contact:1", "contacts:contact:3")
    graph = cli("graph", "relate", "create", "--from", refs[0], "--to", refs[1], "--type", "TEACHES")["data"]
    assert graph["relationship_uid"] and graph["usable"] and graph["relation_type"] == "TEACHES"
    nodes = [cli("graph", "nodes", "resolve", ref)["data"] for ref in refs]
    assert tuple(node["reference"] for node in nodes) == refs
    initial, contacts, relations = _stored_rows(root)
    assert initial["schema_version"] == 10 and not relations
    for side, node, row in zip(("source", "target"), nodes, (contacts[0], contacts[2]), strict=True):
        assert graph[side]["node_uid"] == node["node_uid"]
        assert graph[side]["entity_uid"] == node["entity_uid"] == row["entity_uid"]
    groups = _stored_groups(root)
    assert len(groups) == 1 and groups[0][1] == "Team"

    _load_grouped_schema9(tmp_path, root)
    profile, original, (friend, coach) = _stored_rows(root)
    assert profile == {**initial, "schema_version": 9}
    assert original == contacts and _stored_groups(root) == groups
    assert friend == {"id": 23, "contact_id": 1, "target_id": 2, "type": "good friends"}
    assert coach == {"id": 41, "contact_id": 1, "target_id": 2, "type": "Unmapped role"}
    migrate = ("workspace", "migrate", "--module", "contacts")
    source = cli(*migrate, "--preview")["preview"]
    assert source["safe"] == [{"id": friend["id"], "endpoints": [1, 2], "type_id": "friend"}]
    unresolved, = source["unresolved"]
    assert (unresolved["id"], unresolved["endpoints"]) == (coach["id"], [1, 2])
    proposal = {
        "root": str(root), "profile_id": workspace["profile_id"], "source_fingerprint": source["fingerprint"],
        "new_types": [{"type_id": "coach", "name": "Coach", "inverse": "Trainee"}],
        "relationships": [{"id": coach["id"], "type_id": "coach", "source_id": 2, "target_id": 1}],
    }
    mapping = tmp_path / "proposal.json"
    mapping.write_text(json.dumps(proposal), encoding="utf-8")
    mapping.chmod(0o600)
    mapped = (*migrate, "--mapping", str(mapping))
    plan = cli(*mapped, "--preview")["preview"]
    assert plan["complete"] is True and plan["mapped"] == proposal["relationships"]
    with local_terminal("yes") as question:
        success(None, *selected, *mapped)
    question.assert_called_once()
    prompt = question.call_args.args[1]
    assert str(root) in prompt and workspace["profile_id"] in prompt and plan["fingerprint"] in prompt

    current, rows, edges = _stored_rows(root)
    assert current == initial and rows == original and _stored_groups(root) == groups
    assert [(edge["id"], edge["contact_id"], edge["target_id"], edge["type"]) for edge in edges] == [
        (friend["id"], 1, 2, "friend"), (coach["id"], 2, 1, "coach")]
    assert all(edge["recorded_at"] and edge["event_date"] is None and edge["ended_at"] is None for edge in edges)
    assert cli("contacts", "groups", "members", "Team") == members
    listed = cli("contacts", "list", "full")["contacts"]
    assert [(row["id"], row["name"], row.get("groups", [])) for row in listed] == [
        (row["id"], row["name"], json.loads(row["groups"])) for row in original]
    assert cli("contacts", "get", "3")["contact"] == control
    for source_id, target_id, direction in ((2, 1, "forward"), (1, 2, "inverse")):
        contact = cli("contacts", "get", str(source_id))["contact"]
        assert (contact["id"], contact["groups"]) == (source_id, ["Team"])
        target_name = original[target_id - 1]["name"]
        assert [(item["id"], item["target_name"]) for item in contact["resolved_relations"]] == [
            (friend["id"], target_name), (coach["id"], target_name)]
        links = cli("contacts", "relations", "list", str(source_id))["relationships"]
        assert [(link["id"], link["target_id"], link["type_id"], link["direction"]) for link in links] == [
            (friend["id"], target_id, "friend", "symmetric"), (coach["id"], target_id, "coach", direction)]
    types = cli("contacts", "relations", "types")["types"]
    assert [row for row in types if row["type_id"] != "coach"] == defaults
    custom, = [row for row in types if row["type_id"] == "coach"]
    assert (custom["name"], custom["inverse"], custom["aliases"], custom["inverse_aliases"]) == (
        "Coach", "Trainee", [], [])
    assert cli("graph", "relations", "get", graph["relationship_uid"])["data"] == graph
    assert cli("graph", "relations", "list", "--include-inactive")["data"] == [graph]
    assert [cli("graph", "nodes", "resolve", ref)["data"] for ref in refs] == nodes


@pytest.mark.parametrize("width", [36, 160])
@pytest.mark.parametrize("answer", ["EOF", "", "YES", "no"], ids=["eof", "blank", "uppercase", "refusal"])
def test_schema9_migration_cancels_without_native_yes(tmp_path, monkeypatch, width, answer):
    root, workspace = _schema9_workspace(tmp_path, monkeypatch)
    mapping, plan = _preview_coach_mapping(tmp_path, root, workspace)
    original = _stored_rows(root)
    assert original[0]["schema_version"] == 9
    assert RecoveryStorage().root.is_relative_to(Path.home())
    before = _fingerprint(root), _fingerprint(Path.home()), mapping.read_bytes(), mapping.stat().st_mode

    widths = []

    def resize(fd, size):
        termios.tcsetwinsize(fd, (size[0], width))
        widths.append(termios.tcgetwinsize(fd)[1])

    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1]), "COLUMNS": str(width)}
    with monkeypatch.context() as patch:
        patch.setattr(cli_terminal, "termios", SimpleNamespace(tcsetwinsize=resize))
        # terminal_run waits for the complete question on the PTY before sending input.
        result, prompt = cli_terminal.terminal_run(
            root, "-d", str(root), "workspace", "migrate", "--module", "contacts",
            "--mapping", str(mapping), "--json", answer=answer, env=env,
        )

    assert widths == [width]
    assert prompt.endswith(cli_terminal.QUESTION) and prompt.count(cli_terminal.QUESTION) == 1
    assert f"Workspace {root} [{workspace['profile_id']}]" in prompt
    assert "Migrate Contacts from schema 9 to 10 after a verified Recovery backup" in prompt
    assert "Preserve 1 relationship" in prompt and "1 explicit mapping" in prompt and "Add 1 custom type" in prompt
    assert f"Plan SHA-256 {plan['fingerprint']}" in prompt
    assert "\x1b" not in prompt + result.stdout + result.stderr
    assert result.returncode == 0 and result.stderr == ""
    assert json.loads(result.stdout) == {"status": "cancelled"}
    assert (_fingerprint(root), _fingerprint(Path.home()), mapping.read_bytes(), mapping.stat().st_mode) == before
    assert _stored_rows(root) == original


def test_schema9_migration_stops_before_writes_when_source_backup_fails(tmp_path, monkeypatch):
    root, workspace = _schema9_workspace(tmp_path, monkeypatch)
    mapping, plan = _preview_coach_mapping(tmp_path, root, workspace)
    original = _stored_rows(root)
    assert original[0]["schema_version"] == 9
    assert RecoveryStorage().root.is_relative_to(Path.home())
    before = _fingerprint(root), _fingerprint(Path.home()), mapping.read_bytes(), mapping.stat().st_mode

    def fail_snapshot(target, *, storage, catalog, include_pending):
        question.assert_called_once()
        prompt = question.call_args.args[1]
        assert str(root) in prompt and workspace["profile_id"] in prompt and plan["fingerprint"] in prompt
        scope = current_scope()
        assert target == scope.root == root and scope.identity == workspace["profile_id"]
        assert storage is scope.storage and catalog is scope.catalog and include_pending is False
        raise workspace_recovery.RecoveryError("Synthetic Contacts source snapshot failure")

    backup = Mock(side_effect=fail_snapshot)
    prepare = Mock(wraps=contacts_migration.before_change)
    write = Mock(wraps=mutation_sqlite.before_change)
    with monkeypatch.context() as patch, local_terminal("yes") as question:
        patch.setattr(recovery_snapshots, "_snapshot_locked", backup)
        patch.setattr(contacts_migration, "before_change", prepare)
        patch.setattr(mutation_sqlite, "before_change", write)
        code, stdout, stderr = invoke(None, "-d", str(root), "workspace", "migrate", "--module", "contacts",
                                      "--mapping", str(mapping))

    backup.assert_called_once()
    assert code == 1 and stdout == "" and "Error [backup_required]" in stderr
    prepare.assert_not_called()
    write.assert_not_called()
    assert (_fingerprint(root), _fingerprint(Path.home()), mapping.read_bytes(), mapping.stat().st_mode) == before
    assert _stored_rows(root) == original


def test_schema9_migration_rolls_back_conversion_before_commit(tmp_path, monkeypatch):
    root, workspace = _schema9_workspace(tmp_path, monkeypatch)
    mapping, plan = _preview_coach_mapping(tmp_path, root, workspace)
    original = _stored_rows(root)
    profile, _, (legacy,) = original
    assert profile["schema_version"] == 9
    before = _fingerprint(root), mapping.read_bytes(), mapping.stat().st_mode
    identity = workspace["profile_id"]
    storage = RecoveryStorage()
    directory = storage.root / identity / "generations"
    prior = recovery_snapshots.generations(identity, storage=storage)
    assert prior["valid"] and not prior["invalid"]
    convert = contacts_migration._convert_relationships
    protected = []

    def fail_after_conversion(db, target, reviewed):
        convert(db, target, reviewed)
        assert db.in_transaction and target == root and reviewed == plan
        assert db.execute("SELECT schema_version FROM profile").fetchone()[0] == 10
        edge, = db.execute("SELECT id, contact_id, target_id, type FROM relations").fetchall()
        assert tuple(edge) == (legacy["id"], 19, 7, "coach")
        role, = db.execute("SELECT name, inverse FROM relation_types WHERE type_id = 'coach'").fetchall()
        assert tuple(role) == ("Coach", "Trainee")
        scope = current_scope()
        assert scope.pending is not None and scope.catalog.pending() == scope.pending
        # Inspect protection under the held UUID lock before the transaction unwinds.
        with workspace_recovery._open_dir(directory) as fd:
            protected.append(recovery_snapshots._generations(fd, scope.catalog))
        raise ProfileError("UX011 synthetic rollback before commit", "database_error")

    selected = ("-d", str(root), "workspace")
    with monkeypatch.context() as patch, local_terminal("yes") as question:
        patch.setattr(contacts_migration, "_convert_relationships", fail_after_conversion)
        code, stdout, stderr = invoke(None, *selected, "migrate", "--module", "contacts", "--mapping", str(mapping))
    question.assert_called_once()
    prompt = question.call_args.args[1]
    assert str(root) in prompt and identity in prompt and plan["fingerprint"] in prompt
    assert code == 1 and stdout == "" and "Error [database_error]" in stderr
    assert "UX011 synthetic rollback before commit" in " ".join(stderr.split())
    report, = protected
    assert not report["invalid"] and all(entry in report["valid"] for entry in prior["valid"])
    source, = [entry for entry in report["valid"] if entry not in prior["valid"]]
    assert source["state"]["databases"]["contacts"]["schema_version"] == 9
    assert recovery_snapshots.generations(identity, storage=storage) == report
    with storage.workspace(identity) as catalog:
        assert catalog.pending() is None
    backup = source["manifest"]
    assert (backup["workspace_id"], backup["workspace_path"]) == (identity, str(root))
    stage = tmp_path / "inspection"
    stage.mkdir(mode=0o700)
    saved, digest = workspace_recovery._stage_backup(directory / backup["generation_id"], stage)
    assert digest == backup["archive_sha256"] and _stored_rows(saved) == original

    assert (_fingerprint(root), mapping.read_bytes(), mapping.stat().st_mode) == before
    assert _stored_rows(root) == original
    database = root / ".cerebro/contacts/contacts.sqlite3"
    with closing(sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True)) as db:
        assert dict(db.execute("SELECT name, sql FROM sqlite_master WHERE name NOT GLOB 'sqlite_*'")) == SCHEMA_V9
    status = json.loads(success(None, *selected, "status", "--json"))["workspace"]
    assert (status["root"], status["profile_id"]) == (str(root), identity)
    assert status["initialization"]["ready"] is False
    assert status["initialization"]["module_errors"]["contacts"] == "migration_required"


def test_schema9_migration_keeps_committed_change_pending_when_publication_fails(tmp_path, monkeypatch):
    root, workspace = _schema9_workspace(tmp_path, monkeypatch)
    database = root / ".cerebro/contacts/contacts.sqlite3"
    with closing(sqlite3.connect(database)) as db, db:
        db.execute("UPDATE contacts SET notes = 'Čuvaj 東京', is_favorite = 1 WHERE id = 19")
        db.execute("UPDATE relations SET id = 41")
    mapping, plan = _preview_coach_mapping(tmp_path, root, workspace)
    original = _stored_rows(root)
    profile, contacts, (legacy,) = original
    assert profile["schema_version"] == 9 and legacy["id"] == plan["mapped"][0]["id"] == 41
    identity = workspace["profile_id"]
    storage = RecoveryStorage()
    prior = recovery_snapshots.generations(identity, storage=storage)
    assert prior["valid"] and not prior["invalid"]
    snapshot = recovery_snapshots._snapshot_locked
    backups, failures = [], []
    failure = "UX011 synthetic publication failure after Contacts commit"

    def fail_publication(target, *, storage, catalog, include_pending, generation_id=None):
        question.assert_called_once()
        assert target == root and catalog.entry["workspace_id"] == identity and include_pending is False
        if generation_id is None:
            assert not backups and catalog.pending() is None and _stored_rows(target) == original
            backup = snapshot(target, storage=storage, catalog=catalog, include_pending=include_pending)
            backups.append(backup)
            return backup

        assert len(backups) == 1
        pending = catalog.pending()
        assert pending.generation_id == generation_id and pending.phase == "source_committed"
        committed = _stored_rows(target)
        assert committed[0] == {**profile, "schema_version": 10}
        failures.append((pending, committed))
        raise workspace_recovery.RecoveryError(failure)

    selected = ("-d", str(root), "workspace")
    with monkeypatch.context() as patch, local_terminal("yes") as question:
        # Both the source backup and mutation_scope's entry-time import must see this wrapper.
        patch.setattr(recovery_snapshots, "_snapshot_locked", fail_publication)
        code, stdout, stderr = invoke(None, *selected, "migrate", "--module", "contacts",
                                      "--mapping", str(mapping), "--json")
    question.assert_called_once()
    prompt = question.call_args.args[1]
    assert str(root) in prompt and identity in prompt and plan["fingerprint"] in prompt
    backup, = backups
    (pending, committed), = failures
    assert code == 1 and stdout == ""
    error = json.loads(stderr)
    assert (error["status"], error["code"]) == ("error", "recovery_publication_failed")
    assert error["domain_changes_may_be_committed"] is True and error["recovery_error"] == failure
    assert "Do not repeat the original operation" in error["message"]
    assert "re-establish recovery protection before further mutations" in error["message"]
    assert not error.get("recovery_published") and "generation_id" not in error and "migration" not in error
    assert "generation_id" not in error.get("recovery", {})

    status = json.loads(success(None, *selected, "status", "--json"))["workspace"]
    assert (status["root"], status["profile_id"]) == (str(root), identity)
    assert _stored_rows(root) == committed
    _, rows, (edge,) = committed
    assert rows == contacts
    assert (edge["id"], edge["contact_id"], edge["target_id"], edge["type"]) == (legacy["id"], 19, 7, "coach")
    assert edge["recorded_at"] and edge["event_date"] is None and edge["ended_at"] is None
    with closing(sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True)) as db:
        roles = db.execute("SELECT name, inverse, active, revision FROM relation_types WHERE type_id = 'coach'")
        assert roles.fetchall() == [("Coach", "Trainee", 1, 1)]

    with storage.workspace(identity) as catalog:
        assert catalog.pending() == pending
        assert (pending.workspace_id, pending.kind, pending.phase) == (identity, "mutation", "source_committed")
    report = recovery_snapshots.generations(identity, storage=storage)
    assert not report["invalid"] and all(entry in report["valid"] for entry in prior["valid"])
    assert pending.generation_id not in {entry["manifest"]["generation_id"] for entry in report["valid"]}
    source, = [entry for entry in report["valid"] if entry not in prior["valid"]]
    assert source["state"]["databases"]["contacts"]["schema_version"] == 9
    manifest = source["manifest"]
    assert (manifest["workspace_id"], manifest["workspace_path"]) == (identity, str(root))
    assert manifest["generation_id"] == backup["generation_id"]
    stage = tmp_path / "inspection"
    stage.mkdir(mode=0o700)
    directory = storage.root / identity / "generations"
    saved, digest = workspace_recovery._stage_backup(directory / backup["generation_id"], stage)
    assert digest == manifest["archive_sha256"] == backup["archive_sha256"] and _stored_rows(saved) == original


def _contact_history(root):
    database = root / ".cerebro/contacts/contacts.sqlite3"
    with closing(sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True)) as db:
        for table in ("contacts", "audit_log", "operation_requests", "graph_outbox"):
            ddl, = db.execute("SELECT sql FROM sqlite_master WHERE name = ?", (table,)).fetchone()
            assert ddl == SCHEMA_V9[table]
        # Keep the original serialized snapshots and receipts, including NULL reservations.
        return (db.execute("SELECT * FROM audit_log ORDER BY id").fetchall(),
                db.execute("SELECT * FROM operation_requests ORDER BY request_id").fetchall(),
                db.execute("SELECT * FROM graph_outbox ORDER BY entity_uid").fetchall())


def test_schema9_migration_preserves_audit_requests_and_pending_graph_delivery(tmp_path, monkeypatch):
    root, workspace = _initialized_workspace(tmp_path, monkeypatch)
    selected = ("-d", str(root))

    def cli(*args):
        return json.loads(success(None, *selected, *args, "--json"))

    created = contacts.create_contact(root, "First", notes="Original č", request_id="completed")
    reservation = contacts.prepare_contact_request(root, "reserved", name="Not created")
    assert reservation is None
    cli("contacts", "create", "--name", "Second")
    cli("contacts", "create", "--name", "Archived 東京")
    with local_terminal():
        deleted = cli("contacts", "delete", "3")["contact"]
    events = cli("contacts", "audit")["events"]
    event, = events
    assert (event["operation"], event["record_id"], event["timestamp"]) == ("DELETE", 3, deleted["deleted_at"])
    assert event["record_snapshot"] == {"id": 3, "name": deleted["name"], "surname": None}
    audit, requests, initial_outbox = _contact_history(root)
    completed, reserved = requests
    assert completed[0] == "completed" and json.loads(completed[2]) == created
    assert reserved[0] == "reserved" and reserved[2] is None and not initial_outbox
    graph_args = ("graph", "nodes", "list", "--module", "contacts", "--status", "all")
    nodes = cli(*graph_args)["data"]
    graph = root / ".cerebro/graph.sqlite3"
    graph_before = graph.read_bytes()
    initial, seeded, _ = _stored_rows(root)
    assert initial["schema_version"] == 10
    indexed = {node["entity_uid"]: node for node in nodes}
    assert [indexed[row["entity_uid"]]["status"] for row in seeded] == ["active", "active", "soft_deleted"]

    _load_grouped_schema9(tmp_path, root)
    with closing(sqlite3.connect(root / ".cerebro/contacts/contacts.sqlite3")) as db, db:
        db.executemany("INSERT INTO audit_log VALUES (?, ?, ?, ?, ?, ?)", audit)
        db.executemany("INSERT INTO operation_requests VALUES (?, ?, ?)", requests)
        # Let the historical update triggers queue a real revision against the older Graph node.
        db.execute("UPDATE contacts SET notes = 'Pending 東京' WHERE id = ?", (created["id"],))
    profile, original, (friend, directed) = _stored_rows(root)
    assert profile == {**initial, "schema_version": 9}
    assert original[1:] == seeded[1:] and original[2]["deleted_at"] == deleted["deleted_at"]
    assert original[0]["entity_uid"] == seeded[0]["entity_uid"]
    assert original[0]["updated_at"] != indexed[original[0]["entity_uid"]]["updated_at"]
    history = _contact_history(root)
    assert history[:2] == (audit, requests)
    (uid, revision), = history[2]
    assert uid == original[0]["entity_uid"] and len(revision) == 32
    assert graph.read_bytes() == graph_before

    migrate = ("workspace", "migrate", "--module", "contacts")
    source = cli(*migrate, "--preview")["preview"]
    assert (friend["id"], directed["id"]) == (23, 41)
    proposal = {
        "root": str(root), "profile_id": workspace["profile_id"], "source_fingerprint": source["fingerprint"],
        "new_types": [],
        "relationships": [{"id": directed["id"], "type_id": "mentor", "source_id": 2, "target_id": 1}],
    }
    mapping = tmp_path / "proposal.json"
    mapping.write_text(json.dumps(proposal), encoding="utf-8")
    mapping.chmod(0o600)
    mapped = (*migrate, "--mapping", str(mapping))
    plan = cli(*mapped, "--preview")["preview"]
    assert plan["complete"] is True and plan["mapped"] == proposal["relationships"]
    replay = Mock(wraps=contacts._reserve_contact)
    deliver = Mock(wraps=graph_adapters.sync_contacts)
    with monkeypatch.context() as patch, local_terminal("yes") as question:
        patch.setattr(contacts, "_reserve_contact", replay)
        patch.setattr(graph_adapters, "sync_contacts", deliver)
        result = cli(*mapped)
    question.assert_called_once()
    prompt = question.call_args.args[1]
    assert str(root) in prompt and workspace["profile_id"] in prompt and plan["fingerprint"] in prompt
    replay.assert_not_called()
    deliver.assert_not_called()
    assert result["status"] == "success" and result["migration"]["fingerprint"] == plan["fingerprint"]
    current, rows, edges = _stored_rows(root)
    assert current == initial and rows == original
    assert [(edge["id"], edge["contact_id"], edge["target_id"], edge["type"]) for edge in edges] == [
        (friend["id"], 1, 2, "friend"), (directed["id"], 2, 1, "mentor")]
    live = cli("contacts", "get", "1")["contact"]
    assert live["id"] == created["id"] and live["notes"] == "Pending 東京"
    assert live["relations"] == [{"target_id": 2, "type": "friend"}, {"target_id": 2, "type": "inverse:mentor"}]
    assert cli("contacts", "trash", "list")["contacts"] == [
        {key: deleted[key] for key in ("id", "name", "surname", "deleted_at")}]
    assert cli("contacts", "audit")["events"] == events
    assert cli(*graph_args)["data"] == nodes
    assert _contact_history(root) == history and graph.read_bytes() == graph_before

    report = recovery_snapshots.generations(workspace["profile_id"])
    assert not report["invalid"]
    states = {entry["manifest"]["generation_id"]: entry["state"] for entry in report["valid"]}
    for receipt, version in (("backup", 9), ("recovery", 10)):
        saved = states[result[receipt]["generation_id"]]["databases"]["contacts"]
        assert saved["schema_version"] == version and saved["pending_outbox"] == {"graph_outbox": 1}


def _invalid_proposal_bytes(raw, case, marker):
    proposal = json.loads(raw)
    edge, = proposal["relationships"]
    match case:
        case "malformed-json":
            return raw[:-1]
        case "invalid-utf8":
            return raw.replace(b"Trainee", b"Trainee\xff", 1)
        case "duplicate-key":
            return b'{"root":' + json.dumps(proposal["root"]).encode() + b',' + raw[1:]
        case "extra-authority":
            proposal["approved"] = {"owner": marker, "yes": True}
        case "wrong-root":
            proposal["root"] = str(Path(proposal["root"]).with_name("another-workspace"))
        case "wrong-uuid":
            proposal["profile_id"] = str(uuid4())
        case "stale-source":
            digest = proposal["source_fingerprint"]
            proposal["source_fingerprint"] = ("1" if digest[0] == "0" else "0") + digest[1:]
        case "undeclared-type":
            proposal["new_types"] = []
        case "wrong-endpoints":
            edge["source_id"] = 20
        case "boolean-id":
            assert edge["id"] == 1
            edge["id"] = True
        case "duplicate-id":
            proposal["relationships"].append(edge.copy())
        case "incomplete":
            proposal["relationships"] = []
            proposal["new_types"] = []
        case "colliding-name":
            proposal["new_types"][0]["name"] = "Good Friends"
        case "excluded-spouse":
            proposal["new_types"] = []
            edge["type_id"] = "spouse"
        case _:
            raise AssertionError(case)
    return json.dumps(proposal).encode()


@pytest.mark.parametrize(("case", "expected_code", "reason"), [
    ("malformed-json", "invalid_mapping", "Expected UTF-8 JSON"),
    ("invalid-utf8", "invalid_mapping", "Expected UTF-8 JSON"),
    ("duplicate-key", "invalid_mapping", "unique keys"),
    ("extra-authority", "invalid_mapping", "Expected root, profile_id, source_fingerprint"),
    ("wrong-root", "mapping_workspace_mismatch", "different workspace"),
    ("wrong-uuid", "mapping_workspace_mismatch", "different workspace"),
    ("stale-source", "stale_mapping", "current source preview"),
    ("undeclared-type", "invalid_mapping", "canonical type ID"),
    ("wrong-endpoints", "invalid_mapping", "original endpoints"),
    ("boolean-id", "invalid_mapping", "positive integers"),
    ("duplicate-id", "invalid_mapping", "each unresolved ID once"),
    ("incomplete", "incomplete_mapping", "every unresolved relationship"),
    ("colliding-name", "invalid_mapping", "conflicting relationship type"),
    ("excluded-spouse", "invalid_mapping", "incompatible relationship types"),
    ("world-readable", "unsafe_mapping", "private, stable mapping file"),
    ("symlink", "unsafe_mapping", "without links"),
])
def test_schema9_migration_rejects_invalid_proposal_before_confirmation(
    tmp_path, monkeypatch, case, expected_code, reason,
):
    root, workspace = _schema9_workspace(tmp_path, monkeypatch)
    if case == "excluded-spouse":
        with closing(sqlite3.connect(root / ".cerebro/contacts/contacts.sqlite3")) as db, db:
            db.execute("INSERT INTO relations (contact_id, target_id, type) VALUES (7, 19, 'friend')")
    mapping, plan = _preview_coach_mapping(tmp_path, root, workspace)
    marker = "UX011PrivateApprovalPayload"
    path = mapping
    if case == "world-readable":
        mapping.chmod(0o644)
    elif case == "symlink":
        path = tmp_path / "proposal-link.json"
        path.symlink_to(mapping)
    else:
        mapping.write_bytes(_invalid_proposal_bytes(mapping.read_bytes(), case, marker))

    def state():
        return (_fingerprint(root), _fingerprint(Path.home()), mapping.read_bytes(), mapping.lstat().st_mode,
                path.lstat().st_ino, path.readlink() if path.is_symlink() else None)

    original = _stored_rows(root)
    assert original[0]["schema_version"] == 9
    assert RecoveryStorage().root.is_relative_to(Path.home())
    before = state()
    with local_terminal() as question:
        code, stdout, stderr = invoke(None, "-d", str(root), "workspace", "migrate", "--module", "contacts",
                                      "--mapping", str(path), "--json")
    question.assert_not_called()
    assert code == 1 and stdout == ""
    error = json.loads(stderr)
    assert (error["status"], error["code"]) == ("error", expected_code)
    assert reason in error["message"]
    assert marker not in stderr and plan["source_fingerprint"] not in stderr and "Trainee" not in stderr
    assert state() == before
    assert _stored_rows(root) == original


def test_schema9_migration_rejects_source_changed_during_confirmation(tmp_path, monkeypatch):
    root, workspace = _schema9_workspace(tmp_path, monkeypatch)
    mapping, plan = _preview_coach_mapping(tmp_path, root, workspace)
    assert RecoveryStorage().root.is_relative_to(Path.home())
    unchanged = _fingerprint(Path.home()), mapping.read_bytes(), mapping.stat().st_mode
    profile, (first, second), relations = _stored_rows(root)
    assert profile["schema_version"] == 9
    before = _fingerprint(root)
    revisions = dict(_contact_history(root)[2])
    competing = []

    def edit_during_confirmation(_fd, message):
        assert str(root) in message and workspace["profile_id"] in message and plan["fingerprint"] in message
        note = "Competing edit 東京"
        with closing(sqlite3.connect(root / ".cerebro/contacts/contacts.sqlite3")) as db, db:
            db.execute("UPDATE contacts SET notes = ? WHERE id = ?", (note, second["id"]))
        rows = _stored_rows(root)
        updated_at = rows[1][1]["updated_at"]
        assert updated_at != second["updated_at"]
        assert rows == (profile, [first, {**second, "notes": note, "updated_at": updated_at}], relations)
        history = _contact_history(root)
        uid = second["entity_uid"]
        assert dict(history[2])[uid] != revisions[uid]
        fingerprint = _fingerprint(root)
        assert fingerprint != before
        competing.append((rows, history, fingerprint))
        return True

    backup = Mock(wraps=recovery_snapshots._snapshot_locked)
    prepare = Mock(wraps=contacts_migration.before_change)
    write = Mock(wraps=mutation_sqlite.before_change)
    with monkeypatch.context() as patch, local_terminal("yes") as question:
        patch.setattr(recovery_snapshots, "_snapshot_locked", backup)
        patch.setattr(contacts_migration, "before_change", prepare)
        patch.setattr(mutation_sqlite, "before_change", write)
        question.side_effect = edit_during_confirmation
        code, stdout, stderr = invoke(None, "-d", str(root), "workspace", "migrate", "--module", "contacts",
                                      "--mapping", str(mapping))

    question.assert_called_once()
    assert code == 1 and stdout == "" and "Error [stale_mapping]" in stderr
    assert "does not match the current source preview" in " ".join(stderr.split())
    backup.assert_not_called()
    prepare.assert_not_called()
    write.assert_not_called()
    post_edit, = competing
    assert (_stored_rows(root), _contact_history(root), _fingerprint(root)) == post_edit
    assert (_fingerprint(Path.home()), mapping.read_bytes(), mapping.stat().st_mode) == unchanged


@pytest.mark.parametrize("options", [("--preview",), ()], ids=["preview", "apply"])
@pytest.mark.parametrize(("modules", "effects"), [
    pytest.param(None, {"read", "write"}, id="unrestricted"),
    pytest.param({"contacts"}, {"read"}, id="contacts-read"),
    pytest.param({"contacts"}, {"read", "write"}, id="contacts-read-write"),
])
def test_schema9_migration_requires_local_owner_outside_transport(tmp_path, monkeypatch, modules, effects, options):
    root, workspace = _schema9_workspace(tmp_path, monkeypatch)
    mapping, plan = _preview_coach_mapping(tmp_path, root, workspace)
    original, history = _stored_rows(root), _contact_history(root)
    assert original[0]["schema_version"] == 9
    assert RecoveryStorage().root.is_relative_to(Path.home())
    before = _fingerprint(root), _fingerprint(Path.home()), mapping.read_bytes(), mapping.stat().st_mode

    preview = Mock(wraps=contacts_migration.preview_migration)
    read_mapping = Mock(wraps=contacts_migration._read_mapping)
    protect = Mock(wraps=contacts_migration._protect_source)
    backup = Mock(wraps=recovery_snapshots._snapshot_locked)
    prepare = Mock(wraps=contacts_migration.before_change)
    write = Mock(wraps=mutation_sqlite.before_change)
    with monkeypatch.context() as patch, local_terminal() as question:
        patch.setattr(contacts_migration, "preview_migration", preview)
        patch.setattr(contacts_migration, "_read_mapping", read_mapping)
        patch.setattr(contacts_migration, "_protect_source", protect)
        patch.setattr(recovery_snapshots, "_snapshot_locked", backup)
        patch.setattr(contacts_migration, "before_change", prepare)
        patch.setattr(mutation_sqlite, "before_change", write)
        with invocation_scope(modules, effects):
            code, stdout, stderr = invoke(None, "-d", str(root), "workspace", "migrate", "--module", "contacts",
                                          "--mapping", str(mapping), *options, "--json")

    assert code == 1 and stdout == ""
    error = json.loads(stderr)
    assert (error["status"], error["code"]) == ("error", "not_authorized")
    assert "requires local owner authority" in error["message"]
    assert plan["source_fingerprint"] not in stderr and plan["fingerprint"] not in stderr
    assert "Unmapped role" not in stderr and "Coach" not in stderr and "Trainee" not in stderr
    for contact in original[1]:
        assert contact["name"] not in stderr and contact["entity_uid"] not in stderr
    question.assert_not_called()
    preview.assert_not_called()
    read_mapping.assert_not_called()
    protect.assert_not_called()
    backup.assert_not_called()
    prepare.assert_not_called()
    write.assert_not_called()
    assert (_stored_rows(root), _contact_history(root)) == (original, history)
    assert (_fingerprint(root), _fingerprint(Path.home()), mapping.read_bytes(), mapping.stat().st_mode) == before


@pytest.mark.parametrize("options", [("--preview",), ()], ids=["preview", "apply"])
@pytest.mark.parametrize("damage", [
    pytest.param(8, id="declared-8"), pytest.param(11, id="declared-11"),
    "missing-trigger", "missing-index", "orphan-endpoint",
])
def test_migration_refuses_unsupported_or_damaged_contacts_source(tmp_path, monkeypatch, damage, options):
    root, workspace = _schema9_workspace(tmp_path, monkeypatch)
    mapping, plan = _preview_coach_mapping(tmp_path, root, workspace)
    database = root / ".cerebro/contacts/contacts.sqlite3"
    with closing(sqlite3.connect(database)) as db, db:
        if damage in (8, 11):
            # Probe unsupported metadata only. The underlying format remains SCHEMA_V9.
            db.execute("UPDATE profile SET schema_version = ?", (damage,))
            expected_code = "unsupported_schema"
            message = "Only Contacts schema 9 to 10 is supported."
        elif damage in ("missing-trigger", "missing-index"):
            if damage == "missing-trigger":
                db.execute("DROP TRIGGER relations_inserted")
            else:
                db.execute("DROP INDEX relations_target")
            expected_code = "invalid_profile"
            message = "Contacts schema is missing or incompatible; no repair was attempted."
        else:
            assert damage == "orphan-endpoint"
            db.execute("PRAGMA foreign_keys = OFF")
            db.execute("UPDATE relations SET target_id = 99 WHERE target_id = 19")
            assert db.execute("PRAGMA quick_check").fetchall() == [("ok",)]
            violation, = db.execute("PRAGMA foreign_key_check").fetchall()
            assert violation[0] == "relations" and violation[2] == "contacts"
            expected_code = "database_error"
            message = "Contacts database failed its integrity check."

    def state():
        with closing(sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True)) as db:
            ddl = db.execute("SELECT * FROM sqlite_master ORDER BY type, name").fetchall()
            sequences = db.execute("SELECT * FROM sqlite_sequence ORDER BY name").fetchall()
        return (ddl, sequences, _stored_groups(root), _contact_history(root), _fingerprint(root),
                _fingerprint(Path.home()), mapping.read_bytes(), mapping.stat().st_mode)

    original = _stored_rows(root)
    assert original[0]["schema_version"] == (damage if damage in (8, 11) else 9)
    assert RecoveryStorage().root.is_relative_to(Path.home())
    before = state()
    preview = Mock(wraps=contacts_migration.preview_migration)
    blocked = []
    with monkeypatch.context() as patch, local_terminal() as question:
        patch.setattr(contacts_migration, "preview_migration", preview)
        for module, name in (
            (contacts_migration, "_read_mapping"), (contacts_migration, "_protect_source"),
            (recovery_snapshots, "_snapshot_locked"), (contacts_migration, "before_change"),
            (mutation_sqlite, "before_change"), (contacts_migration, "_convert_relationships"),
        ):
            spy = Mock(name=f"{module.__name__}.{name}", wraps=getattr(module, name))
            patch.setattr(module, name, spy)
            blocked.append(spy)
        code, stdout, stderr = invoke(None, "-d", str(root), "workspace", "migrate", "--module", "contacts",
                                      "--mapping", str(mapping), *options, "--json")

    preview.assert_called_once_with(root, mapping=mapping)
    question.assert_not_called()
    for spy in blocked:
        spy.assert_not_called()
    assert code == 1 and stdout == ""
    error = json.loads(stderr)
    assert (error["status"], error["code"], error["message"]) == ("error", expected_code, message)
    assert plan["source_fingerprint"] not in stderr and plan["fingerprint"] not in stderr
    assert "Unmapped role" not in stderr and "Coach" not in stderr and "Trainee" not in stderr
    for contact in original[1]:
        assert contact["name"] not in stderr and contact["entity_uid"] not in stderr
    assert _stored_rows(root) == original
    assert state() == before


@pytest.mark.parametrize("size", [MAX_SIZE, MAX_SIZE + 1], ids=["at-limit", "one-byte-over"])
def test_schema9_mapping_preview_respects_file_size_limit(tmp_path, monkeypatch, size):
    assert MAX_SIZE == 10 * 1024 * 1024
    root, workspace = _schema9_workspace(tmp_path, monkeypatch)
    mapping, plan = _preview_coach_mapping(tmp_path, root, workspace)
    assert not mapping.is_relative_to(root)
    # Leading JSON whitespace keeps the closing brace at the very last byte.
    padded = mapping.read_bytes().rjust(size, b" ")
    mapping.write_bytes(padded)
    info = mapping.lstat()
    assert info.st_size == size and info.st_mode & 0o7777 == 0o600
    original, history = _stored_rows(root), _contact_history(root)
    assert original[0]["schema_version"] == 9
    assert RecoveryStorage().root.is_relative_to(Path.home())
    before = _fingerprint(root), _fingerprint(Path.home())

    read_mapping = Mock(wraps=contacts_migration._read_mapping)
    decode = Mock(wraps=contacts_migration.decode_json)
    blocked = []
    with monkeypatch.context() as patch, local_terminal() as question:
        patch.setattr(contacts_migration, "_read_mapping", read_mapping)
        patch.setattr(contacts_migration, "decode_json", decode)
        for module, name in (
            (workspace_cli, "decide"), (contacts_migration, "_protect_source"),
            (recovery_snapshots, "_snapshot_locked"), (contacts_migration, "before_change"),
            (mutation_sqlite, "before_change"), (contacts_migration, "_convert_relationships"),
        ):
            spy = Mock(name=f"{module.__name__}.{name}", wraps=getattr(module, name))
            patch.setattr(module, name, spy)
            blocked.append(spy)
        code, stdout, stderr = invoke(None, "-d", str(root), "workspace", "migrate", "--module", "contacts",
                                      "--mapping", str(mapping), "--preview", "--json")

    read_mapping.assert_called_once_with(root, mapping)
    question.assert_not_called()
    for spy in blocked:
        spy.assert_not_called()
    if size == MAX_SIZE:
        decode.assert_called_once()
        assert code == 0 and stderr == ""
        result = json.loads(stdout)
        assert result["status"] == "success" and result["preview"] == plan
    else:
        decode.assert_not_called()
        assert code == 1 and stdout == ""
        error = json.loads(stderr)
        assert (error["status"], error["code"]) == ("error", "unsafe_mapping")
        assert "private, stable mapping file" in error["message"] and "at most 10 MiB" in error["message"]
        assert plan["source_fingerprint"] not in stderr and plan["fingerprint"] not in stderr
        assert "Unmapped role" not in stderr and "Coach" not in stderr and "Trainee" not in stderr
        for contact in original[1]:
            assert contact["name"] not in stderr and contact["entity_uid"] not in stderr

    after = mapping.lstat()
    assert (after.st_size, after.st_mode) == (size, info.st_mode)
    assert mapping.read_bytes() == padded
    assert (_stored_rows(root), _contact_history(root)) == (original, history)
    assert (_fingerprint(root), _fingerprint(Path.home())) == before


def test_schema9_migration_rejects_workspace_uuid_changed_during_confirmation(tmp_path, monkeypatch):
    root, workspace = _schema9_workspace(tmp_path, monkeypatch)
    mapping, plan = _preview_coach_mapping(tmp_path, root, workspace)
    original, history = _stored_rows(root), _contact_history(root)
    assert original[0]["schema_version"] == 9
    proposal = mapping.read_bytes(), mapping.stat().st_mode
    identity, replacement = workspace["profile_id"], str(uuid4())
    registration = require_registration(root)
    assert registration["profile_id"] == identity != replacement
    metadata = root / ".cerebro/profile.json"
    raw = metadata.read_bytes()
    assert raw.count(identity.encode()) == 1
    # Plain init registers the directory locally without adding a named registry entry.
    registry = workspaces.registry_path()
    assert not os.path.lexists(registry)
    assert RecoveryStorage().root.is_relative_to(Path.home())
    before = _fingerprint(root), _fingerprint(Path.home())
    competing, rechecked = [], []

    def changed_target_state():
        selected = workspaces.select(directory=root, allow_incomplete=True)
        assert selected == root
        assert require_registration(selected) == {**registration, "profile_id": replacement}
        assert workspaces.registry_path() == registry and not os.path.lexists(registry)
        return metadata.read_bytes(), metadata.stat().st_mode, _fingerprint(root), _fingerprint(Path.home())

    def replace_uuid_during_confirmation(_fd, message):
        assert f"Workspace {root} [{identity}]" in message
        assert "Migrate Contacts from schema 9 to 10 after a verified Recovery backup" in message
        assert "Preserve 1 relationship" in message and "1 explicit mapping" in message and "Add 1 custom type" in message
        assert f"Plan SHA-256 {plan['fingerprint']}" in message
        assert (_fingerprint(root), _fingerprint(Path.home())) == before
        metadata.write_bytes(raw.replace(identity.encode(), replacement.encode()))
        competing.append(changed_target_state())
        return True

    changed = workspace_cli.changed

    def observe_target_rejection():
        rechecked.append(changed_target_state())
        return changed()

    blocked = []
    with monkeypatch.context() as patch, local_terminal("yes") as question:
        question.side_effect = replace_uuid_during_confirmation
        patch.setattr(workspace_cli, "changed", observe_target_rejection)
        for module, name in (
            (contacts_migration, "_convert_locked"), (contacts_migration, "_protect_source"),
            (recovery_snapshots, "_snapshot_locked"), (contacts_migration, "before_change"),
            (mutation_sqlite, "before_change"), (contacts_migration, "_convert_relationships"),
        ):
            spy = Mock(name=f"{module.__name__}.{name}", wraps=getattr(module, name))
            patch.setattr(module, name, spy)
            blocked.append(spy)
        code, stdout, stderr = invoke(None, "-d", str(root), "workspace", "migrate", "--module", "contacts",
                                      "--mapping", str(mapping), "--json")

    question.assert_called_once()
    post_edit, = competing
    assert rechecked == [post_edit]
    for spy in blocked:
        spy.assert_not_called()
    assert code == 1 and stdout == ""
    error = json.loads(stderr)
    assert (error["status"], error["code"]) == ("error", "confirmation_required")
    assert error["message"] == "The target or effect changed. Review the current state and retry."
    assert plan["source_fingerprint"] not in stderr and plan["fingerprint"] not in stderr
    assert "Unmapped role" not in stderr and "Coach" not in stderr and "Trainee" not in stderr
    for contact in original[1]:
        assert contact["name"] not in stderr and contact["entity_uid"] not in stderr
    assert changed_target_state() == post_edit
    assert _fingerprint(Path.home()) == before[1]
    assert (_stored_rows(root), _contact_history(root)) == (original, history)
    assert (mapping.read_bytes(), mapping.stat().st_mode) == proposal


def test_schema9_builtin_install_refusal_points_to_migration_preview(tmp_path, monkeypatch):
    root, _ = _schema9_workspace(tmp_path, monkeypatch)
    original, history = _stored_rows(root), _contact_history(root)
    assert original[0]["schema_version"] == 9
    assert RecoveryStorage().root.is_relative_to(Path.home())
    before = _fingerprint(root), _fingerprint(Path.home())

    with local_terminal() as question:
        code, stdout, stderr = invoke(None, "-d", str(root), "modules", "install", "contacts", "--yes", "--json")

    question.assert_not_called()
    assert code == 1 and stdout == ""
    error = json.loads(stderr)
    assert (error["status"], error["code"]) == ("error", "builtin_module")
    assert (_stored_rows(root), _contact_history(root)) == (original, history)
    assert (_fingerprint(root), _fingerprint(Path.home())) == before
    assert "cerebro workspace migrate --module contacts --preview" in error["message"]


def test_schema9_human_preview_explains_owner_decisions_at_36_columns(tmp_path, monkeypatch):
    root, workspace = _schema9_workspace(tmp_path, monkeypatch)
    original, history = _stored_rows(root), _contact_history(root)
    assert original[0]["schema_version"] == 9
    assert RecoveryStorage().root.is_relative_to(Path.home())
    before = _fingerprint(root), _fingerprint(Path.home())
    command = ("-d", str(root), "workspace", "migrate", "--module", "contacts", "--preview")
    monkeypatch.setenv("COLUMNS", "36")
    monkeypatch.setenv("NO_COLOR", "1")

    blocked = []
    with monkeypatch.context() as patch, local_terminal() as question:
        for module, name in (
            (contacts_migration, "_protect_source"), (recovery_snapshots, "_snapshot_locked"),
            (contacts_migration, "before_change"), (mutation_sqlite, "before_change"),
            (contacts_migration, "_convert_locked"), (contacts_migration, "_convert_relationships"),
        ):
            spy = Mock(name=f"{module.__name__}.{name}", wraps=getattr(module, name))
            patch.setattr(module, name, spy)
            blocked.append(spy)
        plan = json.loads(success(None, *command, "--json"))["preview"]
        assert (plan["root"], plan["profile_id"]) == (str(root), workspace["profile_id"])
        assert (plan["source_schema"], plan["target_schema"]) == (9, 10)
        assert (plan["safe_count"], plan["unresolved_count"]) == (0, 1)
        assert plan["complete"] is False and plan["owner_decision"]
        code, human, stderr = invoke(None, *command)

    assert code == 0 and stderr == ""
    question.assert_not_called()
    for spy in blocked:
        spy.assert_not_called()
    assert (_stored_rows(root), _contact_history(root)) == (original, history)
    assert (_fingerprint(root), _fingerprint(Path.home())) == before

    lines = human.splitlines()
    assert "Contacts migration preview" in lines
    assert f"Schema: {plan['source_schema']} to {plan['target_schema']}" in lines
    assert f"Safe relationships: {plan['safe_count']}" in lines
    assert f"Needs decisions: {plan['unresolved_count']}" in lines
    prose = " ".join(human.split())
    assert "Owner decision required" in prose and "No changes made" in prose
    assert plan["root"] in "".join(line.strip() for line in lines)
    compact = "".join(human.split())
    assert plan["profile_id"] not in compact and plan["fingerprint"] not in compact
    assert "{" not in human and "}" not in human and "\x1b" not in human
    assert all(cell_len(line) <= 36 for line in lines)


@pytest.mark.parametrize("width", [36, 160])
@pytest.mark.parametrize("mapped", [False, True], ids=["unresolved", "mapped"])
def test_schema9_preview_views_preserve_the_bound_plan(tmp_path, monkeypatch, width, mapped):
    root, workspace = _schema9_workspace(tmp_path, monkeypatch)
    command = ("-d", str(root), "workspace", "migrate", "--module", "contacts")
    if mapped:
        mapping, expected = _preview_coach_mapping(tmp_path, root, workspace)
        proposal = mapping.read_bytes(), mapping.stat().st_mode
        command += ("--mapping", str(mapping))
    monkeypatch.setenv("COLUMNS", str(width))
    monkeypatch.setenv("NO_COLOR", "1")
    original, history = _stored_rows(root), _contact_history(root)
    profile, _, (legacy,) = original
    assert profile["schema_version"] == 9
    assert RecoveryStorage().root.is_relative_to(Path.home())
    before = _fingerprint(root), _fingerprint(Path.home())
    database = root / ".cerebro/contacts/contacts.sqlite3"

    def view(*flags):
        code, output, stderr = invoke(None, *command, "--preview", *flags)
        assert code == 0 and stderr == "" and "\x1b" not in output
        with closing(sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True)) as db:
            assert dict(db.execute("SELECT name, sql FROM sqlite_master WHERE name NOT GLOB 'sqlite_*'")) == SCHEMA_V9
        assert (_stored_rows(root), _contact_history(root)) == (original, history)
        assert (_fingerprint(root), _fingerprint(Path.home())) == before
        if mapped:
            assert (mapping.read_bytes(), mapping.stat().st_mode) == proposal
        return output

    blocked = []
    with monkeypatch.context() as patch, local_terminal() as question:
        for module, name in (
            (workspace_cli, "decide"), (contacts_migration, "_protect_source"),
            (recovery_snapshots, "_snapshot_locked"), (contacts_migration, "before_change"),
            (mutation_sqlite, "before_change"), (contacts_migration, "_convert_locked"),
            (contacts_migration, "_convert_relationships"),
        ):
            spy = Mock(name=f"{module.__name__}.{name}", wraps=getattr(module, name))
            patch.setattr(module, name, spy)
            blocked.append(spy)
        result = json.loads(view("--json"))
        assert result["status"] == "success" and "migration" not in result
        assert json.loads(view("--details", "--json")) == result
        assert json.loads(view("--json", "--details")) == result
        human = view()
        detailed = view("--details")
    question.assert_not_called()
    for spy in blocked:
        spy.assert_not_called()

    plan = result["preview"]
    assert (plan["root"], plan["profile_id"]) == (str(root), workspace["profile_id"])
    assert (plan["module"], plan["source_schema"], plan["target_schema"]) == ("contacts", 9, 10)
    assert plan["complete"] is mapped and plan["safe_count"] == len(plan["safe"]) == 0
    assert plan["unresolved_count"] == len(plan["unresolved"]) == (0 if mapped else 1)
    for text in (human, detailed):
        assert all(cell_len(line) <= width for line in text.splitlines())
        assert str(root) in "".join(line.strip() for line in text.splitlines())
    brief, full = "".join(human.split()), "".join(detailed.split())
    assert len(brief) < len(full) and "{" not in human and "}" not in human
    for value in (plan["profile_id"], plan["fingerprint"]):
        assert value in full and value not in brief
    lines = human.splitlines()
    assert "Contacts migration preview" in lines and "Schema: 9 to 10" in lines
    assert f"Safe relationships: {plan['safe_count']}" in lines
    assert f"Needs decisions: {plan['unresolved_count']}" in lines
    prose = " ".join(human.split())
    assert "No changes made" in prose
    assert not any(word.strip(".:").lower() in {"applied", "committed", "ready"} for word in prose.split())
    fields = [line.strip() for line in detailed.splitlines()]
    assert f"ID: {legacy['id']}" in fields
    if mapped:
        assert plan == expected and plan["mapped"][0]["id"] == legacy["id"]
        assert plan["source_fingerprint"] in full and plan["source_fingerprint"] not in brief
        assert f"Proposed mappings: {len(plan['mapped'])}" in lines
        assert f"Proposed new types: {len(plan['new_types'])}" in lines
        assert "Local owner confirmation required to apply" in prose
        assert "Local owner confirmation required: yes" in " ".join(detailed.split())
        assert fields.count("Type ID: coach") == 2
        assert {"Source ID: 19", "Target ID: 7", "Name: Coach", "Inverse: Trainee"} <= set(fields)
        assert "Source ID:" not in human and "Trainee" not in human
    else:
        edge, = plan["unresolved"]
        assert edge["id"] == legacy["id"] and edge["legacy_label"] == legacy["type"]
        assert edge["endpoints"] == [legacy["contact_id"], legacy["target_id"]]
        assert "Owner decision required" in prose and plan["owner_decision"] in prose
        assert "Endpoints: 7, 19" in fields and f"Legacy label: {legacy['type']}" in fields
        assert "Endpoints:" not in human and legacy["type"] not in human


def test_schema9_page_contacts_refusal_guides_owner_to_same_workspace_preview(tmp_path, monkeypatch):
    root, _ = _schema9_workspace(tmp_path, monkeypatch)
    original, history = _stored_rows(root), _contact_history(root)
    assert original[0]["schema_version"] == 9
    assert RecoveryStorage().root.is_relative_to(Path.home())
    before = _fingerprint(root), _fingerprint(Path.home())

    with local_terminal() as question, pytest.raises(ProfileError) as refused:
        contacts.page_contacts(root)

    assert refused.value.code == "contacts_preparation_required"
    question.assert_not_called()
    assert (_stored_rows(root), _contact_history(root)) == (original, history)
    assert (_fingerprint(root), _fingerprint(Path.home())) == before
    message = str(refused.value)
    assert "cerebro workspace migrate --module contacts --preview" in message
    assert "owner" in message.lower() and "same workspace" in message.lower()
    assert "9 to 10" in message and "new contacts workspace" not in message.lower()
