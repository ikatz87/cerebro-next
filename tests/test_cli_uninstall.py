"""User CLI removal uses disposable installations and never touches personal data."""

from dataclasses import replace
import json
import os
from pathlib import Path
import stat

import pytest

from cerebro.core import cli_uninstall as cleanup
from scripts.install_cli import _inventory


@pytest.fixture
def installation(tmp_path, monkeypatch):
    """Simulate installed runtime identity, retaining real file safety checks."""
    prefix = tmp_path / "application with spaces"
    prefix.mkdir(mode=0o700)
    (prefix / "bin").mkdir()
    (prefix / "pyvenv.cfg").write_text("home = /usr/bin\n")
    (prefix / "pyvenv.cfg").chmod(0o600)
    commands = tmp_path / "commands"
    commands.mkdir(mode=0o700)
    launcher = commands / "cerebro"
    launcher.write_text(cleanup._launcher_content(prefix))
    launcher.chmod(0o755)
    manifest = prefix / "cerebro-install.json"
    manifest.write_text(json.dumps({"application": "cerebro-engine", "layout": 1,
                                    "prefix": str(prefix), "launcher": str(launcher)}))
    manifest.chmod(0o600)
    module = prefix / (
        f"lib/python{cleanup.sys.version_info.major}.{cleanup.sys.version_info.minor}"
        "/site-packages/cerebro/core/cli_uninstall.py"
    )
    module.parent.mkdir(parents=True)
    module.write_text("# installed module\n")
    monkeypatch.setattr(cleanup.sys, "prefix", str(prefix))
    monkeypatch.setattr(cleanup.sys, "base_prefix", "/usr")
    monkeypatch.setattr(cleanup.sys, "executable", str(prefix / "bin/python"))
    monkeypatch.setattr(cleanup, "__file__", str(module))
    # Model root-owned Linux system ancestors obscured by this sandbox's UID mapping.
    system_ancestors = {(info.st_dev, info.st_ino) for parent in tmp_path.parents
                        if (info := parent.stat()).st_uid == 65534}
    original_fstat = os.fstat

    def trusted_fstat(fd):
        info = original_fstat(fd)
        if (info.st_dev, info.st_ino) in system_ancestors:
            fields = list(info)
            fields[4] = 0
            return os.stat_result(fields)
        return info

    monkeypatch.setattr(cleanup.os, "fstat", trusted_fstat)
    record = json.loads(manifest.read_text())
    record["entries"] = _inventory(prefix)
    manifest.write_text(json.dumps(record))
    return prefix, launcher, manifest


def test_plan_is_read_only_and_ignores_environment(installation, monkeypatch, tmp_path):
    prefix, launcher, manifest = installation
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    monkeypatch.setenv("CEREBRO_HOME", str(foreign))
    before = manifest.read_bytes(), launcher.read_bytes()
    plan = cleanup.build_plan()
    assert plan.prefix == prefix
    assert plan.launcher == launcher
    assert len(plan.actions()) == 3
    assert before == (manifest.read_bytes(), launcher.read_bytes())
    assert foreign.is_dir()


def test_remove_preserves_contacts_shell_settings_and_link_targets(installation, tmp_path):
    prefix, launcher, _ = installation
    profile = tmp_path / "workspace/.cerebro"
    profile.mkdir(parents=True)
    contacts = profile / "contacts.sqlite3"
    contacts.write_bytes(b"contact data")
    shell = tmp_path / ".bashrc"
    shell.write_text("export PATH=...\n")
    (prefix / "lib/external-workspace").symlink_to(profile.parent, target_is_directory=True)
    manifest = prefix / "cerebro-install.json"
    record = json.loads(manifest.read_text())
    record["entries"] = _inventory(prefix)
    manifest.write_text(json.dumps(record))
    cleanup.execute_plan(cleanup.build_plan())
    assert not prefix.exists()
    assert not launcher.exists()
    assert contacts.read_bytes() == b"contact data"
    assert shell.read_text() == "export PATH=...\n"
    assert launcher.parent.is_dir()


@pytest.mark.parametrize("change", ["prefix", "application", "layout", "launcher", "traversal", "relative"])
def test_tampered_manifest_cannot_select_another_target(installation, tmp_path, change):
    prefix, launcher, manifest = installation
    record = json.loads(manifest.read_text())
    if change == "prefix":
        record["prefix"] = str(tmp_path)
    elif change == "application":
        record["application"] = "other"
    elif change == "layout":
        record["layout"] = True
    elif change == "launcher":
        record["launcher"] = str(prefix / "bin/cerebro")
    elif change == "traversal":
        record["launcher"] = str(launcher.parent / "../commands/cerebro")
    else:
        record["launcher"] = "commands/cerebro"
    manifest.write_text(json.dumps(record))
    with pytest.raises(cleanup.CliUninstallError):
        cleanup.build_plan()
    assert prefix.is_dir() and launcher.is_file()


