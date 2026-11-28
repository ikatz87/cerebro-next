"""Inspect the real CLI resolver and dispatch tools without constructing an LLM."""

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import subprocess


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--minimal-keys", action="store_true")
    parser.add_argument("--empty", action="store_true")
    args = parser.parse_args()
    os.environ["HERMES_HOME"] = "/lab/home/.hermes/profiles/cerebro_lab"
    from hermes_cli.tools_config import CONFIGURABLE_TOOLSETS, _get_platform_tools
    if args.minimal_keys:
        print(json.dumps([name for name, _, _ in CONFIGURABLE_TOOLSETS]))
        return
    from hermes_cli.config import load_config
    from hermes_cli.plugins import discover_plugins
    from model_tools import get_tool_definitions, handle_function_call
    discover_plugins()
    config = load_config()
    assert not config.get("mcp_servers"), "No external MCP servers are permitted."
    from agent.coding_context import coding_selection
    coding_tools = coding_selection(platform="cli", config=config)
    assert coding_tools is None, "Run from a neutral directory, like normal VM acceptance."
    selected = sorted(_get_platform_tools(config, "cli"))
    disabled = config.get("agent", {}).get("disabled_toolsets") or []
    definitions = get_tool_definitions(selected, disabled, quiet_mode=True)
    names = {item["function"]["name"] for item in definitions}
    if args.empty:
        assert not names, sorted(names)
        print("PASS: no agent-facing tools after uninstall")
        return
    completed = subprocess.run(["/lab/install/bin/cerebro-next", "native-tools"],
                               input=json.dumps({"protocol": 1, "action": "discover"}),
                               text=True, capture_output=True, check=True, timeout=30)
    discovery = json.loads(completed.stdout)
    assert discovery["status"] == "ok", discovery
    tools = discovery["data"]["tools"]
    expected_groups = {"cerebro-" + group["name"].replace("_", "-") for group in discovery["data"]["groups"]}
    assert set(selected) == expected_groups, selected
    assert names == {item["schema"]["name"] for item in tools}, sorted(names)
    for name, arguments in (
        ("cerebro_calendar_now", {"timezone": "Europe/Belgrade"}),
        ("cerebro_tasks_search", {"status": "all", "limit": 2}),
        ("cerebro_calendar_search", {"kind": "upcoming", "days": 7, "limit": 2}),
    ):
        if name not in names:
            continue
        result = json.loads(handle_function_call(name, arguments, enabled_tools=sorted(names),
                                                enabled_toolsets=selected, disabled_toolsets=disabled))
        assert result["status"] == "ok", (name, result)
        print(f"PASS: real Hermes dispatch {name}: {json.dumps(result)}")
    workspace = Path("/lab/install/workspace")
    before = {str(path): hashlib.sha256(path.read_bytes()).hexdigest()
              for path in workspace.rglob("*") if path.is_file()}
    if "cerebro_notes_create" in names:
        rejected = json.loads(handle_function_call("cerebro_notes_create", {"title": "Denied", "content": "No write grant"},
                                                  enabled_tools=sorted(names), enabled_toolsets=selected,
                                                  disabled_toolsets=disabled))
        assert rejected["status"] == "rejected" and rejected["error"]["code"] == "not_authorized", rejected
    assert before == {str(path): hashlib.sha256(path.read_bytes()).hexdigest()
                      for path in workspace.rglob("*") if path.is_file()}
    print("PASS: real write dispatch denied without a grant; workspace bytes unchanged")
    assert not Path("/lab/home/.ssh").exists()
    print(json.dumps({"result": "PASS", "tool_count": len(names), "groups": selected,
                      "group_counts": dict(Counter(item["group"] for item in tools)),
                      "agent_facing_tools": sorted(names), "inference": "NOT TESTED (not authorized)"}))


if __name__ == "__main__":
    main()
