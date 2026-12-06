"""Exercise real offline runtimes with disposable profiles and modeled root ownership.

Only stat results for sandbox-mapped system ancestors are normalized in this
harness. Runtime installation, wheel hashes, CLI code, and profile storage are
real. This is not a substitute for acceptance on an ordinary Linux filesystem.
"""

import base64
import csv
import errno
import hashlib
import io
import importlib.util
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tarfile
import time
import zipfile

import pytest

from scripts import install_cli
from scripts.build_bundle import build_bundle


PROJECT = Path(__file__).resolve().parents[1]
HISTORICAL_COMMIT = "c09bee581fe9d775c4c4d52e7a06f98e77dcc721"


def test_engine_alpha_versions_sort_before_the_corresponding_stable_release():
    versions = ("0.4.28", "1.0.0a0", "1.0.0a1", "1.0.0a10", "1.0.0", "1.0.1a1")
    assert tuple(sorted(reversed(versions), key=install_cli._version)) == versions
    for version in versions:
        assert install_cli.layout.RELEASE_ID.fullmatch(f"{version}-{'a' * 64}")
    with pytest.raises(ValueError, match="Unsupported release version"):
        install_cli._version("1.0.0-alpha.1")


def _release_version(bundle):
    wheel, = (bundle / "wheels").glob("cerebro_engine-*.whl")
    return wheel.name.split("-")[1]