@pytest.mark.parametrize("target", ["manifest", "launcher", "pyvenv", "prefix", "ancestor"])
def test_symlinks_are_rejected_without_deletion(installation, tmp_path, target):
    prefix, launcher, manifest = installation
    if target in {"manifest", "launcher", "pyvenv"}:
        path = {"manifest": manifest, "launcher": launcher, "pyvenv": prefix / "pyvenv.cfg"}[target]
        saved = tmp_path / "saved-file"
        path.rename(saved)
        path.symlink_to(saved)
    elif target == "prefix":
        saved = tmp_path / "saved-application"
        prefix.rename(saved)
        prefix.symlink_to(saved, target_is_directory=True)
    else:
        saved = tmp_path / "saved-commands"
        launcher.parent.rename(saved)
        launcher.parent.symlink_to(saved, target_is_directory=True)
    with pytest.raises(cleanup.CliUninstallError):
        cleanup.build_plan()
    assert saved.exists()


@pytest.mark.parametrize("target", ["prefix", "launcher", "manifest", "ancestor"])
def test_other_user_writable_resources_rejected(installation, target):
    prefix, launcher, manifest = installation
    path = {"prefix": prefix, "launcher": launcher, "manifest": manifest, "ancestor": launcher.parent}[target]
    path.chmod(path.stat().st_mode | 0o020)
    with pytest.raises(cleanup.CliUninstallError):
        cleanup.build_plan()
    assert prefix.exists() and launcher.exists()


@pytest.mark.parametrize("invalid", ["missing", "malformed", "array", "fifo", "hardlink"])
def test_invalid_manifest_fails_closed(installation, tmp_path, invalid):
    prefix, launcher, manifest = installation
    if invalid == "missing":
        manifest.unlink()
    elif invalid == "malformed":
        manifest.write_text("{")
    elif invalid == "array":
        manifest.write_text("[]")
    elif invalid == "fifo":
        manifest.unlink()
        os.mkfifo(manifest)
    else:
        os.link(manifest, tmp_path / "manifest-hardlink")
    with pytest.raises(cleanup.CliUninstallError):
        cleanup.build_plan()
    assert prefix.exists() and launcher.exists()


def test_modified_launcher_is_not_removed(installation):
    prefix, launcher, _ = installation
    launcher.write_text("#!/bin/sh\nexec other-command\n")
    with pytest.raises(cleanup.CliUninstallError, match="launcher"):
        cleanup.build_plan()
    assert prefix.exists() and launcher.exists()


def test_profile_inside_application_blocks_removal(installation):
    prefix, launcher, _ = installation
    data = prefix / "workspace/.cerebro"
    data.mkdir(parents=True)
    (data / "contacts.sqlite3").write_bytes(b"preserve")
    with pytest.raises(cleanup.CliUninstallError, match="Unrecognized"):
        cleanup.build_plan()
    assert (data / "contacts.sqlite3").read_bytes() == b"preserve"
    assert launcher.exists()


@pytest.mark.parametrize("runtime", ["source", "not-venv", "other-interpreter", "root", "setuid"])
def test_unsupported_runtime_rejected(installation, monkeypatch, runtime):
    prefix, launcher, _ = installation
    if runtime == "source":
        monkeypatch.setattr(cleanup, "__file__", str(Path(__file__).parent / "cli_uninstall.py"))
    elif runtime == "not-venv":
        monkeypatch.setattr(cleanup.sys, "base_prefix", str(prefix))
    elif runtime == "other-interpreter":
        monkeypatch.setattr(cleanup.sys, "executable", "/usr/bin/python3")
    elif runtime == "root":
        monkeypatch.setattr(cleanup.os, "getuid", lambda: 0)
        monkeypatch.setattr(cleanup.os, "geteuid", lambda: 0)
    else:
        monkeypatch.setattr(cleanup.os, "geteuid", lambda: os.getuid() + 1)
    with pytest.raises(cleanup.CliUninstallError):
        cleanup.build_plan()
    assert prefix.exists() and launcher.exists()


def test_target_replaced_after_plan_rejected(installation):
    prefix, launcher, _ = installation
    plan = cleanup.build_plan()
    old_launcher = launcher.with_name("old-launcher")
    launcher.rename(old_launcher)
    launcher.write_text(old_launcher.read_text())
    launcher.chmod(0o755)
    with pytest.raises(cleanup.CliUninstallError, match="changed"):
        cleanup.execute_plan(plan)
    assert prefix.exists() and launcher.exists()


