"""Focused release lock, compatibility and immutable publication checks."""

import json
import platform
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
from zipfile import ZipFile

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
    monkeypatch.setattr(release.candidate, "_source_commit", lambda project, branch: commit)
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


def make_bundle(tmp_path, architecture="aarch64", *, version="0.4.28", wheel_metadata=None):
    bundle = tmp_path / f"linux-{architecture}"
    bundle.mkdir()
    wheels = bundle / "wheels"
    wheels.mkdir()
    wheel = wheels / f"cerebro_next-{version}-py3-none-any.whl"
    if wheel_metadata is None:
        wheel.write_bytes(b"shared application wheel fixture")
    else:
        with ZipFile(wheel, "w") as archive:
            for name, value in wheel_metadata.items():
                archive.writestr(name, value)
    digest = release.candidate._sha(wheel)
    requirements = bundle / "requirements.txt"
    requirements.write_text(f"cerebro-next=={version} --hash=sha256:{digest}\n")
    release.write_json(bundle / "target.json", release.target(architecture))
    release.write_json(bundle / "dependency-lock.json", {"format": 1, "target": release.target(architecture), "wheels": []})
    release.write_json(bundle / "candidate.json", {
        "format": 3, "channel": next_install.CHANNEL, "candidate": "ng-" + "a" * 40,
        "source_commit": "a" * 40, "distribution": "cerebro-next", "version": version,
        "wheel": wheel.name, "wheel_sha256": digest,
        "requirements_sha256": release.candidate._sha(requirements),
        "target_sha256": release.candidate._sha(bundle / "target.json"),
    })
    (bundle / "next_install.py").write_text("# Installer fixture\n")
    return bundle


@pytest.mark.parametrize("mode", ["ordinary", "internal", "changed_checkout"])
def test_build_only_selected_architecture(tmp_path, monkeypatch, capsys, mode):
    internal = mode != "ordinary"
    resources = [f"cerebro/modules/forge/{name}" for name in
                 ("worker.py", "DejaVuSans.ttf", "DejaVu-LICENSE.txt", "pillow-files.json")]
    wheel_files = dict.fromkeys(resources, "")
    version = "1.0.0a5" if internal else "0.4.28"
    wheel_files[f"cerebro_next-{version}.dist-info/METADATA"] = f"Version: {version}\n"
    fixture = make_bundle(tmp_path, "x86_64", version=version, wheel_metadata=wheel_files)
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
    if internal:
        runtime = json.loads((release.PROJECT / "scripts/locks/runtime-linux-x86_64.json").read_text())
        runtime_path = tmp_path / runtime["archive"]
        runtime_path.write_bytes(b"Synthetic private runtime")
        runtime["sha256"] = release.candidate._sha(runtime_path)
        release.write_json(tmp_path / "runtime.json", runtime)
        for name in ("cerebro-install", "cerebro-next-install"):
            shutil.copyfile(release.PROJECT / "scripts/cerebro-install", fixture / name)
    snapshot = tmp_path / "source.tar"
    with tarfile.open(snapshot, "w") as archive:
        archive.add(fixture / "dependency-lock.json", arcname="scripts/locks/linux-x86_64.json")
        archive.addfile(tarfile.TarInfo("scripts/requirements-runtime.txt"))
        for resource in resources:
            archive.addfile(tarfile.TarInfo(resource))
        for name in ("multiarch_bundle.py", "next_candidate.py", "port4_acceptance.py", "private_runtime.py"):
            archive.add(release.PROJECT / "scripts" / name, arcname=f"scripts/{name}")
        if internal:
            archive.add(tmp_path / "runtime.json", arcname="scripts/locks/runtime-linux-x86_64.json")
            for name in ("pyproject.toml", "cerebro/__init__.py", "scripts/dist_install.py",
                         "scripts/dist_acceptance.py", "scripts/check_a5_installation.py",
                         "scripts/check_mcp_bindings.py", "scripts/check_hermes_mcp.py"):
                archive.add(release.PROJECT / name, arcname=name)

    def package(source, bundle, cache, commit, **kwargs):
        shutil.copytree(fixture, bundle, dirs_exist_ok=True)
        return json.loads((bundle / "candidate.json").read_text()), None

    commit = "a" * 40
    source_checks = []

    def source_commit(project, branch, *, expected_commit=None):
        assert branch == ("feature/bts-schema-core" if internal else "develop")
        assert expected_commit == (commit if internal else None)
        source_checks.append(branch)
        if mode == "changed_checkout" and len(source_checks) == 2:
            raise ValueError("Synthetic checkout changed during build.")
        return commit

    monkeypatch.setattr(release.candidate, "_source_commit", source_commit)
    monkeypatch.setattr(release.candidate, "_git", lambda *args: snapshot.read_bytes())
    monkeypatch.setattr(release.candidate, "_package", package)
    artifacts = tmp_path / "candidates"
    args = ["multiarch_bundle.py", "build", "--wheel-source", str(tmp_path), "--artifacts", str(artifacts)]
    if internal:
        args.extend(["--internal-bts", "--expected-source-commit", commit, "--runtime-source", str(tmp_path)])
    else:
        args.extend(["--architecture", "x86_64"])
    monkeypatch.setattr(sys, "argv", args)
    destination = artifacts / f"ng-{commit}"
    result = release.main()
    assert len(source_checks) == (2 if internal else 1)
    if mode == "changed_checkout":
        assert result == 1 and not destination.exists() and not list(artifacts.iterdir())
        assert "checkout changed" in capsys.readouterr().err
        return
    assert result == 0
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


