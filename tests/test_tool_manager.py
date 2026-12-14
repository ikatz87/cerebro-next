"""Verify integration lifecycle and authorization using disposable agent homes."""

import json
import os
from pathlib import Path
import shutil
import stat
import sys
from types import SimpleNamespace

import pytest

from cerebro.native_tools import NativeToolEngine
from click.testing import CliRunner

from cerebro import next_cli, tool_manager as manager
from tests.hermes_runtime_support import HermesConfigAPI
from tests.legacy_tools_command import tools_command
from tests.test_hermes_native_tools import integration  # noqa: F401


@pytest.fixture(autouse=True)
def runtime_api(monkeypatch):
    # Profile/file lifecycle tests model Hermes' separate config subprocess API.
    api = HermesConfigAPI()
    monkeypatch.setattr(manager, "runtime_hermes", api.run)
    return api


@pytest.fixture(autouse=True)
def system_ownership(monkeypatch):
    previous_umask = os.umask(0o077)
    original = manager._ancestor_stat

    def modeled(path):
        info = original(path)
        if path in {Path("/"), Path("/tmp")} and info.st_uid == 65534:
            return SimpleNamespace(st_mode=info.st_mode, st_uid=0)
        return info

    monkeypatch.setattr(manager, "_ancestor_stat", modeled)
    yield
    os.umask(previous_umask)


@pytest.fixture
def installation(request, tmp_path):
    from cerebro.core.initialization import initialize_workspace

    _, _, prefix, workspace, _ = request.getfixturevalue("integration")
    initialize_workspace(workspace)
    project = tmp_path / "project"
    project.mkdir(mode=0o700)
    return prefix, workspace, project


def invoke(installation, *args, stdin="", tty=False):
    prefix, workspace, _ = installation
    runner = CliRunner()
    with runner.isolation(input=stdin) as (stdout, stderr, _):
        if tty:
            sys.stdin.isatty = lambda: True
        # Exercise the retained internal manager through the historical
        # adapter. The public retirement guard has its own regression tests.
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(next_cli, "_retired_tools_command", lambda mode: tools_command(workspace, prefix, mode))
            with pytest.raises(SystemExit) as exc:
                next_cli.main(workspace, list(args), install_prefix=prefix)
        sys.stdout.flush()
        sys.stderr.flush()
        return exc.value.code, stdout.getvalue().decode(), stderr.getvalue().decode()


def command(installation, action, *args):
    code, output, error = invoke(installation, "tools", action, "--json", *args)
    assert not code, (output, error)
    return json.loads(output)


def test_project_lifecycle_preserves_grants_modes_and_workspace(installation):
    prefix, workspace, project = installation
    target = manager.destination(directory=project)
    result = command(installation, "install", "hermes", "--directory", str(project), "--groups", "notes", "--allow-write")
    assert result["installation"] == "installed"
    assert result["binding"]["allowed_effects"] == ["read", "write"]
    assert "HERMES_ENABLE_PROJECT_PLUGINS=1" in result["session_command"]
    manifest = (target / "plugin.yaml").read_text()
    assert manifest.count('  - "cerebro_notes_') == 4
    before = {name: (target / name).read_bytes() for name in (*manager.FILES, manager.RECEIPT)}
    (target / "binding.json").chmod(0o640)
    unrelated = target / "personal.txt"
    unrelated.write_text("keep")
    other = target.parent / "unrelated"
    other.mkdir()
    (other / "__init__.py").write_text("keep")
    workspace_before = {p: p.read_bytes() for p in workspace.rglob("*") if p.is_file()}
    result = command(installation, "install", "hermes", "--directory", str(project))
    assert result["installation"] == "unchanged"
    assert all((target / name).read_bytes() == value for name, value in before.items())
    assert not (target.parent.parent / ".cerebro-tools-backups").exists()
    # A managed code modification is backed up before update; grants and modes survive.
    (target / "__init__.py").write_bytes(before["__init__.py"] + b"\n# local change\n")
    result = command(installation, "update", "--directory", str(project))
    assert result["installation"] == "updated"
    assert (Path(result["backup"]) / "__init__.py").read_bytes().endswith(b"# local change\n")
    assert result["binding"]["allowed_effects"] == ["read", "write"]
    assert stat.S_IMODE((target / "binding.json").stat().st_mode) == 0o640
    result = command(installation, "uninstall", "--directory", str(project))
    assert result["installation"] == "uninstalled"
    assert unrelated.read_text() == "keep" and (other / "__init__.py").read_text() == "keep"
    assert all(p.read_bytes() == data for p, data in workspace_before.items())
    # Remaining unrelated files are preserved; a fully absent integration is idempotent.
    assert not (target / "binding.json").exists()


def test_read_only_default_and_explicit_revoke(installation):
    _, _, project = installation
    result = command(installation, "install", "hermes", "--directory", str(project), "--groups", "notes")
    assert result["binding"]["allowed_effects"] == ["read"]
    command(installation, "update", "--directory", str(project), "--allow-write")
    result = command(installation, "update", "--directory", str(project), "--read-only")
    assert result["binding"]["allowed_effects"] == ["read"]
    command(installation, "uninstall", "--directory", str(project))
    assert command(installation, "uninstall", "--directory", str(project))["installation"] == "absent"


@pytest.mark.parametrize("retained_file", [None, "personal.txt"])
def test_install_into_uninstalled_directory_preserves_state_on_failure(installation, monkeypatch, retained_file):
    prefix, _, project = installation
    target = manager.destination(directory=project)
    target.mkdir(parents=True, mode=0o700)
    if retained_file:
        (target / retained_file).write_bytes(b"preserve")
    before = {p.name: p.read_bytes() for p in target.iterdir()}
    original = manager.os.replace

    def replace(source, destination):
        if Path(destination) == target / "binding.json" and str(source).endswith(".publish"):
            raise OSError("injected publish failure")
        return original(source, destination)

    with monkeypatch.context() as patch:
        patch.setattr(manager.os, "replace", replace)
        code, output, _ = invoke(installation, "tools", "install", "--directory", str(project),
                                 "--groups", "notes", "--json")
    assert code == 1 and "injected publish failure" in output
    assert target.is_dir() and before == {p.name: p.read_bytes() for p in target.iterdir()}
    assert not manager.inspect(target, prefix)["installed"]
    result = command(installation, "install", "--directory", str(project), "--groups", "notes")
    assert result["installation"] == "installed" and result["binding"]["allowed_effects"] == ["read"]
    assert all((target / name).read_bytes() == value for name, value in before.items())


