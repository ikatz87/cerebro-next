"""Exercise profile discovery, native registration and the JSON execution boundary."""

import importlib.util
import json
import os
from pathlib import Path
import runpy
import shutil
import site
import subprocess
import sys
from types import SimpleNamespace
from uuid import uuid4

import pytest

from cerebro.core.modules import install_new_workspace_module
from cerebro.application.operations import Operation, Parameter
from cerebro.integrations import native_bridge
from cerebro.native_tools import Effect, NativeToolEngine, ToolGroup, ToolRegistry
from scripts import next_install

PLUGIN = Path(__file__).resolve().parents[1] / "integrations/hermes/cerebro-notes"
CREATE = "cerebro_notes_create"
GET = "cerebro_notes_get"
SEARCH = "cerebro_notes_search"
UPDATE = "cerebro_notes_update"


class PluginContext:
    """Capture the public Hermes register_tool contract."""

    def __init__(self):
        self.tools = {}

    def register_tool(self, *, name, toolset, schema, handler):
        assert name not in self.tools
        self.tools[name] = (schema, handler, toolset)

    def call(self, name, args, **context):
        return json.loads(self.tools[name][1](args, **context))


def write_release(prefix, character, installer):
    release = prefix / "releases" / f"ng-{character * 40}"
    python = release / "venv/bin/python"
    python.parent.mkdir(parents=True)
    python.symlink_to(Path(sys.executable).resolve())
    (release / "next_install.py").write_text(installer)
    next_install._activate(prefix, release.name)
    return release


@pytest.fixture
def integration(tmp_path, monkeypatch):
    prefix = tmp_path / "next"
    workspace = prefix / "workspace"
    def system_owners(path):
        info = path.lstat()
        if path in {Path("/"), Path("/tmp")} and info.st_uid == 65534:
            return SimpleNamespace(st_uid=0, st_mode=info.st_mode)
        return info

    monkeypatch.setattr(next_install, "_ancestor_stat", system_owners)
    next_install._init(prefix, workspace)
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    install_new_workspace_module(workspace, "notes")

    # Use the real managed launcher and dispatcher with editable source for this test.
    source = str(PLUGIN.parents[2])
    installer = (
        f"import sys; sys.path.insert(0, {source!r}); sys.path.extend({site.getsitepackages()!r})\n"
        "import os\n"
        f"os.environ['XDG_STATE_HOME'] = {os.environ['XDG_STATE_HOME']!r}\n"
        "from pathlib import Path\n"
        "from importlib import metadata\n"
        "from scripts import next_install\n"
        "assert sys.argv[1] == '_launch' and sys.argv[3] == 'native-tools'\n"
        "metadata.version = lambda name: '0.4.28' if name == 'cerebro-next' else '0.0.0'\n"
        "next_install._launch(Path(sys.argv[2]), sys.argv[3:])\n"
    )
    write_release(prefix, "a", installer)
    profile = tmp_path / "hermes/profiles/cerebro_next"
    directory = profile / "plugins/cerebro-notes"
    shutil.copytree(PLUGIN, directory)
    assert not (profile.parent / "default/plugins/cerebro-notes").exists()
    manifest = (directory / "plugin.yaml").read_text()
    assert "name: cerebro-notes\n" in manifest
    assert "provides_tools" not in manifest
    spec = importlib.util.spec_from_file_location("hermes_cerebro_notes", directory / "__init__.py")
    plugin = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(plugin)

    def configure(effects=None, groups=("notes",)):
        binding = {"install_prefix": str(prefix), "groups": list(groups)}
        if effects is not None:
            binding["allowed_effects"] = effects
        (directory / "binding.json").write_text(json.dumps(binding))
        ctx = PluginContext()
        plugin.register(ctx)
        return ctx

    return plugin, configure, prefix, workspace, installer


