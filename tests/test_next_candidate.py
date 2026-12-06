"""Verify independent candidate selection and the complete modeled VM transfer."""

import hashlib
import json
from pathlib import Path
import shutil
import subprocess

import pytest

from scripts import next_candidate, publish_vm_bundle


def sha(data):
    return hashlib.sha256(data).hexdigest()


def candidate_files(artifacts, commit, *, format_version=2):
    candidate = f"ng-{commit}"
    path = artifacts / "candidates" / candidate
    path.mkdir(mode=0o700)
    (path / "wheels").mkdir()
    wheel = "cerebro_next-0.4.28-py3-none-any.whl"
    wheel_hash = sha(commit.encode())
    (path / "wheels" / wheel).write_text(commit)
    requirements = f"cerebro-next==0.4.28 --hash=sha256:{wheel_hash}\n"
    files = {
        "requirements.txt": requirements,
        "next_install.py": "# Installer fixture\n",
        "candidate.json": json.dumps({
            "format": format_version, "channel": "cerebro-next-development", "candidate": candidate, "source_commit": commit,
            "distribution": "cerebro-next", "version": "0.4.28", "wheel": wheel, "wheel_sha256": wheel_hash,
            "requirements_sha256": sha(requirements.encode()),
        }),
    }
    for name, contents in files.items():
        (path / name).write_text(contents)
    names = sorted([*files, f"wheels/{wheel}"])
    inventory = "".join(f"{sha((path / name).read_bytes())}  {name}\n" for name in names)
    (path / "SHA256SUMS").write_text(inventory)
    return candidate, sha(inventory.encode()), path


@pytest.fixture
def artifacts(tmp_path):
    root = tmp_path / "next"
    root.mkdir(mode=0o700)
    (root / "candidates").mkdir(mode=0o700)
    return root


def test_selector_requires_explicit_candidate_and_validates_contents(artifacts):
    first, first_hash, first_path = candidate_files(artifacts, "1" * 40)
    second, second_hash, _ = candidate_files(artifacts, "2" * 40)
    project = next_candidate.PROJECT
    with pytest.raises(FileNotFoundError):
        next_candidate.verify(project, artifacts)
    with pytest.raises(ValueError, match="Invalid Next candidate"):
        next_candidate.select(project, artifacts, "../dist", first_hash)
    assert next_candidate.select(project, artifacts, first, first_hash)["candidate"] == first
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        next_candidate.select(project, artifacts, second, first_hash)
    assert next_candidate.verify(project, artifacts)["candidate"] == first
    (first_path / "requirements.txt").write_text("tampered")
    with pytest.raises(ValueError, match="corrupted candidate"):
        next_candidate.verify(project, artifacts)
    assert next_candidate.select(project, artifacts, second, second_hash)["candidate"] == second
    assert first_path.is_dir()


def test_build_provenance_uses_the_clean_next_checkout(tmp_path, monkeypatch):
    project = tmp_path / "repo"
    project.mkdir()

    def git(*arguments):
        return subprocess.check_output(["git", "-C", str(project), *arguments], text=True).strip()

    git("init", "-q", "-b", next_candidate.BRANCH)
    git("-c", "user.name=Test", "-c", "user.email=test@example.test", "commit", "-qm", "fixture", "--allow-empty")
    commit = git("rev-parse", "HEAD")
    monkeypatch.setattr(next_candidate, "NG1", (commit,))
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "foreign-git-dir"))
    assert next_candidate._source_commit(project) == commit
    (project / "changes").touch()
    with pytest.raises(ValueError, match="Commit all source changes"):
        next_candidate._source_commit(project)


def test_transfer_dry_run_stage_verification_and_atomic_replacement(artifacts, tmp_path, monkeypatch):
    first, first_hash, _ = candidate_files(artifacts, "1" * 40)
    second, second_hash, _ = candidate_files(artifacts, "2" * 40)
    project = next_candidate.PROJECT
    host = "tester@vm.example"
    destination = tmp_path / "remote" / "cerebro_next/bundle_for_testing"
    monkeypatch.setattr(next_candidate, "REMOTE_BUNDLE", destination)
    monkeypatch.setattr(publish_vm_bundle, "_validate_next_ancestors", lambda _: None)
    calls = []
    stage = None
    corrupt_staging = False

    def model_ssh_scp(command, **options):
        nonlocal stage
        calls.append(command)
        if command[0] == "scp":
            assert command[-1] == f"{host}:{stage}/"
            shutil.copytree(Path(command[-2]), stage, dirs_exist_ok=True)
            if corrupt_staging:
                (stage / "requirements.txt").write_text("corrupted in transit")
        elif " - stage " in command[-1]:
            assert f"stage {destination}" in command[-1]
            assert command[-1].endswith(" --next")
            stage = publish_vm_bundle.stage(destination, next_delivery=True)
            return subprocess.CompletedProcess(command, 0, stdout=f"{stage}\n".encode())
        else:
            assert " - publish " in command[-1]
            assert command[-1].split()[-1] == "--next"
            publish_vm_bundle.publish(destination, stage, command[-1].split()[-2], next_delivery=True)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(next_candidate.subprocess, "run", model_ssh_scp)
    next_candidate.select(project, artifacts, first, first_hash)
    assert next_candidate.transfer(project, artifacts, host, print_only=True)["sha256"] == first_hash
    assert not calls
    with pytest.raises(ValueError, match="SSH host"):
        next_candidate.transfer(project, artifacts, "-oProxyCommand=x")
    next_candidate.transfer(project, artifacts, host)
    assert json.loads((destination / "candidate.json").read_bytes())["candidate"] == first
    assert (destination / ".next-transfer-sha256").read_text() == f"{first_hash}  SHA256SUMS\n"
    next_candidate.select(project, artifacts, second, second_hash)
    next_candidate.transfer(project, artifacts, host)
    assert json.loads((destination / "candidate.json").read_bytes())["candidate"] == second
    previous, = destination.parent.glob("bundle_for_testing_history/*/bundle_for_testing")
    assert json.loads((previous / "candidate.json").read_bytes())["candidate"] == first
    assert (previous / ".next-transfer-sha256").read_text() == f"{first_hash}  SHA256SUMS\n"
    corrupt_staging = True
    next_candidate.select(project, artifacts, first, first_hash)
    with pytest.raises(ValueError, match="corrupted VM bundle file"):
        next_candidate.transfer(project, artifacts, host)
    assert json.loads((destination / "candidate.json").read_bytes())["candidate"] == second


