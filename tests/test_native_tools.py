"""Exercise the native Notes path against real disposable workspaces."""

import builtins
import json
import os
from pathlib import Path
import sqlite3
import subprocess
from uuid import UUID, uuid4

import pytest

from cerebro.application.operations import Operation
from cerebro.core.modules import install_new_workspace_module
from cerebro.module_sdk import Graph, ModuleError
from cerebro.modules.notes import service, storage
from cerebro.native_tools import Effect, NativeToolEngine, ToolRegistry


CREATE = "cerebro_notes_create"
GET = "cerebro_notes_get"
SEARCH = "cerebro_notes_search"
UPDATE = "cerebro_notes_update"
ALL_EFFECTS = (Effect.READ, Effect.WRITE)


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    install_new_workspace_module(tmp_path, "notes")
    return tmp_path


def engine_for(root):
    return NativeToolEngine(root, allowed_effects=ALL_EFFECTS)


def snapshot(root):
    return {path.relative_to(root): (path.stat().st_mtime_ns, path.read_bytes() if path.is_file() else None)
            for path in root.rglob("*")}


def assert_error(result, status, code, stage):
    assert result["status"] == status
    assert result["error"]["code"] == code
    assert result["error"]["stage"] == stage
    assert json.loads(json.dumps(result, allow_nan=False)) == result


def test_registry_and_function_definitions(tmp_path):
    engine = NativeToolEngine(tmp_path)
    definitions = engine.list_tools(group="notes")
    assert [tool.name for tool in definitions] == [CREATE, GET, SEARCH, UPDATE]
    assert [tool.effect for tool in definitions] == [Effect.WRITE, Effect.READ, Effect.READ, Effect.WRITE]
    assert engine.list_tools(group="other") == ()
    assert engine.get_tool("unregistered") is None
    assert engine.get_tool(GET) == definitions[1]
    assert NativeToolEngine(tmp_path).list_tools(group="notes") == definitions
    for tool in definitions:
        definition = tool.as_function_tool()
        assert definition == {"type": "function", "function": {
            "name": tool.name, "description": tool.description, "parameters": tool.input_schema,
        }}
        json.dumps(definition, allow_nan=False)
        schema = tool.input_schema
        assert schema["type"] == "object"
        assert schema["additionalProperties"] is False
        assert "workspace" not in schema["properties"]
    assert definitions[0].input_schema["required"] == ["title", "content"]
    assert definitions[2].input_schema["properties"]["limit"]["maximum"] == 100
    update = definitions[3].input_schema
    assert update["required"] == ["note_id"]
    assert update["minProperties"] == 2
    assert update["properties"]["tags"]["type"] == ["array", "null"]
    assert update["properties"]["tags"]["items"]["type"] == "string"
    assert update["properties"]["pinned"]["type"] == "boolean"
    definition["function"]["parameters"]["properties"].clear()
    assert engine.get_tool(UPDATE).input_schema == update
    assert not snapshot(tmp_path)


def test_duplicate_and_reverse_registration_order():
    registry = ToolRegistry()

    def handler(root):
        return {}

    for name, group in [("z_tool", "second"), ("a_tool", "first")]:
        registry.register(Operation(name, "A test operation.", group, Effect.READ, handler))
    with pytest.raises(ValueError, match="Duplicate operation"):
        registry.register(Operation("a_tool", "Duplicate.", "other", Effect.WRITE, handler))
    assert [tool.name for tool in registry.list_tools()] == ["a_tool", "z_tool"]
    assert [tool.name for tool in registry.list_tools(group="second")] == ["z_tool"]
    assert registry.get("a_tool").handler is handler


