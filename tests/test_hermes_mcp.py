"""Fixture-based Hermes format verification, not Hermes runtime acceptance."""

import asyncio
import json
from types import SimpleNamespace

import pytest
import yaml

from test_mcp_bindings import environment as environment
from test_mcp_server import managed as managed
from cerebro.core import profiles, workspaces
from cerebro.integrations import hermes_mcp as hermes, mcp_bindings as bindings, mcp_server


@pytest.fixture
def setup(environment):
    env = environment
    root = env.first.parent / "hermes"
    root.mkdir(mode=0o700)
    (root / "profiles").mkdir(mode=0o700)
    for name in ("personal", "office"):
        path = root / "profiles" / name
        path.mkdir(mode=0o700, parents=True)
        config = path / "config.yaml"
        config.write_text('# Preserve model\nmodel: unchanged\nplugins:\n  native-tools: true\nmcp_servers:\n  other:\n    command: /unrelated\n')
        config.chmod(0o600)
    return SimpleNamespace(**vars(env), hermes_root=root)


def options(env, command="install", **kwargs):
    return SimpleNamespace(command=command, profile="personal", hermes_root=str(env.hermes_root),
                           workspace=kwargs.pop("workspace", "First"), module=kwargs.pop("module", ["all"]),
                           allow_write=kwargs.pop("allow_write", False), share=kwargs.pop("share", False),
                           yes=kwargs.pop("yes", True), **kwargs)


def run(env, command="install", **kwargs):
    return hermes.execute(env.prefix, options(env, command, **kwargs))


def config(env, profile="personal"):
    return env.hermes_root / "profiles" / profile / "config.yaml"


def test_plan_consent_and_concrete_grants(setup, capsys):
    env = setup
    before = config(env).read_bytes()
    with pytest.raises(profiles.ProfileError, match="--yes"):
        run(env, yes=False)
    plan = json.loads(capsys.readouterr().err)["plan"]
    assert plan["workspace_path"] == str(env.first) and plan["modules"] == ["notes"]
    assert plan["effects"] == ["read"]
    assert not bindings.config_path().exists() and config(env).read_bytes() == before
    result = run(env)
    assert result["binding"]["modules"] == ["notes"]
    assert result["binding"]["effects"] == ["read"]
    assert config(env).with_name(result["backup"]).read_bytes() == before
    loaded = yaml.safe_load(config(env).read_text())
    assert loaded["model"] == "unchanged" and loaded["plugins"] == {"native-tools": True}
    assert loaded["mcp_servers"]["other"] == {"command": "/unrelated"}
    assert config(env).read_text().startswith('# Preserve model\nmodel: unchanged\n')
    assert run(env)["binding"] == result["binding"]
    assert len(list(config(env).parent.glob('*backup*'))) == 1
    assert run(env, "status")["state"] == "configured"


@pytest.mark.parametrize("content", ["", "{}\n", "model: x\n", "mcp_servers: {}\n"])
def test_fresh_configuration(setup, content):
    config(setup).write_text(content)
    assert run(setup)["state"] == "configured"
    assert run(setup)["backup"] is None
    assert run(setup, "uninstall")["state"] == "uninstalled"
    assert run(setup, "uninstall")["backup"] is None


def test_two_profiles_write_sharing_and_no_rebind(setup):
    env = setup
    first = run(env, module=["notes"], allow_write=True)["binding"]
    opt = options(env, workspace="Second")
    opt.profile = "office"
    second = hermes.execute(env.prefix, opt)["binding"]
    assert first["workspace_uuid"] != second["workspace_uuid"]
    assert second["effects"] == ["read"]
    with pytest.raises(profiles.ProfileError, match="cannot be rebound"):
        run(env, workspace="Second")
    hermes.execute(env.prefix, options(env, "uninstall"))
    opt.workspace = "Second"
    with pytest.raises(profiles.ProfileError, match="sharing"):
        run(env, workspace="Second")
    assert run(env, workspace="Second", share=True)["binding"]["sharing_authorized"]
    assert first["id"] != run(env, workspace="Second", share=True)["binding"]["id"]


