"""Agent-facing relationship CLI integration using real private workspace data."""

import json
import sqlite3

import pytest
from cli_terminal import local_terminal
from typer.testing import CliRunner

from cerebro.core.graph import cli as graph_cli
from cerebro.core.graph.registry import get_node
from cerebro.core.graph.storage import read_status
from cerebro.core.main_router import app
from cerebro.core.modules import available_module_keys, install_module
from cerebro.core.profiles import contacts_database, register_profile
from cerebro.modules import contacts
from cerebro.modules.graph_adapters import entity_resolvers
from graph_fixtures import install_fixture


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    root = tmp_path / "workspace"
    root.mkdir(mode=0o700)
    register_profile(root)
    install_module(root, "contacts")
    contacts.create_contact(root, "Marko")
    contacts.create_contact(root, "Petar")
    return root


def invoke(root, *args, code=0, response=None):
    command = ["graph", "-d", str(root), *args]
    if response is None:
        result = CliRunner().invoke(app, command)
    else:
        with local_terminal(response.removesuffix("\n")) as question:
            result = CliRunner().invoke(app, command)
        assert question.call_count == 1 and args[-1] in question.call_args.args[1]
    assert result.exit_code == code, (args, result.output, result.exception)
    text = result.stdout if result.stdout else result.stderr
    return json.loads(text.splitlines()[-1])


def create(root, *, source="contacts:person:1", target="contacts:person:2", kind="TEACHES", code=0):
    return invoke(root, "relate", "create", "--from", source, "--to", target, "--type", kind, code=code)


def graph_bytes(root):
    return (root / ".cerebro/graph.sqlite3").read_bytes()


def test_resolve_create_query_direct_uids_and_read_only_get(root):
    relationship = create(root)["data"]
    assert relationship["usable"] and relationship["status"] == "active"
    assert relationship["source"]["entity_type"] == relationship["target"]["entity_type"] == "contact"
    assert set(relationship["source"]) == {"node_uid", "module_key", "entity_type", "entity_uid", "status"}
    assert "Marko" not in json.dumps(relationship)
    assert create(root, source=relationship["source_node_uid"], target=relationship["target_node_uid"])["data"] == relationship
    before = graph_bytes(root)
    assert invoke(root, "relations", "get", relationship["relationship_uid"])["data"] == relationship
    assert invoke(root, "relations", "list", "--node", "contacts:person:1")["data"] == [relationship]
    assert invoke(root, "relations", "list", "--node", relationship["target_node_uid"], "--type", "TEACHES")["data"] == [relationship]
    assert invoke(root, "relations", "list", "--type", "OWNS")["data"] == []
    assert invoke(root, "nodes", "get", relationship["source_node_uid"])["data"]["entity_type"] == "contact"
    assert invoke(root, "check")["data"]["integrity"] == "ok"
    assert graph_bytes(root) == before


def test_symmetric_duplicates_directed_reverse_multiple_types_and_pagination(root):
    first = create(root, kind="KNOWS")["data"]
    before = graph_bytes(root)
    assert create(root, source="contacts:person:2", target="contacts:person:1", kind="KNOWS")["data"] == first
    assert graph_bytes(root) == before
    left = create(root)["data"]
    right = create(root, source="contacts:person:2", target="contacts:person:1")["data"]
    assert len({first["relationship_uid"], left["relationship_uid"], right["relationship_uid"]}) == 3
    all_rows = invoke(root, "relations", "list")["data"]
    assert len(all_rows) == 3
    assert invoke(root, "relations", "list", "--limit", "1", "--offset", "1")["data"] == all_rows[1:2]
    assert len(invoke(root, "relations", "list", "--type", "TEACHES")["data"]) == 2
    invoke(root, "relations", "list", "--limit", "501", code=1)
    invoke(root, "relations", "list", "--offset", "-1", code=1)
    assert invoke(root, "relations", "list", "--offset", str(2**63), "--include-inactive",
                  code=1)["error"]["code"] == "invalid_pagination"


