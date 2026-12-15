"""Focused release lock, compatibility and immutable publication checks."""

import json
import platform
from pathlib import Path
import shutil
import sys
import tarfile

import pytest

from scripts import multiarch_bundle as release, next_install


@pytest.mark.parametrize("architecture", release.ARCHITECTURES)
def test_reviewed_locks_cover_exact_baseline(architecture):
    lock = release.read_lock(release.PROJECT, architecture)
    assert len(lock["wheels"]) == (37 if architecture == "x86_64" else 36)
    assert all("cerebro" not in entry["name"] for entry in lock["wheels"])


def test_locks_share_pure_wheels_and_versions():
    locks = [release.read_lock(release.PROJECT, arch) for arch in release.ARCHITECTURES]
    left, right = ({entry["name"]: entry for entry in lock["wheels"]} for lock in locks)
    assert left.pop("pillow")["version"] == "13.0.0"
    assert left.keys() == right.keys()
    native = []
    for name, entry in left.items():
        assert entry["version"] == right[name]["version"]
        if entry["filename"].endswith("-none-any.whl"):
            assert entry == right[name]
        else:
            assert entry["sha256"] != right[name]["sha256"]
            native.append(name)
    assert sorted(native) == ["cffi", "cryptography", "pydantic-core", "pyyaml", "rpds-py"]


@pytest.mark.parametrize("wheel", [
    "native-1-cp312-cp312-manylinux_2_17_x86_64.whl",
    "native-1-cp313-cp313-manylinux_2_17_aarch64.whl",
    "native-1-cp312-cp312-musllinux_1_2_aarch64.whl",
    "native-1-cp312-cp312-manylinux_2_35_aarch64.whl",
    "native-1-cp313-abi3-manylinux_2_17_aarch64.whl",
])
def test_incompatible_wheels_rejected(wheel):
    with pytest.raises(ValueError, match="Incompatible wheel"):
        next_install.validate_target(release.target("aarch64"), [wheel])


@pytest.mark.parametrize("machine,libc,version,python,expected", [
    ("aarch64", "glibc", "2.36", (3, 12), True),
    ("aarch64", "glibc", "2.34", (3, 12), True),
    ("x86_64", "glibc", "2.36", (3, 12), False),
    ("aarch64", "musl", "1.2", (3, 12), False),
    ("aarch64", "glibc", "2.33", (3, 12), False),
    ("aarch64", "glibc", "", (3, 12), False),
    ("aarch64", "glibc", "2.36", (3, 13), False),
])
def test_platform_gate(monkeypatch, machine, libc, version, python, expected):
    monkeypatch.setattr(platform, "machine", lambda: machine)
    monkeypatch.setattr(platform, "libc_ver", lambda: (libc, version))
    monkeypatch.setattr(sys, "version_info", python)
    if expected:
        next_install.check_platform(release.target("aarch64"))
    else:
        with pytest.raises(ValueError, match="Incompatible target"):
            next_install.check_platform(release.target("aarch64"))


def test_platform_rejection_before_filesystem_writes(tmp_path, monkeypatch):
    monkeypatch.setattr(next_install, "verify_bundle", lambda *args: {"format": 3})
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    (bundle / "target.json").write_text(json.dumps(release.target("aarch64")))
    prefix = tmp_path / "installation"
    monkeypatch.setattr(platform, "machine", lambda: "x86_64")
    with pytest.raises(ValueError, match="Incompatible target"):
        next_install.install(bundle, "a" * 64, prefix)
    assert not prefix.exists()


def test_build_never_overwrites_existing_artifacts(tmp_path, monkeypatch):
    commit = "a" * 40
    monkeypatch.setattr(release.candidate, "_source_commit", lambda project: commit)
    artifact = tmp_path / f"ng-{commit}"
    artifact.mkdir()
    marker = artifact / "marker"
    marker.write_text("preserve")
    with pytest.raises(ValueError, match="never overwrite"):
        release.build(release.PROJECT, tmp_path, tmp_path)
    assert marker.read_text() == "preserve"


def test_lock_rejects_untrusted_provenance(tmp_path):
    (tmp_path / "scripts/locks").mkdir(parents=True)
    shutil.copyfile(release.PROJECT / "scripts/requirements-runtime.txt", tmp_path / "scripts/requirements-runtime.txt")
    lock_path = Path("scripts/locks/linux-aarch64.json")
    lock = json.loads((release.PROJECT / lock_path).read_text())
    lock["wheels"][0]["url"] = "https://example.org/forged.whl"
    (tmp_path / lock_path).write_text(json.dumps(lock))
    with pytest.raises(ValueError, match="Untrusted"):
        release.read_lock(tmp_path, "aarch64")


def make_bundle(tmp_path, architecture="aarch64"):
    bundle = tmp_path / f"linux-{architecture}"
    bundle.mkdir()
    wheels = bundle / "wheels"
    wheels.mkdir()
    wheel = wheels / "cerebro_next-0.4.28-py3-none-any.whl"
    wheel.write_bytes(b"shared application wheel fixture")
    digest = release.candidate._sha(wheel)
    requirements = bundle / "requirements.txt"
    requirements.write_text(f"cerebro-next==0.4.28 --hash=sha256:{digest}\n")
    release.write_json(bundle / "target.json", release.target(architecture))
    release.write_json(bundle / "dependency-lock.json", {"format": 1, "target": release.target(architecture), "wheels": []})
    release.write_json(bundle / "candidate.json", {
        "format": 3, "channel": next_install.CHANNEL, "candidate": "ng-" + "a" * 40,
        "source_commit": "a" * 40, "distribution": "cerebro-next", "version": "0.4.28",
        "wheel": wheel.name, "wheel_sha256": digest,
        "requirements_sha256": release.candidate._sha(requirements),
        "target_sha256": release.candidate._sha(bundle / "target.json"),
    })
    (bundle / "next_install.py").write_text("# Installer fixture\n")
    return bundle


