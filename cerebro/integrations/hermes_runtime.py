"""Synchronize profile-local Hermes CLI selection through its configuration API.

Never write YAML directly, import Hermes, or change known_plugin_toolsets.
Only plugin enablement and the selected Cerebro CLI entries are managed.
"""

from contextlib import contextmanager
import json
import subprocess

PLUGIN = "cerebro-notes"
KEYS = ("plugins.enabled", "platform_toolsets.cli")


class RuntimeConfigurationError(ValueError):
    code = "hermes_runtime_configuration"


def _get(run, profile, key):
    try:
        output = run(["-p", profile, "config", "get", key, "--json"])
    except subprocess.CalledProcessError as exc:
        diagnostic = (exc.stdout or "") + (exc.stderr or "")
        if f"Config key not set: {key}" in diagnostic:
            return {"exists": False, "value": None}
        raise RuntimeConfigurationError("Hermes config get --json failed; this environment is unsupported or its configuration is unreadable.") from None
    try:
        value = json.loads(output)
    except (ValueError, TypeError):
        raise RuntimeConfigurationError("Hermes must support config get --json; no configuration was accepted.") from None
    if value is not None and (not isinstance(value, list) or any(not isinstance(item, str) for item in value)):
        raise RuntimeConfigurationError(f"Hermes {key} must be null or a list of toolset/plugin names.")
    # Hermes treats null as the default. Restore via unset: config set rejects
    # null when a field has become list-typed. Other null settings are untouched.
    return {"exists": value is not None, "value": value}


def _put(run, profile, key, value, *, activate=False):
    arguments = (["set", key, json.dumps(value["value"])] if value["exists"] else ["unset", key])
    try:
        if activate and key == "plugins.enabled":
            run(["-p", profile, "plugins", "enable", PLUGIN])
        else:
            run(["-p", profile, "config", *arguments])
    except subprocess.SubprocessError:
        raise RuntimeConfigurationError(f"Hermes could not update {key}; check profile/configuration write support.") from None
    if _get(run, profile, key) != value:
        raise RuntimeConfigurationError(f"Hermes did not persist {key}; check managed configuration restrictions.")


def validate(record, profile):
    if record is None:
        return
    if (not isinstance(record, dict) or set(record) != {"profile", "fields"}
            or record["profile"] != profile or not isinstance(record["fields"], dict)
            or set(record["fields"]) != set(KEYS)):
        raise RuntimeConfigurationError("Invalid managed Hermes runtime receipt or profile mismatch.")
    for key, field in record["fields"].items():
        if not isinstance(field, dict) or set(field) != {"original", "applied", "owned"}:
            raise RuntimeConfigurationError("Invalid managed Hermes runtime field receipt.")
        for name in ("original", "applied"):
            entry = field[name]
            if (not isinstance(entry, dict) or set(entry) != {"exists", "value"}
                    or type(entry["exists"]) is not bool
                    or not entry["exists"] and entry["value"] is not None
                    or entry["value"] is not None and (not isinstance(entry["value"], list)
                        or any(not isinstance(item, str) for item in entry["value"]))):
                raise RuntimeConfigurationError("Invalid managed Hermes runtime value receipt.")
        owned = field["owned"]
        if (not isinstance(owned, list) or any(not isinstance(item, str) for item in owned)
                or len(owned) != len(set(owned))
                or any(item != PLUGIN if key == "plugins.enabled" else not item.startswith("cerebro-") for item in owned)):
            raise RuntimeConfigurationError("Invalid managed Hermes runtime ownership receipt.")


def prepare(run, profile, groups, previous=None, *, remove=False):
    """Read only the bounded runtime fields; plan a reversible, ownership-aware merge."""
    validate(previous, profile)
    current = {key: _get(run, profile, key) for key in KEYS}
    selected = [f"cerebro-{group.replace('_', '-')}" for group in groups]
    if not remove:
        disabled = _get(run, profile, "plugins.disabled")["value"] or []
        suppressed = _get(run, profile, "agent.disabled_toolsets")["value"] or []
        if PLUGIN in disabled or any(item in {*selected, "all", "*"} for item in suppressed):
            raise RuntimeConfigurationError("Selected Cerebro tools are explicitly disabled in Hermes. Resolve that intentional disable before installation/update; it was preserved.")
    fields, changes = {}, {}
    for key in KEYS:
        old = previous["fields"][key] if previous else None
        original = old["original"] if old else current[key]
        owned = old["owned"] if old else []
        values = current[key]["value"] or []
        if remove:
            if old and current[key] == old["applied"]:
                desired = original
            else:
                desired = {**current[key], "value": [value for value in values if value not in owned]}
        else:
            required = selected if key == "platform_toolsets.cli" else [PLUGIN]
            retained = [value for value in values if value not in owned or value in required]
            # Preserve Hermes' default composite when no explicit CLI selection existed.
            if key == "platform_toolsets.cli" and current[key]["value"] is None:
                retained = ["hermes-cli"]
            added = [value for value in required if value not in retained]
            desired_values = [*retained, *added]
            if key == "plugins.enabled" and added:
                # The official activation command persists a set as a sorted list.
                desired_values = sorted(set(desired_values))
            desired = {"exists": True, "value": desired_values}
            fields[key] = {"original": original, "applied": desired,
                           "owned": [value for value in desired["value"] if value in owned or value in added]}
        if desired != current[key]:
            changes[key] = {"before": current[key], "after": desired}
    return {"profile": profile, "changes": changes, "activate": not remove,
            "receipt": {"profile": profile, "fields": fields} if not remove else None}


@contextmanager
def transaction(run, plan):
    """Apply verified field writes; compensate on any subsequent publication failure."""
    applied = []
    profile = plan["profile"]
    try:
        for key, change in plan["changes"].items():
            if _get(run, profile, key) != change["before"]:
                raise RuntimeConfigurationError("Hermes configuration changed concurrently; retry the operation.")
            # A failed process can still have committed the requested field.
            applied.append(key)
            _put(run, profile, key, change["after"], activate=plan["activate"])
        yield
    except BaseException as exc:
        failures = []
        for key in reversed(applied):
            change = plan["changes"][key]
            try:
                current = _get(run, profile, key)
                if current == change["after"]:
                    _put(run, profile, key, change["before"])
                elif current != change["before"]:
                    failures.append(key)
            except (OSError, ValueError, subprocess.SubprocessError):
                failures.append(key)
        if failures:
            raise RuntimeConfigurationError("Hermes configuration rollback is incomplete; inspect the selected profile before retrying.") from exc
        raise


def status(run, profile, groups):
    plan = prepare(run, profile, groups)
    return {"runtime_ready": not plan["changes"], "missing_runtime_settings": sorted(plan["changes"])}


def verify_plugin(run, profile, target):
    """Delegate plugin registration/schema diagnostics to the supported public CLI."""
    try:
        return run(["-p", profile, "plugins", "doctor", str(target)])
    except subprocess.SubprocessError:
        raise RuntimeConfigurationError("Hermes Plugin Doctor failed for the generated plugin; check that profile locally.") from None
