"""JSON subprocess entry point for the Hermes Notes adapter."""

import hashlib
import json
from pathlib import Path
import sys

from cerebro.native_tools import Effect, NativeToolEngine


def _definition(engine, name):
    tool = engine.get_tool(name)
    if tool is None or tool.group != "notes":
        raise ValueError("Unknown Notes tool.")
    definition = {"schema": tool.as_function_tool()["function"], "effect": tool.effect.value}
    encoded = json.dumps(definition, sort_keys=True, separators=(",", ":")).encode("ascii")
    return {**definition, "revision": hashlib.sha256(encoded).hexdigest()}


def serve(workspace: Path):
    request = json.load(sys.stdin)
    engine = NativeToolEngine(workspace, allowed_effects=[Effect(effect) for effect in request.get("effects", [])])
    if request["action"] == "describe":
        result = {name: _definition(engine, name) for name in request["names"]}
    elif request["action"] == "execute":
        name = request["name"]
        definition = _definition(engine, name)
        if definition["revision"] != request["revision"]:
            result = {"status": "rejected", "error": {
                "code": "tool_definition_changed", "stage": "lookup",
                "message": "Restart the Hermes profile to load the active Cerebro tool definitions.",
            }}
        else:
            result = engine.execute(name, request["arguments"])
    else:
        raise ValueError("Unknown bridge request.")
    print(json.dumps(result))