def test_forged_plan_rejected(installation, tmp_path):
    prefix, launcher, _ = installation
    plan = replace(cleanup.build_plan(), prefix=tmp_path)
    with pytest.raises(cleanup.CliUninstallError, match="changed"):
        cleanup.execute_plan(plan)
    assert prefix.exists() and launcher.exists()


def test_partial_removal_failure_preserves_launcher(installation, monkeypatch):
    prefix, launcher, _ = installation
    plan = cleanup.build_plan()

    def failed_removal(*args, **kwargs):
        raise PermissionError("simulated failure")

    failed_removal.avoids_symlink_attacks = True
    monkeypatch.setattr(cleanup.shutil, "rmtree", failed_removal)
    with pytest.raises(cleanup.CliUninstallError, match="some application files"):
        cleanup.execute_plan(plan)
    assert prefix.exists() and launcher.exists()


def test_user_owned_sticky_writable_ancestor_is_rejected(installation):
    _, launcher, _ = installation
    launcher.parent.chmod(0o777 | stat.S_ISVTX)
    with pytest.raises(cleanup.CliUninstallError):
        cleanup.build_plan()


def test_manifest_replaced_after_plan_is_rejected(installation):
    prefix, launcher, manifest = installation
    plan = cleanup.build_plan()
    content = manifest.read_text()
    manifest.rename(manifest.with_name("previous-manifest"))
    manifest.write_text(content)
    manifest.chmod(0o600)
    with pytest.raises(cleanup.CliUninstallError, match="changed|Unrecognized"):
        cleanup.execute_plan(plan)
    assert prefix.exists() and launcher.exists()


def test_unknown_profile_directory_is_never_entered(installation, monkeypatch):
    prefix, launcher, _ = installation
    foreign = prefix / "unknown-profile"
    foreign.mkdir()
    (foreign / ".cerebro").mkdir()
    original_open = os.open

    def guarded_open(path, *args, **kwargs):
        assert path != "unknown-profile", "Removal entered an unknown profile"
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(cleanup.os, "open", guarded_open)
    with pytest.raises(cleanup.CliUninstallError, match="Unrecognized"):
        cleanup.build_plan()
    assert prefix.exists() and launcher.exists()


def test_nested_device_is_not_removed(installation, monkeypatch):
    prefix, launcher, _ = installation
    mounted = prefix / "lib/mounted-workspace"
    mounted.mkdir()
    manifest = prefix / "cerebro-install.json"
    record = json.loads(manifest.read_text())
    record["entries"] = _inventory(prefix)
    manifest.write_text(json.dumps(record))
    original_stat = os.stat

    def mounted_stat(path, *args, **kwargs):
        info = original_stat(path, *args, **kwargs)
        if path == "mounted-workspace":
            fields = list(info)
            fields[2] += 1
            return os.stat_result(fields)
        return info

    monkeypatch.setattr(cleanup.os, "stat", mounted_stat)
    with pytest.raises(cleanup.CliUninstallError, match="Unsafe Engine inventory"):
        cleanup.build_plan()
    assert mounted.exists() and prefix.exists() and launcher.exists()


def test_foreign_owned_metadata_is_rejected(installation, monkeypatch):
    prefix, launcher, manifest = installation
    manifest_id = cleanup._identity(manifest.stat())
    original_fstat = os.fstat

    def foreign_fstat(fd):
        info = original_fstat(fd)
        if cleanup._identity(info) == manifest_id:
            fields = list(info)
            fields[4] = os.getuid() + 10000
            return os.stat_result(fields)
        return info

    monkeypatch.setattr(cleanup.os, "fstat", foreign_fstat)
    with pytest.raises(cleanup.CliUninstallError, match="Unsafe installation file"):
        cleanup.build_plan()
    assert prefix.exists() and launcher.exists()