def test_custom_type_registration_and_immutable_semantics(root):
    types = invoke(root, "types", "list")["data"]
    assert len(types) == 10 and all(row["builtin"] for row in types)
    new = invoke(root, "types", "create", "SHARES_WITH", "--symmetric")["data"]
    assert new["symmetric"] and not new["directed"] and not new["builtin"]
    assert invoke(root, "types", "create", "SHARES_WITH", "--symmetric")["data"] == new
    assert invoke(root, "types", "create", "MENTORS")["data"]["builtin"]
    assert invoke(root, "types", "create", "KNOWS", "--symmetric")["data"]["builtin"]
    assert invoke(root, "types", "create", "SHARES_WITH", code=1)["error"]["code"] == "relationship_type_conflict"
    assert invoke(root, "types", "create", "not_valid", code=1)["error"]["code"] == "invalid_relationship_type"
    first = create(root, kind="SHARES_WITH")["data"]
    assert create(root, source="contacts:person:2", target="contacts:person:1", kind="SHARES_WITH")["data"] == first


def test_described_types_are_workspace_local_and_directed(root, tmp_path):
    name = "RECOMMENDED"
    description = "The source recommended the target as a mentor."
    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    register_profile(other)
    install_module(other, "contacts")

    before = graph_bytes(root)
    unknown = create(root, kind=name, code=1)
    assert unknown["error"]["code"] == "relationship_type_not_found"
    assert f"cerebro graph types create {name}" in unknown["error"]["message"]
    assert graph_bytes(root) == before

    created = invoke(root, "types", "create", name, "--description", description)
    definition = created["data"]
    assert created == {"status": "success", "data": definition, "error": None, "warnings": []}
    assert definition == {"name": name, "description": description, "directed": True,
                          "symmetric": False, "builtin": False, "created_at": definition["created_at"]}
    assert definition["created_at"]
    before = graph_bytes(root)
    assert invoke(root, "types", "get", name) == created
    assert definition in invoke(root, "types", "list")["data"]
    assert invoke(root, "types", "create", name) == created
    assert invoke(root, "types", "create", name, "--description", f" {description} ") == created
    conflict = invoke(root, "types", "create", name, "--description", "Changed meaning.", code=1)
    assert conflict["status"] == "error" and conflict["data"] is None
    assert conflict["error"]["code"] == "relationship_type_conflict"
    for value in ("   ", "a" * 1001):
        invalid = invoke(root, "types", "create", "OTHER", "--description", value, code=1)
        assert invalid["error"]["code"] == "invalid_relationship_type"
    assert invoke(root, "types", "get", name.lower(), code=1)["error"]["code"] == "invalid_relationship_type"
    builtin = invoke(root, "types", "get", "OWNS")["data"]
    assert builtin["builtin"] and builtin["description"] is None
    assert graph_bytes(root) == before

    assert invoke(other, "types", "get", name, code=1)["error"]["code"] == "relationship_type_not_found"
    assert definition not in invoke(other, "types", "list")["data"]
    other_definition = invoke(other, "types", "create", name, "--description", "Another meaning.")["data"]
    assert other_definition["description"] == "Another meaning."
    assert invoke(root, "types", "get", name) == created

    create(root, kind="KNOWS")
    edge = create(root, kind=name)["data"]
    assert invoke(root, "relations", "list", "--type", name)["data"] == [edge]
    assert edge["source_node_uid"] != edge["target_node_uid"]
    for direction, count in (("out", 1), ("in", 0)):
        result = invoke(root, "context", "--node", edge["source_node_uid"],
                        "--type", name, "--direction", direction)["data"]
        assert len(result["relationships"]) == count
    uid = edge["relationship_uid"]
    assert invoke(root, "relations", "delete", uid, response="yes\n")["data"]["relationship_uid"] == uid
    assert invoke(root, "relations", "list", "--type", name)["data"] == []
    assert invoke(root, "relations", "restore", uid)["data"]["relationship_uid"] == uid


