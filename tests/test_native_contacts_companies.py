"""NG6.1 domain, authorization, interoperability and Graph acceptance."""

import json
import sys

from click.testing import CliRunner
import pytest

from cerebro.module_sdk import Graph, ModuleError
from cerebro.modules.contacts_relations import register_type
from cerebro.native_tools import Effect, NativeToolEngine
from cerebro.next_cli import main


def cli(root, *arguments, code=0):
    with CliRunner().isolation() as (stdout, stderr, _):
        with pytest.raises(SystemExit) as exit_info:
            main(root, [*map(str, arguments), "--json"])
        sys.stdout.flush()
        sys.stderr.flush()
        assert exit_info.value.code == code, stderr.getvalue().decode()
        return json.loads(stdout.getvalue() if not code else stderr.getvalue())


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    for group in ("contacts", "companies"):
        cli(tmp_path, "modules", "install", group, "--yes")
    return tmp_path


def engine(root, effects=(Effect.READ, Effect.WRITE)):
    return NativeToolEngine(root, allowed_effects=effects)


def call(root, group, operation, **arguments):
    result = engine(root).execute(f"cerebro_{group}_{operation}", arguments)
    assert result["status"] == "ok", result
    return result["data"]


def reject(root, group, operation, code, **arguments):
    result = engine(root).execute(f"cerebro_{group}_{operation}", arguments)
    assert result["status"] == "rejected", result
    assert result["error"]["code"] == code, result


def snapshot(root):
    return {str(path.relative_to(root)): path.read_bytes() for path in root.rglob("*") if path.is_file()}


def test_contacts_interoperate_fields_ambiguity_and_relations(workspace):
    a = call(workspace, "contacts", "create", name="Ana", surname="Čović", phone="+381 123", tags=["team"], notes="Line\nTwo")
    b = cli(workspace, "contacts", "create", "--name", "Ana", "--surname", "Čović")["contact"]
    a_id, b_id = a["id"], b["id"]
    assert a_id != b_id
    assert {item["id"] for item in call(workspace, "contacts", "search", name="Ana")} == {a_id, b_id}
    assert "notes" not in call(workspace, "contacts", "search", tag="team")[0]
    assert cli(workspace, "contacts", "get", a_id)["contact"]["notes"] == "Line\nTwo"
    reject(workspace, "contacts", "get", "invalid_arguments", contact_id="Ana")
    call(workspace, "contacts", "update", contact_id=a_id, city="Niš", email=None, is_favorite=True)
    assert call(workspace, "contacts", "get", contact_id=a_id)["city"] == "Niš"
    call(workspace, "contacts", "relations_replace", contact_id=a_id, target_ids=[b_id], relation_types=["colleague"])
    assert call(workspace, "contacts", "get", contact_id=b_id)["relations"][0]["target_id"] == a_id
    assert call(workspace, "contacts", "search", relation=a_id, relation_type="colleague")[0]["id"] == b_id
    reject(workspace, "contacts", "relations_replace", "invalid_contact", contact_id=a_id, target_ids=[b_id], relation_types=[])
    reject(workspace, "contacts", "relations_replace", "invalid_relation", contact_id=a_id, target_ids=[a_id], relation_types=["self"])
    call(workspace, "contacts", "relations_remove", contact_id=b_id, target_id=a_id)
    assert call(workspace, "contacts", "get", contact_id=a_id)["relations"] == []
    assert cli(workspace, "graph", "check")["data"]["integrity"] == "ok"


def test_groups_lifecycle_audit_and_read_only(workspace):
    record = call(workspace, "contacts", "create", name="Mila")
    identifier = record["id"]
    call(workspace, "contacts", "group_update", action="create", name="Team")
    call(workspace, "contacts", "group_update", action="add", name="team", contact_id=identifier)
    assert call(workspace, "contacts", "groups")[0]["members_count"] == 1
    assert call(workspace, "contacts", "groups", name="TEAM")["total"] == 1
    reject(workspace, "contacts", "group_update", "confirmation_required", action="delete", name="Team")
    current = call(workspace, "contacts", "get", contact_id=identifier)
    reject(workspace, "contacts", "lifecycle", "contact_changed", contact_id=identifier, action="delete", expected_updated_at=record["updated_at"])
    call(workspace, "contacts", "lifecycle", contact_id=identifier, action="delete", expected_updated_at=current["updated_at"])
    assert call(workspace, "contacts", "overview", detail="trash")[0]["id"] == identifier
    assert call(workspace, "contacts", "overview", detail="audit")[0]["operation"] == "DELETE"
    assert call(workspace, "contacts", "get", contact_id=identifier, include_deleted=True)["deleted_at"]
    call(workspace, "contacts", "group_update", action="delete", name="Team", confirm=True)
    restored = call(workspace, "contacts", "lifecycle", contact_id=identifier, action="restore")
    assert restored["deleted_at"] is None
    assert call(workspace, "contacts", "get", contact_id=identifier)["groups"] == []
    assert call(workspace, "contacts", "overview")["total_contacts"] == 1
    before = snapshot(workspace)
    call(workspace, "contacts", "get", contact_id=identifier)
    call(workspace, "contacts", "search", name="Mila")
    call(workspace, "contacts", "overview", detail="recent")
    call(workspace, "contacts", "groups")
    assert snapshot(workspace) == before