def test_update_uninstall_and_status(setup):
    env = setup
    assert run(env, "status")["state"] == "absent"
    with pytest.raises(profiles.ProfileError, match="No managed"):
        run(env, "update")
    initial = run(env)["binding"]
    updated = run(env, "update", allow_write=True)["binding"]
    assert updated["id"] == initial["id"] and updated["revision"] == 2
    assert "--allow-write" in yaml.safe_load(config(env).read_text())["mcp_servers"][hermes.SERVER]["args"]
    with pytest.raises(profiles.ProfileError, match="--yes"):
        run(env, "uninstall", yes=False)
    assert run(env, "uninstall")["state"] == "uninstalled"
    assert profiles.require_registration(env.first)
    remaining = yaml.safe_load(config(env).read_text())
    assert remaining["plugins"] == {"native-tools": True} and "other" in remaining["mcp_servers"]
    with bindings.store() as state:
        assert bindings.lookup(state, initial["id"])["state"] == "revoked"
    assert run(env, "status")["state"] == "absent"


@pytest.mark.parametrize("content", ["mcpServers: {}", "mcp_servers: []", "mcp_servers: null", "a: 1\na: 2",
    "mcp_servers: {other: {command: x}}", "a: &anchor {}\nb: *anchor", "a: !!str x", "---\na: b\n---\nc: d",
    "mcp_servers:\n  cerebro-next:\n    command: /someone-else", "[one, two]", "a: {1: bad}"])
def test_unsupported_and_conflicts_never_create_binding(setup, content):
    config(setup).write_text(content)
    with pytest.raises(profiles.ProfileError):
        run(setup)
    assert not bindings.config_path().exists()
    assert config(setup).read_text() == content


@pytest.mark.parametrize("name", ["../personal", "Personal", "unknown"])
def test_unknown_unsafe_profile(setup, name):
    opt = options(setup)
    opt.profile = name
    with pytest.raises((profiles.ProfileError, OSError)):
        hermes.execute(setup.prefix, opt)
    assert not bindings.config_path().exists()


def test_conflicting_files_and_environment(setup, monkeypatch):
    opt = options(setup)
    opt.hermes_root = None
    monkeypatch.setenv("HERMES_HOME", str(setup.hermes_root))
    with pytest.raises(profiles.ProfileError, match="explicit --hermes-root"):
        hermes.execute(setup.prefix, opt)
    config(setup).with_name("mcp.json").write_text('{}')
    with pytest.raises(profiles.ProfileError, match="Conflicting"):
        run(setup)


@pytest.mark.parametrize("stage", ["backup", "replace", "fsync", "uninstall"])
def test_interrupted_publication_safe_retry(setup, monkeypatch, stage):
    env = setup
    initial = run(env)["binding"] if stage in {"replace", "fsync", "uninstall"} else None
    publish = hermes._publish_file
    original = config(env).read_bytes()
    def fail(fd, name, content, **kwargs):
        if stage == "backup" or name == "config.yaml":
            if stage == "fsync":
                publish(fd, name, content, **kwargs)
            raise OSError("Simulated interruption")
        return publish(fd, name, content, **kwargs)
    monkeypatch.setattr(hermes, "_publish_file", fail)
    action = "uninstall" if stage == "uninstall" else "install"
    with pytest.raises((profiles.ProfileError, OSError)):
        run(env, action, allow_write=True)
    with bindings.store() as state:
        binding = state["bindings"][0]
        assert len(state["bindings"]) == 1
        assert binding["state"] == ("revoked" if stage == "uninstall" else "enabled")
    if stage != "fsync":
        assert config(env).read_bytes() == original
    if stage == "replace":
        assert run(env, "status")["state"] == "configuration_pending"
    monkeypatch.setattr(hermes, "_publish_file", publish)
    result = run(env, action, allow_write=True)
    assert result["state"] == ("uninstalled" if stage == "uninstall" else "configured")
    if stage != "uninstall":
        assert result["binding"]["id"] == binding["id"]
    if initial:
        assert initial["id"] == binding["id"]


