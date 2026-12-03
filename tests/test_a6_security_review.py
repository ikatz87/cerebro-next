"""Independent adversarial verification of A6-R2 transport authorization."""

import asyncio
import json
from uuid import uuid4

from mcp.types import CallToolRequestParams
import pytest

from test_mcp_bindings import environment, grant, server  # noqa: F401
from cerebro.core import modules
from cerebro.module_sdk import Graph
from cerebro.modules import contacts
from cerebro.modules.graph_adapters import ContactsAdapter
from cerebro.modules.notes import service as notes


async def request(instance, tool, **arguments):
    result = await instance.get_request_handler("tools/call").handler(
        None, CallToolRequestParams(name=tool, arguments=arguments))
    return result.structured_content


@pytest.fixture
def endpoints(environment):  # noqa: F811
    env = environment
    modules.install_new_workspace_module(env.first, "contacts")
    root = notes.create_note(env.first, title="Visible root", content="Allowed")
    peer = notes.create_note(env.first, title="Visible direct", content="Allowed")
    distant = notes.create_note(env.first, title="Behind restricted bridge", content="Allowed but disconnected")
    hidden = contacts.create_contact(env.first, name="Forbidden Person")
    root_ref, peer_ref, distant_ref = (f"notes:note:{note['id']}" for note in (root, peer, distant))
    hidden_ref = f"contacts:contact:{hidden['id']}"
    graph = Graph(env.first)
    graph.relate(root_ref, hidden_ref, "RELATED_TO")
    graph.relate(hidden_ref, distant_ref, "RELATED_TO")
    graph.relate(root_ref, peer_ref, "RELATED_TO")
    return env, root_ref, peer_ref, distant_ref, hidden_ref, graph.resolve(hidden_ref)["node_uid"]


@pytest.mark.parametrize("history", [False, True])
def test_restricted_intermediate_never_hydrated_or_counted(endpoints, monkeypatch, history):
    env, root, peer, distant, forbidden, _ = endpoints
    instance = server(env, grant(env, modules=["notes"]))

    def forbidden_hydration(*args, **kwargs):
        pytest.fail("Unauthorized Contact source was hydrated.")

    monkeypatch.setattr(ContactsAdapter, "resolve_uid", forbidden_hydration)
    monkeypatch.setattr(ContactsAdapter, "resolve_local", forbidden_hydration)
    result = asyncio.run(request(instance, "cerebro_graph_context", node=root, depth=5, include_inactive=history))
    assert result["status"] == "ok", result
    payload = result["data"]
    assert {node["entity_ref"] for node in payload["nodes"]} == {root, peer}
    assert distant not in json.dumps(payload)
    assert forbidden not in json.dumps(payload)
    assert "Forbidden Person" not in json.dumps(payload)
    assert len(payload["relationships"]) == 1
    assert payload["candidates_examined"] == 2  # the same allowed undirected edge at each endpoint
    assert not payload["truncated"]


def test_restricted_edges_do_not_consume_graph_page_limit(endpoints):
    env, root, peer, _, _, _ = endpoints
    result = asyncio.run(request(server(env, grant(env)), "cerebro_graph_context", node=root, depth=1, limit=2))
    assert result["status"] == "ok", result
    assert {item["entity_ref"] for item in result["data"]["nodes"]} == {root, peer}
    assert not result["data"]["truncated"]


def test_contextual_create_denied_before_ledger_and_source_records(endpoints, monkeypatch):
    env, context_ref, _, _, _, _ = endpoints

    def ledger_access(*args, **kwargs):
        pytest.fail("Contextual request ledger accessed before context authorization.")

    monkeypatch.setattr(contacts, "prepare_contact_request", ledger_access)
    instance = server(env, grant(env, modules=["contacts"], allow_write=True), allow_write=True)
    before = {path: path.read_bytes() for path in env.first.rglob("*.sqlite3")}
    result = asyncio.run(request(instance, "cerebro_context_contacts", context_ref=context_ref, mode="create",
                                 name="Unauthorized contextual creation", request_id="security-review"))
    assert result["error"]["code"] == "module_not_authorized", result
    assert {path: path.read_bytes() for path in env.first.rglob("*.sqlite3")} == before


@pytest.mark.parametrize("as_uid", [False, True])
def test_forbidden_endpoint_denied_without_source_hydration(endpoints, monkeypatch, as_uid):
    env, _, _, _, forbidden, uid = endpoints
    instance = server(env, grant(env))

    def source_access(*args, **kwargs):
        pytest.fail("Forbidden endpoint hydrated before module authorization.")

    monkeypatch.setattr(ContactsAdapter, "resolve_uid", source_access)
    monkeypatch.setattr(ContactsAdapter, "resolve_local", source_access)
    result = asyncio.run(request(instance, "cerebro_graph_context", node=uid if as_uid else forbidden))
    assert result["error"]["code"] == "module_not_authorized", result
    assert "Forbidden Person" not in json.dumps(result)


def test_forbidden_uid_and_absent_uid_do_not_form_existence_oracle(endpoints):
    env, _, _, _, _, uid = endpoints
    instance = server(env, grant(env))
    forbidden = asyncio.run(request(instance, "cerebro_graph_context", node=uid))
    absent = asyncio.run(request(instance, "cerebro_graph_context", node=uuid4().hex))
    assert forbidden == absent


@pytest.mark.parametrize("as_uid", [False, True])
def test_relationship_write_denies_restricted_target_before_mutation(endpoints, monkeypatch, as_uid):
    from cerebro.modules.companies import service as companies

    env, _, _, _, forbidden, uid = endpoints
    modules.install_new_workspace_module(env.first, "companies")
    company = companies.create_company(env.first, name="Authorized company")
    instance = server(env, grant(env, modules=["companies"], allow_write=True), allow_write=True)

    def source_access(*args, **kwargs):
        pytest.fail("Forbidden target was hydrated during a relationship write.")

    monkeypatch.setattr(ContactsAdapter, "resolve_uid", source_access)
    monkeypatch.setattr(ContactsAdapter, "resolve_local", source_access)
    before = {path: path.read_bytes() for path in env.first.rglob("*.sqlite3")}
    result = asyncio.run(request(instance, "cerebro_companies_relate", company_id=company["id"],
                                 target=uid if as_uid else forbidden, relation_type="RELATED_TO"))
    assert result["error"]["code"] == "module_not_authorized", result
    assert {path: path.read_bytes() for path in env.first.rglob("*.sqlite3")} == before


def test_disabled_endpoint_is_not_exposed_through_uid_history(endpoints):
    env, root, peer, _, _, _ = endpoints
    full = grant(env, modules=['notes', 'contacts'])
    instance = server(env, full)
    graph = Graph(env.first)
    hidden_uid = graph.resolve(endpoints[4])['node_uid']
    modules.set_module_enabled(env.first, 'contacts', False)
    result = asyncio.run(request(instance, 'cerebro_graph_context', node=hidden_uid, include_inactive=True))
    assert result['error']['code'] == 'module_not_authorized'
    result = asyncio.run(request(instance, 'cerebro_graph_context', node=root, depth=5, include_inactive=True))
    assert {node['entity_ref'] for node in result['data']['nodes']} == {root, peer}