def _versioned_bundle(source: Path, destination: Path, version: str) -> Path:
    """Make a synthetic release with consistent wheel metadata and RECORD hashes."""
    shutil.copytree(source, destination)
    old_wheel, = (destination / "wheels").glob("cerebro_engine-*.whl")
    old_version = old_wheel.name.split("-")[1]
    old_dist = f"cerebro_engine-{old_version}.dist-info"
    new_dist = f"cerebro_engine-{version}.dist-info"
    new_wheel = old_wheel.with_name(old_wheel.name.replace(f"-{old_version}-", f"-{version}-"))
    contents = {}
    with zipfile.ZipFile(old_wheel) as archive:
        for name in archive.namelist():
            if name == f"{old_dist}/RECORD":
                continue
            data = archive.read(name)
            if name == f"{old_dist}/METADATA":
                data = data.replace(f"Version: {old_version}\n".encode(), f"Version: {version}\n".encode())
            contents[name.replace(old_dist, new_dist)] = data
    record = io.StringIO()
    writer = csv.writer(record, lineterminator="\n")
    for name, data in contents.items():
        digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
        writer.writerow([name, f"sha256={digest}", len(data)])
    writer.writerow([f"{new_dist}/RECORD", "", ""])
    contents[f"{new_dist}/RECORD"] = record.getvalue().encode()
    with zipfile.ZipFile(new_wheel, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in contents.items():
            archive.writestr(name, data)
    old_wheel.unlink()
    requirements = destination / "requirements.txt"
    lines = [line for line in requirements.read_text().splitlines() if not line.startswith("cerebro-engine==")]
    lines.append(f"cerebro-engine=={version} --hash=sha256:{hashlib.sha256(new_wheel.read_bytes()).hexdigest()}")
    requirements.write_text("\n".join(lines) + "\n")
    return destination


@pytest.fixture(scope="module")
def releases(tmp_path_factory):
    root = tmp_path_factory.mktemp("lifecycle-releases")
    original = root / "original"
    wheels = Path(os.environ.get("CEREBRO_TEST_WHEEL_SOURCE", PROJECT / ".artifacts/wheels"))
    build_bundle(original, wheels.resolve())
    # A test-only future version avoids colliding with the current release.
    return original, _versioned_bundle(original, root / "newer", "99.0.0")


@pytest.fixture
def lifecycle(tmp_path, monkeypatch, mapped_system_ancestors, model_system_ancestor_ownership, request):
    """Model known Linux system ancestors without changing production validation."""
    identities = {(device, inode) for _, device, inode in mapped_system_ancestors}
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    prefix = tmp_path / getattr(request, "param", "engine")
    commands = tmp_path / "commands"

    def invoke(*arguments, cwd=None, answer=None, check=True, runtime=None):
        # -I excludes checkout/import injection. Only the known mapped ancestor
        # identities get their real Linux root-owner semantics in this test child.
        harness = (
            "import os,runpy,sys\n"
            f"system_ids={identities!r}\n"
            "original_fstat=os.fstat\n"
            "def modeled_fstat(fd):\n"
            "    info=original_fstat(fd)\n"
            "    if (info.st_dev,info.st_ino) in system_ids and info.st_uid==65534:\n"
            "        fields=list(info); fields[4]=0; return os.stat_result(fields)\n"
            "    return info\n"
            "os.fstat=modeled_fstat\n"
            "sys.argv=['cerebro',*sys.argv[1:]]\n"
            "runpy.run_module('cerebro',run_name='__main__')\n"
        )
        command = [str(commands / "cerebro")]
        removal = arguments[0] == "uninstall" or arguments[:2] == ("--", "uninstall")
        if runtime is None and identities and removal:
            target = os.readlink(prefix / "current")
            if target == ".":
                target = os.readlink(prefix / ".cerebro-engine/manager")
            runtime = prefix / target
        if runtime is not None:
            command = [str(runtime / "bin/python"), "-I", "-B", "-c", harness]
        return subprocess.run(
            [*command, *arguments], cwd=cwd or home, input=answer,
            capture_output=True, text=True, check=check, timeout=60,
        )

    original_run = install_cli._run

    def modeled_run(target, *arguments):
        if arguments == ("uninstall", "--dry-run") and target == prefix:
            return invoke(*arguments, runtime=prefix)
        return original_run(target, *arguments)

    monkeypatch.setattr(install_cli, "_run", modeled_run)
    return prefix, commands, home, invoke


def _snapshots(root):
    return {str(path.relative_to(root)): path.read_bytes() for path in root.rglob("*") if path.is_file()}


def _profiles(tmp_path, invoke, *, legacy=False):
    roots = [tmp_path / "agent-one", tmp_path / "agent-two"]
    for root, name in zip(roots, ("Synthetic One", "Synthetic Two"), strict=True):
        root.mkdir(mode=0o700)
        commands = ((("register",), ("install", "contacts", "--yes"),
                     ("contacts", "create", "--name", name)) if legacy else
                    (("modules", "install", "contacts", "--yes"),
                     ("modules", "contacts", "create", "--name", name)))
        for arguments in commands:
            result = invoke(*arguments, cwd=root)
            assert json.loads(result.stdout)["status"] == "success"
    return roots


def test_fresh_repeated_upgrade_and_downgrade_preserve_two_profiles(releases, lifecycle, tmp_path):
    original, newer = releases
    prefix, commands, _, invoke = lifecycle
    assert install_cli.install(original, prefix, commands) == "installed"
    roots = _profiles(tmp_path, invoke)
    invoke("modules", "install", "learning", "--yes", cwd=roots[0])
    learning_args = ("modules", "learning", "concepts")
    concept_id = json.loads(invoke(*learning_args, "create", "MQTT", cwd=roots[0]).stdout)["data"]["id"]
    snapshots = [_snapshots(root) for root in roots]
    manifest = prefix / "cerebro-install.json"
    before = manifest.stat().st_ino, manifest.read_bytes(), (commands / "cerebro").read_bytes()
    assert install_cli.install(original, prefix, commands) == "already_installed"
    assert before == (manifest.stat().st_ino, manifest.read_bytes(), (commands / "cerebro").read_bytes())
    different = tmp_path / "different-build"
    shutil.copytree(original, different)
    with (different / "requirements.txt").open("a", encoding="utf-8") as stream:
        stream.write("# Different build fingerprint at the same version.\n")
    with pytest.raises(ValueError, match="Cannot verify an identical Engine at version"):
        install_cli.install(different, prefix, commands)
    assert before == (manifest.stat().st_ino, manifest.read_bytes(), (commands / "cerebro").read_bytes())
    assert [_snapshots(root) for root in roots] == snapshots
    assert install_cli.install(newer, prefix, commands) == "upgraded"
    assert invoke("--version").stdout.strip() == "Cerebro 99.0.0"
    upgraded_manifest = manifest.read_bytes()
    with pytest.raises(ValueError, match="Downgrade rejected: installed 99.0.0, incoming"):
        install_cli.install(original, prefix, commands)
    assert manifest.read_bytes() == upgraded_manifest
    assert [_snapshots(root) for root in roots] == snapshots
    record = json.loads(manifest.read_text())
    assert record["version"] == "99.0.0"
    assert "entries" in record
    assert all(str(root) not in manifest.read_text() for root in roots)
    for root, name in zip(roots, ("Synthetic One", "Synthetic Two"), strict=True):
        assert [item["name"] for item in json.loads(invoke("modules", "contacts", "list", cwd=root).stdout)["contacts"]] == [name]
    concept = json.loads(invoke(*learning_args, "show", concept_id, cwd=roots[0]).stdout)["data"]
    assert concept["id"] == concept_id and concept["name"] == "MQTT"


def test_failed_fresh_install_can_retry(releases, lifecycle, tmp_path):
    original, _ = releases
    prefix, commands, _, invoke = lifecycle
    damaged = tmp_path / "damaged"
    shutil.copytree(original, damaged)
    wheel, = (damaged / "wheels").glob("cerebro_engine-*.whl")
    with wheel.open("ab") as stream:
        stream.write(b"synthetic corruption")
    with pytest.raises(subprocess.CalledProcessError):
        install_cli.install(damaged, prefix, commands)
    assert not prefix.exists()
    assert not (commands / "cerebro").exists()
    assert not list(tmp_path.glob(".cerebro-candidate-*"))
    assert install_cli.install(original, prefix, commands) == "installed"
    assert invoke("--help").returncode == 0


@pytest.mark.parametrize("failure", ["wheel_hash", "after_activation", "manifest_enospc"])
def test_failed_upgrade_restores_previous_engine(releases, lifecycle, tmp_path, monkeypatch, failure):
    original, newer = releases
    prefix, commands, _, invoke = lifecycle
    install_cli.install(original, prefix, commands)
    roots = _profiles(tmp_path, invoke)
    snapshots = [_snapshots(root) for root in roots]
    old_identity = prefix.stat().st_ino
    old_manifest = (prefix / "cerebro-install.json").read_bytes()
    candidate = newer
    if failure == "wheel_hash":
        candidate = tmp_path / "damaged-newer"
        shutil.copytree(newer, candidate)
        wheel, = (candidate / "wheels").glob("cerebro_engine-*.whl")
        with wheel.open("ab") as stream:
            stream.write(b"synthetic corruption")
        expected = subprocess.CalledProcessError
    elif failure == "after_activation":
        def fail_after_activation(target, launcher, version):
            assert os.readlink(target / "current").startswith("releases/99.0.0-")
            raise OSError("synthetic post-activation smoke failure")

        monkeypatch.setattr(install_cli, "_verify_public", fail_after_activation)
        expected = OSError
    else:
        publish_record = install_cli.layout.publish_record

        def fail_manifest(path, record, **kwargs):
            if path == prefix / "cerebro-install.json":
                assert os.readlink(prefix / "current").startswith("releases/99.0.0-")
                raise OSError(errno.ENOSPC, "No space left on device")
            return publish_record(path, record, **kwargs)

        monkeypatch.setattr(install_cli.layout, "publish_record", fail_manifest)
        expected = OSError
    with pytest.raises(expected):
        install_cli.install(candidate, prefix, commands)
    assert prefix.stat().st_ino == old_identity
    assert (prefix / "cerebro-install.json").read_bytes() == old_manifest
    assert invoke("--version").stdout.strip() == f"Cerebro {_release_version(original)}"
    assert [_snapshots(root) for root in roots] == snapshots
    assert not list(tmp_path.glob(".cerebro-candidate-*"))
    assert not list(tmp_path.glob(".cerebro-previous-*"))


@pytest.mark.parametrize("location", ["home", "unrelated", "workspace"])
def test_engine_uninstall_anywhere_preserves_profiles_and_reinstall(releases, lifecycle, tmp_path, location):
    original, _ = releases
    prefix, commands, home, invoke = lifecycle
    install_cli.install(original, prefix, commands)
    roots = _profiles(tmp_path, invoke)
    invoke("modules", "install", "learning", "--yes", cwd=roots[0])
    learning_args = ("modules", "learning", "concepts")
    concept_id = json.loads(invoke(*learning_args, "create", "MQTT", cwd=roots[0]).stdout)["data"]["id"]
    unrelated = tmp_path / "unrelated"
    unrelated.mkdir(mode=0o700)
    (unrelated / "notes.txt").write_text("synthetic unrelated data")
    roots_to_preserve = [*roots, unrelated]
    snapshots = [_snapshots(root) for root in roots_to_preserve]
    cwd = {"home": home, "unrelated": unrelated, "workspace": roots[0]}[location]
    manifest_bytes = (prefix / "cerebro-install.json").read_bytes()
    preview = json.loads(invoke("uninstall", "--dry-run", cwd=cwd).stdout)
    assert preview["status"] == "preview"
    assert preview["targets"] == {
        "application": str(prefix), "launcher": str(commands / "cerebro"),
        "workspace_launcher": str(commands / "cerebro-workspace"),
    }
    assert (prefix / "cerebro-install.json").read_bytes() == manifest_bytes
    rejected = json.loads(invoke("uninstall", cwd=cwd, answer="DELETE \n").stdout)
    assert rejected["status"] == "cancelled"
    assert prefix.is_dir() and (commands / "cerebro").is_file()
    removed = json.loads(invoke("uninstall", cwd=cwd, answer="DELETE\n").stdout)
    assert removed["status"] == "success"
    assert removed["data_preserved"] is True
    assert not prefix.exists() and not (commands / "cerebro").exists()
    assert not (commands / "cerebro-workspace").exists()
    assert [_snapshots(root) for root in roots_to_preserve] == snapshots
    assert install_cli.install(original, prefix, commands) == "installed"
    for root in roots:
        assert len(json.loads(invoke("modules", "contacts", "list", cwd=root).stdout)["contacts"]) == 1
    concept = json.loads(invoke(*learning_args, "show", concept_id, cwd=roots[0]).stdout)["data"]
    assert concept["id"] == concept_id and concept["name"] == "MQTT"
    assert [_snapshots(root) for root in roots_to_preserve] == snapshots


def test_module_uninstall_and_global_inventory_absence(releases, lifecycle, tmp_path):
    original, _ = releases
    prefix, commands, home, invoke = lifecycle
    install_cli.install(original, prefix, commands)
    home_before = _snapshots(home)
    home_entries = set(home.iterdir())
    roots = _profiles(tmp_path, invoke)
    other_before = _snapshots(roots[1])
    database_before = (roots[0] / ".cerebro/contacts/contacts.sqlite3").read_bytes()
    assert json.loads(invoke("modules", "uninstall", "contacts", "--dry-run", cwd=roots[0]).stdout)["status"] == "preview"
    assert json.loads(invoke("modules", "uninstall", "contacts", cwd=roots[0], answer="DELETE\n").stdout)["status"] == "success"
    assert _snapshots(roots[1]) == other_before
    assert (roots[0] / ".cerebro/contacts/contacts.sqlite3").read_bytes() == database_before
    assert invoke("modules", "contacts", "list", cwd=roots[0], check=False).returncode == 1
    assert len(json.loads(invoke("modules", "contacts", "list", cwd=roots[1]).stdout)["contacts"]) == 1
    assert set(home.iterdir()) == home_entries, "Module operations created shared profile metadata"
    assert _snapshots(home) == home_before
    for arguments in (("profile", "list"), ("workspaces", "list")):
        result = invoke(*arguments, cwd=roots[0], check=False)
        assert result.returncode != 0
        assert str(roots[1]) not in result.stdout + result.stderr
    assert str(roots[1]) not in (prefix / "cerebro-install.json").read_text()


def test_launcher_is_on_path_outside_checkout(releases, lifecycle, tmp_path):
    original, _ = releases
    prefix, commands, home, _ = lifecycle
    install_cli.install(original, prefix, commands)
    result = subprocess.run(
        ["cerebro", "--help"], cwd=home,
        env={**os.environ, "PATH": f"{commands}{os.pathsep}{os.environ['PATH']}"},
        capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert "Cerebro" in result.stdout
    assert str(PROJECT) not in result.stderr


def test_unknown_engine_directory_refused_without_entering_profiles(releases, lifecycle):
    original, _ = releases
    prefix, commands, _, invoke = lifecycle
    install_cli.install(original, prefix, commands)
    foreign = prefix / "unrecognized-profile/.cerebro"
    foreign.mkdir(parents=True, mode=0o700)
    sentinel = foreign / "contacts.sqlite3"
    sentinel.write_bytes(b"synthetic data must survive")
    result = invoke("uninstall", "--dry-run", check=False)
    assert result.returncode == 1
    assert "unknown directories were not entered" in result.stderr
    assert sentinel.read_bytes() == b"synthetic data must survive"
    assert (commands / "cerebro").is_file()


def test_historical_release_upgrade_preserves_uninventoried_engine_files(
    releases, lifecycle, tmp_path, monkeypatch,
):
    """Upgrade the actual committed pre-task release without scanning its tree."""
    current, _ = releases
    prefix, commands, _, invoke = lifecycle
    historical_source = tmp_path / "historical-source"
    historical_source.mkdir(mode=0o700)
    archive = subprocess.run(
        ["git", "archive", "--format=tar", HISTORICAL_COMMIT],
        cwd=PROJECT, capture_output=True, check=True, timeout=30,
    )
    with tarfile.open(fileobj=io.BytesIO(archive.stdout)) as source_archive:
        source_archive.extractall(historical_source, filter="data")
    historical_bundle = tmp_path / "historical-bundle"
    wheels = Path(os.environ.get("CEREBRO_TEST_WHEEL_SOURCE", PROJECT / ".artifacts/wheels"))
    subprocess.run(
        [sys.executable, "-I", str(historical_source / "scripts/build_bundle.py"), "--output", str(historical_bundle),
         "--wheel-source", str(wheels.resolve())], cwd=historical_source, check=True, timeout=120,
    )
    assert _release_version(historical_bundle) == "0.1.0"
    spec = importlib.util.spec_from_file_location(
        "historical_cerebro_installer", historical_bundle / "install_cli.py",
    )
    historical_installer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(historical_installer)
    historical_installer.install(historical_bundle, prefix, commands)
    old_receipt = json.loads((prefix / "cerebro-install.json").read_text())
    assert "entries" not in old_receipt
    assert " -I -m cerebro" in (commands / "cerebro").read_text()
    roots = _profiles(tmp_path, invoke, legacy=True)
    snapshots = [_snapshots(root) for root in roots]
    sentinel = prefix / "synthetic-settings.toml"
    sentinel.write_text('example = "preserve legacy configuration"\n')
    sentinel_bytes = sentinel.read_bytes()
    old_identity = prefix.stat().st_ino
    original_walk = os.walk

    def runtime_only_walk(root, *args, **kwargs):
        path = Path(root)
        assert not path.is_relative_to(prefix) or path.is_relative_to(prefix / "releases"), (
            "Scanned the legacy Engine tree"
        )
        assert not path.name.startswith(".cerebro-previous-"), "Scanned the retained legacy backup"
        return original_walk(root, *args, **kwargs)

    with monkeypatch.context() as guarded_upgrade:
        guarded_upgrade.setattr(install_cli.os, "walk", runtime_only_walk)
        assert install_cli.install(current, prefix, commands) == "upgraded"
    assert invoke("--version").stdout.strip() == f"Cerebro {_release_version(current)}"
    assert prefix.stat().st_ino == old_identity
    assert sentinel.read_bytes() == sentinel_bytes
    assert [_snapshots(root) for root in roots] == snapshots
    preview = invoke("uninstall", "--dry-run")
    assert json.loads(preview.stdout)["targets"]["application"] == str(prefix / "releases")
    removed = invoke("uninstall", answer="DELETE\n")
    assert json.loads(removed.stdout)["status"] == "success"
    assert not (prefix / "releases").exists()
    assert not (commands / "cerebro").exists() and not (commands / "cerebro-workspace").exists()
    assert sentinel.read_bytes() == sentinel_bytes
    assert [_snapshots(root) for root in roots] == snapshots


@pytest.mark.parametrize("shell", ["bash", "zsh"])
@pytest.mark.parametrize("remove_path", [True, False])
def test_manifest_tracks_path_and_installed_cli_offers_cleanup(releases, lifecycle, monkeypatch, shell, remove_path):
    original, newer = releases
    prefix, commands, home, invoke = lifecycle
    monkeypatch.setenv("SHELL", f"/bin/{shell}")
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    rc = home / (".bashrc" if shell == "bash" else ".zshrc")
    rc.write_text("# user settings\n")
    rc.chmod(0o600)
    updates = install_cli._path_updates(commands)
    install_cli.install(original, prefix, commands, path_updates=updates)
    record = json.loads((prefix / "cerebro-install.json").read_text())
    assert record["path_modified"] is True
    assert str(rc) in record["path_config_files"]
    assert record["version"] == _release_version(original)
    assert record["prefix"] == str(prefix)
    assert record["launcher"] == str(commands / "cerebro")
    assert not install_cli._path_updates(commands)
    install_cli.install(newer, prefix, commands)
    assert json.loads((prefix / "cerebro-install.json").read_text())["path_updates"] == record["path_updates"]
    # Execute from inside the installed runtime: no post-removal imports may be required.
    result = invoke("uninstall", cwd=prefix, answer="DELETE\n" + ("y\n" if remove_path else "n\n"))
    assert json.loads(result.stdout)["status"] == "success"
    assert "Remove installer-added PATH" in result.stderr
    assert not prefix.exists() and not (commands / "cerebro").exists()
    assert not (commands / "cerebro-workspace").exists()
    if remove_path:
        assert rc.read_text() == "# user settings\n"
    else:
        assert "# Cerebro CLI PATH" in rc.read_text()
    assert install_cli.install(original, prefix, commands) == "installed"


@pytest.mark.parametrize("remaining", ["prefix", "launcher"])
def test_orphan_targets_are_preserved(releases, lifecycle, remaining):
    original, _ = releases
    prefix, commands, _, _ = lifecycle
    install_cli.install(original, prefix, commands)
    launcher = commands / "cerebro"
    if remaining == "prefix":
        launcher.unlink()
        snapshot = _snapshots(prefix)
    else:
        shutil.rmtree(prefix)
        snapshot = launcher.read_bytes()
    with pytest.raises(ValueError, match="Unverified targets"):
        install_cli.install(original, prefix, commands)
    if remaining == "prefix":
        assert _snapshots(prefix) == snapshot
    else:
        assert launcher.read_bytes() == snapshot


def test_ensurepip_failure_cleans_candidate_and_allows_retry(releases, lifecycle, monkeypatch):
    original, _ = releases
    prefix, commands, _, invoke = lifecycle
    builder = install_cli.venv.EnvBuilder

    class FailedBuilder:
        def create(self, destination):
            (destination / "partial-file").touch()
            raise ValueError("ensurepip is not available")

    monkeypatch.setattr(install_cli.venv, "EnvBuilder", lambda **kwargs: FailedBuilder())
    with pytest.raises(ValueError, match="ensurepip"):
        install_cli.install(original, prefix, commands)
    assert not prefix.exists() and not (commands / "cerebro").exists()
    assert not (commands / "cerebro-workspace").exists()
    assert not list(prefix.parent.glob(".cerebro-candidate-*"))
    monkeypatch.setattr(install_cli.venv, "EnvBuilder", builder)
    assert install_cli.install(original, prefix, commands) == "installed"
    assert invoke("--version").returncode == 0


def test_path_receipt_failure_rolls_back_install_and_shell(releases, lifecycle, monkeypatch):
    original, _ = releases
    prefix, commands, home, _ = lifecycle
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.setenv("SHELL", "/bin/bash")
    updates = install_cli._path_updates(commands)
    original_publish = install_cli.layout.publish_record

    def failed_receipt(path, record, **options):
        if path == prefix / "cerebro-install.json":
            raise OSError("receipt publication failed")
        return original_publish(path, record, **options)

    monkeypatch.setattr(install_cli.layout, "publish_record", failed_receipt)
    with pytest.raises(OSError, match="receipt publication failed"):
        install_cli.install(original, prefix, commands, path_updates=updates)
    assert not prefix.exists() and not (commands / "cerebro").exists()
    assert not (commands / "cerebro-workspace").exists()
    assert not (home / ".bashrc").exists() and not (home / ".profile").exists()


B52_NAME = "cerebro-0.4.12-b5.2-bundle-20261122-01"
B52_SHA256 = "758887f4282f253039f7e644feaf9ea5343772e8fc827aea07a1cdc3d63596c5"


@pytest.mark.parametrize("lifecycle", ["engine", "engine with spaces"], indirect=True)
def test_original_b52_bundle_transition_rollback_and_removal(releases, lifecycle, mapped_system_ancestors, tmp_path):
    current, _ = releases
    dist = PROJECT / "dist"
    b52 = next((path for path in (dist / B52_NAME, dist / "history" / B52_NAME) if path.is_dir()), None)
    if b52 is None:
        pytest.skip("The original B5.2 release bundle is unavailable.")
    wheel, = (b52 / "wheels").glob("cerebro_engine-*.whl")
    assert hashlib.sha256(wheel.read_bytes()).hexdigest() == B52_SHA256
    prefix, commands, home, invoke = lifecycle
    # Use the original shell entry point. Only system ancestry needs modeling
    # here, so intercept its python3 invocation in a disposable PATH directory.
    if mapped_system_ancestors:
        tools = tmp_path / "system-owner-model"
        tools.mkdir()
        harness = tools / "ownership.py"
        harness.write_text(_OWNER_MODEL + _SHELL_INSTALL_SHIM)
        shim = tools / "python3"
        shim.write_text(f'#!/bin/sh\nshift\nexec "{sys.executable}" -I "{harness}" "$@"\n')
        shim.chmod(0o755)
        environment = {**os.environ, "PATH": f"{tools}:{os.environ['PATH']}",
                       "CEREBRO_TEST_SYSTEM_IDS": json.dumps(mapped_system_ancestors, default=str)}
    else:
        environment = os.environ
    def shell_install(bundle):
        return subprocess.run(
            ["sh", str(bundle / "install.sh"), "--prefix", str(prefix), "--bin-dir", str(commands)],
            cwd=home, env=environment, input="n\n", text=True, capture_output=True, timeout=60,
        )

    result = shell_install(b52)
    assert result.returncode == 0, result.stdout + result.stderr
    assert invoke("--version").stdout.strip() == "Cerebro 0.4.12"
    roots = _profiles(tmp_path, invoke)
    snapshots = [_snapshots(root) for root in roots]
    old_python = (prefix / "bin/cerebro-workspace").read_bytes()
    old_inodes = (prefix.stat().st_ino, (prefix / "pyvenv.cfg").stat().st_ino)
    assert subprocess.run(
        [str(prefix / "bin/python"), "-I", "-B", str(prefix / "bin/cerebro-workspace"), "--help"],
        cwd=home, capture_output=True, timeout=10,
    ).returncode == 0
    with (tmp_path / "legacy-interruption.log").open("w") as log:
        child = _pause_install(current, prefix, commands, tmp_path / "legacy-checkpoint",
                               "legacy_prepare", mapped_system_ancestors, log)
        child.kill()
        assert child.wait(timeout=10) == -signal.SIGKILL
    assert invoke("--version").stdout.strip() == "Cerebro 0.4.12"
    assert not list(prefix.glob(f".{prefix.name}-layout-*"))
    result = shell_install(current)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "upgraded" in result.stdout
    assert invoke("--version").stdout.strip() == f"Cerebro {_release_version(current)}"
    assert old_inodes == (prefix.stat().st_ino, (prefix / "pyvenv.cfg").stat().st_ino)
    assert (prefix / "bin/cerebro-workspace").read_bytes() == old_python
    auxiliary = subprocess.run([str(commands / "cerebro-workspace"), "--help"], cwd=home,
                               text=True, capture_output=True, check=True, timeout=10)
    assert auxiliary.stdout.startswith("usage: cerebro-workspace ")
    backup = subprocess.run(
        [str(commands / "cerebro-workspace"), "backup", "--workspace", str(roots[0]),
         "--output", str(tmp_path / "backup"), "--offline"], capture_output=True, text=True, timeout=30,
    )
    assert backup.returncode == 0, backup.stderr
    assert json.loads(backup.stdout)["status"] == "success"
    assert install_cli.rollback(prefix, commands, "previous") == "0.4.12 (legacy)"
    assert invoke("--version").stdout.strip() == "Cerebro 0.4.12"
    assert subprocess.run([str(commands / "cerebro-workspace"), "--help"], cwd=home,
                          capture_output=True, timeout=10).returncode == 0
    assert [_snapshots(root) for root in roots] == snapshots
    assert install_cli.rollback(prefix, commands, "previous").startswith(f"{_release_version(current)} ")
    assert invoke("--version").stdout.strip() == f"Cerebro {_release_version(current)}"
    assert install_cli.rollback(prefix, commands, "legacy") == "0.4.12 (legacy)"
    routed = subprocess.run(
        [str(commands / "cerebro"), "--", "uninstall", "--dry-run"], cwd=home,
        capture_output=True, text=True, timeout=10,
    )
    if mapped_system_ancestors:
        # The manager rejected unmapped system ownership, which proves the
        # real launcher reached it instead of the legacy layout-1 uninstaller.
        assert "Unsafe directory ownership or permissions" in routed.stderr
    else:
        assert routed.returncode == 0, routed.stderr
    assert json.loads(invoke("--", "uninstall", "--dry-run").stdout)["targets"]["application"] == str(prefix)
    assert json.loads(invoke("uninstall", answer="DELETE\n").stdout)["data_preserved"]
    assert not prefix.exists()
    assert not list(commands.iterdir())
    assert [_snapshots(root) for root in roots] == snapshots


_OWNER_MODEL = """
import json, os, sys
from pathlib import Path
system_ids = {(device, inode) for _, device, inode in json.loads(os.environ["CEREBRO_TEST_SYSTEM_IDS"])}
_original_lstat = Path.lstat
def modeled_lstat(path):
    info = _original_lstat(path)
    if (info.st_dev, info.st_ino) in system_ids and info.st_uid == 65534:
        fields = list(info)
        fields[4] = 0
        return os.stat_result(fields)
    return info
Path.lstat = modeled_lstat
"""


_CLI_OWNER_MODEL = """
import json, os, runpy, sys
system_ids = {(device, inode) for _, device, inode in json.loads(os.environ["CEREBRO_TEST_SYSTEM_IDS"])}
original_fstat = os.fstat
def modeled_fstat(fd):
    info = original_fstat(fd)
    if (info.st_dev, info.st_ino) in system_ids and info.st_uid == 65534:
        fields = list(info)
        fields[4] = 0
        return os.stat_result(fields)
    return info
os.fstat = modeled_fstat
sys.argv = ["cerebro", *sys.argv[1:]]
runpy.run_module("cerebro", run_name="__main__")
"""

_SHELL_INSTALL_SHIM = f"""
import runpy, subprocess
sys.argv = sys.argv[1:]
module = runpy.run_path(sys.argv[0])
original_run = module["_run"]
def run(runtime, *arguments):
    if arguments == ("uninstall", "--dry-run"):
        return subprocess.run([str(runtime / "bin/python"), "-I", "-B", "-c",
                               {_CLI_OWNER_MODEL!r}, *arguments],
                              check=True, cwd=runtime.parent, capture_output=True, text=True)
    return original_run(runtime, *arguments)
original_run.__globals__["_run"] = run
module["main"]()
"""


_DEPENDENCY_GATE = """
import os, sys, subprocess, time
from pathlib import Path
resume = Path(sys.argv[1])
resume.with_suffix(".ready").touch()
deadline = time.monotonic() + 30
while not resume.exists() and time.monotonic() < deadline:
    time.sleep(0.01)
if resume.exists():
    try:
        subprocess.run(sys.argv[2:], check=True)
    finally:
        resume.with_suffix(".done").touch()
"""

_INTERRUPTION_WORKER = _OWNER_MODEL + (
    f"\nCLI_OWNER_MODEL = {_CLI_OWNER_MODEL!r}\nDEPENDENCY_GATE = {_DEPENDENCY_GATE!r}\n"
) + """
import signal, subprocess, time
sys.path.insert(0, sys.argv[1])
from scripts import install_cli as installer
bundle, prefix, commands, marker = map(Path, sys.argv[2:6])
boundary = sys.argv[6]
def pause():
    marker.touch()
    while True:
        signal.pause()
def before_stage(original):
    def call(*args, **kwargs):
        pause()
        return original(*args, **kwargs)
    return call
if boundary == "legacy_prepare":
    original_run = installer._run
    def run(runtime, *arguments):
        if arguments == ("uninstall", "--dry-run"):
            return subprocess.run([str(runtime / "bin/python"), "-I", "-B", "-c",
                                   CLI_OWNER_MODEL, *arguments], check=True, cwd=runtime.parent,
                                  capture_output=True, text=True)
        return original_run(runtime, *arguments)
    installer._run = run
    real_rename = Path.rename
    def rename(source, destination):
        if destination == prefix / ".cerebro-engine":
            pause()
        return real_rename(source, destination)
    Path.rename = rename
elif boundary == "before_stage":
    installer._stage = before_stage(installer._stage)
elif boundary == "mkdir":
    real_mkdir = Path.mkdir
    def mkdir(path, *args, **kwargs):
        result = real_mkdir(path, *args, **kwargs)
        if path.parent == prefix / "releases":
            pause()
        return result
    Path.mkdir = mkdir
elif boundary in {"pip", "verification"}:
    real_run = subprocess.run
    def run(args, *pos, **kwargs):
        if boundary == "pip" and "install" in args and "--require-hashes" in args:
            child = subprocess.Popen([sys.executable, "-I", "-c", DEPENDENCY_GATE,
                                      str(marker.with_suffix(".resume")), *args], **kwargs_without_check(kwargs))
            deadline = time.monotonic() + 15
            while not marker.with_suffix(".ready").exists() and time.monotonic() < deadline:
                time.sleep(0.01)
            assert marker.with_suffix(".ready").exists()
            marker.with_suffix(".pid").write_text(str(child.pid))
            pause()
        if boundary == "verification" and str(args[0]).endswith("/bin/cerebro"):
            pause()
        return real_run(args, *pos, **kwargs)
    def kwargs_without_check(kwargs):
        return {key: value for key, value in kwargs.items() if key != "check"}
    subprocess.run = run
elif boundary == "before_selection":
    installer._activate = before_stage(installer._activate)
elif boundary in {"replace_before", "replace_after", "manifest"}:
    replace = os.replace
    def intercepted(source, destination, *args, **kwargs):
        if boundary == "manifest" and destination == prefix / "cerebro-install.json":
            pause()
        if boundary == "replace_before" and destination == prefix / "current":
            assert Path(source).is_symlink()
            pause()
        result = replace(source, destination, *args, **kwargs)
        if boundary == "replace_after" and destination == prefix / "current":
            pause()
        return result
    os.replace = intercepted
elif boundary == "after_selection":
    installer._verify_public = before_stage(installer._verify_public)
installer.install(bundle, prefix, commands)
"""


def _pause_install(release, prefix, commands, marker, boundary, ancestors, log):
    environment = {**os.environ, "CEREBRO_TEST_SYSTEM_IDS": json.dumps(ancestors, default=str)}
    child = subprocess.Popen(
        [sys.executable, "-I", "-c", _INTERRUPTION_WORKER, str(PROJECT), str(release),
         str(prefix), str(commands), str(marker), boundary],
        env=environment, cwd=prefix.parent, stdout=log, stderr=log, start_new_session=True,
    )
    deadline = time.monotonic() + 45
    while not marker.exists() and child.poll() is None and time.monotonic() < deadline:
        time.sleep(0.02)
    if not marker.exists():
        if child.poll() is None:
            os.killpg(child.pid, signal.SIGKILL)
            child.wait(timeout=10)
        pytest.fail(f"{boundary} checkpoint was never reached: {Path(log.name).read_text()}")
    return child


@pytest.mark.parametrize(("boundary", "termination", "activated"), [
    pytest.param("before_stage", signal.SIGKILL, False, id="INT-001"),
    pytest.param("mkdir", signal.SIGKILL, False, id="INT-002"),
    pytest.param("pip", signal.SIGKILL, False, id="INT-003"),
    pytest.param("verification", signal.SIGKILL, False, id="INT-004"),
    pytest.param("before_selection", signal.SIGINT, False, id="INT-005"),
    pytest.param("replace_before", signal.SIGKILL, False, id="INT-006-before"),
    pytest.param("replace_after", signal.SIGKILL, True, id="INT-006-after"),
    pytest.param("after_selection", signal.SIGKILL, True, id="INT-007"),
    pytest.param("manifest", signal.SIGKILL, True, id="INT-008"),
])
def test_interrupted_upgrade(releases, lifecycle, tmp_path, mapped_system_ancestors, boundary, termination, activated):
    original, newer = releases
    prefix, commands, home, invoke = lifecycle
    install_cli.install(original, prefix, commands)
    workspace = tmp_path / "workspace"
    workspace.mkdir(mode=0o700)
    invoke("modules", "install", "contacts", "--yes", cwd=workspace)
    snapshot = _snapshots(workspace)
    old = os.readlink(prefix / "current")
    old_manifest = (prefix / "cerebro-install.json").read_bytes()
    marker = tmp_path / "checkpoint"
    with (tmp_path / "installer.log").open("w") as log:
        child = _pause_install(newer, prefix, commands, marker, boundary, mapped_system_ancestors, log)
        try:
            if termination == signal.SIGKILL:
                if boundary == "pip":
                    child.kill()
                else:
                    os.killpg(child.pid, termination)
                assert child.wait(timeout=10) == -termination
            else:
                child.send_signal(termination)
                assert child.wait(timeout=10) != 0
                assert "KeyboardInterrupt" in Path(log.name).read_text()
        finally:
            if child.poll() is None:
                os.killpg(child.pid, signal.SIGKILL)
                child.wait(timeout=10)
    if boundary == "pip":
        dependency_pid = int(marker.with_suffix(".pid").read_text())
        os.kill(dependency_pid, 0)
        marker.with_suffix(".resume").touch()
    assert (prefix / "cerebro-install.json").read_bytes() == old_manifest
    assert (os.readlink(prefix / "current") != old) == activated
    assert (prefix / "current/cerebro-install.json").is_file()
    version = "99.0.0" if activated else _release_version(original)
    assert invoke("--version").stdout.strip() == f"Cerebro {version}"
    # INT-010: a real workspace invocation works even with a stale cache.
    assert not json.loads(invoke("modules", "contacts", "list", cwd=workspace).stdout)["contacts"]
    assert subprocess.run([str(commands / "cerebro-workspace"), "--help"], cwd=home,
                          capture_output=True, timeout=10).returncode == 0
    # INT-009: an incomplete staging directory is never selected or reused.
    status = install_cli.installation_status(prefix, commands)
    assert status["version"] == version
    assert bool(status["incomplete"]) == (boundary in {"mkdir", "pip", "verification"})
    assert install_cli.install(newer, prefix, commands) == ("already_installed" if activated else "upgraded")
    manifest = json.loads((prefix / "cerebro-install.json").read_bytes())
    assert manifest["active_release"] == os.readlink(prefix / "current")
    assert manifest["previous_release"] == old
    assert invoke("--version").stdout.strip() == "Cerebro 99.0.0"
    if boundary == "pip":
        deadline = time.monotonic() + 15
        while not marker.with_suffix(".done").exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert marker.with_suffix(".done").exists()
        assert manifest["release"] not in status["incomplete"]
    assert _snapshots(workspace) == snapshot


def test_parallel_installers_fail_fast_and_release_crashed_lock(releases, lifecycle, tmp_path, mapped_system_ancestors):
    original, newer = releases
    prefix, commands, _, invoke = lifecycle
    install_cli.install(original, prefix, commands)
    with (tmp_path / "installer.log").open("w") as log:
        child = _pause_install(newer, prefix, commands, tmp_path / "checkpoint", "before_stage",
                               mapped_system_ancestors, log)
        try:
            with pytest.raises(ValueError, match="Another installation or removal is in progress"):
                install_cli.install(newer, prefix, commands)
            assert invoke("--version").stdout.strip() == f"Cerebro {_release_version(original)}"
        finally:
            child.kill()
            child.wait(timeout=10)
    assert install_cli.install(newer, prefix, commands) == "upgraded"
    assert invoke("--version").stdout.strip() == "Cerebro 99.0.0"


@pytest.mark.parametrize("failure", ["storage", "enospc", "permission", "artifact", "dependency", "venv"])
def test_upgrade_preflight_and_staging_failures_preserve_active(releases, lifecycle, tmp_path, monkeypatch, failure):
    original, newer = releases
    prefix, commands, _, invoke = lifecycle
    install_cli.install(original, prefix, commands)
    workspace = tmp_path / "workspace"
    workspace.mkdir(mode=0o700)
    invoke("modules", "install", "bills", "--yes", cwd=workspace)
    snapshot = _snapshots(workspace)
    previous = os.readlink(prefix / "current")
    candidate = newer
    permission_path = prefix
    if failure == "storage":
        monkeypatch.setattr(shutil, "disk_usage", lambda path: shutil._ntuple_diskusage(100, 100, 0))
        expectation = (OSError, "Insufficient storage")
    elif failure == "enospc":
        def no_space(*args, **kwargs):
            raise OSError(errno.ENOSPC, "No space left on device")
        monkeypatch.setattr(install_cli, "_pip", no_space)
        expectation = (OSError, "No space left on device")
    elif failure == "permission":
        permission_path.chmod(0o500)
        expectation = (PermissionError, "not writable")
    elif failure in {"artifact", "dependency"}:
        candidate = tmp_path / "candidate"
        shutil.copytree(newer, candidate)
        if failure == "artifact":
            permission_path, = (candidate / "wheels").glob("cerebro_engine-*.whl")
            permission_path.chmod(0)
            expectation = (PermissionError, "Permission denied")
        else:
            next((candidate / "wheels").glob("rich-*.whl")).unlink()
            expectation = (subprocess.CalledProcessError, "non-zero exit status")
    else:
        monkeypatch.setattr(install_cli, "venv", None)
        expectation = (ValueError, "venv support is required")
    try:
        with pytest.raises(expectation[0], match=expectation[1]):
            install_cli.install(candidate, prefix, commands)
    finally:
        if failure in {"permission", "artifact"}:
            permission_path.chmod(0o700 if failure == "permission" else 0o600)
    assert os.readlink(prefix / "current") == previous
    assert invoke("--version").stdout.strip() == f"Cerebro {_release_version(original)}"
    assert _snapshots(workspace) == snapshot


def test_fresh_selection_interruption_resumes_publication(releases, lifecycle, tmp_path, mapped_system_ancestors):
    original, _ = releases
    prefix, commands, home, invoke = lifecycle
    with (tmp_path / "installer.log").open("w") as log:
        child = _pause_install(original, prefix, commands, tmp_path / "checkpoint",
                               "replace_after", mapped_system_ancestors, log)
        child.kill()
        assert child.wait(timeout=10) == -signal.SIGKILL
    selected = os.readlink(prefix / "current")
    assert not (commands / "cerebro").exists()
    assert install_cli.install(original, prefix, commands) == "already_installed"
    assert os.readlink(prefix / "current") == selected
    assert invoke("--version").stdout.strip() == f"Cerebro {_release_version(original)}"
    assert subprocess.run([str(commands / "cerebro-workspace"), "--help"], cwd=home,
                          capture_output=True, timeout=10).returncode == 0


def test_rollback_rejects_incomplete_target_and_preserves_selection(releases, lifecycle):
    original, newer = releases
    prefix, commands, _, invoke = lifecycle
    install_cli.install(original, prefix, commands)
    previous = prefix / os.readlink(prefix / "current")
    install_cli.install(newer, prefix, commands)
    active = os.readlink(prefix / "current")
    (previous / "bin/cerebro-workspace").unlink()
    with pytest.raises(ValueError, match="Unrecognized or missing Engine files"):
        install_cli.rollback(prefix, commands, "previous")
    assert os.readlink(prefix / "current") == active
    assert invoke("--version").stdout.strip() == "Cerebro 99.0.0"