def test_integration_approval_does_not_authorize_workspace_initialization(installation, tmp_path, monkeypatch):
    prefix, _, project = installation
    empty = tmp_path / "empty-workspace"
    empty.mkdir(mode=0o700)
    args = (prefix, empty, project)
    for options in ([], ["--yes"]):
        code, output, _ = invoke(args, "tools", "install", "hermes", "--directory", str(project), "--json", *options)
        assert code == 1 and json.loads(output)["code"] == "modules_unavailable", output
        assert list(empty.iterdir()) == [] and list(project.iterdir()) == []
    monkeypatch.chdir(empty)
    assert invoke(args, "init", "--yes")[0] == 0
    result = command(args, "install", "hermes", "--directory", str(project), "--groups", "all", "--yes")
    assert result["installation"] == "installed"
    assert len((manager.destination(directory=project) / "plugin.yaml").read_text().split('  - "')) - 1 == len(NativeToolEngine(installation[1]).list_tools())
    assert result["binding"]["allowed_effects"] == ["read"]


def test_cwd_and_registry_inventory(installation, monkeypatch):
    _, _, project = installation
    monkeypatch.chdir(project)
    code, output, _ = invoke(installation, "tools", "--json")
    assert not code and sum(g["tools"] for g in json.loads(output)["integrations"][0]["groups"]) == len(NativeToolEngine(installation[1]).list_tools())
    result = command(installation, "install", "hermes", "--groups", "notes")
    assert result["target"] == str(project / ".hermes/plugins/cerebro-notes")
    human_code, output, _ = invoke(installation, "tools", "list")
    assert not human_code and "hermes" in output and not output.lstrip().startswith("{")


def test_profile_resolution_isolation_and_existing_config(installation, tmp_path, monkeypatch):
    _, _, project = installation
    home = tmp_path / "hermes/profiles/tester"
    home.mkdir(parents=True, mode=0o700)
    config = home / "config.yaml"
    config.write_text("plugins:\n  disabled: []\nmodel: private-model\n")
    calls = []

    def hermes(arguments, **kwargs):
        calls.append((arguments, kwargs))
        if arguments == ["--version"]:
            return "Hermes Agent v0.22.2"
        assert arguments[:3] == ["-p", "tester", "profile"]
        return f"\nActive profile: Friendly (tester)\nPath:           {home}\n"

    monkeypatch.setattr(manager, "hermes", hermes)
    before = config.read_bytes()
    result = command(installation, "install", "hermes", "--profile", "tester", "--groups", "all", "--allow-write", "--yes")
    assert result["target"] == str(home / "plugins/cerebro-notes")
    assert not (home.parent.parent / "plugins").exists() and not list(project.iterdir())
    assert config.read_bytes() == before
    command(installation, "update", "--profile", "tester")
    assert command(installation, "status", "--profile", "tester")["binding"]["allowed_effects"] == ["read", "write"]
    command(installation, "uninstall", "--profile", "tester")
    assert config.read_bytes() == before
    assert all(call[0] in (["--version"], ["-p", "tester", "profile"]) for call in calls)


def test_invalid_profile_and_unsupported_version(installation, monkeypatch):
    for profile in ("../default", "UPPER", ""):
        with pytest.raises(manager.IntegrationError):
            manager.profile_home(profile)
    monkeypatch.setattr(manager, "hermes", lambda *args, **kw: "Hermes Agent v0.23.0")
    with pytest.raises(manager.IntegrationError, match="v0.22.2"):
        manager.profile_home("tester")
    monkeypatch.setattr(manager, "hermes", lambda args, **kw: "v0.22.2" if args == ["--version"] else "Active profile: other\nPath: /tmp\n")
    with pytest.raises(manager.IntegrationError, match="verify"):
        manager.profile_home("tester")


@pytest.mark.parametrize("name", ["binding.json", "__init__.py", "plugin.yaml", manager.RECEIPT])
def test_links_and_foreign_binding_rejected(installation, tmp_path, name):
    prefix, _, project = installation
    command(installation, "install", "hermes", "--directory", str(project), "--groups", "notes")
    target = manager.destination(directory=project)
    external = tmp_path / "external"
    external.write_bytes((target / name).read_bytes())
    before = external.read_bytes()
    (target / name).unlink()
    (target / name).symlink_to(external)
    with pytest.raises((OSError, ValueError)):
        manager.inspect(target, prefix)
    assert external.read_bytes() == before


def test_unknown_groups_unmanaged_plugin_and_foreign_prefix(installation):
    prefix, workspace, project = installation
    for selection in ("missing", "notes,notes", ""):
        with pytest.raises(manager.IntegrationError):
            manager.select_groups(workspace, selection)
    target = manager.destination(directory=project)
    target.mkdir(parents=True)
    (target / "__init__.py").write_text("raise RuntimeError('must not execute')")
    (target / "plugin.yaml").write_text("name: unrelated")
    (target / "binding.json").write_text(json.dumps({"install_prefix": str(prefix), "groups": ["notes"]}))
    with pytest.raises(manager.IntegrationError, match="not recognized"):
        manager.inspect(target, prefix)
    (target / "binding.json").write_text(json.dumps({"install_prefix": "/other", "groups": ["notes"]}))
    with pytest.raises(manager.IntegrationError, match="binding"):
        manager.inspect(target, prefix)


def test_legacy_plugin_adoption_preserves_empty_grants(installation):
    prefix, _, project = installation
    target = manager.destination(directory=project)
    shutil.copytree(manager.ASSETS, target)
    target.chmod(0o700)
    for file in target.iterdir():
        if file.is_file():
            file.chmod(0o600)
    (target / "binding.json").write_text(json.dumps({"install_prefix": str(prefix), "groups": ["notes"]}))
    result = command(installation, "update", "--directory", str(project))
    assert result["binding"]["allowed_effects"] == []
    assert (Path(result["backup"]) / "binding.json").is_file()
    assert manager.inspect(target, prefix)["managed"]


def test_doctor_project_requires_explicit_trust(installation, monkeypatch):
    _, _, project = installation
    command(installation, "install", "hermes", "--directory", str(project), "--groups", "notes")
    code, output, _ = invoke(installation, "tools", "doctor", "--directory", str(project), "--json")
    assert code == 1 and json.loads(output)["status"] == "confirmation_required", output
    calls = []
    def hermes(arguments, **kwargs):
        calls.append((arguments, kwargs))
        return "Hermes v0.22.2" if arguments == ["--version"] else "Doctor: PASS"
    monkeypatch.setattr(manager, "hermes", hermes)
    assert command(installation, "doctor", "--directory", str(project), "--trust-project")["hermes_doctor"] == "Doctor: PASS"
    assert calls[-1][1] == {"cwd": project, "project": True}


def test_generation_failure_preserves_existing_installation(installation, monkeypatch):
    prefix, _, project = installation
    command(installation, "install", "hermes", "--directory", str(project), "--groups", "notes")
    target = manager.destination(directory=project)
    before = {p.name: p.read_bytes() for p in target.iterdir()}
    def fail(*args):
        raise RuntimeError("discovery failed")
    monkeypatch.setattr(manager.hermes_manifest, "render", fail)
    code, _, _ = invoke(installation, "tools", "update", "--directory", str(project), "--json")
    assert code == 1 and before == {p.name: p.read_bytes() for p in target.iterdir()}
    assert manager.inspect(target, prefix)["modified_files"] == []


