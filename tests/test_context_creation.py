"""TL-2 source transaction replay and independent Graph commit recovery."""

from concurrent.futures import ThreadPoolExecutor

import pytest

from cerebro.core import operation_requests
from cerebro.core.profiles import ProfileError
from cerebro.module_sdk import Graph
from cerebro.modules import contacts
from cerebro.native_tools import Effect, NativeToolEngine
from tests.test_context_operations import contact, execute
from tests.test_timeline import cli, snapshot, timeline


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    cli(tmp_path, "modules", "install", "timeline", "--yes")
    return tmp_path


def request(root, **changes):
    return {"context_ref": timeline(root)["entity_ref"], "mode": "create", "name": "Durable person",
            "request_id": "test-request-1", **changes}


def records(root):
    return contacts.list_contacts(root)


def prepare(root, **changes):
    cli(root, "modules", "install", "contacts", "--yes")
    return request(root, **changes)


def test_create_replay_conflicts_and_relationship_identity(root):
    args = prepare(root)
    first = execute(root, **args)["data"]
    again = execute(root, **args)["data"]
    assert first == again
    assert first["outcome"] == "linked" and first["domain_outcome"] == "committed"
    assert len(records(root)) == 1
    for change in ({"name": "Other"}, {"relation_type": "PART_OF"},
                   {"mode": "find_or_create"}, {"context_ref": timeline(root)["entity_ref"]}):
        conflict = execute(root, **{**args, **change})
        assert conflict["error"]["code"] == "request_conflict", conflict
    assert len(records(root)) == 1


def test_find_or_create_discovery_requires_selection_and_has_actionable_guidance(root):
    args = prepare(root, mode="find_or_create")
    first = execute(root, **args)["data"]
    assert first["outcome"] == "linked"
    assert execute(root, **args)["data"] == first
    another = {**args, "request_id": "second"}
    found = execute(root, **another)["data"]
    assert found["outcome"] == "clarification_required"
    conflict = execute(root, **{**another, "name": "Different discovery"})
    assert conflict["error"]["code"] == "request_conflict"
    assert "mode=link" in found["next_action"] and "omit query" in found["next_action"]
    contact(root, name=args["name"])
    assert execute(root, **another)["data"]["outcome"] == "ambiguous"
    assert len(records(root)) == 2
    selected = execute(root, context_ref=args["context_ref"], entity_ref=first["entity_ref"])["data"]
    assert selected["relationship"] == first["relationship"]


@pytest.mark.parametrize("after_commit", [False, True])
def test_interruption_at_graph_commit_boundary(root, monkeypatch, after_commit):
    args = prepare(root)
    original = Graph.relate
    edges = []
    def interrupt(*a, **kw):
        if after_commit:
            edges.append(original(*a, **kw))
        raise RuntimeError("simulated Graph interruption")
    monkeypatch.setattr(Graph, "relate", interrupt)
    response = execute(root, **args)
    assert response["status"] == "incomplete"
    failed = response["data"]
    assert failed["outcome"] == "incomplete" and failed["entity_ref"]
    assert len(records(root)) == 1
    monkeypatch.setattr(Graph, "relate", original)
    recovered = execute(root, **args)["data"]
    assert recovered["outcome"] == "linked" and recovered["entity_ref"] == failed["entity_ref"]
    assert len(records(root)) == 1
    assert len(Graph(root).relations(node=args["context_ref"])) == 1
    if edges:
        assert edges[0]["relationship_uid"] == recovered["relationship"]["relationship_uid"]


def test_interrupted_source_result_and_safe_explicit_replay(root, monkeypatch):
    args = prepare(root, mode="find_or_create")
    original = contacts.create_contact
    calls = []
    def interrupt(*a, **kw):
        calls.append(1)
        original(*a, **kw)
        raise RuntimeError("source committed; caller did not receive result")
    monkeypatch.setattr(contacts, "create_contact", interrupt)
    failed = execute(root, **args)["data"]
    assert failed["outcome"] == "uncertain" and failed["domain_outcome"] == "unknown"
    assert len(calls) == 1 and len(records(root)) == 1
    # Replay must read the source result before discovery; otherwise its own new
    # Contact would incorrectly cause clarification instead of completing the link.
    monkeypatch.setattr(contacts, "create_contact", lambda *a, **kw: pytest.fail("must replay ledger"))
    recovered = execute(root, **args)["data"]
    assert recovered["outcome"] == "linked" and len(records(root)) == 1