def test_concurrent_edit_is_preserved(setup, monkeypatch):
    publish = hermes._publish_file
    path = config(setup)
    def edit(fd, name, content, **kwargs):
        publish(fd, name, content, **kwargs)
        if "backup" in name:
            path.write_text("model: externally-changed\n")
    monkeypatch.setattr(hermes, "_publish_file", edit)
    with pytest.raises(profiles.ProfileError, match="changed after backup"):
        run(setup)
    assert path.read_text() == "model: externally-changed\n"


def test_cli_routing_and_generated_stdio(setup, managed, capsys):
    from mcp import Client
    from mcp.client.stdio import StdioServerParameters
    env = setup
    launcher, legacy = managed
    args = ["install", "--profile", "personal", "--hermes-root", str(env.hermes_root),
            "--workspace", "First", "--module", "notes", "--allow-write", "--yes"]
    mcp_server.serve(env.second, args, install_prefix=launcher.parent.parent)
    result = json.loads(capsys.readouterr().out)["data"]
    assert result["state"] == "configured"
    entry = yaml.safe_load(config(env).read_text())["mcp_servers"][hermes.SERVER]
    legacy.rename(legacy.with_name("retained"))
    workspaces.activate("Second")
    async def check():
        async with asyncio.timeout(20):
            async with Client(StdioServerParameters(**entry, cwd=str(env.second))) as client:
                assert "cerebro_notes_create" in {t.name for t in (await client.list_tools()).tools}
                response = await client.call_tool("cerebro_notes_create", {"title": "A4", "content": "first only"})
                assert response.structured_content["status"] == "ok"
    asyncio.run(check())


def test_unrelated_mcp_bytes_and_readable_file_preserved(setup):
    path = config(setup)
    before = '# Header\nmodel: "x" # comment\nmcp_servers:\n  other: {command: /unrelated} # keep\nprovider: unchanged\n'
    path.write_text(before)
    path.chmod(0o644)
    run(setup)
    after = path.read_text()
    assert '  other: {command: /unrelated} # keep\n' in after
    assert after.startswith('# Header\nmodel: "x" # comment\n') and after.endswith('provider: unchanged\n')
    run(setup, "uninstall")
    assert path.read_text() == before


@pytest.mark.parametrize("kind", ["symlink", "hardlink", "writable", "profile_symlink", "tombstone"])
def test_unsafe_profile_files(setup, kind):
    import os
    env = setup
    path = config(env)
    if kind == "symlink":
        target = path.with_name("original")
        path.rename(target)
        path.symlink_to(target)
    elif kind == "hardlink":
        os.link(path, path.with_name("original"))
    elif kind == "writable":
        path.chmod(0o666)
    elif kind == "profile_symlink":
        target = path.parent.with_name("retained")
        path.parent.rename(target)
        path.parent.symlink_to(target)
    else:
        tombstones = env.hermes_root / "profiles/.deleted"
        tombstones.mkdir(mode=0o700)
        (tombstones / "personal").write_text("deleted\n")
    with pytest.raises((profiles.ProfileError, OSError)):
        run(env)
    assert not bindings.config_path().exists()


def test_installed_harness_with_managed_launcher(managed, tmp_path):
    import subprocess
    import sys
    from pathlib import Path
    script = Path(__file__).resolve().parents[1] / "scripts/check_hermes_mcp.py"
    result = subprocess.run([sys.executable, "-I", str(script), "--launcher", str(managed[0])],
                            cwd=tmp_path, text=True, capture_output=True, timeout=120)
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert json.loads(result.stdout)["status"] == "ok"


def test_identity_change_since_plan_never_persists_binding(setup, monkeypatch):
    original = hermes.require_registration
    def changed(root):
        record = dict(original(root))
        record["profile_id"] = profiles.require_registration(setup.second)["profile_id"]
        return record
    monkeypatch.setattr(hermes, "require_registration", changed)
    before = config(setup).read_bytes()
    with pytest.raises(profiles.ProfileError, match="identity changed"):
        run(setup)
    with bindings.store() as state:
        assert not state["bindings"]
    assert config(setup).read_bytes() == before