def test_companies_fields_cli_ambiguity_graph_and_lifecycle(workspace):
    a = call(workspace, "companies", "create", name="Fenix", roles=["supplier", "SUPPLIER"],
             phones=["123"], emails=["orders@example.org"], notes="Private\nnotes")
    b = cli(workspace, "companies", "create", "--name", "Fenix")["data"]
    assert a["roles"] == ["supplier"]
    assert {r["id"] for r in call(workspace, "companies", "search", name="FENIX")} == {a["id"], b["id"]}
    assert {**cli(workspace, "companies", "get", a["id"])["data"], "entity_ref": a["entity_ref"]} == a
    assert call(workspace, "companies", "get", company_id=a["id"].upper()) == a
    reject(workspace, "companies", "get", "invalid_uuid", company_id="Fenix")
    reject(workspace, "companies", "create", "invalid_email", name="Bad", emails=["bad"])
    reject(workspace, "companies", "create", "invalid_url", name="Bad", website="file:///secret")
    updated = call(workspace, "companies", "update", company_id=a["id"], notes=None, roles=[])
    assert updated["id"] == a["id"] and updated["notes"] is None and updated["roles"] == []
    person = call(workspace, "contacts", "create", name="Owner")
    reference = f"companies:company:{a['id']}"
    node = Graph(workspace).resolve(reference)["node_uid"]
    edge = call(workspace, "companies", "relate", company_id=a["id"], target=f"contacts:contact:{person['id']}", relation_type="RELATED_TO")
    assert call(workspace, "companies", "relationships", company_id=a["id"])
    reject(workspace, "companies", "lifecycle", "company_changed", company_id=a["id"], action="delete", expected_updated_at=a["updated_at"])
    call(workspace, "companies", "lifecycle", company_id=a["id"], action="delete", expected_updated_at=updated["updated_at"])
    reject(workspace, "companies", "get", "company_deleted", company_id=a["id"])
    assert call(workspace, "companies", "search", status="soft_deleted")[0]["id"] == a["id"]
    assert call(workspace, "companies", "relationships", company_id=a["id"], include_inactive=True)
    call(workspace, "companies", "lifecycle", company_id=a["id"], action="restore")
    assert Graph(workspace).resolve(reference)["node_uid"] == node
    assert call(workspace, "companies", "relationships", company_id=a["id"])[0]["relationship_uid"] == edge["relationship_uid"]
    assert cli(workspace, "graph", "check")["data"]["integrity"] == "ok"
    before = snapshot(workspace)
    call(workspace, "companies", "search", limit=1)
    call(workspace, "companies", "get", company_id=a["id"])
    call(workspace, "companies", "relationships", company_id=a["id"])
    assert snapshot(workspace) == before