def test_build_only_selected_architecture(tmp_path, monkeypatch, capsys):
    fixture = make_bundle(tmp_path, "x86_64")
    lock_path = fixture / "dependency-lock.json"
    lock = json.loads(lock_path.read_text())
    pillow, = (
        entry for entry in release.read_lock(release.PROJECT, "x86_64")["wheels"]
        if entry["name"] == "pillow"
    )
    cached_wheel = tmp_path / pillow["filename"]
    cached_wheel.write_bytes(b"synthetic Pillow wheel fixture")
    pillow["sha256"] = release.candidate._sha(cached_wheel)
    shutil.copyfile(cached_wheel, fixture / "wheels" / cached_wheel.name)
    lock["wheels"].append(pillow)
    release.write_json(lock_path, lock)
    requirements = fixture / "requirements.txt"
    requirements.write_text(
        requirements.read_text() + f"pillow=={pillow['version']} --hash=sha256:{pillow['sha256']}\n"
    )
    metadata_path = fixture / "candidate.json"
    metadata = json.loads(metadata_path.read_text())
    metadata["requirements_sha256"] = release.candidate._sha(requirements)
    release.write_json(metadata_path, metadata)
    snapshot = tmp_path / "source.tar"
    with tarfile.open(snapshot, "w") as archive:
        archive.add(fixture / "dependency-lock.json", arcname="scripts/locks/linux-x86_64.json")
        archive.addfile(tarfile.TarInfo("scripts/requirements-runtime.txt"))
        for name in ("multiarch_bundle.py", "next_candidate.py", "port4_acceptance.py", "private_runtime.py"):
            archive.add(release.PROJECT / "scripts" / name, arcname=f"scripts/{name}")

    def package(source, bundle, cache, commit, **kwargs):
        shutil.copytree(fixture, bundle, dirs_exist_ok=True)
        return json.loads((bundle / "candidate.json").read_text()), None

    commit = "a" * 40
    monkeypatch.setattr(release.candidate, "_source_commit", lambda project: commit)
    monkeypatch.setattr(release.candidate, "_git", lambda *args: snapshot.read_bytes())
    monkeypatch.setattr(release.candidate, "_package", package)
    artifacts = tmp_path / "candidates"
    monkeypatch.setattr(sys, "argv", ["multiarch_bundle.py", "build", "--architecture", "x86_64",
                                      "--wheel-source", str(tmp_path), "--artifacts", str(artifacts)])
    assert release.main() == 0
    destination = artifacts / f"ng-{commit}"
    assert {path.name for path in destination.iterdir()} == {"linux-x86_64", "release.json"}
    record, = json.loads((destination / "release.json").read_text())
    assert record["path"] == "linux-x86_64" and record["target"] == release.target("x86_64")
    assert json.loads(capsys.readouterr().out) == [{**record, "path": str(destination / record["path"])}]


def test_build_rejects_unknown_architecture(tmp_path, monkeypatch, capsys):
    artifacts = tmp_path / "candidates"
    monkeypatch.setattr(sys, "argv", ["multiarch_bundle.py", "build", "--architecture", "i686",
                                      "--wheel-source", str(tmp_path), "--artifacts", str(artifacts)])
    with pytest.raises(SystemExit) as error:
        release.main()
    assert error.value.code == 2 and "invalid choice" in capsys.readouterr().err
    assert not artifacts.exists()


def test_deterministic_integrity_and_transferred_corruption(tmp_path):
    bundle = make_bundle(tmp_path)
    digest = release.seal(bundle)
    assert release.seal(bundle) == digest
    assert release.verify(bundle, digest)["target"] == release.target("aarch64")
    (bundle / "target.json").write_text("{}")
    with pytest.raises(ValueError, match="corrupted"):
        release.verify(bundle, digest)
    with pytest.raises(ValueError, match="metadata digest"):
        release.verify(bundle, release.seal(bundle))


def test_provenance_lock_must_match_payload(tmp_path):
    bundle = make_bundle(tmp_path)
    release.write_json(bundle / "dependency-lock.json", {"format": 1, "target": release.target("aarch64"),
                                                        "wheels": [{"filename": "unexpected.whl", "sha256": "b" * 64}]})
    with pytest.raises(ValueError, match="provenance"):
        release.verify(bundle, release.seal(bundle))


def test_32_bit_python_rejected_on_64_bit_kernel(monkeypatch):
    monkeypatch.setattr(platform, "machine", lambda: "aarch64")
    monkeypatch.setattr(platform, "libc_ver", lambda: ("glibc", "2.36"))
    monkeypatch.setattr(sys, "maxsize", 2**31 - 1)
    with pytest.raises(ValueError, match="Incompatible target"):
        next_install.check_platform(release.target("aarch64"))