def test_packaged_assets_match_existing_universal_plugin():
    original = Path(__file__).resolve().parents[1] / "integrations/hermes"
    assert (original / "cerebro-notes/__init__.py").read_bytes() == (manager.ASSETS / "__init__.py").read_bytes()
    assert (original / "cerebro-notes/plugin.yaml").read_bytes() == (manager.ASSETS / "plugin.yaml").read_bytes()
    assert (original / "render_manifest.py").read_bytes() == Path(manager.hermes_manifest.__file__).read_bytes()


def test_interactive_menu_and_group_write_selection(installation, monkeypatch):
    _, _, project = installation
    monkeypatch.chdir(project)
    # Menu, integration, groups, deny writes; Notes is already installed.
    code, output, error = invoke(installation, "tools", "install", "hermes", "--directory", str(project), "--groups", "notes", stdin="n\n", tty=True)
    assert code == 0, (output, error)
    assert "Installation: installed" in output
    state = manager.inspect(manager.destination(directory=project), installation[0])
    assert state["binding"]["groups"] == ["notes"]
    assert state["binding"]["allowed_effects"] == ["read"]


def test_interactive_integration_cannot_initialize_a_builtin(installation, tmp_path):
    prefix, _, project = installation
    empty = tmp_path / "interactive-workspace"
    empty.mkdir(mode=0o700)
    code, output, error = invoke((prefix, empty, project), "tools", "install", "hermes", "--directory", str(project),
                                 "--groups", "notes", stdin="n\ny\n", tty=True)
    assert code == 1 and "cerebro init" in output + error
    assert not list(empty.iterdir()) and not list(project.iterdir())


@pytest.mark.parametrize("action", ["update", "uninstall"])
def test_io_failure_rolls_back_managed_files(installation, monkeypatch, action):
    prefix, _, project = installation
    command(installation, "install", "hermes", "--directory", str(project), "--groups", "notes")
    target = manager.destination(directory=project)
    before = {p.name: p.read_bytes() for p in target.iterdir()}
    if action == "update":
        original = manager.os.replace
        def replace(source, destination):
            if Path(destination) == target / "binding.json" and str(source).endswith(".publish"):
                raise OSError("injected publish failure")
            return original(source, destination)
        monkeypatch.setattr(manager.os, "replace", replace)
        args = ("--allow-write",)
    else:
        original = manager.os.unlink
        def unlink(path, *args, **kwargs):
            if path == "binding.json" and kwargs.get("dir_fd") is not None:
                raise OSError("injected unlink failure")
            return original(path, *args, **kwargs)
        monkeypatch.setattr(manager.os, "unlink", unlink)
        args = ()
    code, output, _ = invoke(installation, "tools", action, "--directory", str(project), "--json", *args)
    assert code == 1, output
    assert before == {p.name: p.read_bytes() for p in target.iterdir()}
    assert manager.inspect(target, prefix)["modified_files"] == []


def test_malformed_binding_and_modified_uninstall_fail_closed(installation):
    prefix, _, project = installation
    command(installation, "install", "hermes", "--directory", str(project), "--groups", "notes")
    target = manager.destination(directory=project)
    before = (target / "binding.json").read_bytes()
    for value in ([], {}, {"install_prefix": str(prefix), "groups": ["notes"], "allowed_effects": [{}]}):
        (target / "binding.json").write_text(json.dumps(value))
        with pytest.raises(manager.IntegrationError):
            manager.binding(target, prefix)
    (target / "binding.json").write_bytes(before + b"\n")
    with pytest.raises(manager.IntegrationError, match="modified"):
        manager.uninstall(target, prefix)
    assert (target / "binding.json").is_file()


def test_directory_links_hardlinks_and_world_write_fail_closed(installation, tmp_path):
    _, _, project = installation
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir(mode=0o700)
    (project / ".hermes").symlink_to(elsewhere)
    with pytest.raises(manager.IntegrationError):
        manager.destination(directory=project)
    assert list(elsewhere.iterdir()) == []
    (project / ".hermes").unlink()
    project.chmod(0o777)
    with pytest.raises(manager.IntegrationError):
        manager.destination(directory=project)
    project.chmod(0o700)
    file = elsewhere / "file"
    file.write_text("data")
    (elsewhere / "alias").hardlink_to(file)
    with pytest.raises(manager.IntegrationError):
        manager._read(file)


