"""Synchronize profile-local Hermes CLI selection through its configuration API.

Never write YAML directly or import Hermes. Installation preserves known-plugin
bookkeeping; explicit uninstall cleans only identified integration references.
Installation manages plugin enablement and selected CLI entries. Uninstall
removes exact, independently identified integration references from tool lists.
"""

from contextlib import contextmanager
import json
import subprocess

PLUGIN = "cerebro-notes"
KEYS = ("plugins.enabled", "platform_toolsets.cli")
_MAPPING_KEYS = {"platform_toolsets", "known_plugin_toolsets"}
_CLEANUP_KEYS = ("plugins.enabled", "plugins.disabled", "platform_toolsets",
                 "known_plugin_toolsets", "toolsets", "agent.disabled_toolsets")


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
    def name_list(item):
        return item is None or isinstance(item, list) and all(isinstance(name, str) for name in item)

    valid = (value is None or isinstance(value, dict) and all(name_list(item) for item in value.values())
             if key in _MAPPING_KEYS else name_list(value))
    if not valid:
        shape = "a platform mapping of name lists" if key in _MAPPING_KEYS else "a list of names"
        raise RuntimeConfigurationError(f"Hermes {key} must be null or {shape}; cleanup/configuration is unsupported.")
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
        # Activation may add the plugin's primary toolset to the CLI selection.
        # Publish the complete registry-derived selection first so that Hermes
        # sees it already selected rather than changing our pending snapshot.
        keys = sorted(plan["changes"], key=lambda key: plan["activate"] and key == "plugins.enabled")
        for key in keys:
            change = plan["changes"][key]
            if _get(run, profile, key) != change["before"]:
                raise RuntimeConfigurationError("Hermes configuration changed concurrently; retry the operation.")
            # A failed process can still have committed the requested field.
            applied.append(key)
            _put(run, profile, key, change["after"], activate=plan["activate"])
        if plan["activate"]:
            for key, field in plan["receipt"]["fields"].items():
                if _get(run, profile, key) != field["applied"]:
                    raise RuntimeConfigurationError("Hermes changed the selected integration settings during activation; configuration was not accepted.")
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


class CleanupIncompleteError(RuntimeConfigurationError):
    code = "hermes_cleanup_incomplete"


def prepare_cleanup(run, profile, toolsets):
    """Plan exact-name removal, independent of plugin-directory presence.

    The caller supplies identities from the native registry, the bound groups,
    or an explicit ownership receipt. Prefix matching is never ownership proof.
    """
    owned = frozenset(toolsets)
    changes, removed = {}, set()
    for key in _CLEANUP_KEYS:
        before = _get(run, profile, key)
        value = before["value"]
        names = {PLUGIN} if key in {"plugins.enabled", "plugins.disabled"} else owned

        def clean(items):
            if items is None:
                return None
            removed.update(name for name in items if name in names)
            return [name for name in items if name not in names]

        if key in _MAPPING_KEYS:
            # Hermes refuses whole-section replacement without --force, even
            # for mappings. Use its public dotted list API instead; this also
            # preserves concurrent edits to unrelated platforms during rollback.
            for platform, items in (value or {}).items():
                if (not isinstance(platform, str) or not platform or platform != platform.strip()
                        or any(char in platform for char in "\x00\n\r")):
                    raise RuntimeConfigurationError("Hermes platform keys are unsupported; no cleanup was accepted.")
                desired = clean(items)
                if desired != items:
                    leaf = key + "." + platform.replace(".", "\\.")
                    changes[leaf] = {
                        "before": {"exists": items is not None, "value": items},
                        "after": {"exists": True, "value": desired},
                    }
            continue
        desired = clean(value)
        after = {**before, "value": desired}
        if after != before:
            changes[key] = {"before": before, "after": after}
    return {"profile": profile, "changes": changes, "activate": False, "toolsets": sorted(owned),
            "removed_references": sorted(removed)}


def verify_cleanup(run, plan):
    """Re-read every cleanup surface, including fields that needed no initial write."""
    remaining = prepare_cleanup(run, plan["profile"], plan["toolsets"])
    if remaining["changes"]:
        raise CleanupIncompleteError("Cerebro integration references remain in Hermes; cleanup is incomplete. Inspect the selected profile before retrying.")
    return {"configuration_cleanup": "verified", "configuration_changed": bool(plan["changes"]),
            "cleanup_scope": "registered_and_recorded_toolsets", "cleaned_fields": sorted(plan["changes"]),
            "removed_references": plan["removed_references"]}