@pytest.mark.parametrize("group", ["contacts", "companies"])
def test_authorization_missing_module_and_isolation(tmp_path, group, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    denied = engine(tmp_path, ())
    name = f"cerebro_{group}_create"
    assert denied.execute(name, {"name": "Denied"})["error"]["stage"] == "authorization"
    assert not list(tmp_path.iterdir())
    cli(tmp_path, "modules", "install", "notes", "--yes")
    reject(tmp_path, group, "create", "module_not_installed", name="Absent")
    cli(tmp_path, "modules", "install", group, "--yes")
    readonly = engine(tmp_path, (Effect.READ,))
    before = snapshot(tmp_path)
    for tool in readonly.list_tools(group=group):
        if tool.effect is Effect.WRITE:
            args = {"name": "Denied"} if tool.name == name else None
            if args is not None:
                assert readonly.execute(tool.name, args)["error"]["code"] == "not_authorized"
    assert snapshot(tmp_path) == before


@pytest.mark.parametrize("group,service_name", [("contacts", "sync_contacts"), ("companies", "sync")])
def test_committed_graph_pending_does_not_invite_retries(workspace, monkeypatch, group, service_name):
    def fail(*args, **kwargs):
        raise ModuleError("Sensitive path must stay private", "graph_database_error")
    if group == "contacts":
        monkeypatch.setattr("cerebro.modules.graph_adapters.sync_contacts", fail)
    else:
        monkeypatch.setattr(Graph, service_name, fail)
    result = engine(workspace).execute(f"cerebro_{group}_create", {"name": "Committed"})
    assert result["status"] == "committed_pending_sync", result
    assert "Sensitive" not in json.dumps(result)
    # TL-2 explicitly publishes the safe committed Contacts identity as well.
    assert set(result["data"]) == {"id", "entity_ref"}
    assert result["data"]["entity_ref"] == f"{group}:{'contact' if group == 'contacts' else 'company'}:{result['data']['id']}"
    data = call(workspace, group, "search", **({"name": "Committed"} if group == "contacts" else {}))
    assert len(data) == 1
    assert data[0]["id"] == result["data"]["id"]


def test_all_new_writes_require_grant_before_workspace_access(tmp_path, monkeypatch):
    arguments = {
        "contacts_create": {"name": "A"},
        "contacts_update": {"contact_id": 1, "name": "B"},
        "contacts_relations_replace": {"contact_id": 1, "target_ids": [], "relation_types": []},
        "contacts_relations_remove": {"contact_id": 1, "target_id": 2},
        "contacts_lifecycle": {"contact_id": 1, "action": "restore"},
        "contacts_group_update": {"name": "Team", "action": "create"},
        "companies_create": {"name": "A"},
        "companies_update": {"company_id": "A", "name": "B"},
        "companies_lifecycle": {"company_id": "A", "action": "restore"},
        "companies_relate": {"company_id": "A", "target": "B", "relation_type": "RELATED_TO"},
        "context_contacts": {"context_ref": "timeline:entry:example", "mode": "create",
                             "name": "A", "request_id": "denied"},
    }
    def unexpected(*args, **kwargs):
        pytest.fail("Unauthorized call accessed workspace")
    monkeypatch.setattr("cerebro.application.operations.resolve_workspace", unexpected)
    readonly = engine(tmp_path, (Effect.READ,))
    writes = {tool.name.removeprefix("cerebro_") for tool in readonly.list_tools()
              if tool.group in {"contacts", "companies"} and tool.effect is Effect.WRITE}
    assert writes == arguments.keys()
    for suffix, args in arguments.items():
        result = readonly.execute(f"cerebro_{suffix}", args)
        assert result["error"]["stage"] == "authorization", result
    assert not list(tmp_path.iterdir())


def test_cross_workspace_ids_and_graph_target_validation(workspace, tmp_path):
    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    for group in ("contacts", "companies"):
        cli(other, "modules", "install", group, "--yes")
    contact = call(workspace, "contacts", "create", name="Local")
    company = call(workspace, "companies", "create", name="Local")
    reject(other, "contacts", "get", "contact_not_found", contact_id=contact["id"])
    reject(other, "companies", "get", "company_not_found", company_id=company["id"])
    reject(workspace, "companies", "relate", "graph_entity_not_found", company_id=company["id"],
           target="contacts:contact:99999", relation_type="RELATED_TO")
    reject(workspace, "companies", "relate", "relationship_type_not_found", company_id=company["id"],
           target=f"contacts:contact:{contact['id']}", relation_type="UNREGISTERED")
    reject(workspace, "companies", "relate", "invalid_entity_reference", company_id=company["id"],
           target="contacts:contact:0", relation_type="RELATED_TO")
    assert call(workspace, "companies", "relationships", company_id=company["id"]) == []


def test_returned_references_discovery_and_directed_interoperability(workspace):
    company = call(workspace, "companies", "create", name="Graph source")
    contact = call(workspace, "contacts", "create", name="Graph target")
    assert contact["entity_ref"] == f"contacts:contact:{contact['id']}"
    assert company["entity_ref"] == f"companies:company:{company['id']}"
    graph = Graph(workspace)
    source = graph.resolve(company["entity_ref"])["node_uid"]
    target = graph.resolve(contact["entity_ref"])["node_uid"]
    before = snapshot(workspace)
    discovery = call(workspace, "companies", "relationships", company_id=company["id"], detail="types")
    assert snapshot(workspace) == before
    types = {item["name"]: item for item in discovery["types"]}
    assert set(types) == {"RELATED_TO", "KNOWS", "TEACHES", "MENTORS", "PART_OF", "DEPENDS_ON",
                          "USES", "OWNS", "ASSIGNED_TO", "PURCHASED_FOR"}
    assert types["RELATED_TO"]["symmetric"] and not types["RELATED_TO"]["directed"]
    assert types["OWNS"]["directed"] and not types["OWNS"]["symmetric"]
    assert not {"EMPLOYS", "EMPLOYMENT", "WORKS_AT"} & types.keys()
    assert discovery["source_ref"] == company["entity_ref"]
    assert "No per-type entity restrictions" in discovery["target_constraint"]
    assert "company source -> target" in discovery["direction"]
    for label in ("employs", "employment", "works_at"):
        reject(workspace, "companies", "relate", "invalid_relationship_type",
               company_id=company["id"], target=contact["entity_ref"], relation_type=label)
    for label in ("EMPLOYS", "EMPLOYMENT", "WORKS_AT"):
        reject(workspace, "companies", "relate", "relationship_type_not_found",
               company_id=company["id"], target=contact["entity_ref"], relation_type=label)
    reject(workspace, "companies", "relate", "invalid_entity_reference",
           company_id=company["id"], target=f"contact:{contact['id']}", relation_type="RELATED_TO")
    assert snapshot(workspace) == before
    directed = call(workspace, "companies", "relate", company_id=company["id"],
                    target=contact["entity_ref"], relation_type="OWNS")
    assert directed["source_node_uid"] == source and directed["target_node_uid"] == target
    assert graph.relations(node=contact["entity_ref"])[0]["relationship_uid"] == directed["relationship_uid"]
    symmetric = call(workspace, "companies", "relate", company_id=company["id"],
                     target=target, relation_type="RELATED_TO")
    assert graph.relate(contact["entity_ref"], company["entity_ref"], "RELATED_TO") == symmetric
    assert call(workspace, "contacts", "search", name="Graph target")[0]["entity_ref"] == contact["entity_ref"]
    assert call(workspace, "contacts", "get", contact_id=contact["id"])["entity_ref"] == contact["entity_ref"]
    assert call(workspace, "companies", "search", name="Graph source")[0]["entity_ref"] == company["entity_ref"]
    assert call(workspace, "companies", "get", company_id=company["id"].upper())["entity_ref"] == company["entity_ref"]


def test_custom_type_discovery_and_contact_domain_labels(workspace):
    company = call(workspace, "companies", "create", name="Source")
    a = call(workspace, "contacts", "create", name="A")
    b = call(workspace, "contacts", "create", name="B")
    # Exercise the existing v1 registration contract without defining a new product type.
    cli(workspace, "graph", "types", "create", "TEST_LINK", "--description", "Disposable test link")
    before = snapshot(workspace)
    discovery = call(workspace, "companies", "relationships", company_id=company["id"], detail="types")
    assert snapshot(workspace) == before
    custom = next(item for item in discovery["types"] if item["name"] == "TEST_LINK")
    assert custom["directed"] and custom["description"] == "Disposable test link"
    call(workspace, "companies", "relate", company_id=company["id"], target=a["entity_ref"], relation_type=custom["name"])
    reject(workspace, "contacts", "relations_replace", "invalid_relation", contact_id=a["id"],
           target_ids=[b["id"]], relation_types=["custom domain label"])
    register_type(workspace, "custom_link", "custom domain label")
    relations = call(workspace, "contacts", "relations_replace", contact_id=a["id"],
                     target_ids=[b["id"]], relation_types=["custom domain label"])
    assert relations["relations"][0]["type"] == "custom_link"
    assert relations["entity_ref"] == a["entity_ref"]
    assert relations["relations"][0]["target_ref"] == b["entity_ref"]
    assert call(workspace, "contacts", "get", contact_id=b["id"])["relations"][0]["target_ref"] == a["entity_ref"]
    call(workspace, "contacts", "group_update", action="create", name="Refs")
    call(workspace, "contacts", "group_update", action="add", name="Refs", contact_id=a["id"])
    assert call(workspace, "contacts", "groups", name="Refs")["members"][0]["entity_ref"] == a["entity_ref"]
    assert call(workspace, "contacts", "overview", detail="recent")[0]["entity_ref"]
    assert cli(workspace, "graph", "check")["data"]["integrity"] == "ok"
