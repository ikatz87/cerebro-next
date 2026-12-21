"""Recovery acknowledgment coverage for supported direct module service APIs."""

import json

import pytest

from cerebro.core import modules, profiles
from cerebro.mutation import mutation_scope
from cerebro.recovery_snapshots import generations
from cerebro.recovery_storage import RecoveryStorage


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    root = tmp_path / "workspace"
    root.mkdir(mode=0o700)
    profiles.register_profile(root)
    with mutation_scope(root):
        for name in modules._registrations():
            modules.install_module(root, name)
    return root


def reports(root):
    identity = profiles.require_registration(root)["profile_id"]
    return generations(identity, storage=RecoveryStorage())["valid"]


def test_every_module_service_acknowledgment_has_one_generation(workspace):
    from cerebro.modules.assets import service as assets
    from cerebro.modules.bills import service as bills
    from cerebro.modules.calendar import service as calendar
    from cerebro.modules.companies import service as companies
    from cerebro.modules import contacts
    from cerebro.modules.forge import service as forge
    from cerebro.modules.learning.concepts import create_concept
    from cerebro.modules.links import service as links
    from cerebro.modules.notes import service as notes
    from cerebro.modules.places import service as places
    from cerebro.modules.projects import service as projects
    from cerebro.modules.shopping import service as shopping
    from cerebro.modules.tasks import service as tasks
    from cerebro.modules.timeline import service as timeline
    from cerebro.modules.workflows import service as workflows

    operations = {
        "assets": lambda: assets.create_type(workspace, "Device"),
        "bills": lambda: bills.create_bill(workspace, "Rent", amount="100", currency="EUR", amount_kind="confirmed"),
        "calendar": lambda: calendar.create_event(workspace, title="Meeting", start_at="2026-12-04T12:00:00Z",
                                                   end_at="2026-12-04T13:00:00Z"),
        "companies": lambda: companies.create_company(workspace, name="Synthetic company"),
        "contacts": lambda: contacts.create_contact(workspace, "Synthetic contact"),
        "forge": lambda: forge.create(workspace, name="Recovery draft", description="Unapproved test draft",
                                      source="def run(inputs):\n    return {}\n", inputs={}, outputs={}),
        "learning": lambda: create_concept(workspace, "Recovery"),
        "links": lambda: links.create_link(workspace, url="https://example.test/", title="Example"),
        "notes": lambda: notes.create_note(workspace, title="Protected", content="Content"),
        "places": lambda: places.create_place(workspace, name="Synthetic place"),
        "projects": lambda: projects.create_project(workspace, name="Protected project"),
        "shopping": lambda: shopping.create_list(workspace, name="Groceries"),
        "tasks": lambda: tasks.create_task(workspace, title="Verify recovery"),
        "timeline": lambda: timeline.create(workspace, kind="timeline", title="Recovery history"),
        "workflows": lambda: workflows.create_trigger(workspace, name="Recovery trigger", fields={}),
    }
    assert operations.keys() == modules._registrations().keys()
    previous = {entry["manifest"]["generation_id"] for entry in reports(workspace)}
    for name, operation in operations.items():
        operation()
        current = reports(workspace)
        current_ids = {entry["manifest"]["generation_id"] for entry in current}
        # Retention can remove earlier generations without changing this write's acknowledgment.
        assert len(current_ids - previous) == 1, name
        assert all(entry["state"]["state"] == "synchronized" for entry in current), name
        previous = current_ids


def test_nested_direct_services_and_read_noop(workspace):
    from cerebro.modules.notes import service as notes, queries
    from cerebro.modules.tasks import service as tasks

    before = len(reports(workspace))
    with mutation_scope(workspace):
        note = notes.create_note(workspace, title="Nested", content="Content")
        tasks.create_task(workspace, title="Same logical operation")
    assert len(reports(workspace)) == before + 1
    queries.get_note(workspace, note["id"])
    notes.update_note(workspace, note["id"], title="Nested")
    assert len(reports(workspace)) == before + 1


