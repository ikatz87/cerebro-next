"""NG6.1.1 schema census and reusable Graph identities."""

from collections import Counter

import pytest

from cerebro.core.modules import install_new_workspace_module
from cerebro.module_sdk import Graph
from cerebro.native_tools import Effect, NativeToolEngine


def test_all_registered_schemas_publish_finite_choices_and_dynamic_discovery(tmp_path):
    engine = NativeToolEngine(tmp_path)
    tools = engine.list_tools()
    assert len(tools) == 95
    assert Counter(tool.group for tool in tools) == {
        "timeline": 9, "tasks": 10, "calendar": 7, "contacts": 12, "companies": 7, "notes": 4, "learning": 30, "projects": 16,
    }
    finite_names = {"action", "detail", "status", "source_kind", "actor_kind", "evidence_type",
                    "related_type", "project_type", "record_type", "types", "view", "sort",
                    "date_field", "visibility", "priority", "event_type", "kind", "group_by"}
    enum_count = 0
    for tool in tools:
        schema = tool.input_schema
        assert schema["additionalProperties"] is False
        assert set(schema["required"]) <= schema["properties"].keys()
        for name, parameter in schema["properties"].items():
            item = parameter.get("items", parameter)
            assert parameter["description"]
            if name in finite_names:
                assert item.get("enum"), (tool.name, name)
            if "enum" in item:
                enum_count += 1
                assert len(item["enum"]) == len(set(item["enum"]))
                if isinstance(item["type"], list) and "null" in item["type"]:
                    assert None in item["enum"]
            if parameter["type"] == "array":
                assert "items" in parameter
    assert enum_count == 57
    relate = engine.get_tool("cerebro_companies_relate")
    dynamic = relate.input_schema["properties"]["relation_type"]
    assert "enum" not in dynamic  # Custom registered v1 types must remain accepted.
    assert "detail=types" in dynamic["description"]
    assert "company -> active target" in relate.description
    assert engine.get_tool("cerebro_companies_relationships").input_schema["properties"]["detail"]["enum"] == [
        "relationships", "types",
    ]
    for tool_name, arguments in (
        ("cerebro_companies_relationships", {"company_id": "id", "detail": "invented"}),
        ("cerebro_projects_create", {"name": "A", "project_type": "invented"}),
        ("cerebro_projects_record_search", {"project_id": "id", "types": ["invented"]}),
    ):
        result = engine.execute(tool_name, arguments)
        assert result["error"]["code"] == "invalid_arguments"
        assert result["error"]["stage"] == "validation"
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("group,entity_type,create,get,search,update,payload,query", [
    ("notes", "note", "create", "get", "search", "update", {"title": "Refs", "content": "Reference text"}, {"query": "Refs"}),
    ("projects", "project", "create", "get", "search", "update", {"name": "Refs"}, {"query": "Refs"}),
    ("learning", "concept", "concept_create", "concept_get", "concept_search", "concept_update", {"name": "Refs"}, {"query": "Refs"}),
])
def test_graph_entity_references_in_create_get_search_update_and_context(
        tmp_path, monkeypatch, group, entity_type, create, get, search, update, payload, query):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    install_new_workspace_module(tmp_path, group)
    engine = NativeToolEngine(tmp_path, allowed_effects=(Effect.READ, Effect.WRITE))

    def call(operation, **arguments):
        result = engine.execute(f"cerebro_{group}_{operation}", arguments)
        assert result["status"] == "ok", result
        return result["data"]

    created = call(create, **payload)
    reference = created["entity_ref"]
    assert reference == f"{group}:{entity_type}:{created['id']}"
    identity = Graph(tmp_path).resolve(reference)["node_uid"]
    key = f"{entity_type}_id"
    assert call(get, **{key: created["id"]})["entity_ref"] == reference
    assert call(search, **query)["items"][0]["entity_ref"] == reference
    changes = {"title": "Updated"} if group == "notes" else {"description": "Updated"}
    assert call(update, **{key: created["id"]}, **changes)["entity_ref"] == reference
    assert Graph(tmp_path).resolve(reference)["node_uid"] == identity
    if group == "projects":
        assert call("context", project_id=created["id"])["project"]["entity_ref"] == reference
        assert call("overview", project_id=created["id"])["project"]["entity_ref"] == reference
        record = call("record_create", project_id=created["id"], record_type="finding", title="Refs", content="Text")
        assert "entity_ref" not in record  # Project records are not Graph entities.
    if group == "learning":
        assert call("concept_list")["items"][0]["entity_ref"] == reference
        assert call("concept_context", concept_id=created["id"])["concept"]["entity_ref"] == reference
        area = call("area_create", name="Refs")
        assert "entity_ref" not in area  # Only concepts implement the Graph adapter.
        verified = call("concept_verify", concept_id=created["id"], expected_revision=2, verifier="Tester")
        assert verified["entity_ref"] == reference
