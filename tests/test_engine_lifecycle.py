"""Exercise real offline runtimes with disposable profiles and modeled root ownership.

Only stat results for sandbox-mapped system ancestors are normalized in this
harness. Runtime installation, wheel hashes, CLI code, and profile storage are
real. This is not a substitute for acceptance on an ordinary Linux filesystem.
"""

import base64
import csv
import hashlib
import io
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import zipfile

import pytest

from scripts import install_cli
from scripts.build_bundle import build_bundle


PROJECT = Path(__file__).resolve().parents[1]
HISTORICAL_COMMIT = "c09bee581fe9d775c4c4d52e7a06f98e77dcc721"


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
def lifecycle(tmp_path, monkeypatch, mapped_system_ancestors, model_system_ancestor_ownership):
    """Model known Linux system ancestors without changing production validation."""
    identities = {(device, inode) for _, device, inode in mapped_system_ancestors}
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    prefix = tmp_path / "engine"
    commands = tmp_path / "commands"

    def invoke(*arguments, cwd=None, answer=None, check=True):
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
        return subprocess.run(
            [str(prefix / "bin/python"), "-I", "-B", "-c", harness, *arguments],
            cwd=cwd or home, input=answer, env={**os.environ, "CEREBRO_HOME": str(prefix)},
            capture_output=True, text=True, check=check, timeout=60,
        )

    original_run = install_cli._run

    def modeled_run(target, *arguments):
        if arguments == ("uninstall", "--dry-run") and target == prefix:
            return invoke(*arguments)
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


@pytest.mark.parametrize("failure", ["wheel_hash", "after_activation"])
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
    else:
        original_run = install_cli._run

        def fail_after_activation(target, *arguments):
            if target == prefix and arguments == ("--help",):
                raise OSError("synthetic post-activation smoke failure")
            return original_run(target, *arguments)

        monkeypatch.setattr(install_cli, "_run", fail_after_activation)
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
    assert preview["targets"] == {"application": str(prefix), "launcher": str(commands / "cerebro")}
    assert (prefix / "cerebro-install.json").read_bytes() == manifest_bytes
    rejected = json.loads(invoke("uninstall", cwd=cwd, answer="DELETE \n").stdout)
    assert rejected["status"] == "cancelled"
    assert prefix.is_dir() and (commands / "cerebro").is_file()
    removed = json.loads(invoke("uninstall", cwd=cwd, answer="DELETE\n").stdout)
    assert removed["status"] == "success"
    assert removed["data_preserved"] is True
    assert not prefix.exists() and not (commands / "cerebro").exists()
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
        assert not path.is_relative_to(prefix), "Scanned the legacy Engine tree"
        assert not path.name.startswith(".cerebro-previous-"), "Scanned the retained legacy backup"
        return original_walk(root, *args, **kwargs)

    with monkeypatch.context() as guarded_upgrade:
        guarded_upgrade.setattr(install_cli.os, "walk", runtime_only_walk)
        assert install_cli.install(current, prefix, commands) == "upgraded"
    assert invoke("--version").stdout.strip() == f"Cerebro {_release_version(current)}"
    backups = list(tmp_path.glob(".cerebro-previous-*"))
    assert len(backups) == 1
    assert backups[0].stat().st_ino == old_identity
    assert (backups[0] / sentinel.name).read_bytes() == sentinel_bytes
    assert [_snapshots(root) for root in roots] == snapshots
    preview = invoke("uninstall", "--dry-run")
    assert json.loads(preview.stdout)["targets"]["application"] == str(prefix)
    removed = invoke("uninstall", answer="DELETE\n")
    assert json.loads(removed.stdout)["status"] == "success"
    assert not prefix.exists() and not (commands / "cerebro").exists()
    assert (backups[0] / sentinel.name).read_bytes() == sentinel_bytes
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
    original_replace = Path.replace

    def failed_receipt(path, target):
        if path.name.startswith(".path-receipt-"):
            raise OSError("receipt publication failed")
        return original_replace(path, target)

    monkeypatch.setattr(Path, "replace", failed_receipt)
    with pytest.raises(OSError, match="receipt publication failed"):
        install_cli.install(original, prefix, commands, path_updates=updates)
    assert not prefix.exists() and not (commands / "cerebro").exists()
    assert not (home / ".bashrc").exists() and not (home / ".profile").exists()