def test_hermes_process_does_not_inherit_project_trust(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setenv("HERMES_ENABLE_PROJECT_PLUGINS", "1")
    monkeypatch.setattr(manager.shutil, "which", lambda _: "/usr/bin/hermes")
    def run(args, **kwargs):
        calls.append((args, kwargs))
        return SimpleNamespace(stdout="done")
    monkeypatch.setattr(manager.subprocess, "run", run)
    manager.hermes(["-p", "tester", "profile"])
    assert "HERMES_ENABLE_PROJECT_PLUGINS" not in calls[-1][1]["env"]
    assert calls[-1][1]["env"]["UV_OFFLINE"] == "1"
    assert calls[-1][1]["env"]["PIP_NO_INDEX"] == "1"
    manager.hermes(["plugins", "doctor", "plugin"], cwd=tmp_path, project=True)
    assert calls[-1][1]["env"]["HERMES_ENABLE_PROJECT_PLUGINS"] == "1"


def test_doctor_rejects_stale_registry_manifest(installation, monkeypatch):
    _, _, project = installation
    command(installation, "install", "hermes", "--directory", str(project), "--groups", "notes")
    original = manager.hermes_manifest.render
    monkeypatch.setattr(manager.hermes_manifest, "render", lambda *args: original(*args) + "# new registry\n")
    monkeypatch.setattr(manager, "hermes", lambda *args, **kw: pytest.fail("No live diagnostic for a stale manifest"))
    code, output, _ = invoke(installation, "tools", "doctor", "--directory", str(project), "--trust-project", "--json")
    assert code == 1 and json.loads(output)["code"] == "stale_manifest"


def test_profile_path_expands_tilde_and_checks_identity(monkeypatch, tmp_path):
    home = tmp_path / "profiles" / "cerebro_next"
    home.mkdir(parents=True, mode=0o700)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(manager, "check_hermes_version", lambda: None)
    monkeypatch.setattr(manager, "hermes", lambda args: "Active profile: cerebro_next\nPath: ~/profiles/cerebro_next\n")
    assert manager.profile_home("cerebro_next") == home


def test_profile_path_wrong_basename_rejected(monkeypatch, tmp_path):
    home = tmp_path / "different"
    home.mkdir(mode=0o700)
    monkeypatch.setattr(manager, "check_hermes_version", lambda: None)
    monkeypatch.setattr(manager, "hermes", lambda args: f"Active profile: cerebro_next\nPath: {home}\n")
    with pytest.raises(manager.IntegrationError, match="does not match"):
        manager.profile_home("cerebro_next")


def test_discover_profiles_parses_hermes_profile_list(monkeypatch):
    output = " Profile Model Gateway Alias\n ─────────────\n default gpt-6 stopped\n"
    output += " ◆cerebro_next   gpt-6-luna running cerebro_next\n other_profile   model stopped\n"
    monkeypatch.setattr(manager, "hermes", lambda args: output)
    assert manager.discover_profiles() == ["cerebro_next", "default", "other_profile"]


def test_interactive_group_menu_arrow_space_and_enter(installation, monkeypatch):
    _, workspace, _ = installation
    from tests import legacy_tools_command as tool_manager_cli
    monkeypatch.setattr(manager, "discover_profiles", lambda: ["cerebro_next", "other"])
    monkeypatch.setattr(manager, "hermes", lambda args: "enabled")
    keys = iter(["\r", "\r", "\r", " ", "\x1b[B", "\r"])
    monkeypatch.setattr(tool_manager_cli.click, "getchar", lambda: next(keys))
    monkeypatch.setattr(manager, "catalog", lambda _: [
        {"name": "notes", "tools": 4, "read": 2, "write": 2},
        {"name": "learning", "tools": 30, "read": 20, "write": 10},
        {"name": "projects", "tools": 16, "read": 10, "write": 6},
    ])
    monkeypatch.setattr(manager, "profile_home", lambda name: manager.safe_path(installation[2] / "hermes" / "profiles" / name))
    profile_home = installation[2] / "hermes" / "profiles" / "cerebro_next"
    profile_home.mkdir(parents=True, mode=0o700)
    monkeypatch.setattr(manager, "check_hermes_version", lambda: None)
    monkeypatch.setattr(manager, "hermes", lambda args: "enabled" if "enable" in args else "Active profile: cerebro_next\nPath: " + str(profile_home))
    from cerebro.cli_presentation import OutputMode
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    calls = []
    def hermes(args):
        calls.append(args)
        return "enabled"
    monkeypatch.setattr(manager, "hermes", hermes)
    monkeypatch.setattr(tool_manager_cli.click, "confirm", lambda *a, **kw: True)
    cli = tools_command(workspace, installation[0], OutputMode())
    runner = CliRunner()
    # CliRunner replaces stdin; install a terminal marker inside its isolation.
    with runner.isolation() as (stdout, stderr, _):
        sys.stdin.isatty = lambda: True
        with pytest.raises(SystemExit) as exit_info:
            cli.main(args=["install"])
        result_output = stdout.getvalue().decode()
        result_error = stderr.getvalue().decode()
    assert exit_info.value.code == 0, result_output
    assert "↑/↓ navigate" in result_error
    assert manager.inspect(profile_home / "plugins/cerebro-notes", installation[0])["binding"]["groups"] == ["learning", "projects"]
    assert json.loads(result_output)["launch_command"] == "hermes -p cerebro_next chat"
    assert not calls
    assert "--toolsets" not in result_output


def test_vm_profile_container_775_lifecycle(installation, monkeypatch):
    prefix, _, project = installation
    hermes_home = project / ".hermes"
    home = hermes_home / "profiles/cerebro_next"
    home.mkdir(parents=True, mode=0o700)
    hermes_home.chmod(0o700)
    home.parent.chmod(0o775)
    (home / "plugins").mkdir(mode=0o775)
    (home / "plugins").chmod(0o775)
    (home / "config.yaml").write_text("# preserve profile\n")
    monkeypatch.setattr(manager, "hermes", lambda args: "v0.22.2" if args == ["--version"]
                        else f"Active profile: Cerebro Next (cerebro_next)\nPath: {home}\n")
    target = home / "plugins/cerebro-notes"
    result = command(installation, "install", "hermes", "--profile", "cerebro_next", "--groups", "notes", "--read-only")
    assert result["target"] == str(target)
    assert stat.S_IMODE(target.stat().st_mode) == 0o700
    assert stat.S_IMODE(home.parent.stat().st_mode) == 0o775
    assert stat.S_IMODE(target.parent.stat().st_mode) == 0o775
    command(installation, "update", "--profile", "cerebro_next")
    command(installation, "uninstall", "--profile", "cerebro_next")
    assert (home / "config.yaml").read_text() == "# preserve profile\n"
    assert not target.exists()


@pytest.mark.parametrize("unsafe", ["world", "foreign", "symlink", "home", "plugins", "target", "exposed"])
def test_profile_container_exception_is_bounded(tmp_path, monkeypatch, unsafe):
    root = tmp_path / ".hermes"
    home = root / "profiles/cerebro_next"
    target = home / "plugins/cerebro-notes"
    target.mkdir(parents=True, mode=0o700)
    home.chmod(0o700)
    root.chmod(0o700)
    home.parent.chmod(0o775)
    original = manager._ancestor_stat
    if unsafe == "world":
        home.parent.chmod(0o777)
    elif unsafe == "foreign":
        monkeypatch.setattr(manager, "_ancestor_stat", lambda path: SimpleNamespace(
            st_mode=original(path).st_mode, st_uid=os.getuid() + 1,
        ) if path == home.parent else original(path))
    elif unsafe == "symlink":
        renamed = home.parent.with_name("real-profiles")
        home.parent.rename(renamed)
        home.parent.symlink_to(renamed, target_is_directory=True)
    elif unsafe in {"home", "plugins", "target"}:
        {"home": home, "plugins": target.parent, "target": target}[unsafe].chmod(0o775)
    else:
        def exposed(path):
            info = original(path)
            return SimpleNamespace(st_uid=info.st_uid, st_mode=stat.S_IFDIR | 0o755) if path in home.parent.parents else info
        monkeypatch.setattr(manager, "_ancestor_stat", exposed)
    with pytest.raises(manager.IntegrationError, match="Unsafe|canonical"):
        # A protected intermediate directory may be group-writable, but a
        # directly selected profile home or installation destination may not.
        manager.safe_path({"home": home, "plugins": target.parent}.get(unsafe, target))


def test_discovery_display_names_long_ids_and_default(monkeypatch):
    long_id = "a" * 64
    output = (" Profile          Model                        Gateway      Alias\n"
              " ◆Personal Assistant (personal) gpt-6                        stopped      —\n"
              "  default         —                            stopped      —\n"
              f"  {long_id} model                        running      alias\n"
              "  Work (Research) (research) model                        stopped      —\n"
              "Warning: unrelated text\n")
    monkeypatch.setattr(manager, "hermes", lambda args: output)
    assert manager.discover_profiles() == [long_id, "default", "personal", "research"]


def test_default_profile_uses_verified_canonical_home(tmp_path, monkeypatch):
    home = tmp_path / ".hermes"
    home.mkdir(mode=0o700)
    monkeypatch.setattr(manager, "hermes", lambda args: "v0.22.2" if args == ["--version"]
                        else f"Active profile: default\nPath: {home}\n")
    assert manager.destination(profile="default") == home / "plugins/cerebro-notes"


def test_exact_vm_layout_interactive_installation_and_activation(installation, monkeypatch):
    from tests import legacy_tools_command as tool_manager_cli

    prefix, workspace, project = installation
    root = project / ".hermes"
    home = root / "profiles/cerebro_next"
    plugins = home / "plugins"
    plugins.mkdir(parents=True)
    layout = {root: 0o700, home.parent: 0o775, home: 0o700, plugins: 0o775}
    for path, mode in layout.items():
        path.chmod(mode)
    sibling = home.parent / "personal"
    sibling.mkdir(mode=0o700)
    preserved = {root / "config.yaml": b"# default configuration\n",
                 home / "config.yaml": b"# selected profile configuration\n",
                 sibling / "config.yaml": b"# sibling profile configuration\n"}
    for path, content in preserved.items():
        path.write_bytes(content)
    workspace_before = {p.relative_to(workspace): p.read_bytes() for p in workspace.rglob("*") if p.is_file()}
    target = plugins / manager.PLUGIN_ID
    expected_binding = {"install_prefix": str(prefix), "groups": ["notes"], "allowed_effects": ["read"]}
    calls = []

    def assert_plugin():
        assert manager.binding(target, prefix) == expected_binding
        assert (target / "__init__.py").read_bytes() == (manager.ASSETS / "__init__.py").read_bytes()
        manifest = (target / "plugin.yaml").read_text()
        assert manifest == manager.hermes_manifest.render(manager.ASSETS / "plugin.yaml", target)
        assert manifest.count('  - "cerebro_notes_') == 4
        assert manager.inspect(target, prefix)["modified_files"] == []
        assert stat.S_IMODE(target.stat().st_mode) == 0o700
        for name in (*manager.FILES, manager.RECEIPT):
            assert stat.S_IMODE((target / name).stat().st_mode) == 0o600

    def hermes(args, **kwargs):
        calls.append(args)
        if args == ["--version"]:
            return "Hermes Agent v0.22.2"
        if args == ["profile", "list"]:
            return " ◆Cerebro Next (cerebro_next) model stopped\n personal model stopped\n"
        if args == ["-p", "cerebro_next", "profile"]:
            return f"Active profile: Cerebro Next (cerebro_next)\nPath: {home}\n"
        if args == ["-p", "cerebro_next", "plugins", "enable", "cerebro-notes"]:
            pytest.fail("Profile installation configures activation without a separate command")
            # Activation must occur only after successful creation and validation.
            assert_plugin()
            return "enabled"
        if args == ["-p", "cerebro_next", "plugins", "doctor", str(target)]:
            assert kwargs["cwd"] == home
            assert not kwargs["project"]
            assert_plugin()
            return "healthy"
        raise AssertionError(args)

    monkeypatch.setattr(manager, "hermes", hermes)
    available = manager.catalog(workspace)
    keys = ["\r", "\r", "\r"]
    for group in available:
        if group["name"] != "notes":
            keys.append(" ")
        keys.append("\x1b[B")
    keys.append("\r")
    inputs = iter(keys)
    monkeypatch.setattr(tool_manager_cli.click, "getchar", lambda: next(inputs))
    approvals = []

    def confirm(message, **kwargs):
        approvals.append(message)
        if message == "Allow Cerebro write operations?":
            return False
        pytest.fail("No separate activation prompt is needed after profile installation")

    monkeypatch.setattr(tool_manager_cli.click, "confirm", confirm)
    assert not target.exists()
    code, output, error = invoke(installation, "tools", "install", tty=True)
    assert code == 0, (output, error)
    assert "Installation: installed" in output
    assert_plugin()
    enable = ["-p", "cerebro_next", "plugins", "enable", "cerebro-notes"]
    assert calls.count(enable) == 0
    assert len(approvals) == 1
    for title in ("Select AI integration", "Select destination type", "Select Hermes profile", "Select tool groups"):
        assert error.count(title) == 1
    assert command(installation, "status", "--profile", "cerebro_next")["binding"] == expected_binding
    assert command(installation, "doctor", "--profile", "cerebro_next")["hermes_doctor"] == "healthy"
    (target / "__init__.py").write_bytes((target / "__init__.py").read_bytes() + b"\n# local change\n")
    result = command(installation, "update", "--profile", "cerebro_next")
    assert (Path(result["backup"]) / "__init__.py").read_bytes().endswith(b"# local change\n")
    assert_plugin()
    cache = target / "__pycache__/__init__.cpython-312.pyc"
    cache.parent.mkdir()
    cache.write_bytes(b"disposable bytecode fixture")
    unrelated = target / "personal.txt"
    unrelated.write_text("preserve")
    command(installation, "uninstall", "--profile", "cerebro_next")
    assert not manager.inspect(target, prefix)["installed"]
    assert cache.read_bytes() == b"disposable bytecode fixture"
    assert unrelated.read_text() == "preserve"
    inputs = iter(keys)
    code, output, error = invoke(installation, "tools", "install", tty=True)
    assert code == 0, (output, error)
    assert "Installation: installed" in output
    assert_plugin()
    assert cache.read_bytes() == b"disposable bytecode fixture"
    assert unrelated.read_text() == "preserve"
    command(installation, "uninstall", "--profile", "cerebro_next")
    code, output, error = invoke(installation, "tools", "update", "--profile", "cerebro_next", "--json")
    assert code == 1 and json.loads(output)["code"] == "not_installed", (output, error)
    assert {p.name for p in sibling.iterdir()} == {"config.yaml"}
    assert not (root / "plugins").exists()
    for path, mode in layout.items():
        assert stat.S_IMODE(path.stat().st_mode) == mode
    for path, content in preserved.items():
        assert path.read_bytes() == content
    assert workspace_before == {p.relative_to(workspace): p.read_bytes() for p in workspace.rglob("*") if p.is_file()}


@pytest.mark.parametrize("barrier_mode,allowed", [(0o700, True), (0o744, True), (0o710, False), (0o755, False)])
def test_effective_search_permission_applies_to_all_intermediate_directories(tmp_path, monkeypatch, barrier_mode, allowed):
    barrier = tmp_path / "private"
    container = barrier / "container/nested"
    target = container / "plugin"
    container.mkdir(parents=True)
    barrier.chmod(barrier_mode)
    container.parent.chmod(0o775)
    container.chmod(0o775)
    original = manager._ancestor_stat

    def ancestors(path):
        info = original(path)
        if path in barrier.parents:
            return SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_uid=info.st_uid)
        return info

    monkeypatch.setattr(manager, "_ancestor_stat", ancestors)
    if allowed:
        assert manager.safe_path(target) == target
    else:
        with pytest.raises(manager.IntegrationError, match="Unsafe integration directory"):
            manager.safe_path(target)
    assert not target.exists()