def test_permission_expansion_requires_complete_confirmation(setup):
    from cerebro.core import modules
    env = setup
    initial = run(env, module=["notes"])["binding"]
    modules.install_new_workspace_module(env.first, "tasks")
    with pytest.raises(profiles.ProfileError, match="--yes"):
        run(env, "update", allow_write=True, yes=False)
    with bindings.store() as state:
        assert bindings.lookup(state, initial["id"]) == initial
    expanded = run(env, "update", allow_write=True)["binding"]
    assert expanded["modules"] == ["notes", "tasks"]
    assert expanded["effects"] == ["read", "write"] and expanded["revision"] == 2


def test_ambiguous_active_bindings_are_not_adopted(setup):
    env = setup
    run(env)
    bindings.authorize(env.prefix, env.first, f"hermes:{config(env).parent}", ["notes"])
    before = config(env).read_bytes()
    with pytest.raises(profiles.ProfileError, match="Multiple active"):
        run(env)
    assert config(env).read_bytes() == before


def test_default_profile_custom_root_and_unknown_workspace(setup, monkeypatch):
    env = setup
    path = env.hermes_root / "config.yaml"
    path.write_text("model: unchanged\n")
    path.chmod(0o600)
    opt = options(env, workspace="Missing")
    opt.profile = "default"
    monkeypatch.setenv("HERMES_HOME", "/ignored/explicit-root-wins")
    with pytest.raises(profiles.ProfileError):
        hermes.execute(env.prefix, opt)
    assert not bindings.config_path().exists()
    opt.workspace = "First"
    result = hermes.execute(env.prefix, opt)
    assert result["plan"]["profile_path"] == str(env.hermes_root)


@pytest.mark.parametrize("selector", ["process", "profile_dotenv", "root_dotenv", "managed_marker", "managed_environment", "managed_directory"])
def test_alternate_backends_and_overlays_rejected_before_changes(setup, monkeypatch, selector):
    env = setup
    if selector == "process":
        monkeypatch.setenv("HERMES_CONFIG_BACKEND", "remote")
    elif selector in {"profile_dotenv", "root_dotenv"}:
        directory = config(env).parent if selector == "profile_dotenv" else env.hermes_root
        path = directory / ".env"
        path.write_text('API_KEY=secret-fixture-never-print\nHERMES_CONFIG_BACKEND=remote\n')
        path.chmod(0o600)
    elif selector == "managed_marker":
        (config(env).parent / ".managed").write_text("nixos")
    elif selector == "managed_environment":
        monkeypatch.setenv("HERMES_MANAGED", "nixos")
    else:
        monkeypatch.setenv("HERMES_MANAGED_DIR", "/unsupported-overlay")
    before = config(env).read_bytes()
    with pytest.raises(profiles.ProfileError) as error:
        run(env)
    assert error.value.code == "invalid_hermes_configuration"
    assert "secret-fixture" not in str(error.value)
    assert not bindings.config_path().exists() and config(env).read_bytes() == before


@pytest.mark.parametrize("entry", [
    {"command": "/legacy/bin/cerebro", "args": ["mcp", "serve"]},
    {"command": "/legacy/bin/cerebro-next", "args": ["mcp", "serve"]},
    {"command": "/usr/bin/python3", "args": ["-m", "cerebro", "mcp", "serve"]},
    {"command": "/bin/sh", "args": ["-c", "exec /legacy/bin/cerebro mcp serve"]},
    {"command": "/scripts/start-cerebro.sh", "args": []},
])
def test_legacy_mcp_any_key_stops_before_mutation(setup, entry):
    original = config(setup).read_bytes()
    data = yaml.safe_load(original)
    data["mcp_servers"]["arbitrary-agent-name"] = entry
    config(setup).write_text(yaml.safe_dump(data))
    before = config(setup).read_bytes()
    with pytest.raises(profiles.ProfileError, match="arbitrary-agent-name") as caught:
        run(setup)
    assert caught.value.code == "legacy_mcp_conflict"
    assert config(setup).read_bytes() == before and not bindings.config_path().exists()
    assert not list(config(setup).parent.glob("*backup*"))