def test_contacts_delete_restore_preserves_link_and_confirmation_contract(root):
    relationship = create(root)["data"]
    uid = relationship["relationship_uid"]
    runner = CliRunner()
    args = ["contacts", "-d", str(root), "delete", "1"]
    cancelled = runner.invoke(app, args, input="DELETE\n")
    assert cancelled.exit_code == 1 and json.loads(cancelled.stderr)["code"] == "confirmation_required"
    assert invoke(root, "relations", "list")["data"] == [relationship]
    with local_terminal():
        deleted = runner.invoke(app, args)
    assert deleted.exit_code == 0, deleted.output
    assert invoke(root, "relations", "list")["data"] == []
    history = invoke(root, "relations", "get", uid, "--include-inactive")["data"]
    assert history["status"] == "active" and not history["usable"]
    assert history["source"]["status"] == "soft_deleted"
    assert invoke(root, "relations", "get", uid, code=1)["error"]["code"] == "inactive_relationship"
    assert create(root, code=1)["error"]["code"] == "graph_node_inactive"
    restored = runner.invoke(app, ["contacts", "-d", str(root), "restore", "1"])
    assert restored.exit_code == 0, restored.output
    assert invoke(root, "relations", "get", uid)["data"] == relationship
    assert create(root)["data"] == relationship


def test_relationship_soft_delete_confirmation_idempotency_and_restore(root):
    relationship = create(root)["data"]
    uid = relationship["relationship_uid"]
    before = graph_bytes(root)
    assert invoke(root, "relations", "delete", uid, code=1)["error"]["code"] == "confirmation_required"
    assert invoke(root, "relations", "delete", uid, response="n\n")["status"] == "cancelled"
    assert invoke(root, "relations", "delete", uid, response="DELETE\n")["status"] == "cancelled"
    assert graph_bytes(root) == before
    assert invoke(root, "relations", "delete", uid, response="y\n")["status"] == "cancelled"
    deleted = invoke(root, "relations", "delete", uid, response="yes\n")["data"]
    assert deleted["relationship_uid"] == uid and deleted["status"] == "soft_deleted" and deleted["deleted_at"]
    before = graph_bytes(root)
    assert invoke(root, "relations", "delete", uid)["data"] == deleted
    assert graph_bytes(root) == before
    assert invoke(root, "relations", "list")["data"] == []
    assert invoke(root, "relations", "list", "--include-inactive")["data"] == [deleted]
    assert create(root, code=1)["error"]["code"] == "relationship_deleted"
    restored = invoke(root, "relations", "restore", uid)["data"]
    assert restored["relationship_uid"] == uid and restored["created_at"] == relationship["created_at"]
    assert restored["usable"] and restored["deleted_at"] is None
    before = graph_bytes(root)
    assert invoke(root, "relations", "restore", uid)["data"] == restored
    assert graph_bytes(root) == before


def test_inactive_source_and_pending_delete_cannot_create_or_restore(root):
    relationship = create(root)["data"]
    uid = relationship["relationship_uid"]
    invoke(root, "relations", "delete", uid, response="yes\n")
    with contacts_database(root) as (db, *_), db:
        db.execute("UPDATE contacts SET deleted_at='2026-11-18T12:00:00+00:00' WHERE id=1")
    assert get_node(root, relationship["source_node_uid"])["status"] == "active"
    before = graph_bytes(root)
    assert create(root, source=relationship["source_node_uid"], code=1)["error"]["code"] == "graph_node_inactive"
    assert invoke(root, "relations", "restore", uid, code=1)["error"]["code"] == "graph_node_inactive"
    assert graph_bytes(root) == before
    invoke(root, "sync")
    assert invoke(root, "relations", "list")["data"] == []


def test_uninstall_reinstall_retains_nodes_links_and_history_filter(root):
    relationship = create(root)["data"]
    uid = relationship["relationship_uid"]
    result = CliRunner().invoke(app, ["modules", "-d", str(root), "uninstall", "contacts"], input="DELETE\n")
    assert result.exit_code == 0, result.output
    assert invoke(root, "relations", "list")["data"] == []
    assert create(root, code=1)["error"]["code"] == "graph_module_unavailable"
    history = invoke(root, "relations", "list", "--node", relationship["source_node_uid"], "--include-inactive")["data"]
    assert len(history) == 1 and not history[0]["usable"] and history[0]["source"]["status"] == "unavailable"
    assert invoke(root, "relations", "restore", uid, code=1)["error"]["code"] == "graph_module_unavailable"
    install_module(root, "contacts")
    assert invoke(root, "relations", "get", uid)["data"] == relationship