@pytest.mark.parametrize("location", ["profiles", "home", "plugins", "target"])
@pytest.mark.parametrize("problem", ["world_write", "foreign_owner", "symlink"])
def test_vm_profile_install_rejects_unsafe_paths_without_writes(installation, monkeypatch, location, problem):
    _, workspace, project = installation
    root = project / ".hermes"
    home = root / "profiles/cerebro_next"
    plugins = home / "plugins"
    target = plugins / manager.PLUGIN_ID
    target.mkdir(parents=True, mode=0o700)
    for path, mode in ((root, 0o700), (home.parent, 0o775), (home, 0o700), (plugins, 0o775)):
        path.chmod(mode)
    selected = {"profiles": home.parent, "home": home, "plugins": plugins, "target": target}[location]
    if problem == "world_write":
        selected.chmod(0o777)
    elif problem == "foreign_owner":
        original = manager._ancestor_stat
        monkeypatch.setattr(manager, "_ancestor_stat", lambda path: SimpleNamespace(
            st_mode=original(path).st_mode, st_uid=os.getuid() + 1,
        ) if path == selected else original(path))
    else:
        real = selected.with_name(selected.name + "-real")
        selected.rename(real)
        selected.symlink_to(real, target_is_directory=True)
    calls = []

    def hermes(args):
        calls.append(args)
        if args == ["--version"]:
            return "Hermes Agent v0.22.2"
        assert args == ["-p", "cerebro_next", "profile"]
        return f"Active profile: cerebro_next\nPath: {home}\n"

    monkeypatch.setattr(manager, "hermes", hermes)

    def snapshot(path):
        return {str(p.relative_to(path)): (p.lstat().st_mode,
                os.readlink(p) if p.is_symlink() else p.read_bytes() if p.is_file() else None)
                for p in path.rglob("*")}

    before = snapshot(project), snapshot(workspace)
    code, output, error = invoke(installation, "tools", "install", "hermes", "--profile", "cerebro_next",
                                 "--groups", "notes", "--read-only", "--yes", "--json")
    assert code == 1, (output, error)
    assert json.loads(output)["code"] == "unsafe_path"
    assert before == (snapshot(project), snapshot(workspace))
    assert calls == [["--version"], ["-p", "cerebro_next", "profile"]]