def test_exact_registry_and_notes_lifecycle(integration, tmp_path, monkeypatch):
    _, configure, prefix, workspace, installer = integration
    ctx = configure(["read", "write"])
    schema = {tool.name: tool.as_function_tool()["function"] for tool in NativeToolEngine(workspace).list_tools(group="notes")}
    assert {name: entry[0] for name, entry in ctx.tools.items()} == schema
    assert set(ctx.tools) == {CREATE, GET, SEARCH, UPDATE}

    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    install_new_workspace_module(other, "notes")
    monkeypatch.chdir(other)
    monkeypatch.setenv("HERMES_HOME", str(other))
    legacy = other / "cerebro"
    legacy.write_text("#!/bin/sh\ntouch legacy-called\nexit 1\n")
    legacy.chmod(0o700)
    monkeypatch.setenv("PATH", str(other))

    created = ctx.call(CREATE, {"title": "Hermes test", "content": "Original", "tags": [" CAFÉ ", "cafe\u0301"]})
    assert created["status"] == "ok"
    note_id = created["data"]["id"]
    assert created["data"]["tags"] == ["café"]
    assert ctx.call(GET, {"note_id": note_id}, workspace=str(other))["data"]["content"] == "Original"
    assert ctx.call(SEARCH, {"query": "Hermes test"})["data"]["items"][0]["id"] == note_id
    assert ctx.call(GET, {"note_id": note_id, "workspace": str(other)})["error"]["code"] == "invalid_arguments"
    assert ctx.call(GET, {"note_id": "invalid"})["error"]["code"] == "invalid_uuid"
    assert ctx.call(GET, {"note_id": str(uuid4())})["error"]["code"] == "note_not_found"
    assert NativeToolEngine(other, allowed_effects=(Effect.READ,)).execute(GET, {"note_id": note_id})["status"] == "rejected"

    # The same handler follows a new active interpreter using the stable launcher.
    old_release = prefix / (prefix / "current").readlink()
    write_release(prefix, "b", installer)
    (old_release / "next_install.py").write_text("raise SystemExit(31)\n")
    updated = ctx.call(UPDATE, {"note_id": note_id, "content": "Updated"})
    assert updated["status"] == "ok" and updated["data"]["changed"]
    assert configure(["read"]).call(GET, {"note_id": note_id})["data"]["content"] == "Updated"
    assert not (other / "legacy-called").exists()


def test_authorization_and_unavailable_installation(integration):
    plugin, configure, prefix, _, _ = integration
    for effects in (None, ["read"]):
        ctx = configure(effects)
        result = ctx.call(CREATE, {"title": "Denied", "content": "Denied"}, allowed_effects=["write"])
        assert result["status"] == "rejected"
        assert result["error"]["code"] == "not_authorized"
    assert ctx.call(SEARCH, {"query": "Denied"})["data"]["items"] == []

    (prefix / "current").unlink()
    result = ctx.call(GET, {"note_id": str(uuid4())})
    assert result["status"] == "rejected"
    assert result["error"]["code"] == "cerebro_unavailable"
    empty = PluginContext()
    with pytest.raises(RuntimeError, match="available Cerebro Next installation"):
        plugin.register(empty)
    assert not empty.tools


def test_schema_mismatch_and_ambiguous_write_are_never_retried(integration, monkeypatch):
    plugin, configure, prefix, workspace, installer = integration
    ctx = configure(["read", "write"])
    changed = installer.replace(
        "next_install._launch",
        "from cerebro.integrations import native_bridge\n"
        "original = native_bridge._definition\n"
        "native_bridge._definition = lambda tool: {**original(tool), 'revision': 'changed'}\n"
        "next_install._launch",
    )
    write_release(prefix, "b", changed)
    result = ctx.call(CREATE, {"title": "Blocked", "content": "Stale definition"})
    assert result["error"]["code"] == "tool_definition_changed"
    assert NativeToolEngine(workspace, allowed_effects=(Effect.READ,)).execute(
        SEARCH, {"query": "Blocked"},
    )["data"]["items"] == []

    calls = []

    def time_out(command, **kwargs):
        calls.append(command)
        raise subprocess.TimeoutExpired(command, kwargs["timeout"])

    monkeypatch.setattr(plugin.subprocess, "run", time_out)
    result = ctx.call(CREATE, {"title": "Ambiguous", "content": "Timed out"})
    assert result["status"] == "commit_unknown"
    assert calls == [[str(prefix / "bin/cerebro-next"), "native-tools", "--group", "notes",
                      "--allow-effect", "read", "--allow-effect", "write"]]