@pytest.mark.parametrize("case", ["accepted", "wrong_branch", "missing_sha", "short_sha", "other_sha",
                                 "base_only", "dirty", "staged", "untracked",
                                 "no_bts_ancestor", "no_develop", "no_ng1"])
def test_internal_bts_source_gate(tmp_path, monkeypatch, case):
    commit = release.candidate.BTS_BASE if case == "base_only" else "a" * 40
    expected = {"missing_sha": None, "short_sha": "a" * 12, "other_sha": "b" * 40}.get(case, commit)
    branch = "develop" if case == "wrong_branch" else "feature/bts-schema-core"
    ancestors = {"c36255b49de988e6421df13a3d9a733ae84a8372", "develop", *release.candidate.NG1}
    missing = {"no_bts_ancestor": release.candidate.BTS_BASE,
               "no_develop": "develop", "no_ng1": release.candidate.NG1[0]}.get(case)
    status = {"dirty": b" M pyproject.toml\n", "staged": b"M  pyproject.toml\n",
              "untracked": b"?? unexpected.txt\n"}.get(case, b"")
    proven = set()

    def git(project, *args):
        assert project == tmp_path
        if args[:2] == ("merge-base", "--is-ancestor"):
            assert args[3] == commit and args[2] in ancestors
            if args[2] == missing:
                raise subprocess.CalledProcessError(1, args)
            proven.add(args[2])
            return b""
        return {
            ("rev-parse", "--show-toplevel"): str(project).encode(),
            ("check-ref-format", "--branch", "feature/bts-schema-core"): b"",
            ("symbolic-ref", "HEAD"): f"refs/heads/{branch}".encode(),
            ("status", "--porcelain", "--untracked-files=all"): status,
            ("rev-parse", "HEAD"): commit.encode(),
        }[args]

    monkeypatch.setattr(release.candidate, "_git", git)
    artifacts = tmp_path / "artifacts"
    if case == "accepted":
        assert release.candidate._source_commit(tmp_path, branch, expected_commit=expected) == commit
        assert proven == ancestors
    else:
        with pytest.raises((ValueError, subprocess.CalledProcessError)):
            release.build(tmp_path, artifacts, tmp_path, tmp_path, internal_bts=True,
                          expected_source_commit=expected)
        assert not artifacts.exists()


def test_internal_bts_options_do_not_fall_back(tmp_path):
    artifacts = tmp_path / "artifacts"
    for options in (
        {"internal_bts": True, "source_branch": "develop"},
        {"internal_bts": True, "architecture": "aarch64"},
        {"expected_source_commit": "a" * 40},
        {"source_branch": "feature/bts-schema-core"},
    ):
        with pytest.raises(ValueError):
            release.build(tmp_path, artifacts, tmp_path, tmp_path, **options)
        assert not artifacts.exists()
    with pytest.raises(ValueError, match="runtime-source"):
        release.build(tmp_path, artifacts, tmp_path, internal_bts=True)
    assert not artifacts.exists()