def test_domain_result_is_atomic_with_entity_and_pending_identity(root, monkeypatch):
    args = prepare(root)
    original = operation_requests.finish
    monkeypatch.setattr(operation_requests, "finish", lambda *a: (_ for _ in ()).throw(RuntimeError("before source commit")))
    assert execute(root, **args)["data"]["outcome"] == "uncertain"
    assert records(root) == []
    # The separately committed intent keeps its fingerprint even after rollback.
    assert execute(root, **{**args, "name": "Changed"})["error"]["code"] == "request_conflict"
    monkeypatch.setattr(operation_requests, "finish", original)
    from cerebro.modules import graph_adapters
    original_sync = graph_adapters.sync_contacts
    monkeypatch.setattr(graph_adapters, "sync_contacts", lambda *a: (_ for _ in ()).throw(ProfileError("sync failed")))
    failed = execute(root, **args)["data"]
    assert failed["outcome"] == "incomplete" and failed["entity_ref"]
    monkeypatch.setattr(graph_adapters, "sync_contacts", original_sync)
    assert execute(root, **args)["data"]["entity_ref"] == failed["entity_ref"]
    assert len(records(root)) == 1


def test_concurrent_replay_creates_one_entity(root):
    args = prepare(root)
    with ThreadPoolExecutor(max_workers=3) as pool:
        outcomes = list(pool.map(lambda _: execute(root, **args), range(3)))
    assert all(item["data"]["outcome"] == "linked" for item in outcomes), outcomes
    assert len({item["data"]["entity_ref"] for item in outcomes}) == 1
    assert len(records(root)) == 1


def test_authorization_disabled_modules_and_recovery_reauthorization(root, monkeypatch):
    args = prepare(root)
    before = snapshot(root)
    for grants in ((), (Effect.READ,), (Effect.WRITE,)):
        result = NativeToolEngine(root, allowed_effects=grants).execute("cerebro_context_contacts", args)
        assert result["error"]["code"] == "not_authorized"
    assert snapshot(root) == before
    original = Graph.relate
    monkeypatch.setattr(Graph, "relate", lambda *a: (_ for _ in ()).throw(RuntimeError("link failed")))
    pending = execute(root, **args)["data"]
    monkeypatch.setattr(Graph, "relate", original)
    cli(root, "modules", "uninstall", "contacts", input="DELETE\n")
    assert execute(root, **args)["error"]["code"] == "module_not_installed"
    cli(root, "modules", "install", "contacts", "--yes")
    owner_id = args["context_ref"].split(":")[-1]
    from tests.test_timeline import call
    current = call(root, "get", entity_id=owner_id)
    call(root, "lifecycle", action="delete", entity_id=owner_id, expected_updated_at=current["updated_at"])
    assert execute(root, **args)["error"]["code"] == "graph_node_inactive"
    call(root, "lifecycle", action="restore", entity_id=owner_id)
    assert execute(root, **args)["data"]["entity_ref"] == pending["entity_ref"]
    assert len(records(root)) == 1


def test_independent_workspaces_and_cli(root, tmp_path_factory):
    args = prepare(root)
    first = execute(root, **args)["data"]
    other = tmp_path_factory.mktemp("tl2-independent")
    cli(other, "modules", "install", "timeline", "--yes")
    cli(other, "modules", "install", "contacts", "--yes")
    invalid = execute(other, **args)
    assert invalid["status"] != "ok" and records(other) == []
    other_args = request(other, request_id=args["request_id"])
    created = cli(other, "context", "contacts", other_args["context_ref"], "--mode", "create",
                  "--request-id", args["request_id"], "--name", args["name"],
                  "--fields-json", '{"city":"Niš"}')["data"]
    assert created["outcome"] == "linked"
    assert records(other)[0]["city"] == "Niš" and records(root)[0]["city"] is None
    assert len(Graph(root).relations(node=args["context_ref"])) == 1
    assert first["relationship"]["relationship_uid"] != created["relationship"]["relationship_uid"]


@pytest.mark.parametrize("changes", [{"request_id": None}, {"request_id": "bad/id"}, {"name": ""},
                                     {"entity_ref": "contacts:contact:1"}, {"query": "ignored"}])
def test_invalid_creation_does_not_mutate(root, changes):
    args = prepare(root)
    before = snapshot(root)
    result = execute(root, **{**args, **changes})
    assert result["status"] != "ok", result
    assert snapshot(root) == before


def test_v8_migration_preserves_existing_contacts_and_graph_identities(root):
    args = prepare(root)
    peer = contact(root, name="Existing person")
    old_edge = Graph(root).relate(args["context_ref"], peer["entity_ref"], "RELATED_TO")
    from cerebro.core.profiles import contacts_database
    with contacts_database(root) as (db, _, _), db:
        old_uid = db.execute("SELECT entity_uid FROM contacts WHERE id=?", (peer["id"],)).fetchone()[0]
        db.execute("DROP TABLE operation_requests")
        db.execute("UPDATE profile SET schema_version=8")
    assert execute(root, **args)["data"]["outcome"] == "linked"
    with contacts_database(root) as (db, _, _):
        assert db.execute("SELECT entity_uid FROM contacts WHERE id=?", (peer["id"],)).fetchone()[0] == old_uid
        assert db.execute("SELECT schema_version FROM profile").fetchone()[0] == 9
    assert Graph(root).relate(args["context_ref"], peer["entity_ref"], "RELATED_TO") == old_edge
    assert list((root / ".cerebro/contacts").glob("contacts-before-v9-*.sqlite3"))


