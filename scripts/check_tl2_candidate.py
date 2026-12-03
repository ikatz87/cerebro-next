#!/usr/bin/env python3
"""Exercise TL-2 using an installed candidate interpreter and disposable data.

Usage: INSTALLED_PYTHON -I -B check_tl2_candidate.py --launcher INSTALLED_LAUNCHER
The worker uses installed imports only. No sealed candidate files are modified.
"""

import argparse
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def worker(root, interruption):
    from cerebro.module_sdk import Graph
    from cerebro.modules import contacts
    from cerebro.core import operation_requests
    from cerebro.native_tools import Effect, NativeToolEngine

    arguments = json.load(sys.stdin)
    if interruption == "domain_committed":
        original = contacts.create_contact
        def create(*args, **kwargs):
            original(*args, **kwargs)
            os._exit(73)
        contacts.create_contact = create
    elif interruption == "domain_uncommitted":
        operation_requests.finish = lambda *args: os._exit(73)
    elif interruption in {"graph_before", "graph_after"}:
        original = Graph.relate
        def relate(*args, **kwargs):
            if interruption == "graph_after":
                original(*args, **kwargs)
            os._exit(73)
        Graph.relate = relate
    result = NativeToolEngine(root, allowed_effects=(Effect.READ, Effect.WRITE)).execute(
        "cerebro_context_contacts", arguments)
    print(json.dumps(result))


