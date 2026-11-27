"""Hermes native tool registration for Cerebro Next Notes."""

import json
import logging
import os
from pathlib import Path
import subprocess

LOGGER = logging.getLogger(__name__)
TOOL_NAMES = (
    "cerebro_notes_create",
    "cerebro_notes_get",
    "cerebro_notes_search",
    "cerebro_notes_update",
)


def _request(prefix, request):
    launcher = prefix / "bin/cerebro-next"
    if not (prefix / "current/venv/bin/python").is_file():
        raise FileNotFoundError("No active Cerebro Next interpreter.")
    completed = subprocess.run(
        [str(launcher), "hermes-notes"],
        input=json.dumps(request).encode("ascii"), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        cwd=prefix, env={"PATH": os.defpath, "HOME": str(Path.home())},
        check=True, timeout=15,
    )
    result = json.loads(completed.stdout)
    if not isinstance(result, dict):
        raise ValueError("Invalid Cerebro Next response.")
    return result


def _error(status, code, message, stage):
    return json.dumps({"status": status, "error": {"code": code, "message": message, "stage": stage}})


def _handler(prefix, effects, name, effect, revision):
    def run(args, **kwargs):
        try:
            result = _request(prefix, {
                "action": "execute", "name": name, "arguments": args, "effects": effects, "revision": revision,
            })
            if result.get("status") not in (
                "ok", "rejected", "committed_pending_sync", "internal_error", "commit_unknown",
            ):
                raise ValueError("Invalid Cerebro Next operation status.")
        except OSError:
            return _error("rejected", "cerebro_unavailable", "The Cerebro Next installation is unavailable.", "execution")
        except (subprocess.SubprocessError, ValueError, TypeError, RecursionError):
            if effect == "write" and effect in effects:
                return _error("commit_unknown", "cerebro_bridge_error",
                              "Cerebro Next returned no usable result. Verify the note before retrying.", "execution")
            return _error("internal_error", "cerebro_bridge_error",
                          "Cerebro Next returned no usable result.", "execution")
        return json.dumps(result)

    return run


def register(ctx):
    """Register the four fixed tool names with schemas from the active candidate."""
    try:
        config = json.loads(Path(__file__).with_name("binding.json").read_text(encoding="utf-8"))
        prefix = Path(config["install_prefix"])
        effects = config.get("allowed_effects", [])
        if not prefix.is_absolute() or prefix != prefix.resolve():
            raise ValueError("Cerebro Next requires an absolute canonical installation prefix.")
        if not isinstance(effects, list) or any(effect not in ("read", "write") for effect in effects):
            raise ValueError("Invalid Cerebro Next grants.")
        definitions = _request(prefix, {"action": "describe", "names": TOOL_NAMES})
        tools = []
        for name in TOOL_NAMES:
            definition = definitions[name]
            schema, effect, revision = definition["schema"], definition["effect"], definition["revision"]
            if schema["name"] != name or effect not in ("read", "write") or not isinstance(revision, str):
                raise ValueError("Invalid Cerebro Next tool definition.")
            tools.append((name, schema, _handler(prefix, tuple(effects), name, effect, revision)))
    except (OSError, KeyError, ValueError, TypeError, AttributeError, RuntimeError, subprocess.SubprocessError):
        LOGGER.warning("Cerebro Notes could not load. Check binding.json and the active Cerebro Next installation.")
        # Signal an unsuccessful load to Hermes while keeping diagnostics free of profile paths.
        raise RuntimeError("Cerebro Notes requires a configured, available Cerebro Next installation.") from None

    for name, schema, handler in tools:
        ctx.register_tool(name=name, toolset="cerebro-notes", schema=schema, handler=handler)
