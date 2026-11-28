"""NG6.2.1 regression of normal-session selection, lifecycle and failure safety."""

from copy import deepcopy
import json
import subprocess

import pytest

from cerebro.integrations import hermes_runtime as runtime
from tests.hermes_runtime_support import HermesConfigAPI


@pytest.fixture
def api():
    result = HermesConfigAPI()
    result.profiles["tester"] = {
        "toolsets": None,
        "platform_toolsets": {"cli": ["cerebro-notes", "file", "terminal", "cerebro-companies"],
                              "telegram": ["web"]},
        "known_plugin_toolsets": {"cli": ["a2a"]},
        "agent": {"disabled_toolsets": None},
        "plugins": {"enabled": ["cerebro-notes"], "disabled": [], "other": {"keep": True}},
        "model": "private-model",
    }
    return result


def apply(api, groups, previous=None):
    plan = runtime.prepare(api.run, "tester", groups, previous)
    with runtime.transaction(api.run, plan):
        pass
    return plan["receipt"]


def test_vm_configuration_and_known_plugin_semantics(api):
    original = deepcopy(api.config())
    # Stale startup plugin-key snapshot: explicit names pass through even before
    # newly registered plugin keys are visible to the normal session resolver.
    selected = ["notes", "companies", "tasks", "calendar", "future_group"]
    receipt = apply(api, selected)
    expected = ["cerebro-notes", "file", "terminal", "cerebro-companies",
                "cerebro-tasks", "cerebro-calendar", "cerebro-future-group"]
    assert api.config()["platform_toolsets"]["cli"] == expected
    assert {f"cerebro-{group.replace('_', '-')}" for group in selected} <= set(expected)
    original["platform_toolsets"]["cli"] = expected
    assert api.config() == original  # known_plugin_toolsets and every other setting survive.
    calls = len(api.calls)
    assert apply(api, selected, receipt) == receipt
    assert all(args[3] == "get" for args in api.calls[calls:])
    assert runtime.status(api.run, "tester", selected)["runtime_ready"]


@pytest.mark.parametrize("groups", [["tasks"], ["future_group", "calendar", "tasks"]])
def test_selection_is_published_before_real_activation_side_effect(api, groups):
    api.config()["plugins"]["enabled"] = []
    api.activation_toolset = "cerebro-" + groups[0].replace("_", "-")
    receipt = apply(api, groups)
    writes = [args for args in api.calls if args[2:4] in (["config", "set"], ["plugins", "enable"])]
    assert writes[0][2:5] == ["config", "set", "platform_toolsets.cli"]
    assert writes[1][2:4] == ["plugins", "enable"]
    assert api.config()["platform_toolsets"]["cli"] == receipt["fields"]["platform_toolsets.cli"]["applied"]["value"]
    assert apply(api, groups, receipt) == receipt


def test_unexpected_activation_selection_change_is_not_accepted(api):
    api.config()["plugins"]["enabled"] = []
    api.activation_toolset = "unrelated-concurrent-toolset"
    with pytest.raises(runtime.RuntimeConfigurationError, match="rollback is incomplete"):
        apply(api, ["tasks"])
    assert "unrelated-concurrent-toolset" in api.config()["platform_toolsets"]["cli"]
    assert api.config()["plugins"]["enabled"] == []


def test_future_groups_updates_selection_and_uninstall_preserve_user_edits(api):
    original = deepcopy(api.config())
    receipt = apply(api, ["notes", "tasks"])
    receipt = apply(api, ["notes", "calendar", "future_module"], receipt)
    names = api.config()["platform_toolsets"]["cli"]
    assert "cerebro-tasks" not in names and "cerebro-future-module" in names
    names.append("personal-tools")
    api.config()["plugins"]["enabled"].append("personal-plugin")
    plan = runtime.prepare(api.run, "tester", (), receipt, remove=True)
    with runtime.transaction(api.run, plan):
        pass
    assert api.config()["platform_toolsets"]["cli"] == original["platform_toolsets"]["cli"] + ["personal-tools"]
    assert api.config()["plugins"]["enabled"] == ["cerebro-notes", "personal-plugin"]
    assert api.config()["known_plugin_toolsets"] == original["known_plugin_toolsets"]


@pytest.mark.parametrize("value", [None, []])
def test_defaults_empty_selection_enablement_and_exact_restore(value):
    api = HermesConfigAPI()
    api.profiles["tester"] = {"platform_toolsets": {"cli": value}, "plugins": {"enabled": []}}
    original = api.snapshot()
    receipt = apply(api, ["tasks"])
    assert api.config()["platform_toolsets"]["cli"] == (["hermes-cli"] if value is None else []) + ["cerebro-tasks"]
    assert api.config()["plugins"]["enabled"] == ["cerebro-notes"]
    plan = runtime.prepare(api.run, "tester", (), receipt, remove=True)
    with runtime.transaction(api.run, plan):
        pass
    if value is None:
        original["tester"]["platform_toolsets"].pop("cli")
    assert api.snapshot() == original