def configure_runtime_profile(installation, monkeypatch, api):
    home = installation[2] / "profiles/tester"
    home.mkdir(parents=True, mode=0o700)
    monkeypatch.setattr(manager, "hermes", lambda args, **kw:
        "Hermes Agent v0.22.2" if args == ["--version"] else f"Active profile: tester\nPath: {home}\n")
    api.profiles["tester"] = {
        "platform_toolsets": {"cli": ["cerebro-notes", "file", "terminal", "cerebro-companies"]},
        "known_plugin_toolsets": {"cli": ["a2a"]},
        "plugins": {"enabled": ["cerebro-notes"], "disabled": []},
        "agent": {"disabled_toolsets": None}, "model": "keep-model",
    }
    return home / "plugins/cerebro-notes"


def test_normal_session_has_all_selected_tools_without_flags(installation, monkeypatch, runtime_api):
    import importlib.util
    from copy import deepcopy
    from tests.test_hermes_native_tools import PluginContext

    target = configure_runtime_profile(installation, monkeypatch, runtime_api)
    before = deepcopy(runtime_api.config())
    result = command(installation, "install", "hermes", "--profile", "tester", "--groups", "all", "--yes")
    assert result["launch_command"] == "hermes -p tester chat"
    assert result["binding"]["allowed_effects"] == ["read"]
    groups = [group.name for group in NativeToolEngine(installation[1]).list_groups()]
    assert result["binding"]["groups"] == groups
    selected = runtime_api.config()["platform_toolsets"]["cli"]
    assert {f"cerebro-{group.replace('_', '-')}" for group in groups} <= set(selected)
    assert "file" in selected and "terminal" in selected
    assert runtime_api.config()["known_plugin_toolsets"] == before["known_plugin_toolsets"]
    assert runtime_api.config()["model"] == before["model"]
    # Load the installed plugin, then apply the normal session's saved selection
    # without --toolsets. The pre-fix snapshot exposed only Notes and Companies.
    spec = importlib.util.spec_from_file_location("ng621_installed", target / "__init__.py")
    plugin = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(plugin)
    ctx = PluginContext()
    plugin.register(ctx)
    assert len(ctx.tools) == 95
    visible = {name for name, entry in ctx.tools.items() if entry[2] in selected}
    assert visible == set(ctx.tools)
    assert ctx.call("cerebro_calendar_now", {"timezone": "UTC"})["status"] == "ok"
    assert ctx.call("cerebro_tasks_search", {})["status"] == "ok"
    assert ctx.call("cerebro_tasks_create", {"title": "Denied"})["error"]["code"] == "not_authorized"
    calls = len(runtime_api.calls)
    assert command(installation, "update", "--profile", "tester")["installation"] == "unchanged"
    assert all(args[2:4] == ["config", "get"] or args[2:4] == ["plugins", "doctor"]
               for args in runtime_api.calls[calls:])
    assert command(installation, "status", "--profile", "tester")["runtime_ready"]
    command(installation, "uninstall", "--profile", "tester")
    before["platform_toolsets"]["cli"] = ["file", "terminal"]
    before["plugins"]["enabled"] = []
    assert runtime_api.config() == before
    assert command(installation, "uninstall", "--profile", "tester")["installation"] == "absent"


def test_all_selection_discovers_future_registry_groups_on_update(installation, monkeypatch, runtime_api):
    target = configure_runtime_profile(installation, monkeypatch, runtime_api)
    command(installation, "install", "hermes", "--profile", "tester", "--groups", "all", "--yes")
    existing = manager.catalog(installation[1])
    monkeypatch.setattr(manager, "catalog", lambda _: [*existing, {"name": "future_group"}])
    # Future domain modules are outside this phase. Model their installed module
    # and discovery response at the adapter's trusted seams only.
    monkeypatch.setattr(manager, "missing_modules", lambda *args: [])
    old_render = manager.hermes_manifest.render
    monkeypatch.setattr(manager.hermes_manifest, "render", lambda *args: old_render(*args) if
        "future_group" not in json.loads((args[1] / "binding.json").read_text())["groups"] else "name: cerebro-notes\n# future registry fixture\n")
    result = command(installation, "update", "--profile", "tester")
    assert "future_group" in result["binding"]["groups"]
    assert "cerebro-future-group" in runtime_api.config()["platform_toolsets"]["cli"]
    assert manager._receipt(target, installation[0])["group_selection"] == "all"
    result = command(installation, "update", "--profile", "tester", "--groups", "notes")
    assert result["binding"]["groups"] == ["notes"]
    assert "cerebro-future-group" not in runtime_api.config()["platform_toolsets"]["cli"]
    assert command(installation, "update", "--profile", "tester")["binding"]["groups"] == ["notes"]


def test_failed_runtime_publication_restores_plugin_and_configuration(installation, monkeypatch, runtime_api):
    target = configure_runtime_profile(installation, monkeypatch, runtime_api)
    command(installation, "install", "hermes", "--profile", "tester", "--groups", "notes")
    before = {p.name: p.read_bytes() for p in target.iterdir() if p.is_file()}
    settings = runtime_api.snapshot()
    runtime_api.fail_key = "platform_toolsets.cli"
    runtime_api.fail_after_write = True
    code, output, _ = invoke(installation, "tools", "update", "--profile", "tester", "--groups", "tasks", "--yes", "--json")
    assert code == 1 and "Private diagnostic" not in output
    assert {p.name: p.read_bytes() for p in target.iterdir() if p.is_file()} == before
    assert runtime_api.snapshot() == settings


