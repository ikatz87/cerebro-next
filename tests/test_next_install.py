"""Verify the NG development installer and its independent activation."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
from types import SimpleNamespace

import pytest

from scripts import next_install, publish_vm_bundle


@pytest.fixture(autouse=True)
def user_bin(tmp_path, monkeypatch):
    home = tmp_path / "test-home"
    home.mkdir(mode=0o700)
    bin_dir = home / ".local/bin"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("PATH", f"{bin_dir}:{os.environ['PATH']}")
    return bin_dir


@pytest.fixture
def modeled_system_owners(monkeypatch):
    """Model the root ownership that the sandbox maps to its overflow UID."""
    real_stat = next_install._ancestor_stat

    def ancestor_stat(path):
        details = real_stat(path)
        if path in {Path("/"), Path("/tmp")} and details.st_uid == 65534:
            return SimpleNamespace(st_uid=0, st_mode=details.st_mode)
        return details

    monkeypatch.setattr(next_install, "_ancestor_stat", ancestor_stat)
    monkeypatch.setattr(publish_vm_bundle, "_ancestor_stat", ancestor_stat)


def _sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _seal(bundle):
    lines = []
    for file in sorted(bundle.rglob("*")):
        if file.is_file() and file.name != "SHA256SUMS":
            relative = file.relative_to(bundle).as_posix()
            lines.append(f"{_sha256(file)}  {relative}\n")
    index = bundle / "SHA256SUMS"
    index.write_text("".join(sorted(lines, key=lambda line: line.split("  ", 1)[1])), encoding="ascii")
    return _sha256(index)


def _bundle(root, letter="a"):
    commit = letter * 40
    bundle = root / f"bundle-{letter}"
    wheels = bundle / "wheels"
    wheels.mkdir(parents=True)
    name = "cerebro_next-0.4.28-py3-none-any.whl"
    wheel = wheels / name
    wheel.write_bytes(f"synthetic wheel {letter}".encode("ascii"))
    wheel_hash = _sha256(wheel)
    requirements = bundle / "requirements.txt"
    requirements.write_text(f"cerebro-next==0.4.28 --hash=sha256:{wheel_hash}\n", encoding="ascii")
    (bundle / "next_install.py").write_bytes(Path(next_install.__file__).read_bytes())
    manifest = {
        "format": 1,
        "channel": "cerebro-next-development",
        "candidate": f"ng-{commit}",
        "source_commit": commit,
        "distribution": "cerebro-next",
        "version": "0.4.28",
        "wheel": name,
        "wheel_sha256": wheel_hash,
        "requirements_sha256": _sha256(requirements),
    }
    (bundle / "candidate.json").write_text(json.dumps(manifest), encoding="utf-8")
    return bundle, _seal(bundle), manifest


def _publish_testing(bundle, digest, destination):
    stage = publish_vm_bundle.stage(destination, next_delivery=True)
    shutil.copytree(bundle, stage, dirs_exist_ok=True)
    return publish_vm_bundle.publish(destination, stage, digest, next_delivery=True)


def test_verifies_full_inventory_and_expected_external_digest(tmp_path):
    bundle, expected, manifest = _bundle(tmp_path)
    assert next_install.verify_bundle(bundle, expected) == manifest
    with pytest.raises(ValueError, match="manifest SHA-256 mismatch"):
        next_install.verify_bundle(bundle, "0" * 64)
    wheel = bundle / "wheels" / manifest["wheel"]
    wheel.write_bytes(b"corruption")
    with pytest.raises(ValueError, match="corrupted candidate file"):
        next_install.verify_bundle(bundle, expected)


def test_rejects_untracked_files_and_symbolic_links(tmp_path):
    bundle, expected, _ = _bundle(tmp_path)
    added = bundle / "untracked"
    added.write_bytes(b"outside release inventory")
    with pytest.raises(ValueError, match="Unexpected or corrupted"):
        next_install.verify_bundle(bundle, expected)
    added.unlink()
    destination = tmp_path / "outside"
    destination.write_bytes(b"outside bundle")
    added.symlink_to(destination)
    with pytest.raises(ValueError, match="unsafe file"):
        next_install.verify_bundle(bundle, expected)


def test_rejects_resealed_external_requirements(tmp_path):
    bundle, _, manifest = _bundle(tmp_path)
    requirements = bundle / "requirements.txt"
    extra = tmp_path / "external-requirements.txt"
    requirements.write_text(requirements.read_text(encoding="ascii") + f"-r {extra}\n", encoding="ascii")
    manifest["requirements_sha256"] = _sha256(requirements)
    (bundle / "candidate.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="only hash-pinned distributions"):
        next_install.verify_bundle(bundle, _seal(bundle))


def test_refuses_unsafe_ancestry_before_writing(tmp_path, modeled_system_owners):
    bundle, expected, _ = _bundle(tmp_path)
    unsafe_parent = tmp_path / "unsafe"
    unsafe_parent.mkdir(mode=0o700)
    unsafe_parent.chmod(0o770)
    prefix = unsafe_parent / "ng"
    with pytest.raises(ValueError, match=r"Unsafe Cerebro Next installation ancestor: .*/unsafe"):
        next_install.install(bundle, expected, prefix)
    assert not prefix.exists()


def test_install_testing_uses_published_receipt_and_dedicated_layout(tmp_path, monkeypatch, modeled_system_owners):
    home = tmp_path / "home/ilija"
    home.mkdir(parents=True, mode=0o700)
    (home.parent).chmod(0o700)
    legacy_markers = [home / name for name in (".cerebro", ".cerebro-engine", "cerebro-install.json")]
    for marker in legacy_markers:
        marker.write_text("existing legacy state")
    root = home / "profiles/ilija/cerebro_next"
    for parent in (home / "profiles", home / "profiles/ilija", root, root / "testing"):
        parent.mkdir(mode=0o700)
    destination = root / "bundle_for_testing"
    monkeypatch.setattr(next_install, "TEST_BUNDLE", destination)

    def publish(letter):
        bundle, digest, manifest = _bundle(tmp_path, letter)
        stage = publish_vm_bundle.stage(destination, next_delivery=True)
        stage.rmdir()
        bundle.rename(stage)
        archive = publish_vm_bundle.publish(destination, stage, digest, next_delivery=True)
        return digest, manifest, archive

    first_hash, first, _ = publish("a")
    receipt = destination / next_install.TRANSFER_RECEIPT
    receipt.unlink()
    with pytest.raises(FileNotFoundError):
        next_install.install_testing(destination)
    receipt.write_text(f"{'0' * 64}  SHA256SUMS\n", encoding="ascii")
    receipt.chmod(0o600)
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        next_install.install_testing(destination)
    receipt.write_text(f"{first_hash}  SHA256SUMS\n", encoding="ascii")
    prefix = root / "testing/install"
    workspace = root / "user_workspace"
    assert not prefix.exists() and not workspace.exists()
    home.chmod(0o770)
    with pytest.raises(ValueError, match="Unsafe Cerebro Next installation ancestor"):
        next_install.install_testing(destination)
    home.chmod(0o700)
    for marker in (root / ".cerebro", prefix.parent / "cerebro-install.json"):
        marker.write_text("existing state inside the dedicated tree")
        with pytest.raises(ValueError, match="existing Cerebro installation or workspace"):
            next_install.install_testing(destination)
        assert not prefix.exists() and not workspace.exists()
        assert marker.read_text() == "existing state inside the dedicated tree"
        marker.unlink()
    workspace.mkdir(mode=0o700)
    marker = workspace / ".cerebro"
    marker.write_text("existing workspace")
    with pytest.raises(ValueError, match="empty Next testing workspace"):
        next_install.install_testing(destination)
    assert not prefix.exists() and marker.read_text() == "existing workspace"
    marker.unlink()

    def prepare(bundle, expected, data, release):
        assert next_install.verify_bundle(bundle, expected) == data
        next_install._write(release / "installed.json", json.dumps({
            "candidate": data["candidate"], "version": data["version"], "sha256": expected,
        }))

    # These synthetic releases have no installed application; initialization is tested separately.
    monkeypatch.setattr(next_install, "_initialize_new_workspace", lambda *_: None)
    monkeypatch.setattr(next_install, "_prepare_release", prepare)
    monkeypatch.setattr(next_install, "_probe", lambda *_: None)
    record = next_install.install_testing(destination)
    assert record["active"] == first["candidate"]
    assert Path(record["prefix"]) == prefix and Path(record["workspace"]) == workspace
    for directory in (root, destination, prefix.parent, prefix, workspace):
        assert stat.S_IMODE(directory.stat().st_mode) == 0o700
    note = workspace / "test-state"
    note.write_text("persisted")
    _, second, archive = publish("b")
    with pytest.raises(ValueError, match="current VM bundle directory"):
        next_install.install_testing(archive)
    assert not (archive.parent / "testing").exists()
    assert next_install.install_testing(destination)["active"] == second["candidate"]
    assert next_install.rollback(prefix, first["candidate"])["workspace"] == str(workspace)
    assert note.read_text() == "persisted"
    assert all(marker.read_text() == "existing legacy state" for marker in legacy_markers)


def test_separate_installation_activation_rollback_and_failed_upgrade(
        tmp_path, monkeypatch, modeled_system_owners, user_bin):
    legacy = tmp_path / "cerebro"
    legacy.mkdir(mode=0o700)
    legacy_file = legacy / "cerebro-install.json"
    legacy_file.write_text("legacy remains managed by its own installer", encoding="ascii")
    legacy_snapshot = legacy_file.read_bytes()
    user_bin.mkdir(mode=0o700, parents=True)
    user_bin.parent.chmod(0o700)
    legacy_launcher = user_bin / "cerebro"
    legacy_launcher.write_text("#!/bin/sh\nprintf 'Legacy Cerebro 0.4.28\\n'\n")
    legacy_launcher.chmod(0o700)
    legacy_launcher_state = legacy_launcher.stat()
    root = tmp_path / "cerebro_next"
    destination = root / "bundle_for_testing"
    prefix = root / "testing/install"
    monkeypatch.setattr(next_install, "TEST_BUNDLE", destination)
    first, first_hash, first_manifest = _bundle(tmp_path)
    second, second_hash, second_manifest = _bundle(tmp_path, "b")
    broken, broken_hash, broken_manifest = _bundle(tmp_path, "c")
    probe_calls = []

    def prepare(bundle, expected, data, release):
        if data["candidate"] == broken_manifest["candidate"]:
            (release / "partial").touch()
            raise RuntimeError("simulated offline installation error")
        script = release / "next_install.py"
        script.write_text(f"print('Next candidate {data['candidate']}')\n", encoding="ascii")
        interpreter = release / "venv/bin/python"
        interpreter.parent.mkdir(parents=True)
        interpreter.symlink_to(Path(sys.executable).resolve())
        next_install._write(release / "installed.json", json.dumps({
            "candidate": data["candidate"], "version": data["version"], "sha256": expected,
        }))

    # These synthetic releases have no installed application; initialization is tested separately.
    monkeypatch.setattr(next_install, "_initialize_new_workspace", lambda *_: None)
    monkeypatch.setattr(next_install, "_prepare_release", prepare)
    monkeypatch.setattr(next_install, "_probe", lambda interpreter, version: probe_calls.append((interpreter, version)))

    def install(bundle, digest):
        _publish_testing(bundle, digest, destination)
        return next_install.install_testing(destination)

    record = install(first, first_hash)
    assert record["active"] == first_manifest["candidate"]
    assert not list(Path(record["workspace"]).iterdir())
    assert Path(record["python"]).is_relative_to(prefix)
    public = user_bin / "cerebro-next"
    assert record["launcher_on_path"] and record["public_launcher"] == str(public)
    assert public.readlink() == Path(record["launcher"])
    assert subprocess.check_output([prefix / "bin/cerebro", "--version"], cwd=legacy, text=True).strip() == (
        f"Next candidate {first_manifest['candidate']}")
    link_identity = public.lstat().st_ino
    assert subprocess.check_output(["cerebro-next", "--version"], cwd=legacy, text=True).strip() == (
        f"Next candidate {first_manifest['candidate']}")
    assert subprocess.check_output(["cerebro", "--version"], cwd=legacy, text=True).strip() == "Legacy Cerebro 0.4.28"
    workspace_file = Path(record["workspace"]) / "notes-marker"
    workspace_file.write_bytes(b"separate NG state")
    next_install.install_testing(destination)
    assert probe_calls[-1][0] == Path(record["python"])
    interrupted = prefix / "releases" / second_manifest["candidate"]
    interrupted.mkdir(mode=0o700)
    (interrupted / "partial-env").write_bytes(b"interrupted")
    assert install(second, second_hash)["active"] == second_manifest["candidate"]
    assert subprocess.check_output(["cerebro-next", "--version"], cwd=legacy, text=True).strip() == (
        f"Next candidate {second_manifest['candidate']}")
    archived, = (prefix / "releases").glob(f".incomplete-*/{interrupted.name}/partial-env")
    assert archived.read_bytes() == b"interrupted"
    with pytest.raises(RuntimeError, match="simulated offline"):
        install(broken, broken_hash)
    assert not (prefix / "releases" / broken_manifest["candidate"]).exists()
    assert next_install.status(prefix)["active"] == second_manifest["candidate"]
    assert next_install.rollback(prefix, first_manifest["candidate"])["active"] == first_manifest["candidate"]
    assert public.lstat().st_ino == link_identity
    assert subprocess.check_output(["cerebro-next", "--version"], cwd=legacy, text=True).strip() == (
        f"Next candidate {first_manifest['candidate']}")
    assert next_install.uninstall(prefix)["installed"] == []
    assert next_install.uninstall(prefix)["public_launcher"] is None
    assert not os.path.lexists(public)
    assert subprocess.check_output(["cerebro", "--version"], cwd=legacy, text=True).strip() == "Legacy Cerebro 0.4.28"
    assert legacy_launcher.stat().st_ino == legacy_launcher_state.st_ino
    assert install(first, first_hash)["launcher_on_path"]
    public.unlink()
    public.symlink_to(legacy_launcher)
    assert next_install.uninstall(prefix)["active"] is None
    assert public.readlink() == legacy_launcher
    public.unlink()
    assert workspace_file.read_bytes() == b"separate NG state"
    assert legacy_file.read_bytes() == legacy_snapshot
    assert list(legacy.iterdir()) == [legacy_file]
    with pytest.raises((OSError, ValueError)):
        next_install.install(first, first_hash, legacy)
    with pytest.raises(ValueError, match="existing Cerebro"):
        next_install.install(first, first_hash, legacy / "ng-subdir")
    assert not (legacy / "ng-subdir").exists()


@pytest.mark.parametrize("symlink", [False, True])
def test_install_refuses_unrelated_public_launcher(tmp_path, monkeypatch, modeled_system_owners, user_bin, symlink):
    user_bin.parent.mkdir(mode=0o700)
    user_bin.mkdir(mode=0o700)
    public = user_bin / "cerebro-next"
    if symlink:
        public.symlink_to(tmp_path / "missing-target")
    else:
        public.write_text("unrelated executable")
    original_inode = public.lstat().st_ino
    bundle, expected, _ = _bundle(tmp_path)
    destination = tmp_path / "cerebro_next/bundle_for_testing"
    monkeypatch.setattr(next_install, "TEST_BUNDLE", destination)
    _publish_testing(bundle, expected, destination)
    prefix = destination.parent / "testing/install"
    with pytest.raises(ValueError, match="unrelated launcher"):
        next_install.install_testing(destination)
    assert not prefix.exists() and public.lstat().st_ino == original_inode


def test_missing_path_is_reported_and_configured_once(monkeypatch, capsys, user_bin):
    home = user_bin.parent.parent
    startup = home / ".zshrc"
    startup.write_text("# existing user configuration\n")
    startup.chmod(0o644)
    monkeypatch.setenv("SHELL", "/bin/zsh")
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    for _ in range(2):
        next_install._configure_public_path(user_bin)
    assert "missing from the current PATH" in capsys.readouterr().err
    assert startup.read_text().startswith("# existing user configuration\n")
    for path in (startup, home / ".zprofile"):
        assert path.read_text().count("# Cerebro Next user bin") == 1
    configured = subprocess.check_output(
        ["/bin/sh", "-c", '. "$HOME/.zshrc"; . "$HOME/.zprofile"; printf "%s" "$PATH"'], text=True)
    assert configured == f"/usr/bin:/bin:{user_bin}"


def test_path_configuration_preserves_symlinked_startup_file(tmp_path, monkeypatch, capsys, user_bin):
    original = tmp_path / "user-dotfiles"
    original.write_text("# user managed\n")
    startup = user_bin.parent.parent / ".zshrc"
    startup.symlink_to(original)
    monkeypatch.setenv("SHELL", "/bin/zsh")
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    next_install._configure_public_path(user_bin)
    assert "Cannot configure PATH" in capsys.readouterr().err
    assert startup.readlink() == original and original.read_text() == "# user managed\n"


def test_workspace_initialization_intent_retry_and_existing_prefix(tmp_path, monkeypatch):
    prefix = tmp_path / "prefix"
    prefix.mkdir(mode=0o700)
    workspace = tmp_path / "workspace"
    release = prefix / "release"
    path = prefix / next_install.WORKSPACE_INITIALIZATION
    calls = []
    monkeypatch.setattr(next_install.subprocess, "run", lambda *args, **kwargs: calls.append((args, kwargs)))
    next_install._initialize_new_workspace(prefix, workspace, release)
    assert not calls and not path.exists()  # Legacy installations never opt in on upgrade.
    pending = {"root": str(workspace), "state": "pending"}
    next_install._write(path, json.dumps(pending))

    def interrupted(*args, **kwargs):
        raise subprocess.CalledProcessError(1, args[0])

    monkeypatch.setattr(next_install.subprocess, "run", interrupted)
    with pytest.raises(subprocess.CalledProcessError):
        next_install._initialize_new_workspace(prefix, workspace, release)
    assert next_install._read_record(path) == pending
    monkeypatch.setattr(next_install.subprocess, "run", lambda *args, **kwargs: calls.append((args, kwargs)))
    next_install._initialize_new_workspace(prefix, workspace, release)
    assert len(calls) == 1
    assert calls[0][0][0][0] == str(release / "venv/bin/python")
    assert calls[0][0][0][-1] == str(workspace)
    assert calls[0][1]["check"] is True
    assert next_install._read_record(path)["state"] == "complete"
    next_install._initialize_new_workspace(prefix, workspace, release)
    assert len(calls) == 1
    next_install._write(path, json.dumps({**pending, "root": str(tmp_path / "other")}))
    with pytest.raises(ValueError, match="initialization intent"):
        next_install._initialize_new_workspace(prefix, workspace, release)