@pytest.mark.parametrize("after_write", [False, True])
def test_partial_failure_rolls_back_only_managed_fields(api, after_write):
    api.config()["plugins"]["enabled"] = []
    before = api.snapshot()
    plan = runtime.prepare(api.run, "tester", ["tasks"])
    api.fail_key = "plugins.enabled"
    api.fail_after_write = after_write
    with pytest.raises(Exception):
        with runtime.transaction(api.run, plan):
            pass
    assert api.snapshot() == before


def test_publication_failure_and_concurrent_edit_are_not_silently_accepted(api):
    before = api.snapshot()
    plan = runtime.prepare(api.run, "tester", ["tasks"])
    with pytest.raises(OSError):
        with runtime.transaction(api.run, plan):
            raise OSError("Publication failure")
    assert api.snapshot() == before
    plan = runtime.prepare(api.run, "tester", ["tasks"])
    api.config()["platform_toolsets"]["cli"].append("concurrent-toolset")
    with pytest.raises(runtime.RuntimeConfigurationError, match="concurrently"):
        with runtime.transaction(api.run, plan):
            pass
    assert "concurrent-toolset" in api.config()["platform_toolsets"]["cli"]


@pytest.mark.parametrize("section,key,value", [
    ("plugins", "disabled", ["cerebro-notes"]),
    ("agent", "disabled_toolsets", ["cerebro-tasks"]),
    ("agent", "disabled_toolsets", ["*"]),
    ("platform_toolsets", "cli", "not-a-list"),
])
def test_unsupported_or_explicitly_disabled_environment_fails_without_writes(api, section, key, value):
    api.config()[section][key] = value
    before = api.snapshot()
    with pytest.raises(runtime.RuntimeConfigurationError):
        runtime.prepare(api.run, "tester", ["tasks"])
    assert api.snapshot() == before
    assert all(args[3] == "get" for args in api.calls)


def test_invalid_receipt_profile_or_unrelated_ownership_is_rejected(api):
    receipt = apply(api, ["tasks"])
    for changed in (
        {**receipt, "profile": "another-profile"},
        {**receipt, "fields": {**receipt["fields"], "model": {}}},
    ):
        with pytest.raises(runtime.RuntimeConfigurationError):
            runtime.prepare(api.run, "tester", ["tasks"], changed)
    receipt["fields"]["platform_toolsets.cli"]["owned"] = ["terminal"]
    with pytest.raises(runtime.RuntimeConfigurationError):
        runtime.prepare(api.run, "tester", ["tasks"], receipt)


def test_non_json_config_command_is_unsupported():
    with pytest.raises(runtime.RuntimeConfigurationError, match="config get --json"):
        runtime.prepare(lambda _: "Usage: hermes config", "tester", ["tasks"])


def test_missing_keys_are_unset_on_removal():
    api = HermesConfigAPI()
    receipt = apply(api, ["tasks"])
    plan = runtime.prepare(api.run, "tester", (), receipt, remove=True)
    with runtime.transaction(api.run, plan):
        pass
    assert runtime._get(api.run, "tester", "platform_toolsets.cli")["exists"] is False
    assert runtime._get(api.run, "tester", "plugins.enabled")["exists"] is False
    assert not any("known_plugin_toolsets" in json.dumps(args) for args in api.calls)


def test_cleanup_exact_identities_across_all_tool_lists_and_plugin_lists(api):
    api.config().update({
        "model": {"default": "cerebro-review:9b", "provider": "local"},
        "toolsets": ["cerebro-tasks", "file", "cerebro-review:9b"],
        "platform_toolsets": {"cli": ["cerebro-tasks", "terminal", "cerebro-unrelated"],
                              "telegram": ["cerebro-calendar", "web"]},
        "known_plugin_toolsets": {"cli": ["cerebro-tasks", "a2a"], "telegram": ["cerebro-calendar"]},
        "plugins": {"enabled": ["cerebro-notes", "cerebro-unrelated", "other"],
                    "disabled": ["cerebro-notes", "cerebro-unrelated"], "entries": {"other": {"keep": True}}},
        "agent": {"disabled_toolsets": ["cerebro-calendar", "terminal"], "keep": "value"},
    })
    plan = runtime.prepare_cleanup(api.run, "tester", {"cerebro-tasks", "cerebro-calendar"})
    with runtime.transaction(api.run, plan):
        result = runtime.verify_cleanup(api.run, plan)
    assert result["configuration_cleanup"] == "verified" and result["configuration_changed"]
    assert api.config() == {
        "model": {"default": "cerebro-review:9b", "provider": "local"},
        "toolsets": ["file", "cerebro-review:9b"],
        "platform_toolsets": {"cli": ["terminal", "cerebro-unrelated"], "telegram": ["web"]},
        "known_plugin_toolsets": {"cli": ["a2a"], "telegram": []},
        "plugins": {"enabled": ["cerebro-unrelated", "other"], "disabled": ["cerebro-unrelated"],
                    "entries": {"other": {"keep": True}}},
        "agent": {"disabled_toolsets": ["terminal"], "keep": "value"},
    }
    calls = len(api.calls)
    plan = runtime.prepare_cleanup(api.run, "tester", {"cerebro-tasks", "cerebro-calendar"})
    with runtime.transaction(api.run, plan):
        assert not runtime.verify_cleanup(api.run, plan)["configuration_changed"]
    assert all(args[2:4] == ["config", "get"] for args in api.calls[calls:])