@pytest.mark.parametrize(("name", "arguments"), [
    (CREATE, None), (CREATE, ["title", "content"]), (CREATE, {"title": "Only title"}),
    (CREATE, {"title": "Title", "content": "Body", "workspace": "/private"}),
    (CREATE, {"title": "Title", "content": "Body", "pinned": 1}),
    (CREATE, {"title": "x" * 201, "content": "Body"}),
    (CREATE, {"title": "Title", "content": "Body", "tags": [None]}),
    (GET, {"note_id": 22}), (SEARCH, {"query": "term", "limit": True}),
    (SEARCH, {"query": "term", "limit": 101}), (SEARCH, {"query": "term", "offset": -1}),
    (SEARCH, {"query": "term", "limit": 1.5}), (SEARCH, {"query": "term", "limit": float("nan")}),
    (UPDATE, {"note_id": str(uuid4())}),
    (UPDATE, {"note_id": str(uuid4()), "title": None}),
    (UPDATE, {"note_id": str(uuid4()), "content": None}),
    (UPDATE, {"note_id": str(uuid4()), "pinned": None}),
])
def test_schema_rejects_invalid_arguments_before_workspace_access(tmp_path, name, arguments):
    result = engine_for(tmp_path).execute(name, arguments)
    assert_error(result, "rejected", "invalid_arguments", "validation")
    assert not snapshot(tmp_path)
    assert "/private" not in json.dumps(result)


@pytest.mark.parametrize("name", ["cerebro_notes_delete", "private/path", None, []])
def test_unknown_tool_is_structured(tmp_path, name):
    assert_error(engine_for(tmp_path).execute(name, {}), "rejected", "unknown_tool", "lookup")


def test_authorization_denies_before_any_workspace_or_handler_access(tmp_path):
    default = NativeToolEngine(tmp_path)
    reader = NativeToolEngine(tmp_path, allowed_effects=(Effect.READ,))
    writer = NativeToolEngine(tmp_path, allowed_effects=(Effect.WRITE,))
    assert_error(default.execute(GET, {"note_id": str(uuid4())}), "rejected", "not_authorized", "authorization")
    assert_error(reader.execute(CREATE, {"title": "Title", "content": "Body"}),
                 "rejected", "not_authorized", "authorization")
    assert_error(writer.execute(SEARCH, {"query": "Title"}), "rejected", "not_authorized", "authorization")
    assert not snapshot(tmp_path)


@pytest.mark.parametrize("path", ["", " \t"])
def test_empty_workspace_configuration_is_rejected(path):
    with pytest.raises(ValueError, match="explicit workspace"):
        NativeToolEngine(path)


def test_bound_workspace_ignores_cwd_and_has_separate_records(workspace, monkeypatch):
    other = workspace / "other"
    other.mkdir(mode=0o700)
    install_new_workspace_module(other, "notes")
    monkeypatch.chdir(workspace.parent)
    first = engine_for(Path(workspace.name))
    monkeypatch.chdir(other)
    note = first.execute(CREATE, {"title": "Isolated", "content": "Only in the first workspace"})["data"]
    second = engine_for(other)
    assert_error(second.execute(GET, {"note_id": note["id"]}), "rejected", "note_not_found", "execution")
    assert second.execute(SEARCH, {"query": "Isolated"})["data"]["items"] == []
    assert first.execute(GET, {"note_id": note["id"]})["data"]["id"] == note["id"]
    link = other / "link"
    link.symlink_to(workspace, target_is_directory=True)
    result = engine_for(link).execute(SEARCH, {"query": "Isolated"})
    assert_error(result, "rejected", "unsafe_path", "execution")
    assert str(workspace) not in json.dumps(result)