@pytest.mark.parametrize("working_directory", ["application", "unregistered", "registered", "root"])
def test_cli_removal_from_any_directory_preserves_workspace_data(installation, tmp_path, monkeypatch, working_directory):
    from typer.testing import CliRunner

    from cerebro.core import main_router as cli
    from cerebro.core.profiles import register_profile

    prefix, launcher, _ = installation
    workspace = tmp_path / "workspace"
    workspace.mkdir(mode=0o700)
    register_profile(workspace)
    data = workspace / ".cerebro/contacts/contacts.sqlite3"
    data.parent.mkdir(mode=0o700)
    data.write_bytes(b"preserve database")
    notes = workspace / "notes.txt"
    notes.write_text("preserve user files")
    unregistered = tmp_path / "elsewhere"
    unregistered.mkdir(mode=0o700)
    untouched = unregistered / "unrelated.sqlite3"
    untouched.write_bytes(b"preserve unrelated database")
    snapshots = {path: path.read_bytes() for root in (workspace, unregistered)
                 for path in root.rglob("*") if path.is_file()}
    cwd = {"application": prefix, "unregistered": unregistered,
           "registered": workspace, "root": Path("/")}[working_directory]
    monkeypatch.chdir(cwd)
    monkeypatch.setenv("CEREBRO_HOME", str(workspace))
    runner = CliRunner()

    preview = runner.invoke(cli.app, ["uninstall", "--dry-run"])
    assert preview.exit_code == 0, preview.output
    assert json.loads(preview.stdout)["targets"] == {"application": str(prefix), "launcher": str(launcher)}
    assert prefix.is_dir() and launcher.is_file()
    assert all(path.read_bytes() == content for path, content in snapshots.items())

    removed = runner.invoke(cli.app, ["uninstall"], input="DELETE\n")
    assert removed.exit_code == 0, removed.output
    assert json.loads(removed.stdout)["data_preserved"] is True
    assert not prefix.exists() and not launcher.exists()
    assert all(path.read_bytes() == content for path, content in snapshots.items())


@pytest.mark.parametrize("entries", [None, {}, [], {"bin": []}, {"bin": {}}, {"../foreign": "directory"}])
def test_missing_or_malformed_inventory_never_scans(installation, monkeypatch, entries):
    prefix, launcher, manifest = installation
    record = json.loads(manifest.read_text())
    record["entries"] = entries
    manifest.write_text(json.dumps(record))

    def forbidden_walk(*args, **kwargs):
        pytest.fail("Invalid inventory triggered filesystem discovery")

    monkeypatch.setattr(cleanup.os, "walk", forbidden_walk)
    with pytest.raises(cleanup.CliUninstallError):
        cleanup.build_plan()
    assert prefix.exists() and launcher.exists()


@pytest.fixture
def path_receipt(installation, tmp_path, monkeypatch):
    import shlex

    prefix, launcher, manifest = installation
    monkeypatch.setenv("HOME", str(tmp_path))
    rc = tmp_path / ".bashrc"
    quoted = shlex.quote(str(launcher.parent))
    block = ("\n# Cerebro CLI PATH\n"
             f'case ":$PATH:" in\n    *:{quoted}:*) ;;\n'
             f'    *) export PATH={quoted}:"$PATH" ;;\nesac\n')
    rc.write_text("# user settings\n" + block)
    rc.chmod(0o600)
    record = json.loads(manifest.read_text())
    record.update(path_modified=True, path_config_files=[str(rc)], path_updates=[{"file": str(rc), "block": block}])
    manifest.write_text(json.dumps(record))
    return rc, block


@pytest.mark.parametrize("change", ["foreign-file", "foreign-block", "symlink", "hardlink"])
def test_untrusted_path_receipt_never_changes_shell_files(installation, path_receipt, tmp_path, change):
    _, _, manifest = installation
    rc, block = path_receipt
    record = json.loads(manifest.read_text())
    foreign = tmp_path / "user-notes"
    foreign.write_text(rc.read_text())
    foreign.chmod(0o600)
    if change == "foreign-file":
        record["path_updates"][0]["file"] = str(foreign)
    elif change == "foreign-block":
        record["path_updates"][0]["block"] = "# user settings\n"
    else:
        rc.unlink()
        if change == "symlink":
            rc.symlink_to(foreign)
        else:
            os.link(foreign, rc)
    manifest.write_text(json.dumps(record))
    before = foreign.read_bytes(), rc.read_bytes()
    with pytest.raises((cleanup.CliUninstallError, OSError)):
        cleanup.remove_path_configuration(cleanup.build_plan())
    assert before == (foreign.read_bytes(), rc.read_bytes())


def test_path_removal_replace_failure_preserves_original(installation, path_receipt, monkeypatch):
    rc, _ = path_receipt
    original = rc.read_bytes()

    def failed_replace(*args, **kwargs):
        raise OSError("simulated replace failure")

    monkeypatch.setattr(cleanup.os, "replace", failed_replace)
    with pytest.raises(OSError, match="simulated replace failure"):
        cleanup.remove_path_configuration(cleanup.build_plan())
    assert rc.read_bytes() == original
    assert not list(rc.parent.glob(".cerebro-path-*"))


def test_user_edited_path_block_is_preserved(installation, path_receipt):
    rc, block = path_receipt
    rc.write_text(rc.read_text().replace(block, block + "# additional user PATH\n").replace("export PATH=", "export PATH=/custom:"))
    before = rc.read_bytes()
    cleanup.remove_path_configuration(cleanup.build_plan())
    assert rc.read_bytes() == before
