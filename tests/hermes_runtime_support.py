"""Model the official Hermes config API without touching a real agent profile."""

from copy import deepcopy
import json
import subprocess
import re


class HermesConfigAPI:
    def __init__(self):
        self.profiles = {}
        self.calls = []
        self.fail_key = None
        self.fail_after_write = False
        self.activation_toolset = None

    def config(self, profile="tester"):
        return self.profiles.setdefault(profile, {})

    def run(self, args):
        self.calls.append(args)
        assert args[0] == "-p", args
        if args[2:4] == ["plugins", "enable"]:
            assert args[4] == "cerebro-notes"
            plugins = self.config(args[1]).setdefault("plugins", {})
            if self.fail_key == "plugins.enabled" and not self.fail_after_write:
                self.fail_key = None
                raise subprocess.CalledProcessError(1, args, stderr="Private diagnostic")
            plugins["enabled"] = sorted(set(plugins.get("enabled") or []) | {args[4]})
            if self.activation_toolset:
                selected = self.config(args[1]).setdefault("platform_toolsets", {}).setdefault("cli", [])
                if self.activation_toolset not in selected:
                    selected.append(self.activation_toolset)
            if self.fail_key == "plugins.enabled":
                self.fail_key = None
                raise subprocess.CalledProcessError(1, args, stderr="Private diagnostic")
            return "Enabled"
        if args[2:4] == ["plugins", "doctor"]:
            return "Doctor: PASS"
        assert args[2] == "config", args
        profile, operation, key = args[1], args[3], args[4]
        section = self.config(profile)
        parts = [part.replace("\\.", ".") for part in re.split(r"(?<!\\)\.", key)]
        for part in parts[:-1]:
            if operation == "set":
                section = section.setdefault(part, {})
            else:
                section = section.get(part, {}) or {}
        name = parts[-1]
        if operation == "get":
            assert args[-1] == "--json"
            if name not in section:
                raise subprocess.CalledProcessError(1, args, stderr=f"Config key not set: {key}")
            return json.dumps(section[name])
        if key == self.fail_key and not self.fail_after_write:
            self.fail_key = None
            raise subprocess.CalledProcessError(1, args, stderr="Private diagnostic")
        if operation == "set":
            value = json.loads(args[5])
            # Real Hermes 0.22.2 rejects replacing a mapping section unless
            # explicitly forced. Cerebro must use individual dotted list keys.
            if key in {"platform_toolsets", "known_plugin_toolsets"}:
                raise subprocess.CalledProcessError(1, args, stderr="Cannot replace a config section without --force")
            section[name] = value
        else:
            assert operation == "unset"
            section.pop(name, None)
        if key == self.fail_key:
            self.fail_key = None
            raise subprocess.CalledProcessError(1, args, stderr="Private diagnostic")
        return "Saved"

    def snapshot(self):
        return deepcopy(self.profiles)