@pytest.mark.parametrize("key,value", [
    ("platform_toolsets", {"cli": "not-a-list"}),
    ("known_plugin_toolsets", ["wrong-container"]),
    ("toolsets", "not-a-list"),
    ("plugins", {"enabled": [], "disabled": "not-a-list"}),
])
def test_cleanup_unsupported_config_is_rejected_before_any_write(api, key, value):
    api.config()[key] = value
    before = api.snapshot()
    with pytest.raises(runtime.RuntimeConfigurationError, match="unsupported"):
        runtime.prepare_cleanup(api.run, "tester", {"cerebro-tasks"})
    assert api.snapshot() == before
    assert all(args[2:4] == ["config", "get"] for args in api.calls)


def test_cleanup_detects_references_added_to_previously_clean_fields(api):
    plan = runtime.prepare_cleanup(api.run, "tester", {"cerebro-tasks"})
    with pytest.raises(runtime.CleanupIncompleteError, match="incomplete"):
        with runtime.transaction(api.run, plan):
            api.config()["plugins"]["disabled"] = [runtime.PLUGIN]
            runtime.verify_cleanup(api.run, plan)
    assert runtime.PLUGIN in api.config()["plugins"]["disabled"]


def test_cleanup_nonpersistent_official_command_is_an_error(api):
    plan = runtime.prepare_cleanup(api.run, "tester", {"cerebro-notes"})
    def no_write(args):
        return "Saved" if args[2:4] == ["config", "set"] else api.run(args)
    with pytest.raises(runtime.RuntimeConfigurationError, match="did not persist"):
        with runtime.transaction(no_write, plan):
            runtime.verify_cleanup(no_write, plan)
    assert runtime.PLUGIN in api.config()["plugins"]["enabled"]


def test_real_hermes_section_guard_and_leaf_cleanup(api):
    with pytest.raises(subprocess.CalledProcessError):
        api.run(["-p", "tester", "config", "set", "platform_toolsets", '{"cli":[]}'])
    plan = runtime.prepare_cleanup(api.run, "tester", {"cerebro-notes", "cerebro-companies"})
    assert "platform_toolsets.cli" in plan["changes"]
    with runtime.transaction(api.run, plan):
        runtime.verify_cleanup(api.run, plan)
    writes = [args[4] for args in api.calls if args[2:4] == ["config", "set"]]
    assert writes.count("platform_toolsets") == 1  # Only the deliberate rejected probe.
    assert "platform_toolsets.cli" in writes
    assert api.config()["platform_toolsets"]["telegram"] == ["web"]


def test_cleanup_escaped_platform_names_and_concurrent_other_platform(api):
    api.config()["platform_toolsets"]["custom.platform"] = ["cerebro-tasks", "unrelated"]
    plan = runtime.prepare_cleanup(api.run, "tester", {"cerebro-tasks"})
    assert "platform_toolsets.custom\\.platform" in plan["changes"]
    with pytest.raises(OSError):
        with runtime.transaction(api.run, plan):
            api.config()["platform_toolsets"]["telegram"].append("concurrent-toolset")
            raise OSError("Publication failed")
    assert api.config()["platform_toolsets"]["custom.platform"] == ["cerebro-tasks", "unrelated"]
    assert api.config()["platform_toolsets"]["telegram"] == ["web", "concurrent-toolset"]


@pytest.mark.parametrize("after_write", [False, True])
def test_cleanup_rolls_back_multiple_leaf_writes(api, after_write):
    api.config()["platform_toolsets"]["telegram"] = ["cerebro-tasks", "web"]
    api.config()["known_plugin_toolsets"]["cli"].append("cerebro-tasks")
    before = api.snapshot()
    plan = runtime.prepare_cleanup(api.run, "tester", {"cerebro-tasks", "cerebro-notes"})
    api.fail_key = "known_plugin_toolsets.cli"
    api.fail_after_write = after_write
    with pytest.raises(runtime.RuntimeConfigurationError):
        with runtime.transaction(api.run, plan):
            pass
    assert api.snapshot() == before


@pytest.mark.parametrize("platform", ["", " trailing ", "line\nbreak"])
def test_cleanup_rejects_unsafe_platform_paths_before_writes(api, platform):
    api.config()["platform_toolsets"][platform] = ["cerebro-tasks"]
    before = api.snapshot()
    with pytest.raises(runtime.RuntimeConfigurationError, match="platform keys are unsupported"):
        runtime.prepare_cleanup(api.run, "tester", {"cerebro-tasks"})
    assert api.snapshot() == before
    assert all(args[2:4] == ["config", "get"] for args in api.calls)