def test_contacts_import_publishes_once_for_all_records(workspace, tmp_path):
    from cerebro.modules.contacts_transfer import import_contacts

    source = tmp_path / "contacts.json"
    source.write_text(json.dumps({"format_version": 1,
                                  "contacts": [{"name": f"Imported {index}"} for index in range(50)]}))
    before = len(reports(workspace))
    result = import_contacts(workspace, source)
    assert result["imported"] == 50
    assert len(reports(workspace)) == before + 1


def _native(root, name, arguments, *, effects=None):
    from cerebro.integrations.mcp_registry import production_registry
    from cerebro.native_tools import Effect, NativeToolEngine

    if effects is None:
        effects = (Effect.READ, Effect.WRITE)
    return NativeToolEngine(root, allowed_effects=effects, registry=production_registry()).execute(name, arguments)


def _mcp(root, name, arguments, *, writable=True, selected=("notes",)):
    import asyncio

    from mcp.types import CallToolRequestParams

    from cerebro.integrations.mcp_server import create_server

    async def call():
        server = create_server(root, modules=selected, allow_write=writable)
        async with asyncio.timeout(20):
            response = await server.get_request_handler("tools/call").handler(
                None, CallToolRequestParams(name=name, arguments=arguments))
        assert json.loads(response.content[0].text) == response.structured_content
        assert response.is_error is (response.structured_content["status"] != "ok")
        return response.structured_content

    return asyncio.run(call())


@pytest.mark.parametrize("transport", [_native, _mcp], ids=["native", "mcp"])
def test_transport_acknowledgment_and_authorization(workspace, transport):
    from cerebro.native_tools import Effect

    before = len(reports(workspace))
    denied = (transport(workspace, "cerebro_notes_create", {"title": "Denied", "content": "No write"},
                        effects=(Effect.READ,)) if transport is _native else
              transport(workspace, "cerebro_notes_create", {"title": "Denied", "content": "No write"},
                        writable=False))
    assert denied["status"] == "rejected"
    assert denied["error"]["code"] == "not_authorized"
    assert len(reports(workspace)) == before
    result = transport(workspace, "cerebro_notes_create", {"title": "Protected transport", "content": "Content"})
    assert result["status"] == "ok", result
    assert len(reports(workspace)) == before + 1
    read = transport(workspace, "cerebro_notes_get", {"note_id": result["data"]["id"]})
    assert read["status"] == "ok"
    assert read["data"]["title"] == "Protected transport"
    assert len(reports(workspace)) == before + 1
    if transport is _mcp:
        outside = transport(workspace, "cerebro_tasks_create", {"title": "Outside grant"})
        assert outside["error"]["code"] == "module_not_authorized"
        assert len(reports(workspace)) == before + 1


def test_cli_acknowledgment(workspace):
    from tests.test_timeline import cli

    before = len(reports(workspace))
    identity = profiles.require_registration(workspace)["profile_id"]
    result = cli(workspace, "notes", "create", "--title", "CLI protected", "--content", "Content")
    assert result["data"]["title"] == "CLI protected"
    assert len(reports(workspace)) == before + 1
    assert profiles.require_registration(workspace)["profile_id"] == identity
    cli(workspace, "notes", "get", result["data"]["id"])
    assert len(reports(workspace)) == before + 1


@pytest.mark.parametrize("transport", [_native, _mcp], ids=["native", "mcp"])
def test_transport_failure_after_commit_is_explicit_and_blocks_replay(workspace, monkeypatch, transport):
    import errno
    import sqlite3

    from cerebro import recovery_snapshots

    before = len(reports(workspace))

    def fail(*args, **kwargs):
        raise OSError(errno.ENOSPC, "Synthetic publication disk full")

    monkeypatch.setattr(recovery_snapshots, "_snapshot_locked", fail)
    result = transport(workspace, "cerebro_notes_create", {"title": "Committed once", "content": "Preserve"})
    assert result["status"] != "ok"
    assert result["error"]["code"] == "recovery_publication_failed", result
    assert "committed" in result["error"]["message"].lower()
    assert "repeat" in (result["error"]["message"] + result["error"]["recovery"]).lower()
    assert len(reports(workspace)) == before
    with sqlite3.connect(workspace / ".cerebro/notes/notes.sqlite3") as db:
        assert db.execute("SELECT title FROM notes").fetchall() == [("Committed once",)]
    blocked = transport(workspace, "cerebro_notes_create", {"title": "Must not run", "content": "Blocked"})
    assert blocked["error"]["code"] == "recovery_pending", blocked
    with sqlite3.connect(workspace / ".cerebro/notes/notes.sqlite3") as db:
        assert db.execute("SELECT count(*) FROM notes").fetchone()[0] == 1