def test_hermes_permission_diagnostics_name_path_and_policy(setup):
    parent = setup.hermes_root / "profiles"
    parent.chmod(0o775)
    with pytest.raises(profiles.ProfileError) as caught:
        run(setup)
    assert caught.value.code == "unsafe_permissions"
    text = str(caught.value)
    assert str(parent) in text and "0775" in text and "uid" in text and "owner-authorized" in text
    assert parent.stat().st_mode & 0o777 == 0o775
    assert not bindings.config_path().exists()


@pytest.mark.parametrize("command", ["update", "uninstall"])
def test_legacy_conflict_preserves_existing_binding_and_configuration(setup, command):
    run(setup)
    data = yaml.safe_load(config(setup).read_text())
    data["mcp_servers"]["old-alias"] = {"command": "/legacy/bin/cerebro", "args": ["mcp", "serve"]}
    config(setup).write_text(yaml.safe_dump(data))
    before_config = config(setup).read_bytes()
    before_bindings = bindings.config_path().read_bytes()
    with pytest.raises(profiles.ProfileError) as caught:
        run(setup, command)
    assert caught.value.code == "legacy_mcp_conflict"
    assert config(setup).read_bytes() == before_config
    assert bindings.config_path().read_bytes() == before_bindings


def test_legacy_managed_entry_preserves_grants_and_revocation(setup):
    binding = run(setup)["binding"]
    original = config(setup).read_bytes()
    legacy = hermes.render(original, None)
    legacy = hermes.render(legacy, hermes.entry_for(setup.prefix, binding, server=hermes.LEGACY_SERVER),
                           server=hermes.LEGACY_SERVER)
    config(setup).write_bytes(legacy)
    assert run(setup, "status")["state"] == "configured"
    assert run(setup)["binding"] == binding
    assert config(setup).read_bytes() == legacy

    both = hermes.render(legacy, hermes.entry_for(setup.prefix, binding))
    config(setup).write_bytes(both)
    with pytest.raises(profiles.ProfileError, match="Both cerebro"):
        run(setup, "uninstall")
    assert config(setup).read_bytes() == both

    config(setup).write_bytes(legacy)
    bindings.revoke(setup.prefix, binding["id"])
    assert run(setup, "status")["state"] == "revoked"
    assert run(setup, "uninstall")["state"] == "uninstalled"
    with bindings.store() as state:
        assert bindings.lookup(state, binding["id"])["state"] == "revoked"


def test_stale_profile_requires_explicit_fresh_grant(setup):
    env = setup
    original = config(env).read_bytes()
    before = run(env, module=["notes"], allow_write=True)["binding"]
    stale_config = config(env).read_bytes()

    receipt = env.prefix / "next-installation.json"
    replacement = receipt.with_suffix(".replacement")
    replacement.write_bytes(receipt.read_bytes())
    replacement.chmod(0o600)
    replacement.replace(receipt)

    with pytest.raises(profiles.ProfileError):
        run(env)
    assert config(env).read_bytes() == stale_config
    config(env).write_bytes(original)
    with pytest.raises(profiles.ProfileError, match="another installation"):
        run(env)
    bindings.revoke(env.prefix, before["id"], expected_installation_id=before["installation"]["id"])
    with pytest.raises(profiles.ProfileError, match="Specify --module"):
        run(env, module=None)
    assert config(env).read_bytes() == original
    fresh = run(env, module=["notes"])["binding"]
    assert fresh["id"] != before["id"] and fresh["effects"] == ["read"]
    assert yaml.safe_load(config(env).read_text())["mcp_servers"]["other"] == {"command": "/unrelated"}


def test_managed_update_cannot_reactivate_revoked_binding(setup):
    before = run(setup, allow_write=True)["binding"]
    bindings.revoke(setup.prefix, before["id"])
    assert run(setup, "status")["state"] == "revoked"
    with pytest.raises(profiles.ProfileError, match="permanently revoked"):
        run(setup, "update")
    with pytest.raises(profiles.ProfileError, match="permanently revoked"):
        run(setup)
    run(setup, "uninstall")
    fresh = run(setup)["binding"]
    assert fresh["id"] != before["id"] and fresh["effects"] == ["read"]
    with bindings.store() as state:
        assert bindings.lookup(state, before["id"])["state"] == "revoked"