def test_cross_module_with_real_opaque_fixture_and_sync_compatibility(root, monkeypatch):
    fixture = install_fixture(root)
    adapters = {**entity_resolvers(), "fixture": fixture}
    monkeypatch.setattr(graph_cli, "entity_resolvers", lambda: adapters)
    monkeypatch.setattr(graph_cli, "available_modules", lambda workspace: available_module_keys(workspace) | {"fixture"})
    opaque = "fixture:item:opaque%2Fkey%3A%CE%B1"
    target = invoke(root, "nodes", "resolve", opaque)["data"]
    relationship = create(root, target=opaque, kind="PURCHASED_FOR")["data"]
    assert relationship["target_node_uid"] == target["node_uid"] and relationship["target"]["module_key"] == "fixture"
    assert invoke(root, "relations", "list", "--node", opaque)["data"] == [relationship]
    # Standard sync lacks a production fixture module; inject only test availability.
    contacts.update_contact(root, 1, name="Updated")
    assert invoke(root, "relations", "get", relationship["relationship_uid"])["data"] == relationship
    assert read_status(root)["relationships"] == 1


def test_invalid_endpoints_types_and_workspace_isolation_are_no_write(root, tmp_path):
    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    register_profile(other)
    install_module(other, "contacts")
    contacts.create_contact(other, "Foreign")
    foreign = invoke(other, "nodes", "resolve", "contacts:person:1")["data"]["node_uid"]
    before = graph_bytes(root)
    assert create(root, target=foreign, code=1)["error"]["code"] == "graph_node_not_found"
    assert create(root, target="contacts:person:999", code=1)["error"]["code"] == "graph_entity_not_found"
    assert create(root, kind="NOT_REGISTERED", code=1)["error"]["code"] == "relationship_type_not_found"
    assert create(root, kind="wrong-type", code=1)["error"]["code"] == "invalid_relationship_type"
    assert invoke(root, "relations", "get", "missing", code=1)["error"]["code"] == "relationship_not_found"
    install_module(root, "learning")
    before = graph_bytes(root)
    assert create(root, target="learning:topic:42", code=1)["error"]["code"] == "graph_entity_type_unsupported"
    assert graph_bytes(root) == before
    with sqlite3.connect(root / ".cerebro/graph.sqlite3") as db:
        assert db.execute("SELECT count(*) FROM graph_relationships").fetchone()[0] == 0


def test_failed_delete_delivery_is_filtered_before_pagination(root, monkeypatch):
    first = create(root)["data"]
    contacts.create_contact(root, "Third")
    contacts.create_contact(root, "Fourth")
    second = create(root, source="contacts:person:3", target="contacts:person:4")["data"]
    def fail(*args, **kwargs):
        from cerebro.core.profiles import ProfileError
        raise ProfileError("Graph unavailable", "injected")
    with monkeypatch.context() as patch:
        patch.setattr("cerebro.modules.graph_adapters.synchronize", fail)
        from cerebro.core.profiles import ProfileError
        with pytest.raises(ProfileError, match="write committed"):
            contacts.change_trash_state(root, 1, delete=True, expected=contacts.deletion_preview(root, 1))
    assert get_node(root, first["source_node_uid"])["status"] == "active"
    before = graph_bytes(root)
    assert invoke(root, "relations", "list", "--limit", "1")["data"] == [second]
    assert invoke(root, "relations", "list", "--limit", "1", "--offset", "1")["data"] == []
    assert invoke(root, "relations", "get", first["relationship_uid"], code=1)["error"]["code"] == "inactive_relationship"
    history = invoke(root, "relations", "get", first["relationship_uid"], "--include-inactive")["data"]
    assert not history["usable"] and history["source"]["status"] == "soft_deleted"
    assert graph_bytes(root) == before
    invoke(root, "sync")
    contacts.change_trash_state(root, 1)
    assert invoke(root, "relations", "get", first["relationship_uid"])["data"] == first