def verify(launcher):
    from mcp import Client
    from mcp.client.stdio import StdioServerParameters

    checks = []
    with tempfile.TemporaryDirectory(prefix="cerebro-tl2-installed-") as temporary:
        root = Path(temporary)
        env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
        for key in ("HOME", "XDG_CONFIG_HOME", "XDG_STATE_HOME", "XDG_DATA_HOME"):
            directory = root / key.lower()
            directory.mkdir(mode=0o700)
            env[key] = str(directory)
        for key in ("PYTHONPATH", "HERMES_HOME", "HERMES_SKILLS_DIR"):
            env.pop(key, None)

        def cli(*arguments, success=True):
            output_options = [] if arguments[0] == "mcp" else ["--json"]
            result = subprocess.run([str(launcher), *map(str, arguments), *output_options], cwd=root,
                                    env=env, capture_output=True, text=True, timeout=45)
            assert (result.returncode == 0) == success, (arguments, result.stdout, result.stderr)
            return json.loads(result.stdout if result.returncode == 0 else result.stderr)

        workspaces = [root / name for name in ("First", "Second")]
        contexts = []
        for path in workspaces:
            cli("workspace", "create", path.name, "--directory", path, "--yes")
            cli("-d", path, "modules", "install", "timeline", "--yes")
            contexts.append(cli("-d", path, "timeline", "create", "Historical context")["data"])
        first, second = workspaces
        owner = contexts[0]
        base = {"context_ref": owner["entity_ref"], "mode": "find_or_create", "name": "Durable installed contact"}

        def execute(arguments, interruption="none"):
            process = subprocess.run([sys.executable, "-I", "-B", str(Path(__file__).resolve()), "--worker", str(first), interruption],
                                     input=json.dumps(arguments), cwd=root, env=env, capture_output=True, text=True, timeout=45)
            assert process.returncode == (73 if interruption != "none" else 0), process.stderr
            return json.loads(process.stdout) if process.returncode == 0 else None

        for index, interruption in enumerate(("domain_uncommitted", "domain_committed", "graph_before", "graph_after")):
            args = {**base, "name": f"Boundary {index} distinct contact", "mode": "create", "request_id": interruption}
            execute(args, interruption)
            recovered = execute(args)["data"]
            assert recovered["outcome"] == "linked"
            assert execute(args)["data"] == recovered
            assert len(cli("-d", first, "contacts", "list")["contacts"]) == index + 1
            conflict = execute({**args, "name": "Conflicting name"})
            assert conflict["error"]["code"] == "request_conflict"
        checks.append("real process exits before domain commit, after domain commit, before/after Graph commit; stable explicit replay")
        created = cli("-d", first, "context", "contacts", owner["entity_ref"], "--mode", "find_or_create",
                      "--request-id", "cli-created", "--name", base["name"])["data"]
        assert created["outcome"] == "linked"
        found = execute({**base, "request_id": "select-existing"})["data"]
        assert found["outcome"] == "clarification_required"
        assert len(found["candidates"]) == 1
        contact = found["candidates"][0]
        linked = cli("-d", first, "context", "contacts", owner["entity_ref"], "--entity-ref", contact["entity_ref"])["data"]
        assert linked["relationship"] == created["relationship"]
        checks.append("installed CLI create/find-or-create, candidate selection and existing LINK identity")
        before = cli("-d", second, "contacts", "list")
        assert before["contacts"] == []
        checks.append("independent initialized workspaces")

        def grant(client, write=False, share=False, modules=("all",)):
            return cli("mcp", "binding", "create", "--directory", first, "--client-profile", client,
                       *[arg for module in modules for arg in ("--module", module)], "--yes",
                       *(["--allow-write"] if write else []), *(["--share"] if share else []))["data"]
        binding = grant("tl2-writer", write=True)
        reader = grant("tl2-reader", share=True)
        partial = grant("tl2-partial", write=True, share=True, modules=("timeline", "contacts"))
        def parameters(binding):
            entry = next(iter(cli("mcp", "config", "--binding", binding["id"])["data"]["mcpServers"].values()))
            entry["env"] = {**env, **entry.get("env", {})}
            return StdioServerParameters(**entry, cwd=str(second))
        def data(response):
            assert json.loads(response.content[0].text) == response.structured_content
            return response.structured_content
        async def mcp_check():
            args = {**base, "request_id": "mcp-created", "name": "Unique MCP contact", "mode": "create"}
            async with asyncio.timeout(45):
                async with Client(parameters(binding), read_timeout_seconds=10) as client:
                    response = data(await client.call_tool("cerebro_context_contacts", args))
                    assert response["status"] == "ok", response
                    outcome = response["data"]
                    assert outcome["outcome"] == "linked"
                async with Client(parameters(binding), read_timeout_seconds=10) as client:
                    assert data(await client.call_tool("cerebro_context_contacts", args))["data"] == outcome
                    assert data(await client.call_tool("cerebro_context_contacts", {**args, "name": "Conflict"}))["error"]["code"] == "request_conflict"
                    cli("mcp", "binding", "revoke", binding["id"], "--yes")
                    assert data(await client.call_tool("cerebro_context_contacts", args))["error"]["code"] == "binding_invalid"
                async with Client(parameters(partial), read_timeout_seconds=10) as client:
                    assert "cerebro_context_contacts" in {tool.name for tool in (await client.list_tools()).tools}
                    assert data(await client.call_tool("cerebro_context_contacts", args))["data"] == outcome
                    denied = data(await client.call_tool("cerebro_notes_search", {"query": "outside grant"}))
                    assert denied["error"]["code"] == "module_not_authorized"
                    assert denied["error"]["retryability"] == "never"
                async with Client(parameters(reader), read_timeout_seconds=10) as client:
                    assert "cerebro_context_contacts" not in {tool.name for tool in (await client.list_tools()).tools}
                    assert data(await client.call_tool("cerebro_context_contacts", args))["error"]["code"] == "not_authorized"
        asyncio.run(mcp_check())
        checks.append("actual installed MCP stdio: persistent bindings, restart replay, conflicts, revocation, read-only/partial-grant denial, unrelated CWD")
        assert cli("-d", second, "contacts", "list")["contacts"] == []
        overview = cli("-d", first, "timeline", "overview", owner["id"])["data"]
        assert overview["connections"]["total"] == 6
        assert len(cli("-d", first, "contacts", "list")["contacts"]) == 6
        checks.append("Timeline compact retrieval retains created relationships and workspace isolation")
    return checks


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--worker":
        worker(Path(sys.argv[2]), sys.argv[3])
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--launcher", required=True, type=Path)
        options = parser.parse_args()
        print(json.dumps({"status": "passed", "checks": verify(options.launcher.resolve())}, indent=2))