def test_partial_graph_commit_is_preserved_and_reported(workspace, monkeypatch, tmp_path):
    import sqlite3

    from cerebro.modules.notes import service as notes
    from cerebro import workspace_recovery

    def fail(*args, **kwargs):
        raise profiles.ProfileError("Synthetic Graph failure", "injected_graph_failure")

    monkeypatch.setattr(notes.Graph, "sync", fail)
    before = len(reports(workspace))
    with pytest.raises(profiles.ProfileError) as caught:
        notes.create_note(workspace, title="Partial", content="Retain pending outbox")
    assert caught.value.code == "graph_sync_pending"
    assert caught.value.details["committed"] is True
    after = reports(workspace)
    assert len(after) == before + 1
    pending = [record for record in after if record["state"]["state"] == "recoverable_pending"]
    assert len(pending) == 1
    directory = tmp_path / "extract"
    directory.mkdir(mode=0o700)
    generation = RecoveryStorage().root / pending[0]["manifest"]["workspace_id"] / "generations" / pending[0]["manifest"]["generation_id"]
    copied = workspace_recovery._stage_backup(generation, directory)[0]
    with sqlite3.connect(copied / ".cerebro/notes/notes.sqlite3") as db:
        assert db.execute("SELECT title FROM notes").fetchone()[0] == "Partial"
        assert db.execute("SELECT count(*) FROM graph_outbox").fetchone()[0] == 1


def test_passive_inspection_does_not_open_recovery_workspace(workspace, tmp_path, monkeypatch):
    from cerebro.core.graph.storage import read_status
    from cerebro.modules.contacts import list_contacts
    from cerebro.modules.notes import queries

    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "unused-state"))
    assert any(item["name"] == "notes" and item["status"] == "installed"
               for item in modules.list_modules(workspace))
    assert read_status(workspace)["integrity"] == "ok"
    assert queries.list_notes(workspace)["items"] == []
    assert list_contacts(workspace) == []
    assert not (tmp_path / "unused-state").exists()


def test_read_operation_with_internal_persistent_sync_is_protected(workspace):
    import sqlite3

    from cerebro.application.operations import Effect, Operation, WorkspaceContext, execute
    from cerebro.modules.graph_adapters import sync_workspace
    from cerebro.modules.notes.service import create_note

    create_note(workspace, title="Synchronization", content="Content")
    # Inject a committed source/outbox state as if delivery was interrupted.
    with sqlite3.connect(workspace / ".cerebro/notes/notes.sqlite3") as db:
        db.execute("UPDATE notes SET updated_at='2026-12-05T12:00:00Z'")
    before = len(reports(workspace))
    operation = Operation("recovery_sync_read", "Read that synchronizes persistent state.", "notes", Effect.READ,
                          sync_workspace)
    context = WorkspaceContext(workspace, frozenset((Effect.READ,)))
    result = execute(context, operation, {})
    assert result["status"] == "ok", result
    assert len(reports(workspace)) == before + 1
    assert all(entry["state"]["state"] == "synchronized" for entry in reports(workspace))
    result = execute(context, operation, {})
    assert result["status"] == "ok", result
    assert len(reports(workspace)) == before + 1


