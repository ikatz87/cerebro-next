#!/usr/bin/env python3
"""Verify A3 through an installed launcher with disposable HOME/XDG/workspaces.

Run with the installed candidate interpreter outside the checkout. Only the
disposable Notes fixture uses the runtime's module API. No source Cerebro
imports, live services, personal profiles or network access are used.
"""

import argparse
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import AsyncExitStack
import json
import os
from pathlib import Path
import subprocess
import tempfile
from unittest.mock import patch


def _set_fixture_notes(scratch, env, profile_id, binding, enabled):
    """Prepare only the First workspace created by this run, never a caller-selected path."""
    first = scratch / "First"
    if (first.resolve(strict=True) != first or binding["workspace_path"] != str(first)
            or binding["workspace_uuid"] != profile_id):
        raise RuntimeError("Notes fixture does not match the newly created workspace.")

    # Synchronous, before the concurrent writers. Use the launcher's private
    # registry and Recovery storage for the entire protected mutation.
    with patch.dict(os.environ, env, clear=True):
        from cerebro.core import modules, profiles
        from cerebro.mutation import mutation_scope

        if profiles.require_registration(first)["profile_id"] != profile_id:
            raise RuntimeError("Notes fixture registration changed.")
        with mutation_scope(first) as scope:
            if scope.identity != profile_id:
                raise RuntimeError("Notes fixture identity changed.")
            was_enabled = not modules.module_is_disabled(first, "notes")
            if was_enabled == enabled:
                raise RuntimeError("Unexpected initial Notes availability.")
            modules.set_module_enabled(first, "notes", enabled)
            if modules.module_is_disabled(first, "notes") == enabled:
                raise RuntimeError("Notes availability did not change.")


def result(response):
    if len(response.content) != 1 or json.loads(response.content[0].text) != response.structured_content:
        raise RuntimeError("Inconsistent MCP response.")
    return response.structured_content


async def _check_notes_availability(client, note_id, set_enabled):
    async def tools():
        return {tool.name for tool in (await client.list_tools()).tools}

    async def get_note():
        return result(await client.call_tool("cerebro_notes_get", {"note_id": note_id}))

    before = await tools()
    if not {"cerebro_notes_get", "cerebro_notes_create"} <= before:
        raise RuntimeError("Expected Notes tools are missing before disable.")
    set_enabled(False)
    if await tools() != {"cerebro_capabilities", "cerebro_search", "cerebro_entity_get", "cerebro_graph_context"}:
        raise RuntimeError("Unexpected tool discovery with Notes disabled.")
    denied = await get_note()
    if denied["status"] != "rejected" or denied["error"]["code"] != "module_not_authorized":
        raise RuntimeError("Disabled Notes call was not rejected as required.")

    set_enabled(True)
    if await tools() != before:
        raise RuntimeError("Re-enabling Notes changed the granted tools.")
    restored = await get_note()
    if restored["status"] != "ok" or restored["data"]["id"] != note_id:
        raise RuntimeError("Original Notes access was not restored.")
    denied = result(await client.call_tool("cerebro_tasks_search"))
    if denied["status"] != "rejected" or denied["error"]["code"] != "module_not_authorized":
        raise RuntimeError("Tasks must remain outside the binding grant.")