def test_pending_sync_identity_is_published_for_existing_contacts_create(root, monkeypatch):
    prepare(root)
    from cerebro.modules import graph_adapters
    monkeypatch.setattr(graph_adapters, "sync_contacts", lambda *a: (_ for _ in ()).throw(ProfileError("sync failed")))
    response = NativeToolEngine(root, allowed_effects=(Effect.WRITE,)).execute(
        "cerebro_contacts_create", {"name": "Committed contact"})
    assert response["status"] == "committed_pending_sync"
    assert response["data"]["entity_ref"] == f"contacts:contact:{response['data']['id']}"


def test_source_duplicate_policy_remains_explicit_and_no_error_text_leaks(root, monkeypatch):
    args = prepare(root, phone="+381 123")
    assert execute(root, **args)["data"]["outcome"] == "linked"
    duplicate = execute(root, **{**args, "request_id": "new-create"})
    assert duplicate["error"]["code"] == "duplicate_contact"
    monkeypatch.setattr(contacts, "create_contact", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("private secret")))
    failed = execute(root, **{**args, "request_id": "uncertain-new"})
    assert failed["data"]["outcome"] == "uncertain" and "private secret" not in str(failed)


def test_literal_and_fuzzy_search_are_candidates_and_context_preserves_direction(root):
    args = prepare(root, name="Aleksandar")
    created = execute(root, **args)["data"]
    fuzzy = execute(root, context_ref=args["context_ref"], mode="find_or_link", query="Aleksandr")["data"]
    assert fuzzy["outcome"] == "clarification_required"
    assert "fuzzy" in fuzzy["search_behavior"]
    engine = NativeToolEngine(root, allowed_effects=(Effect.READ, Effect.WRITE))
    literal = engine.execute("cerebro_contacts_search", {"name": "Aleksandr"})
    assert literal["data"] == []
    directed = execute(root, context_ref=args["context_ref"], entity_ref=created["entity_ref"], relation_type="PART_OF")["data"]
    from tests.test_timeline import call
    context = call(root, "context", entity_id=args["context_ref"].split(":")[-1])
    edge = next(item for item in context["items"] if item["relationship_uid"] == directed["relationship"]["relationship_uid"])
    assert edge["source_ref"] == args["context_ref"] and edge["provenance"] == "direct"
    assert edge["relation_type"] == "PART_OF"


def test_replay_never_recreates_a_trashed_contact(root):
    args = prepare(root)
    first = execute(root, **args)["data"]
    identifier = int(first["entity_ref"].split(":")[-1])
    contacts.change_trash_state(root, identifier, delete=True,
                               expected=contacts.deletion_preview(root, identifier))
    replay = execute(root, **args)["data"]
    assert replay["outcome"] == "incomplete" and replay["entity_ref"] == first["entity_ref"]
    assert records(root) == []
    assert len(contacts.trash_contacts(root)) == 1


def test_direct_source_request_replay_returns_original_result(root):
    prepare(root)
    first = contacts.create_contact(root, "Source person", request_id="source-request")
    contacts.update_contact(root, first["id"], name="Updated person")
    assert contacts.create_contact(root, "Source person", request_id="source-request") == first
    with pytest.raises(ProfileError) as conflict:
        contacts.create_contact(root, "Changed request", request_id="source-request")
    assert conflict.value.code == "request_conflict"
    assert len(records(root)) == 1 and records(root)[0]["name"] == "Updated person"


@pytest.mark.parametrize("module", ["contacts", "timeline"])
def test_disabled_module_blocks_creation_and_replay(root, module):
    args = prepare(root)
    created = execute(root, **args)["data"]
    cli(root, "modules", "disable", module)
    before = snapshot(root)
    for operation in (args, {**args, "request_id": "disabled-new"}):
        assert execute(root, **operation)["status"] != "ok"
    assert snapshot(root) == before
    cli(root, "modules", "enable", module)
    assert execute(root, **args)["data"]["entity_ref"] == created["entity_ref"]
    assert len(records(root)) == 1


def test_cli_fields_json_cannot_override_operation_controls(root):
    args = prepare(root)
    before = snapshot(root)
    response = cli(root, "context", "contacts", args["context_ref"], "--mode", "find_or_create",
                   "--request-id", args["request_id"], "--name", args["name"],
                   "--fields-json", '{"query":"Another query"}', code=1)
    assert response["code"] == "invalid_arguments" and snapshot(root) == before