def test_transfer_refuses_stage_outside_next_namespace(artifacts, monkeypatch):
    candidate, digest, _ = candidate_files(artifacts, "1" * 40)
    project = next_candidate.PROJECT
    next_candidate.select(project, artifacts, candidate, digest)
    calls = []

    def foreign_stage(command, **options):
        calls.append(command[0])
        return subprocess.CompletedProcess(command, 0, stdout=b"/legacy/.cerebro-incoming-00000000000000000000000000000000\n")

    monkeypatch.setattr(next_candidate.subprocess, "run", foreign_stage)
    with pytest.raises(ValueError, match="invalid Next staging"):
        next_candidate.transfer(project, artifacts, "tester@vm.example")
    assert calls == ["ssh"]


def test_transfer_requires_candidate_with_receipt_support(artifacts):
    candidate, digest, _ = candidate_files(artifacts, "1" * 40, format_version=1)
    project = next_candidate.PROJECT
    next_candidate.select(project, artifacts, candidate, digest)
    assert next_candidate.verify(project, artifacts)["candidate"] == candidate
    with pytest.raises(ValueError, match="transfer-receipt support"):
        next_candidate.transfer(project, artifacts, "tester@vm.example", print_only=True)


def test_explicit_task_branch_candidate_without_develop_integration(tmp_path, monkeypatch):
    project = tmp_path / "repo"
    project.mkdir()

    def git(*arguments):
        return subprocess.check_output(["git", "-C", str(project), *arguments], text=True).strip()

    git("init", "-q", "-b", "develop")
    git("-c", "user.name=Test", "-c", "user.email=test@example.test", "commit", "-qm", "baseline", "--allow-empty")
    baseline = git("rev-parse", "HEAD")
    monkeypatch.setattr(next_candidate, "NG1", (baseline,))
    git("switch", "-c", "feature/a1")
    git("-c", "user.name=Test", "-c", "user.email=test@example.test", "commit", "-qm", "implementation", "--allow-empty")
    commit = git("rev-parse", "HEAD")
    with pytest.raises(ValueError, match="Build candidates on develop"):
        next_candidate._source_commit(project)
    assert next_candidate._source_commit(project, "feature/a1") == commit
    assert git("rev-parse", "develop") == baseline
    (project / "uncommitted").touch()
    with pytest.raises(ValueError, match="Commit all source changes"):
        next_candidate._source_commit(project, "feature/a1")
    with pytest.raises(ValueError, match="development candidates"):
        next_candidate._source_commit(project, "main")


def test_package_seals_both_installer_names(tmp_path, monkeypatch):
    from zipfile import ZipFile

    project = next_candidate.PROJECT
    source, output = tmp_path / "source", tmp_path / "bundle"
    for name in ("cerebro", "docs/testing", "integrations/hermes", "scripts"):
        (source / name).mkdir(parents=True)
    output.mkdir()
    for name in ("pyproject.toml", "scripts/next_install.py", "scripts/cerebro-install"):
        shutil.copyfile(project / name, source / name)
    for name in ("README.md", "PRODUCT.md", "ROADMAP.md", "WORKFLOW.md", "REAL_TEST.txt",
                 "docs/testing/NEXT_TESTER_README.md", "scripts/requirements-runtime.txt"):
        (source / name).write_text("")
    wheel = tmp_path / "cerebro_next-0.4.28-py3-none-any.whl"
    with ZipFile(wheel, "w") as archive:
        archive.writestr("cerebro_next-0.4.28.dist-info/METADATA", "Name: cerebro-next\n")
    monkeypatch.setattr(next_candidate.subprocess, "run", lambda *args, **kwargs: None)

    manifest, digest = next_candidate._package(source, output, tmp_path, "a" * 40,
                                               application_wheel=wheel)
    public = output / "cerebro-install"
    legacy = output / "cerebro-next-install"
    inventory = output / "SHA256SUMS"
    assert manifest["distribution"] == "cerebro-next" and manifest["format"] == 2
    assert public.read_bytes() == legacy.read_bytes()
    for launcher in (public, legacy):
        assert launcher.stat().st_mode & 0o111
        assert f"{sha(launcher.read_bytes())}  {launcher.name}" in inventory.read_text().splitlines()
    assert digest == sha(inventory.read_bytes())
