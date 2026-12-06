#!/usr/bin/env python3
"""Check installed A4 with disposable Hermes YAML fixtures and real MCP stdio.

This does not start Hermes or constitute Hermes/model runtime acceptance.
"""

import argparse
import asyncio
from contextlib import AsyncExitStack
import json
import os
from pathlib import Path
import subprocess
import tempfile

from mcp import Client
from mcp.client.stdio import StdioServerParameters
import yaml


def verify(launcher):
    checks = []
    with tempfile.TemporaryDirectory(prefix="cerebro-a4-") as scratch:
        root = Path(scratch)
        env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
        for key in ("HOME", "XDG_CONFIG_HOME", "XDG_STATE_HOME", "XDG_DATA_HOME"):
            directory = root / key.lower()
            directory.mkdir(mode=0o700)
            env[key] = str(directory)
        for key in ("PYTHONPATH", "HERMES_HOME", "HERMES_DATA_DIR_SUFFIX", "HERMES_SKILLS_DIR",
                    "HERMES_CONFIG_BACKEND", "HERMES_MANAGED", "HERMES_MANAGED_DIR"):
            env.pop(key, None)
        hermes = Path(env["HOME"]) / ".hermes"
        hermes.mkdir(mode=0o700)
        (hermes / "profiles").mkdir(mode=0o700)
        original = ('# Native integration fixture\nmodel: unchanged\nprovider: untouched\n'
                    'plugins:\n  native-tools: true\nmcp_servers:\n  unrelated: {command: /unrelated}\n')
        for name in ("personal", "business", "shared", "fresh"):
            path = hermes / "profiles" / name
            path.mkdir(mode=0o700)
            (path / "config.yaml").write_text("" if name == "fresh" else original)
            (path / "config.yaml").chmod(0o600)
            (path / "SOUL.md").write_text("Unchanged persona fixture\n")

        def cli(*args, success=True):
            result = subprocess.run([str(launcher), *map(str, args)], env=env, cwd=root,
                                    text=True, capture_output=True, timeout=45)
            assert (result.returncode == 0) == success, (args, result.stdout, result.stderr)
            return json.loads(result.stdout)

        def action(command, profile, *extra, success=True):
            if command == "install" and "--module" not in extra:
                extra = (*extra, "--module", "all")
            return cli("mcp", command, "--profile", profile, *extra, success=success)

        def config(profile):
            return hermes / "profiles" / profile / "config.yaml"

        for name in ("personal", "Office"):
            cli("workspace", "create", name, "--directory", root / name, "--yes", "--json")
        assert action("install", "personal", "--workspace", "personal", success=False)["code"] == "confirmation_required"
        assert not (Path(env["XDG_CONFIG_HOME"]) / "cerebro/mcp/bindings.json").exists()
        one = action("install", "personal", "--workspace", "personal", "--allow-write", "--yes")["data"]
        two = action("install", "business", "--workspace", "Office", "--module", "notes", "--yes")["data"]
        assert one["binding"]["workspace_uuid"] != two["binding"]["workspace_uuid"]
        assert one["binding"]["effects"] == ["read", "write"] and two["binding"]["effects"] == ["read"]
        assert two["binding"]["modules"] == ["notes"]
        assert (config("personal").parent / one["backup"]).read_text() == original
        assert action("install", "personal", "--workspace", "personal", "--allow-write", "--yes")["data"]["binding"] == one["binding"]
        checks.append("primary install command, explicit consent, concrete grants, independent profile/workspace names and idempotence")
        assert action("install", "shared", "--workspace", "personal", "--yes", success=False)["code"] == "sharing_authorization_required"
        action("install", "shared", "--workspace", "personal", "--share", "--module", "notes", "--yes")
        action("install", "fresh", "--workspace", "Office", "--share", "--yes")
        assert action("status", "fresh")["data"]["state"] == "configured"
        checks.append("fresh configuration, read-only default, explicit module and sharing authorization")

        # Restore the retained pre-install fixture to model a crash before config publication.
        # Retry must recover the already persisted grant without making a second one.
        config("personal").write_text(original)
        assert action("status", "personal")["data"]["state"] == "configuration_pending"
        retry = action("install", "personal", "--workspace", "personal", "--allow-write", "--yes")["data"]
        assert retry["binding"] == one["binding"]
        checks.append("backup bytes, modeled interrupted configuration and safe retry with the same binding")
        cli("workspace", "activate", "Office", "--json")

        async def exercise():
            async with asyncio.timeout(60):
                async with AsyncExitStack() as stack:
                    clients = []
                    for profile in ("personal", "business"):
                        servers = yaml.safe_load(config(profile).read_text())["mcp_servers"]
                        entry = servers["cerebro" if "cerebro" in servers else "cerebro-next"]
                        assert Path(entry["command"]).is_absolute()
                        # Pass the fixture's configuration unchanged into the real MCP SDK.
                        entry["env"] = {**entry["env"], "HOME": env["HOME"],
                                        "XDG_STATE_HOME": env["XDG_STATE_HOME"], "XDG_DATA_HOME": env["XDG_DATA_HOME"]}
                        clients.append(await stack.enter_async_context(Client(
                            StdioServerParameters(**entry, cwd=str(root)), read_timeout_seconds=10)))
                    writer, reader = clients
                    assert "cerebro_notes_create" in {t.name for t in (await writer.list_tools()).tools}
                    assert "cerebro_notes_create" not in {t.name for t in (await reader.list_tools()).tools}
                    created = await writer.call_tool("cerebro_notes_create", {"title": "A4 installed", "content": "Personal only"})
                    assert created.structured_content["status"] == "ok"
                    cli("workspace", "activate", "personal", "--json")
                    assert (await reader.call_tool("cerebro_notes_search", {"query": "A4 installed"})).structured_content["data"]["matching_count"] == 0
                    assert (await writer.call_tool("cerebro_notes_search", {"query": "A4 installed"})).structured_content["data"]["matching_count"] == 1
        asyncio.run(exercise())
        checks.append("actual MCP stdio from generated Hermes fixture; activation independence, write/read-only behavior and workspace isolation")
        updated = action("update", "business", "--workspace", "Office", "--module", "notes", "--allow-write", "--share", "--yes")["data"]
        assert updated["binding"]["id"] == two["binding"]["id"]
        assert updated["binding"]["revision"] == 2
        config("business").write_text("mcpServers: {}\n")
        assert action("install", "business", "--workspace", "Office", "--yes", success=False)["code"] == "invalid_hermes_configuration"
        config("business").write_bytes((config("business").parent / updated["backup"]).read_bytes())
        action("install", "business", "--workspace", "Office", "--module", "notes", "--allow-write", "--share", "--yes")
        env["HERMES_CONFIG_BACKEND"] = "remote"
        assert action("status", "fresh", success=False)["code"] == "invalid_hermes_configuration"
        env.pop("HERMES_CONFIG_BACKEND")
        dotenv = config("fresh").parent / ".env"
        dotenv.write_text("HERMES_CONFIG_BACKEND=remote\n")
        dotenv.chmod(0o600)
        assert action("install", "fresh", "--workspace", "Office", "--share", "--yes", success=False)["code"] == "invalid_hermes_configuration"
        checks.append("alternate process/dotenv configuration backends rejected by installed CLI")
        action("uninstall", "personal", "--yes")
        assert action("status", "personal")["data"]["state"] == "absent"
        action("uninstall", "personal", "--yes")
        record = cli("mcp", "binding", "show", one["binding"]["id"])["data"]
        assert record["state"] == "revoked"
        assert config("personal").read_text() == original
        assert (config("personal").parent / "SOUL.md").read_text() == "Unchanged persona fixture\n"
        assert (root / "personal/.cerebro/profile.json").exists()
        checks.append("status/update/uninstall, revocation, unsupported-format rejection, backup recovery, unrelated settings/servers/Native Tools fixture preservation")
    return {"status": "ok", "checks": checks, "launcher": str(launcher),
            "hermes_verification": "fixture-based configuration only; actual Hermes runtime deferred"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--launcher", required=True, type=Path)
    options = parser.parse_args()
    print(json.dumps(verify(options.launcher.absolute()), indent=2))


if __name__ == "__main__":
    main()
