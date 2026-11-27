"""Verify the dedicated NG source backup end to end without a remote host."""

import hashlib
from pathlib import Path
import subprocess

import pytest

from scripts import next_backup


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    repository = tmp_path / "next source"
    repository.mkdir()
    git(repository, "init", "--initial-branch", next_backup.BRANCH)
    git(repository, "config", "user.name", "Backup Test")
    git(repository, "config", "user.email", "backup@example.invalid")
    (repository / ".gitignore").write_text("dist/\nworkspace/\n", encoding="utf-8")
    (repository / "tracked.txt").write_text("NG1 first\n", encoding="utf-8")
    git(repository, "add", ".gitignore", "tracked.txt")
    git(repository, "commit", "-m", "Commit the first required reference")
    first = git(repository, "rev-parse", "HEAD")
    (repository / "tracked.txt").write_text("NG1 second\n", encoding="utf-8")
    git(repository, "commit", "-am", "Commit the second required reference")
    second = git(repository, "rev-parse", "HEAD")
    monkeypatch.setattr(next_backup, "REQUIRED_COMMITS", (first, second))
    return repository


def git(repository: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repository), *args], capture_output=True, text=True,
                          check=True).stdout.strip()


def test_independent_backup_round_trip(checkout, tmp_path):
    for excluded in ("dist", "workspace"):
        (checkout / excluded).mkdir()
        (checkout / excluded / "untracked").write_text("Private local data\n", encoding="utf-8")
    bundle = tmp_path / "cerebro next.gitbundle"
    tip = git(checkout, "rev-parse", "HEAD")
    assert next_backup.create(checkout, bundle) == tip
    sidecar = bundle.with_name(bundle.name + ".sha256")
    expected_hash = hashlib.sha256(bundle.read_bytes()).hexdigest()
    assert sidecar.read_text(encoding="utf-8") == f"{expected_hash}  {bundle.name}\n"
    assert all((path.stat().st_mode & 0o777) == 0o600 for path in (bundle, sidecar))

    checkout.rename(tmp_path / "moved-source")
    assert next_backup.verify(bundle) == tip
    destination = tmp_path / "restored checkout"
    assert next_backup.restore(bundle, destination) == tip
    assert git(destination, "symbolic-ref", "HEAD") == next_backup.BRANCH_REF
    assert git(destination, "rev-parse", "HEAD") == tip
    assert not git(destination, "remote")
    assert not git(destination, "status", "--porcelain")
    assert (destination / "tracked.txt").read_text(encoding="utf-8") == "NG1 second\n"
    assert not (destination / "workspace").exists()
    assert not (destination / "dist").exists()


def test_rejects_changed_branch_or_source(checkout, tmp_path, monkeypatch):
    bundle = tmp_path / "next.gitbundle"
    (checkout / "untracked.txt").touch()
    with pytest.raises(ValueError, match="Commit all development source changes"):
        next_backup.create(checkout, bundle)
    (checkout / "untracked.txt").unlink()
    git(checkout, "switch", "-c", "other")
    with pytest.raises(ValueError, match="Check out feature/ai-interface"):
        next_backup.create(checkout, bundle)
    git(checkout, "switch", next_backup.BRANCH)
    monkeypatch.setattr(next_backup, "REQUIRED_COMMITS", ("0" * 40,))
    with pytest.raises(ValueError, match="missing required NG1 commit"):
        next_backup.create(checkout, bundle)
    assert not bundle.exists()


def test_preserves_existing_backup_and_restore_destination(checkout, tmp_path):
    bundle = tmp_path / "next.gitbundle"
    sidecar = bundle.with_name(bundle.name + ".sha256")
    sidecar.write_bytes(b"sentinel")
    with pytest.raises(FileExistsError):
        next_backup.create(checkout, bundle)
    assert sidecar.read_bytes() == b"sentinel"
    assert not bundle.exists()

    sidecar.unlink()
    next_backup.create(checkout, bundle)
    contents = bundle.read_bytes()
    with pytest.raises(FileExistsError):
        next_backup.create(checkout, bundle)
    assert bundle.read_bytes() == contents
    destination = tmp_path / "existing"
    destination.mkdir()
    sentinel = destination / "sentinel"
    sentinel.write_bytes(b"preserve")
    with pytest.raises(FileExistsError):
        next_backup.restore(bundle, destination)
    assert sentinel.read_bytes() == b"preserve"


def test_rejects_corruption_and_symlink(checkout, tmp_path):
    bundle = tmp_path / "next.gitbundle"
    next_backup.create(checkout, bundle)
    bundle.write_bytes(bundle.read_bytes() + b"x")
    with pytest.raises(ValueError, match="SHA-256"):
        next_backup.verify(bundle)
    destination = tmp_path / "restore"
    with pytest.raises(ValueError, match="SHA-256"):
        next_backup.restore(bundle, destination)
    assert not destination.exists()
    original = bundle.with_name("original.gitbundle")
    bundle.rename(original)
    bundle.symlink_to(original)
    with pytest.raises(OSError):
        next_backup.verify(bundle)


def test_rejects_bundle_missing_prerequisite_history(checkout, tmp_path):
    bundle = tmp_path / "next.gitbundle"
    git(checkout, "bundle", "create", str(bundle), next_backup.BRANCH_REF, "^HEAD~1")
    sidecar = bundle.with_name(bundle.name + ".sha256")
    digest = hashlib.sha256(bundle.read_bytes()).hexdigest()
    sidecar.write_text(f"{digest}  {bundle.name}\n", encoding="utf-8")
    destination = tmp_path / "incomplete"
    with pytest.raises(ValueError):
        next_backup.restore(bundle, destination)
    assert not destination.exists()