def test_profile_explicit_disable_is_preserved(installation, monkeypatch, runtime_api):
    target = configure_runtime_profile(installation, monkeypatch, runtime_api)
    runtime_api.config()["plugins"]["disabled"] = [manager.PLUGIN_ID]
    before = runtime_api.snapshot()
    code, output, _ = invoke(installation, "tools", "install", "hermes", "--profile", "tester", "--groups", "notes", "--json")
    assert code == 1 and json.loads(output)["code"] == "hermes_runtime_configuration"
    assert not target.exists() and runtime_api.snapshot() == before


def test_profile_uninstall_failure_restores_settings_and_files(installation, monkeypatch, runtime_api):
    import py_compile

    target = configure_runtime_profile(installation, monkeypatch, runtime_api)
    command(installation, "install", "hermes", "--profile", "tester", "--groups", "all", "--yes")
    compiled = Path(py_compile.compile(str(target / "__init__.py"), doraise=True))
    bytecode = compiled.read_bytes()
    settings = runtime_api.snapshot()
    before = {p.name: p.read_bytes() for p in target.iterdir() if p.is_file()}
    unlink = manager.os.unlink
    failed = False
    def fail_once(path, *args, **kwargs):
        nonlocal failed
        if path == "binding.json" and kwargs.get("dir_fd") is not None and not failed:
            failed = True
            raise OSError("modeled unlink failure")
        return unlink(path, *args, **kwargs)
    monkeypatch.setattr(manager.os, "unlink", fail_once)
    code, output, _ = invoke(installation, "tools", "uninstall", "--profile", "tester", "--json")
    assert code == 1, output
    assert runtime_api.snapshot() == settings
    assert {p.name: p.read_bytes() for p in target.iterdir() if p.is_file()} == before
    assert compiled.read_bytes() == bytecode


def test_public_activation_and_automatic_doctor_are_delegated(installation, monkeypatch, runtime_api):
    target = configure_runtime_profile(installation, monkeypatch, runtime_api)
    runtime_api.config()["plugins"]["enabled"] = ["other-plugin"]
    result = command(installation, "install", "hermes", "--profile", "tester", "--groups", "notes")
    assert result["runtime_ready"]
    assert ["-p", "tester", "plugins", "enable", "cerebro-notes"] in runtime_api.calls
    assert ["-p", "tester", "plugins", "doctor", str(target)] in runtime_api.calls
    assert not any(args[2:5] == ["config", "set", "plugins.enabled"] for args in runtime_api.calls)
    assert runtime_api.config()["plugins"]["enabled"] == ["cerebro-notes", "other-plugin"]


def test_automatic_doctor_failure_compensates_publication(installation, monkeypatch, runtime_api):
    import subprocess

    target = configure_runtime_profile(installation, monkeypatch, runtime_api)
    runtime_api.config()["plugins"]["enabled"] = []
    before = runtime_api.snapshot()
    run = runtime_api.run
    def fail_doctor(args):
        if args[2:4] == ["plugins", "doctor"]:
            raise subprocess.CalledProcessError(1, args, stderr="Private Doctor diagnostic")
        return run(args)
    monkeypatch.setattr(manager, "runtime_hermes", fail_doctor)
    code, output, _ = invoke(installation, "tools", "install", "hermes", "--profile", "tester", "--groups", "notes", "--json")
    assert code == 1 and json.loads(output)["code"] == "hermes_runtime_configuration"
    assert "Private Doctor diagnostic" not in output
    assert not target.exists()
    assert runtime_api.snapshot() == before


@pytest.mark.parametrize("directory_present", [False, True])
def test_uninstall_cleans_exact_references_even_after_manual_directory_removal(
    installation, monkeypatch, runtime_api, directory_present,
):
    from copy import deepcopy

    target = configure_runtime_profile(installation, monkeypatch, runtime_api)
    command(installation, "install", "hermes", "--profile", "tester", "--groups", "all", "--yes")
    groups = [group.name for group in NativeToolEngine(installation[1]).list_groups()]
    owned = [f"cerebro-{group.replace('_', '-')}" for group in groups]
    settings = runtime_api.config()
    settings.update({"model": {"default": "cerebro-review:9b", "provider": "local"},
                     "custom_providers": [{"name": "cerebro-review:9b", "base_url": "http://localhost:1234"}],
                     "toolsets": [*owned, "file", "cerebro-unrelated"]})
    settings["plugins"]["enabled"] += ["personal-plugin", "cerebro-unrelated"]
    settings["plugins"]["disabled"] = ["cerebro-notes", "personal-disabled", "cerebro-unrelated"]
    settings["platform_toolsets"]["cli"] += ["cerebro-unrelated"]
    settings["platform_toolsets"]["telegram"] = [*owned, "web"]
    settings["known_plugin_toolsets"]["cli"] = ["a2a", *owned]
    settings["agent"]["disabled_toolsets"] = [*owned, "terminal"]
    expected = deepcopy(settings)
    for key in ("enabled", "disabled"):
        expected["plugins"][key] = [name for name in expected["plugins"][key] if name != "cerebro-notes"]
    for mapping in ("platform_toolsets", "known_plugin_toolsets"):
        for key, value in expected[mapping].items():
            expected[mapping][key] = [name for name in value if name not in owned]
    expected["toolsets"] = ["file", "cerebro-unrelated"]
    expected["agent"]["disabled_toolsets"] = ["terminal"]
    workspace = installation[1]
    data_before = {p.relative_to(workspace): p.read_bytes() for p in workspace.rglob("*") if p.is_file()}
    if not directory_present:
        shutil.rmtree(target)  # Disposable plugin fixture only; reproduce the VM finding.
    result = command(installation, "uninstall", "--profile", "tester")
    assert result["installation"] == ("uninstalled" if directory_present else "absent")
    assert result["configuration_cleanup"] == "verified" and result["configuration_changed"]
    assert runtime_api.config() == expected
    assert data_before == {p.relative_to(workspace): p.read_bytes() for p in workspace.rglob("*") if p.is_file()}
    calls = len(runtime_api.calls)
    again = command(installation, "uninstall", "--profile", "tester")
    assert again["installation"] == "absent" and again["configuration_cleanup"] == "verified"
    assert not again["configuration_changed"]
    assert all(args[2:4] == ["config", "get"] for args in runtime_api.calls[calls:])
    assert runtime_api.config() == expected