def test_module_lifecycle_and_retained_database(workspace):
    from cerebro.modules.contacts import create_contact, list_contacts

    identity = profiles.require_registration(workspace)["profile_id"]
    contact = create_contact(workspace, "Retained person")
    before = len(reports(workspace))
    with mutation_scope(workspace):
        for name in modules._registrations():
            modules.set_module_enabled(workspace, name, False)
    assert len(reports(workspace)) == before + 1
    with mutation_scope(workspace):
        for name in modules._registrations():
            modules.set_module_enabled(workspace, name, True)
    assert len(reports(workspace)) == before + 2
    data = (workspace / ".cerebro/contacts/contacts.sqlite3").read_bytes()
    plan = modules.build_module_plan(workspace, "contacts")
    assert len(reports(workspace)) == before + 2
    modules.execute_module_plan(workspace, "contacts", plan)
    assert len(reports(workspace)) == before + 3
    assert (workspace / ".cerebro/contacts/contacts.sqlite3").read_bytes() == data
    modules.install_module(workspace, "contacts")
    assert len(reports(workspace)) == before + 4
    assert list_contacts(workspace) == [contact]
    assert profiles.require_registration(workspace)["profile_id"] == identity


def test_concurrent_cli_and_real_mcp_stdio_clients(workspace):
    import asyncio
    import os
    from pathlib import Path
    import sqlite3
    import sys

    from mcp import Client
    from mcp.client.stdio import StdioServerParameters

    project = Path(__file__).resolve().parents[1]
    server_code = ("from pathlib import Path; import sys; "
                   "from cerebro.integrations.mcp_server import serve; "
                   "serve(Path(sys.argv[1]), ['serve', '--module', 'notes', '--allow-write'])")
    before = len(reports(workspace))
    # Both children must resolve the same Recovery catalog as the test process.
    env = {key: os.environ[key] for key in ("HOME", "XDG_STATE_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME")}
    env.update(PYTHONPATH=str(project), PYTHONDONTWRITEBYTECODE="1")

    async def exercise():
        parameters = StdioServerParameters(
            command=sys.executable, args=["-c", server_code, str(workspace)], cwd=str(workspace), env=env)
        async with asyncio.timeout(30):
            async with Client(parameters, mode="legacy", read_timeout_seconds=20) as client:
                mcp_call = asyncio.create_task(client.call_tool("cerebro_notes_create", {
                    "title": "MCP concurrent", "content": "Concurrent content"}))
                process = await asyncio.create_subprocess_exec(
                    sys.executable, "-m", "cerebro", "notes", "--directory", str(workspace),
                    "create", "--title", "CLI concurrent", "--content", "Concurrent content",
                    cwd=workspace, env=env,
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
                mcp_response, (stdout, stderr) = await asyncio.gather(mcp_call, process.communicate())
                mcp_result = mcp_response.structured_content
                wire = stdout if process.returncode == 0 else stderr
                cli_result = json.loads(wire.decode().splitlines()[-1])
                successful = int(mcp_result["status"] == "ok") + int(process.returncode == 0)
                assert successful >= 1, (mcp_result, cli_result)
                if mcp_result["status"] != "ok":
                    assert mcp_result["error"]["code"] in {"workspace_busy", "recovery_busy"}, mcp_result
                if process.returncode:
                    assert cli_result["code"] in {"workspace_busy", "recovery_busy"}, cli_result
                else:
                    assert cli_result["status"] == "success", cli_result
                    assert cli_result["data"]["title"] == "CLI concurrent", cli_result
                if mcp_result["status"] == "ok":
                    assert mcp_result["data"]["title"] == "MCP concurrent", mcp_result
                    read = await client.call_tool("cerebro_notes_get", {"note_id": mcp_result["data"]["id"]})
                    assert read.structured_content["status"] == "ok"
                return successful

    successful = asyncio.run(exercise())
    assert len(reports(workspace)) == before + successful
    with sqlite3.connect(workspace / ".cerebro/notes/notes.sqlite3") as db:
        assert db.execute("SELECT count(*) FROM notes").fetchone()[0] == successful
    identity = profiles.require_registration(workspace)["profile_id"]
    with RecoveryStorage().workspace(identity) as catalog:
        assert catalog.pending() is None