EXTRA_TOOL = """\
from cerebro import native_tools
from cerebro.application.operations import Operation, Parameter
from cerebro.native_tools import Effect, ToolGroup
production_registry = native_tools._production_registry

def extend_registry():
    registry = production_registry()
    registry.register_group(ToolGroup("test_catalog", "Disposable test-only catalog."))
    registry.register(Operation(
        "cerebro_test_catalog_find", "Find a fixture item.", "test_catalog", Effect.READ,
        lambda workspace, query: {"item": query, "workspace_matches": workspace == workspace.parent / "workspace"},
        {"query": Parameter("string", "Item query.", min_length=1)}, ("query",),
    ))
    return registry

native_tools._production_registry = extend_registry
"""


def test_new_group_is_discovered_after_upgrade_without_plugin_changes(integration):
    _, configure, prefix, _, installer = integration
    assert set(configure(["read"]).tools) == {CREATE, GET, SEARCH, UPDATE}
    with pytest.raises(RuntimeError, match="configured groups"):
        configure(["read"], ["test_catalog"])

    extended = installer.replace("next_install._launch", EXTRA_TOOL + "\nnext_install._launch")
    write_release(prefix, "b", extended)
    new_tool = "cerebro_test_catalog_find"
    both = configure(["read"], ["test_catalog", "notes"])
    assert list(both.tools) == sorted({CREATE, GET, SEARCH, UPDATE, new_tool})
    assert both.tools[new_tool][2] == "cerebro-test-catalog"
    assert {both.tools[name][2] for name in (CREATE, GET, SEARCH, UPDATE)} == {"cerebro-notes"}
    assert both.call(new_tool, {"query": "fixture"}) == {
        "status": "ok", "data": {"item": "fixture", "workspace_matches": True},
    }
    assert both.call(new_tool, {"query": "x", "install_prefix": "/ignored"})["error"]["code"] == "invalid_arguments"
    assert set(configure(["read"], ["test_catalog"]).tools) == {new_tool}
    assert set(configure(["read"]).tools) == {CREATE, GET, SEARCH, UPDATE}
    assert configure(groups=["test_catalog"]).call(new_tool, {"query": "x"})["error"]["code"] == "not_authorized"


def test_registry_selection_and_bridge_rejections(tmp_path):
    registry = ToolRegistry()
    registry.register_group(ToolGroup("fixture", "A test-only group."))
    registry.register_group(ToolGroup("other", "An empty test group."))
    calls = []
    operation = Operation("cerebro_fixture_echo", "Echo text.", "fixture", Effect.WRITE,
                          lambda root, text: {"call": calls.append((root, text))},
                          {"text": Parameter("string", "Example text.")}, ("text",))
    registry.register(operation)
    with pytest.raises(ValueError, match="Duplicate operation"):
        registry.register(operation)
    with pytest.raises(ValueError, match="unique lowercase identifier"):
        registry.register_group(ToolGroup("fixture", "Duplicate."))

    engine = NativeToolEngine(tmp_path, registry=registry, allowed_effects=[Effect.WRITE])
    discover = {"protocol": 1, "action": "discover"}
    data = native_bridge.dispatch(engine, discover)["data"]
    assert [group["name"] for group in data["groups"]] == ["fixture", "other"]
    assert data["groups"][0]["description"] == "A test-only group."
    assert [tool["schema"]["name"] for tool in data["tools"]] == [operation.name]
    for name, kwargs, code in (
        (operation.name, {"groups": ["other"]}, "unknown_tool"),
        ("unknown", {}, "unknown_tool"),
        (CREATE, {"groups": ["missing"]}, "unknown_group"),
    ):
        assert native_bridge.dispatch(engine, {**discover, "names": [name]}, **kwargs)["error"]["code"] == code

    tool, = native_bridge.dispatch(engine, {**discover, "names": [operation.name]}, groups=["fixture"])["data"]["tools"]
    assert tool["schema"] == engine.get_tool(operation.name).as_function_tool()["function"]
    execute = {"protocol": 1, "action": "execute", "name": operation.name,
               "revision": tool["revision"], "arguments": {"text": "value"}}
    for request, groups, code in (
        ({**execute, "effects": ["write"]}, [], "invalid_request"),
        ({**execute, "workspace": str(tmp_path)}, [], "invalid_request"),
        ({**execute, "protocol": True}, [], "invalid_request"),
        ({**execute, "action": "import"}, [], "invalid_request"),
        ({**execute, "name": "unknown"}, [], "unknown_tool"),
        (execute, ["other"], "unknown_tool"),
        ({**execute, "revision": "wrong"}, [], "tool_definition_changed"),
        ({**execute, "arguments": {"text": "value", "path": "/elsewhere"}}, [], "invalid_arguments"),
    ):
        assert native_bridge.dispatch(engine, request, groups=groups)["error"]["code"] == code

    denied = NativeToolEngine(tmp_path, registry=registry)
    assert native_bridge.dispatch(denied, execute)["error"]["code"] == "not_authorized"
    assert calls == []
    assert native_bridge.dispatch(engine, execute, groups=["fixture"])["status"] == "ok"
    assert calls == [(tmp_path, "value")]