def test_notes_lifecycle_with_stable_graph_identity(workspace):
    engine = engine_for(workspace)
    created = engine.execute(CREATE, {
        "title": "Čačak", "content": "First line\nLiteral 100%_", "category": "Travel", "tags": ["PLAN"], "pinned": True,
    })
    assert created["status"] == "ok"
    note = created["data"]
    assert UUID(note["id"]).version == 4
    ref = f"notes:note:{note['id']}"
    node_uid = Graph(workspace).resolve(ref)["node_uid"]
    reader = NativeToolEngine(workspace, allowed_effects=(Effect.READ,))
    search = reader.execute(SEARCH, {"query": "literal 100%_", "limit": 1.0})
    assert search["status"] == "ok" and search["data"]["matching_count"] == 1
    assert search["data"]["items"][0]["id"] == note["id"]
    assert type(search["data"]["limit"]) is int
    record = reader.execute(GET, {"note_id": note["id"].upper()})["data"]
    assert record["content"] == "First line\nLiteral 100%_"
    assert record["tags"] == ["plan"]
    updated = engine.execute(UPDATE, {"note_id": note["id"], "category": None, "tags": None, "pinned": False})
    assert updated["status"] == "ok" and updated["data"]["changed"] is True
    after = engine_for(workspace).execute(GET, {"note_id": note["id"]})["data"]
    assert after == {**record, "category": None, "tags": [], "pinned": False,
                     "updated_at": updated["data"]["updated_at"]}
    assert after["updated_at"] > record["updated_at"]
    unchanged = engine.execute(UPDATE, {"note_id": note["id"], "tags": []})
    assert unchanged["status"] == "ok" and unchanged["data"]["changed"] is False
    assert Graph(workspace).resolve(ref)["node_uid"] == node_uid


def test_reads_do_not_initialize_or_repair_storage(workspace):
    unregistered = workspace / "unregistered"
    unregistered.mkdir(mode=0o700)
    assert_error(engine_for(unregistered).execute(SEARCH, {"query": "Test"}),
                 "rejected", "workspace_not_registered", "execution")
    assert not snapshot(unregistered)
    engine = engine_for(workspace)
    note = engine.execute(CREATE, {"title": "Test", "content": "Data"})["data"]
    graph = workspace / ".cerebro/graph.sqlite3"
    graph.rename(workspace / "retained-graph.sqlite3")
    before = snapshot(workspace)
    assert engine.execute(GET, {"note_id": note["id"]})["status"] == "ok"
    assert engine.execute(SEARCH, {"query": "Test"})["status"] == "ok"
    assert snapshot(workspace) == before
    source = workspace / ".cerebro/notes" / storage.FILENAME
    with sqlite3.connect(source) as db:
        db.execute("PRAGMA user_version=2")
    before = snapshot(workspace)
    assert_error(engine.execute(GET, {"note_id": note["id"]}), "rejected", "notes_schema_unsupported", "execution")
    assert snapshot(workspace) == before


def test_domain_validation_and_trash_visibility(workspace):
    engine = engine_for(workspace)
    assert_error(engine.execute(GET, {"note_id": "not-a-uuid"}), "rejected", "invalid_uuid", "validation")
    assert_error(engine.execute(CREATE, {"title": "  ", "content": "Body"}),
                 "rejected", "invalid_arguments", "validation")
    note = engine.execute(CREATE, {"title": "Trash candidate", "content": "Body"})["data"]
    service.delete_note(workspace, note["id"])
    assert_error(engine.execute(GET, {"note_id": note["id"]}), "rejected", "note_deleted", "execution")
    assert_error(engine.execute(UPDATE, {"note_id": note["id"], "title": "New"}),
                 "rejected", "note_deleted", "execution")
    assert engine.execute(SEARCH, {"query": "Trash candidate"})["data"]["items"] == []


def test_invalid_installed_receipt_rejects_without_writing(workspace):
    path = workspace / ".cerebro/modules/notes/module.json"
    receipt = json.loads(path.read_bytes())
    receipt["skills_dir"] = str(workspace.parent / "outside-private-workspace")
    path.write_text(json.dumps(receipt), encoding="utf-8")
    before = snapshot(workspace)
    engine = engine_for(workspace)
    assert_error(engine.execute(SEARCH, {"query": "Test"}), "rejected", "invalid_skills_path", "execution")
    assert_error(engine.execute(CREATE, {"title": "Test", "content": "Body"}),
                 "rejected", "invalid_skills_path", "execution")
    assert snapshot(workspace) == before