def verify(launcher):
    from mcp import Client
    from mcp.client.stdio import StdioServerParameters

    checks = []
    with tempfile.TemporaryDirectory(prefix="cerebro-a3-") as scratch:
        root = Path(scratch)
        env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
        for key in ("HOME", "XDG_CONFIG_HOME", "XDG_STATE_HOME", "XDG_DATA_HOME"):
            directory = root / key.lower()
            directory.mkdir(mode=0o700)
            env[key] = str(directory)
        for key in ("PYTHONPATH", "HERMES_HOME", "HERMES_SKILLS_DIR"):
            env.pop(key, None)

        def cli(*args, success=True):
            result = subprocess.run([str(launcher), *map(str, args)], env=env, cwd=root,
                                    text=True, capture_output=True, timeout=45)
            assert (result.returncode == 0) == success, (args, result.stdout, result.stderr)
            return json.loads(result.stdout)

        def create(name):
            path = root / name
            created = cli("workspace", "create", name, "--directory", path, "--yes", "--json")["workspace"]
            if created["root"] != str(path):
                raise RuntimeError("Unexpected workspace creation path.")
            return path, created["profile_id"]

        (first, first_id), (second, _) = create("First"), create("Second")
        checks.append("one installation, two independently initialized workspaces")

        def grant(path, client, *extra, success=True):
            return cli("mcp", "binding", "create", "--directory", path, "--client-profile", client,
                       "--module", "notes", *extra, success=success)

        denied = grant(first, "one", success=False)
        assert denied["code"] == "confirmation_required"
        a = grant(first, "one", "--yes", "--allow-write")["data"]
        b = grant(second, "two", "--yes", "--allow-write")["data"]
        assert a["installation"] == b["installation"] and a["workspace_uuid"] != b["workspace_uuid"]
        assert grant(first, "reader", "--yes", success=False)["code"] == "sharing_authorization_required"
        reader = grant(first, "reader", "--yes", "--share")["data"]
        checks.append("explicit consent, persistent identities, explicit sharing")

        def config(binding):
            data = cli("mcp", "config", "--binding", binding["id"])["data"]
            entry = next(iter(data["mcpServers"].values()))
            entry["env"] = {**entry["env"], "XDG_STATE_HOME": env["XDG_STATE_HOME"]}
            return entry

        configurations = [config(binding) for binding in (a, b, reader)]
        cli("workspace", "activate", "Second", "--json")

        def set_notes_enabled(enabled):
            _set_fixture_notes(root, env, first_id, a, enabled)

        async def exercise():
            async with asyncio.timeout(90):
                async with AsyncExitStack() as stack:
                    clients = []
                    for entry in configurations:
                        clients.append(await stack.enter_async_context(Client(
                            StdioServerParameters(**entry, cwd=str(second)), read_timeout_seconds=10)))
                    one, two, read = clients
                    assert "cerebro_notes_create" in {t.name for t in (await one.list_tools()).tools}
                    assert "cerebro_notes_create" not in {t.name for t in (await read.list_tools()).tools}
                    note_a = result(await one.call_tool("cerebro_notes_create", {"title": "First only", "content": "A"}))
                    note_b = result(await two.call_tool("cerebro_notes_create", {"title": "Second only", "content": "B"}))
                    assert note_a["status"] == note_b["status"] == "ok"
                    assert result(await read.call_tool("cerebro_notes_get", {"note_id": note_a["data"]["id"]}))["status"] == "ok"
                    assert result(await one.call_tool("cerebro_notes_get", {"note_id": note_b["data"]["id"]}))["status"] == "rejected"
                    assert result(await read.call_tool("cerebro_notes_create", {"title": "Denied", "content": "No"}))["error"]["code"] == "not_authorized"
                    assert result(await one.call_tool("cerebro_tasks_search"))["error"]["code"] == "module_not_authorized"
                    assert result(await one.call_tool("cerebro_notes_search", {"query": "First", "workspace": str(second)}))["error"]["code"] == "invalid_arguments"
                    cli("workspace", "activate", "First", "--json")
                    assert result(await two.call_tool("cerebro_notes_search", {"query": "Second"}))["data"]["matching_count"] == 1
                    checks.append("actual generic stdio startup, workspace/CWD/activation isolation, read/write and module grants")
                    await _check_notes_availability(one, note_a["data"]["id"], set_notes_enabled)
                    checks.append("disabled modules hidden and rejected; enable preserves fixed grants")

                    def cli_writes():
                        for index in range(6):
                            cli("-d", first, "notes", "create", "--title", f"CLI {index}", "--content", "Synthetic", "--json")

                    with ThreadPoolExecutor(1) as pool:
                        pending = pool.submit(cli_writes)
                        for index in range(6):
                            assert result(await one.call_tool("cerebro_notes_create", {"title": f"MCP {index}", "content": "Synthetic"}))["status"] == "ok"
                        pending.result(timeout=45)
                    assert result(await one.call_tool("cerebro_notes_search", {"query": "Synthetic"}))["data"]["matching_count"] == 12
                    checks.append("safe concurrent installed CLI and MCP writes without lost data")
                    cli("mcp", "binding", "update", a["id"], "--directory", first, "--client-profile", "one",
                        "--module", "notes", "--yes", "--share")
                    assert result(await one.call_tool("cerebro_notes_search", {"query": "First"}))["error"]["code"] == "binding_invalid"
                    cli("mcp", "binding", "revoke", reader["id"], "--yes")
                    assert result(await read.call_tool("cerebro_notes_search", {"query": "First"}))["error"]["code"] == "binding_invalid"
                    checks.append("live revision and revocation invalidate subsequent operations")
                # A new process sees the reduced persistent grant after restart.
                async with Client(StdioServerParameters(**config(a), cwd=str(second))) as restarted:
                    assert "cerebro_notes_create" not in {t.name for t in (await restarted.list_tools()).tools}
                    assert result(await restarted.call_tool("cerebro_notes_search", {"query": "First"}))["status"] == "ok"
                checks.append("restart retains explicit reduced grants")
        asyncio.run(exercise())
        bad = subprocess.run([str(launcher), "mcp", "serve", "--binding", a["id"], "--allow-write"],
                             env=env, cwd=root, capture_output=True, text=True, timeout=15)
        assert bad.returncode != 0 and not bad.stdout and "exceeds" in bad.stderr
        moved = root / "Moved"
        first.rename(moved)
        cli("mcp", "config", "--binding", a["id"], success=False)
        first.symlink_to(second, target_is_directory=True)
        cli("mcp", "config", "--binding", a["id"], success=False)
        checks.append("transport cannot expand grants; missing/replaced paths fail without fallback")
        return {"status": "ok", "checks": checks, "launcher": str(launcher)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--launcher", required=True, type=Path)
    options = parser.parse_args()
    print(json.dumps(verify(options.launcher.absolute()), indent=2))


if __name__ == "__main__":
    main()
