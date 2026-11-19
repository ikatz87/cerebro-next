"""Agent JSON context, authoritative lifecycle and cross-module composition."""

import json

from cerebro.core.graph import cli_context
from cerebro.core.profiles import contacts_database
from cerebro.modules import contacts
from cerebro.modules.graph_adapters import entity_resolvers
from graph_fixtures import install_fixture
from test_graph_relationships_cli import invoke, create, graph_bytes
from test_graph_relationships_cli import root as root


def test_context_reference_uid_alias_json_and_read_only(root):
    edge = create(root)["data"]
    before = graph_bytes(root)
    reference = invoke(root, "context", "--node", "contacts:contact:1")["data"]
    assert reference == invoke(root, "context", "--node", "contacts:person:1")["data"]
    assert reference == invoke(root, "context", "--node", edge["source_node_uid"])["data"]
    assert len(reference["nodes"]) == 2 and reference["nodes"][0]["distance"] == 0
    assert reference["relationships"][0]["relationship_uid"] == edge["relationship_uid"]
    assert not reference["truncated"]
    assert "Marko" not in json.dumps(reference)
    assert graph_bytes(root) == before
    assert invoke(root, "nodes", "get", edge["source_node_uid"])["data"]["node_uid"] == edge["source_node_uid"]
    assert invoke(root, "check")["data"]["integrity"] == "ok"


def test_context_pending_tombstone_excluded_without_sync_and_no_writes(root):
    edge = create(root)["data"]
    with contacts_database(root) as (db, *_):
        with db:
            db.execute("UPDATE contacts SET deleted_at='2026-11-19' WHERE id=2")
    graph_before = graph_bytes(root)
    source_path = root / ".cerebro/contacts/contacts.sqlite3"
    source_before = source_path.read_bytes()
    current = invoke(root, "context", "--node", edge["source_node_uid"])["data"]
    assert len(current["nodes"]) == 1 and current["relationships"] == []
    history = invoke(root, "context", "--node", edge["source_node_uid"], "--include-inactive")["data"]
    assert not history["relationships"][0]["usable"]
    tombstone = next(n for n in history["nodes"] if n["node_uid"] == edge["target_node_uid"])
    assert tombstone["status"] == "soft_deleted" and tombstone["stored_status"] == "active"
    assert invoke(root, "context", "--node", edge["target_node_uid"], code=1)["error"]["code"] == "inactive_graph_node"
    assert invoke(root, "context", "--node", "contacts:contact:2", code=1)["error"]["code"] == "graph_sync_required"
    assert graph_bytes(root) == graph_before
    assert source_path.read_bytes() == source_before


def test_history_after_source_trash_and_restore(root):
    edge = create(root)["data"]
    contacts.change_trash_state(root, 2, delete=True, expected=contacts.deletion_preview(root, 2))
    assert len(invoke(root, "context", "--node", "contacts:contact:1")["data"]["nodes"]) == 1
    historical = invoke(root, "context", "--node", "contacts:contact:2", "--include-inactive")["data"]
    assert historical["root"]["status"] == "soft_deleted"
    contacts.change_trash_state(root, 2, delete=False)
    restored = invoke(root, "context", "--node", "contacts:contact:1")["data"]
    assert restored["relationships"][0]["relationship_uid"] == edge["relationship_uid"]
    assert restored["relationships"][0]["usable"]


def test_context_cross_module_without_core_domain_dependencies(root, monkeypatch):
    adapter = install_fixture(root)
    available = {"contacts", "fixture"}
    # Relationship composition and context composition share public adapter contracts.
    from cerebro.core.graph import cli as graph_cli
    for module in (graph_cli, cli_context):
        monkeypatch.setattr(module, "available_modules", lambda root: available)
        monkeypatch.setattr(module, "entity_resolvers", lambda: {**entity_resolvers(), "fixture": adapter})
    edge = create(root, target="fixture:item:opaque%2Fkey%3A%CE%B1")["data"]
    context = invoke(root, "context", "--node", "contacts:contact:1", "--depth", "2")["data"]
    assert {n["module_key"] for n in context["nodes"]} == {"contacts", "fixture"}
    assert context["relationships"][0]["relationship_uid"] == edge["relationship_uid"]
    available.remove("fixture")
    assert len(invoke(root, "context", "--node", "contacts:contact:1")["data"]["nodes"]) == 1
    history = invoke(root, "context", "--node", "contacts:contact:1", "--include-inactive")["data"]
    assert next(n for n in history["nodes"] if n["module_key"] == "fixture")["status"] == "unavailable"
    # Retained UIDs work for history even when the owning module cannot resolve local IDs.
    assert invoke(root, "context", "--node", edge["target_node_uid"], "--include-inactive")["data"]["root"]["status"] == "unavailable"


def test_context_errors_and_limits_preserve_envelope(root):
    cases = [("contacts:contact:nope", "invalid_entity_reference"),
             ("contacts:contact:999", "graph_entity_not_found"),
             ("contacts:contact:1:bad", "invalid_entity_reference"),
             ("missing", "graph_node_not_found")]
    for reference, error in cases:
        result = invoke(root, "context", "--node", reference, code=1)
        assert result["error"]["code"] == error and result["data"] is None and result["warnings"] == []
    for option, value in (("--depth", "6"), ("--depth", "-1"), ("--limit", "501"),
                          ("--limit", "0"), ("--direction", "wrong"), ("--type", "UNKNOWN")):
        assert invoke(root, "context", "--node", "contacts:contact:1", option, value, code=1)["status"] == "error"
    create(root)
    result = invoke(root, "context", "--node", "contacts:contact:1", "--limit", "1")["data"]
    assert result["truncated"] and result["relationships"] == []


def test_context_never_initializes_graph(tmp_path):
    from cerebro.core.profiles import register_profile

    workspace = tmp_path / "no-graph"
    workspace.mkdir(mode=0o700)
    register_profile(workspace)
    before = {str(p.relative_to(workspace)): p.read_bytes() for p in workspace.rglob("*") if p.is_file()}
    response = invoke(workspace, "context", "--node", "missing", code=1)
    assert response["error"]["code"] == "graph_not_initialized"
    assert {str(p.relative_to(workspace)): p.read_bytes() for p in workspace.rglob("*") if p.is_file()} == before
