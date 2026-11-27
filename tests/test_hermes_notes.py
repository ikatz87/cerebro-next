"""Exercise profile discovery, native registration and the JSON execution boundary."""

import importlib.util
import json
from pathlib import Path
import shutil
import site
import subprocess
import sys
from types import SimpleNamespace
from uuid import uuid4

import pytest

from cerebro.core.modules import install_new_workspace_module
from cerebro.native_tools import Effect, NativeToolEngine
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
        assert toolset == "cerebro-notes"
        assert name not in self.tools
        self.tools[name] = (schema, handler)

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
        "from pathlib import Path\n"
        "from importlib import metadata\n"
        "from scripts import next_install\n"
        "assert sys.argv[1] == '_launch' and sys.argv[3:] == ['hermes-notes']\n"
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
    assert {line.strip().removeprefix("- ") for line in manifest.splitlines() if line.startswith("  - ")} == {
        CREATE, GET, SEARCH, UPDATE,
    }
    spec = importlib.util.spec_from_file_location("hermes_cerebro_notes", directory / "__init__.py")
    plugin = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(plugin)

    def configure(effects=None):
        binding = {"install_prefix": str(prefix)}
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
    schema = {tool.name: tool.as_function_tool()["function"] for tool in NativeToolEngine(workspace).list_tools()}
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
        "from cerebro.integrations import hermes_notes\n"
        "original = hermes_notes._definition\n"
        "hermes_notes._definition = lambda *args: {**original(*args), 'revision': 'changed'}\n"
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
    assert calls == [[str(prefix / "bin/cerebro-next"), "hermes-notes"]]
