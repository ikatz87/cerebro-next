"""Versioned JSON transport for trusted hosts running registered native operations."""

import argparse
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import sys

from cerebro.application.operations import valid_identifier
from cerebro.native_tools import Effect, NativeToolEngine, ToolRegistry

PROTOCOL = 1


def _reject(code, message, stage="lookup"):
    return {"status": "rejected", "error": {"code": code, "message": message, "stage": stage}}


def _definition(tool):
    entry = {"schema": tool.as_function_tool()["function"], "group": tool.group, "effect": tool.effect.value}
    encoded = json.dumps(entry, sort_keys=True, separators=(",", ":")).encode("ascii")
    return {**entry, "revision": hashlib.sha256(encoded).hexdigest()}


def _valid_request(request):
    if not isinstance(request, dict) or type(request.get("protocol")) is not int:
        return False
    if request["protocol"] != PROTOCOL:
        return False
    if request.get("action") == "execute":
        return (
            request.keys() == {"protocol", "action", "name", "arguments", "revision"}
            and valid_identifier(request["name"])
            and isinstance(request["revision"], str)
        )
    if request.get("action") == "discover":
        if request.keys() == {"protocol", "action"}:
            return True
        names = request.get("names")
        return (
            request.keys() == {"protocol", "action", "names"}
            and isinstance(names, list)
            and bool(names)
            and all(valid_identifier(name) for name in names)
            and len(names) == len(set(names))
        )
    return False


def dispatch(engine: NativeToolEngine, request, *, groups=()):
    """Restrict a request to the registry and the host's group selection."""
    if not _valid_request(request):
        return _reject("invalid_request", "Invalid native bridge request.", "validation")

    selected = set(groups)
    group_definitions = engine.list_groups()
    if selected - {group.name for group in group_definitions}:
        return _reject("unknown_group", "A selected native tool group is not registered.")

    if request["action"] == "discover":
        tools = [tool for tool in engine.list_tools() if not selected or tool.group in selected]
        if "names" in request:
            names = set(request["names"])
            tools = [tool for tool in tools if tool.name in names]
            if len(tools) != len(names):
                return _reject("unknown_tool", "A requested tool is outside the selected registry.")
        return {"status": "ok", "data": {
            "protocol": PROTOCOL,
            "groups": [asdict(group) for group in group_definitions if not selected or group.name in selected],
            "tools": [_definition(tool) for tool in tools],
        }}

    tool = engine.get_tool(request["name"])
    if tool is None or (selected and tool.group not in selected):
        return _reject("unknown_tool", "The requested tool is outside the selected registry.")
    if _definition(tool)["revision"] != request["revision"]:
        return _reject("tool_definition_changed", "Reload the active Cerebro native tool definitions.")
    return engine.execute(tool.name, request["arguments"])


def _unique_object(entries):
    result = {}
    for key, value in entries:
        if key in result:
            raise ValueError("Duplicate JSON key.")
        result[key] = value
    return result


def _invalid_constant(value):
    raise ValueError(f"Invalid JSON constant: {value}")


def serve(workspace: Path, arguments, *, registry: ToolRegistry | None = None):
    """Serve one request. The launcher supplies the workspace and the host supplies grants."""
    parser = argparse.ArgumentParser(prog="cerebro native-tools", allow_abbrev=False)
    parser.add_argument("--group", action="append", default=[])
    parser.add_argument("--allow-effect", action="append", choices=list(Effect), default=[])
    options = parser.parse_args(arguments)
    from cerebro.core.initialization import TIMELINE_MODULES
    # Legacy groups select top-level tools. Preserve their historical nested module
    # access while excluding owners introduced after this bridge's frozen inventory.
    ceiling = set(TIMELINE_MODULES)
    if registry is not None:
        ceiling.update(group.name for group in registry.list_groups() if group.name != "places")
    engine = NativeToolEngine(workspace, allowed_effects=map(Effect, options.allow_effect),
                              allowed_modules=ceiling, registry=registry)
    try:
        request = json.load(sys.stdin, object_pairs_hook=_unique_object, parse_constant=_invalid_constant)
    except (ValueError, RecursionError):
        request = None
    print(json.dumps(dispatch(engine, request, groups=options.group), allow_nan=False))
