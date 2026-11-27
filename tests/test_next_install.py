"""Verify the NG development installer and its independent activation."""

import hashlib
import json
from pathlib import Path
import stat
import subprocess
import sys
from types import SimpleNamespace

import pytest

from scripts import next_install, publish_vm_bundle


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


def test_separate_installation_activation_rollback_and_failed_upgrade(tmp_path, monkeypatch, modeled_system_owners):
    legacy = tmp_path / "cerebro"
    legacy.mkdir(mode=0o700)
    legacy_file = legacy / "cerebro-install.json"
    legacy_file.write_text("legacy remains managed by its own installer", encoding="ascii")
    legacy_snapshot = legacy_file.read_bytes()
    prefix = tmp_path / "NG prefix with spaces"
    first, first_hash, first_manifest = _bundle(tmp_path)
    second, second_hash, second_manifest = _bundle(tmp_path, "b")
    broken, broken_hash, broken_manifest = _bundle(tmp_path, "c")
    probe_calls = []

    def prepare(bundle, expected, data, release):
        if bundle == broken:
            (release / "partial").touch()
            raise RuntimeError("simulated offline installation error")
        script = release / "next_install.py"
        script.write_text("print('launcher from the selected release')\n", encoding="ascii")
        interpreter = release / "venv/bin/python"
        interpreter.parent.mkdir(parents=True)
        interpreter.symlink_to(Path(sys.executable).resolve())
        next_install._write(release / "installed.json", json.dumps({
            "candidate": data["candidate"], "version": data["version"], "sha256": expected,
        }))

    monkeypatch.setattr(next_install, "_prepare_release", prepare)
    monkeypatch.setattr(next_install, "_probe", lambda interpreter, version: probe_calls.append((interpreter, version)))
    record = next_install.install(first, first_hash, prefix)
    assert record["active"] == first_manifest["candidate"]
    assert not list(Path(record["workspace"]).iterdir())
    assert Path(record["python"]).is_relative_to(prefix)
    assert subprocess.check_output([record["launcher"], "--version"], text=True).strip() == (
        "launcher from the selected release"
    )
    workspace_file = Path(record["workspace"]) / "notes-marker"
    workspace_file.write_bytes(b"separate NG state")
    next_install.install(first, first_hash, prefix)
    assert probe_calls[-1][0] == Path(record["python"])
    interrupted = prefix / "releases" / second_manifest["candidate"]
    interrupted.mkdir(mode=0o700)
    (interrupted / "partial-env").write_bytes(b"interrupted")
    assert next_install.install(second, second_hash, prefix)["active"] == second_manifest["candidate"]
    archived, = (prefix / "releases").glob(f".incomplete-*/{interrupted.name}/partial-env")
    assert archived.read_bytes() == b"interrupted"
    with pytest.raises(RuntimeError, match="simulated offline"):
        next_install.install(broken, broken_hash, prefix)
    assert not (prefix / "releases" / broken_manifest["candidate"]).exists()
    assert next_install.status(prefix)["active"] == second_manifest["candidate"]
    assert next_install.rollback(prefix, first_manifest["candidate"])["active"] == first_manifest["candidate"]
    assert workspace_file.read_bytes() == b"separate NG state"
    assert legacy_file.read_bytes() == legacy_snapshot
    assert list(legacy.iterdir()) == [legacy_file]
    with pytest.raises((OSError, ValueError)):
        next_install.install(first, first_hash, legacy)
    with pytest.raises(ValueError, match="existing Cerebro"):
        next_install.install(first, first_hash, legacy / "ng-subdir")
    assert not (legacy / "ng-subdir").exists()