def test_internal_bts_source_versions():
    assert release.BTS_VERSION == "1.0.0a5"
    release.check_bts_source_version(release.PROJECT)


@pytest.mark.parametrize("project_version,module_version", [
    ("1.0.0a4", "1.0.0a5"),
    ("1.0.0a5", "1.0.0a4"),
    ("1.0.0a5.dev1", "1.0.0a5"),
    ("1.0.0a5", "1.0.0a5.dev1"),
    ("1.0.0a5.dev1", "1.0.0a5.dev1"),
])
def test_internal_bts_source_versions_reject_wrong_version(tmp_path, project_version, module_version):
    (tmp_path / "cerebro").mkdir()
    (tmp_path / "pyproject.toml").write_text(f'[project]\nversion = "{project_version}"\n')
    (tmp_path / "cerebro/__init__.py").write_text(f'__version__ = "{module_version}"\n')
    with pytest.raises(ValueError, match="source version declarations"):
        release.check_bts_source_version(tmp_path)


@pytest.mark.parametrize("case,wrong_version", [
    ("accepted", None),
    ("changed_content", None),
    ("changed_digest", None),
    ("manifest_version", "1.0.0a4"),
    ("manifest_version", "1.0.0a5.dev1"),
    ("pin_version", "1.0.0a4"),
    ("pin_version", "1.0.0a5.dev1"),
    ("metadata_version", "1.0.0a4"),
    ("metadata_version", "1.0.0a5.dev1"),
    ("metadata_path", "1.0.0a5.dev1"),
])
def test_internal_bts_sealed_version_and_integrity(tmp_path, case, wrong_version):
    version = wrong_version if case == "manifest_version" else "1.0.0a5"
    metadata_version = wrong_version if case == "metadata_version" else version
    path_version = wrong_version if case == "metadata_path" else version
    bundle = make_bundle(tmp_path, "x86_64", version=version, wheel_metadata={
        f"cerebro_next-{path_version}.dist-info/METADATA": f"Name: cerebro-next\nVersion: {metadata_version}\n",
    })
    runtime = json.loads((release.PROJECT / "scripts/locks/runtime-linux-x86_64.json").read_text())
    (bundle / "runtime").mkdir()
    archive = bundle / "runtime" / runtime["archive"]
    archive.write_bytes(b"Synthetic private runtime")
    runtime["sha256"] = release.candidate._sha(archive)
    release.write_json(bundle / "runtime.json", runtime)
    for name in ("dist_install.py", "private_runtime.py"):
        (bundle / name).write_text("# Synthetic script")
    manifest_path = bundle / "candidate.json"
    manifest = json.loads(manifest_path.read_text())
    manifest.update(format=4, runtime_sha256=release.candidate._sha(bundle / "runtime.json"))
    if case == "pin_version":
        requirements = bundle / "requirements.txt"
        requirements.write_text(requirements.read_text().replace(version, wrong_version))
        manifest["requirements_sha256"] = release.candidate._sha(requirements)
    release.write_json(manifest_path, manifest)
    release.write_json(bundle / "source.json", {
        "source_branch": "feature/bts-schema-core", "source_commit": manifest["source_commit"],
    })
    digest = release.seal(bundle)
    if case == "changed_content":
        (bundle / "source.json").write_text("{}")
    elif case == "changed_digest":
        (bundle / "source.json").write_text("{}")
        release.seal(bundle)

    errors = {"metadata_version": "wheel metadata must use version", "metadata_path": "wheel metadata path",
              "pin_version": "Requirements do not match",
              "manifest_version": "manifest and installation pin", "changed_content": "corrupted",
              "changed_digest": "SHA-256"}
    if case == "accepted":
        assert release.verify(bundle, digest, internal_bts=True)["version"] == "1.0.0a5"
    else:
        with pytest.raises(ValueError, match=errors[case]):
            release.verify(bundle, digest, internal_bts=True)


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
