"""Register Cerebro native operations through the Hermes plugin API."""

import json
import logging
import os
from pathlib import Path
import re
import subprocess

LOGGER = logging.getLogger(__name__)
PROTOCOL = 1
EFFECTS = {"read", "write"}
IDENTIFIER = re.compile(r"[a-z][a-z0-9_]{0,63}")
STATUSES = {"ok", "rejected", "committed_pending_sync", "internal_error", "commit_unknown"}


def _request(prefix, groups, effects, request, *, timeout):
    launcher = prefix / "bin/cerebro-next"
    if not (prefix / "current/venv/bin/python").is_file():
        raise FileNotFoundError("No active Cerebro Next interpreter.")
    command = [str(launcher), "native-tools"]
    for group in groups:
        command.extend(("--group", group))
    for effect in effects:
        command.extend(("--allow-effect", effect))
    completed = subprocess.run(
        command, input=json.dumps({"protocol": PROTOCOL, **request}, allow_nan=False).encode("ascii"),
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        cwd=prefix, env={"PATH": os.defpath, "HOME": str(Path.home())}, check=True, timeout=timeout,
    )
    result = json.loads(completed.stdout)
    if not isinstance(result, dict) or result.get("status") not in STATUSES:
        raise ValueError("Invalid Cerebro Next response.")
    return result


def _error(status, code, message, stage="execution"):
    return json.dumps({"status": status, "error": {"code": code, "message": message, "stage": stage}})


def _handler(prefix, effects, group, name, effect, revision):
    def run(args, **kwargs):
        if effect not in effects:
            return _error("rejected", "not_authorized", "This operation effect is not authorized.", "authorization")
        try:
            result = _request(prefix, (group,), effects, {
                "action": "execute", "name": name, "arguments": args, "revision": revision,
            }, timeout=15)
        except OSError:
            return _error("rejected", "cerebro_unavailable", "The Cerebro Next installation is unavailable.")
        except (subprocess.SubprocessError, ValueError, TypeError, RecursionError):
            if effect == "write":
                return _error("commit_unknown", "cerebro_bridge_error",
                              "Cerebro Next returned no usable result. Verify workspace state before retrying.")
            return _error("internal_error", "cerebro_bridge_error", "Cerebro Next returned no usable result.")
        return json.dumps(result)

    return run


def _binding():
    path = Path(__file__).with_name("binding.json")
    if path.is_symlink():
        raise ValueError("Use a profile-local binding file.")
    config = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(config, dict) or config.keys() - {"install_prefix", "groups", "allowed_effects"}:
        raise ValueError("Invalid Cerebro Next binding.")
    prefix = Path(config["install_prefix"])
    groups = config["groups"]
    effects = config.get("allowed_effects", [])
    if not prefix.is_absolute() or prefix != prefix.resolve():
        raise ValueError("Cerebro Next requires an absolute canonical installation prefix.")
    if (not isinstance(groups, list) or not groups
            or any(not isinstance(group, str) or not IDENTIFIER.fullmatch(group) for group in groups)
            or len(groups) != len(set(groups))):
        raise ValueError("Select one or more distinct Cerebro tool groups.")
    if not isinstance(effects, list) or set(effects) - EFFECTS or len(effects) != len(set(effects)):
        raise ValueError("Invalid Cerebro Next grants.")
    return prefix, groups, tuple(effects)


def register(ctx):
    """Discover the selected native definitions once during Hermes plugin loading."""
    try:
        prefix, groups, effects = _binding()
        response = _request(prefix, groups, (), {"action": "discover"}, timeout=5)
        data = response["data"]
        if (response["status"] != "ok" or data["protocol"] != PROTOCOL
                or {group["name"] for group in data["groups"]} != set(groups)):
            raise ValueError("Invalid Cerebro Next discovery response.")
        tools = {}
        for definition in data["tools"]:
            schema, group = definition["schema"], definition["group"]
            name, effect, revision = schema["name"], definition["effect"], definition["revision"]
            if (not IDENTIFIER.fullmatch(name) or name in tools or group not in groups or effect not in EFFECTS
                    or not re.fullmatch(r"[0-9a-f]{64}", revision)):
                raise ValueError("Invalid Cerebro Next tool definition.")
            toolset = f"cerebro-{group.replace('_', '-')}"
            tools[name] = (toolset, schema, _handler(prefix, effects, group, name, effect, revision))
    except (OSError, LookupError, ValueError, TypeError, RuntimeError, subprocess.SubprocessError):
        LOGGER.warning("Cerebro could not load. Check the profile binding and active Cerebro Next installation.")
        raise RuntimeError("Cerebro requires configured groups and an available Cerebro Next installation.") from None

    for name, (toolset, schema, handler) in tools.items():
        ctx.register_tool(name=name, toolset=toolset, schema=schema, handler=handler)