@pytest.mark.parametrize("raw", [
    '{"protocol":1,"action":"discover","action":"execute"}',
    '{"protocol":1,"action":"discover","names":[NaN]}',
    '[]',
    '{',
])
def test_bridge_invalid_json_is_structured(raw, tmp_path, monkeypatch, capsys):
    from io import StringIO

    monkeypatch.setattr(sys, "stdin", StringIO(raw))
    native_bridge.serve(tmp_path, [])
    assert json.loads(capsys.readouterr().out)["error"]["code"] == "invalid_request"


def test_binding_is_read_from_the_installed_profile(integration, tmp_path, monkeypatch):
    plugin, configure, prefix, _, _ = integration
    primary = configure(["read", "write"])
    path = tmp_path / "hermes/profiles/control/plugins/cerebro-notes"
    shutil.copytree(PLUGIN, path)
    control_spec = importlib.util.spec_from_file_location("hermes_cerebro_control", path / "__init__.py")
    control = importlib.util.module_from_spec(control_spec)
    control_spec.loader.exec_module(control)
    monkeypatch.setenv("HERMES_HOME", str(Path(plugin.__file__).parents[2]))
    with pytest.raises(RuntimeError, match="configured groups"):
        control.register(PluginContext())
    config = path / "binding.json"
    config.symlink_to(Path(plugin.__file__).with_name("binding.json"))
    with pytest.raises(RuntimeError, match="configured groups"):
        control.register(PluginContext())

    config.unlink()
    config.write_text(json.dumps({"install_prefix": str(prefix), "groups": ["notes"], "allowed_effects": ["read"]}))
    isolated = PluginContext()
    control.register(isolated)
    values = {"title": "Primary only", "content": "Write permission"}
    assert isolated.call(CREATE, values)["error"]["code"] == "not_authorized"
    assert primary.call(CREATE, values)["status"] == "ok"


@pytest.mark.parametrize("groups", [
    ("tasks",), ("calendar",), ("tasks", "calendar"), ("contacts",), ("companies",), ("contacts", "companies"), ("notes",), ("learning",), ("projects",), ("learning", "projects"), ("notes", "learning", "projects"),
])
def test_production_groups_and_generated_doctor_manifest(integration, groups):
    plugin, configure, _, workspace, _ = integration
    engine = NativeToolEngine(workspace)
    assert [group.name for group in engine.list_groups()] == ["calendar", "companies", "contacts", "learning", "notes", "projects", "tasks", "timeline"]
    ctx = configure(["read"], groups)
    selected = {tool.name: tool for tool in engine.list_tools() if tool.group in groups}
    assert {tool.group for tool in selected.values()} == set(groups)
    assert set(ctx.tools) == set(selected)
    for name, (schema, _, toolset) in ctx.tools.items():
        tool = selected[name]
        assert schema == tool.as_function_tool()["function"]
        assert toolset == f"cerebro-{tool.group}"

    render = runpy.run_path(str(PLUGIN.parent / "render_manifest.py"))["render"]
    directory = Path(plugin.__file__).parent
    manifest = render(PLUGIN / "plugin.yaml", directory)
    base, names = manifest.split("provides_tools:\n")
    assert base == (PLUGIN / "plugin.yaml").read_text()
    assert [json.loads(line.removeprefix("  - ")) for line in names.splitlines()] == sorted(ctx.tools)
    assert "allowed_effects" not in manifest
    assert str(workspace) not in manifest