def test_committed_graph_pending_never_retries_write(workspace, monkeypatch):
    attempts = []

    def fail_sync(self, module):
        attempts.append(module)
        raise OSError(f"Private Graph failure at {workspace}")

    with monkeypatch.context() as patch:
        patch.setattr(Graph, "sync", fail_sync)
        engine = engine_for(workspace)
        created = engine.execute(CREATE, {"title": "Pending", "content": "Original"})
        assert_error(created, "committed_pending_sync", "graph_sync_pending", "execution")
        note_id = created["data"]["id"]
        assert created["data"]["entity_ref"] == f"notes:note:{note_id}"
        updated = engine.execute(UPDATE, {"note_id": note_id, "content": "Changed"})
        assert_error(updated, "committed_pending_sync", "graph_sync_pending", "execution")
        assert updated["data"]["id"] == note_id and updated["data"]["changed"]
        assert str(workspace) not in json.dumps([created, updated])
        before = snapshot(workspace)
        assert engine.execute(GET, {"note_id": note_id})["data"]["content"] == "Changed"
        assert engine.execute(SEARCH, {"query": "Pending"})["data"]["matching_count"] == 1
        assert snapshot(workspace) == before
    assert attempts == ["notes", "notes"]
    assert Graph(workspace).sync("notes")["acknowledged"] == 1
    assert Graph(workspace).resolve(f"notes:note:{note_id}")["node_uid"]


def test_internal_read_failure_and_ambiguous_write_are_sanitized(workspace, monkeypatch):
    create_note = service.create_note
    attempts = []

    def lose_write_response(root, **fields):
        attempts.append(create_note(root, **fields)["id"])
        raise ModuleError(f"Private failure at {workspace}", "notes_database_error", details={"path": str(workspace)})

    monkeypatch.setattr(service, "create_note", lose_write_response)
    engine = engine_for(workspace)
    result = engine.execute(CREATE, {"title": "One write", "content": "Body"})
    assert_error(result, "commit_unknown", "notes_database_error", "execution")
    assert len(attempts) == 1 and engine.execute(GET, {"note_id": attempts[0]})["status"] == "ok"
    assert str(workspace) not in json.dumps(result)

    def fail_connect(*_, **__):
        raise RuntimeError(f"Private failure at {workspace}")

    monkeypatch.setattr(storage.sqlite3, "connect", fail_connect)
    result = engine.execute(GET, {"note_id": attempts[0]})
    assert_error(result, "internal_error", "internal_error", "execution")
    assert str(workspace) not in json.dumps(result)


def test_tools_execute_without_cli_or_child_processes(workspace, monkeypatch):
    real_import = builtins.__import__
    blocked = []

    def reject_child_process(*_, **__):
        blocked.append("child process")
        raise AssertionError("Native tools must not launch a process")

    def check_import(name, globals=None, locals=None, fromlist=(), level=0):
        if (name in {"typer", "cerebro.core.main_router", "cerebro.modules.notes.cli"}
                or "main_router" in (fromlist or ()) or "cli" in (fromlist or ())):
            blocked.append(name)
            raise AssertionError("Native tools must not import the CLI")
        return real_import(name, globals, locals, fromlist, level)

    with monkeypatch.context() as patch:
        patch.setattr(subprocess, "Popen", reject_child_process)
        patch.setattr(os, "system", reject_child_process)
        patch.setattr(builtins, "__import__", check_import)
        engine = engine_for(workspace)
        created = engine.execute(CREATE, {"title": "Native", "content": "Direct"})
        assert created["status"] == "ok"
        note_id = created["data"]["id"]
        assert engine.execute(GET, {"note_id": note_id})["status"] == "ok"
        assert engine.execute(SEARCH, {"query": "Native"})["status"] == "ok"
        assert engine.execute(UPDATE, {"note_id": note_id, "content": "Updated"})["status"] == "ok"
    assert not blocked