def test_absent_uninstall_no_receipt_or_plugins_directory(installation, monkeypatch, runtime_api):
    target = configure_runtime_profile(installation, monkeypatch, runtime_api)
    assert not target.parent.exists()
    runtime_api.config()["model"] = "cerebro-review:9b"
    result = command(installation, "uninstall", "--profile", "tester")
    assert result["configuration_cleanup"] == "verified" and result["configuration_changed"]
    assert not target.parent.exists()  # Cleanup must not recreate plugin directories.
    assert runtime_api.config()["platform_toolsets"]["cli"] == ["file", "terminal"]
    assert runtime_api.config()["plugins"]["enabled"] == []
    assert runtime_api.config()["model"] == "cerebro-review:9b"


def test_uninstall_cleans_retired_toolset_with_explicit_receipt_provenance(installation, monkeypatch, runtime_api):
    target = configure_runtime_profile(installation, monkeypatch, runtime_api)
    command(installation, "install", "hermes", "--profile", "tester", "--groups", "notes")
    path = target / manager.RECEIPT
    receipt = json.loads(path.read_text())
    receipt["runtime"]["fields"]["platform_toolsets.cli"]["owned"].append("cerebro-retired-group")
    path.write_text(json.dumps(receipt))
    runtime_api.config()["platform_toolsets"]["cli"] += ["cerebro-retired-group", "cerebro-unrelated"]
    command(installation, "uninstall", "--profile", "tester")
    assert runtime_api.config()["platform_toolsets"]["cli"] == ["file", "terminal", "cerebro-unrelated"]


def test_absent_uninstall_reports_unsupported_and_partial_failure(installation, monkeypatch, runtime_api):
    configure_runtime_profile(installation, monkeypatch, runtime_api)
    before = runtime_api.snapshot()
    runtime_api.fail_key = "platform_toolsets.cli"
    runtime_api.fail_after_write = True
    code, output, _ = invoke(installation, "tools", "uninstall", "--profile", "tester", "--json")
    assert code == 1 and "Private diagnostic" not in output
    assert runtime_api.snapshot() == before
    runtime_api.config()["platform_toolsets"]["cli"] = "not-a-list"
    before = runtime_api.snapshot()
    code, output, _ = invoke(installation, "tools", "uninstall", "--profile", "tester", "--json")
    assert code == 1 and json.loads(output)["code"] == "hermes_runtime_configuration"
    assert "unsupported" in output and runtime_api.snapshot() == before


def test_absent_uninstall_reports_incomplete_final_verification(installation, monkeypatch, runtime_api):
    configure_runtime_profile(installation, monkeypatch, runtime_api)
    verify = manager.hermes_runtime.verify_cleanup
    def reintroduce_reference(run, plan):
        runtime_api.config()["toolsets"] = ["cerebro-tasks"]
        return verify(run, plan)
    monkeypatch.setattr(manager.hermes_runtime, "verify_cleanup", reintroduce_reference)
    code, output, _ = invoke(installation, "tools", "uninstall", "--profile", "tester", "--json")
    assert code == 1 and json.loads(output)["code"] == "hermes_cleanup_incomplete"
    assert "incomplete" in output and "configuration_cleanup" not in json.loads(output)


def test_uninstall_removes_only_validated_managed_bytecode(installation):
    import py_compile

    prefix, _, project = installation
    command(installation, "install", "hermes", "--directory", str(project), "--groups", "notes")
    target = manager.destination(directory=project)
    source = target / "__init__.py"
    compiled = Path(py_compile.compile(str(source), doraise=True))
    compiled.chmod(0o600)
    unknown = compiled.parent / "foreign.pyc"
    unknown.write_bytes(b"unverifiable bytecode")
    personal = target / "personal.txt"
    personal.write_text("keep")
    result = command(installation, "uninstall", "--directory", str(project))
    assert not compiled.exists()
    assert (Path(result["backup"]) / "__pycache__" / compiled.name).is_file()
    assert unknown.read_bytes() == b"unverifiable bytecode" and personal.read_text() == "keep"
    assert result["retained_unknown_files"] == ["__pycache__", "personal.txt"]


@pytest.mark.parametrize("kind", ["symlink", "hardlink", "invalid", "unsafe", "different_code", "stale"])
def test_uninstall_preserves_unverifiable_caches(installation, kind):
    import py_compile

    _, _, project = installation
    command(installation, "install", "hermes", "--directory", str(project), "--groups", "notes")
    target = manager.destination(directory=project)
    source = target / "__init__.py"
    compiled = Path(py_compile.compile(str(source), doraise=True))
    original = compiled.read_bytes()
    if kind == "symlink":
        compiled.unlink()
        compiled.symlink_to(target / "personal.pyc")
        (target / "personal.pyc").write_bytes(original)
    elif kind == "hardlink":
        os.link(compiled, target / "personal.pyc")
    elif kind == "invalid":
        compiled.write_bytes(b"not bytecode")
    elif kind == "unsafe":
        compiled.chmod(0o666)
    elif kind == "different_code":
        compiled.write_bytes(original[:16] + b"foreign payload")
    elif kind == "stale":
        compiled.write_bytes(original[:8] + b"\x00" * 8 + original[16:])
    before = compiled.read_bytes()
    result = command(installation, "uninstall", "--directory", str(project))
    assert compiled.read_bytes() == before
    assert "__pycache__" in result["retained_unknown_files"]


def test_uninstall_removes_empty_validated_cache_directory(installation):
    import py_compile

    _, _, project = installation
    command(installation, "install", "hermes", "--directory", str(project), "--groups", "notes")
    target = manager.destination(directory=project)
    py_compile.compile(str(target / "__init__.py"), doraise=True)
    command(installation, "uninstall", "--directory", str(project))
    assert not target.exists()


@pytest.mark.parametrize("invalidation", ["checked_hash", "unchecked_hash"])
def test_uninstall_validates_hash_based_managed_caches(installation, invalidation):
    import py_compile

    _, _, project = installation
    command(installation, "install", "hermes", "--directory", str(project), "--groups", "notes")
    target = manager.destination(directory=project)
    mode = getattr(py_compile.PycInvalidationMode, invalidation.upper())
    compiled = Path(py_compile.compile(str(target / "__init__.py"), doraise=True, invalidation_mode=mode))
    result = command(installation, "uninstall", "--directory", str(project))
    assert not compiled.exists() and result["retained_unknown_files"] == []


def test_uninstall_never_follows_cache_directory_symlink(installation, tmp_path):
    import py_compile

    _, _, project = installation
    command(installation, "install", "hermes", "--directory", str(project), "--groups", "notes")
    target = manager.destination(directory=project)
    compiled = Path(py_compile.compile(str(target / "__init__.py"), doraise=True))
    foreign = tmp_path / "foreign-cache"
    compiled.parent.rename(foreign)
    compiled.parent.symlink_to(foreign, target_is_directory=True)
    before = {p.name: p.read_bytes() for p in foreign.iterdir()}
    result = command(installation, "uninstall", "--directory", str(project))
    assert {p.name: p.read_bytes() for p in foreign.iterdir()} == before
    assert compiled.parent.is_symlink() and result["retained_unknown_files"] == ["__pycache__"]
