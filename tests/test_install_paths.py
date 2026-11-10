"""Installer destinations reject namespaces that other users can replace."""

import os
from pathlib import Path
import stat

import pytest

from scripts.install_cli import create_private_directory, install, validate_path


@pytest.fixture
def trusted_system_ancestors(monkeypatch):
    """Model Linux root ownership, which this sandbox's user namespace hides."""
    original_lstat = Path.lstat

    def trusted_lstat(path):
        info = original_lstat(path)
        if path in (Path("/"), Path("/tmp")):
            values = list(info)
            values[4] = 0
            return os.stat_result(values)
        return info

    monkeypatch.setattr(Path, "lstat", trusted_lstat)


@pytest.mark.parametrize("destination", ["prefix", "bin_dir"])
@pytest.mark.parametrize("sticky", [False, True])
def test_writable_ancestor_is_rejected_before_any_writes(tmp_path, destination, sticky, trusted_system_ancestors):
    shared = tmp_path / "shared"
    shared.mkdir(mode=0o700)
    private = shared / "private"
    private.mkdir(mode=0o700)
    shared.chmod(0o777 | (stat.S_ISVTX if sticky else 0))
    safe = tmp_path / "safe"
    safe.mkdir(mode=0o700)
    prefix = private / "new-parent/application" if destination == "prefix" else safe / "new-parent/application"
    bin_dir = private / "new-commands" if destination == "bin_dir" else safe / "new-commands"

    with pytest.raises(ValueError, match="not writable by other users") as failure:
        install(tmp_path / "missing-bundle", prefix, bin_dir)

    assert str(shared) in str(failure.value)
    assert list(private.iterdir()) == []
    assert list(safe.iterdir()) == []


def test_foreign_owned_ancestor_is_rejected_before_any_writes(tmp_path, monkeypatch):
    foreign = tmp_path / "foreign-owned"
    foreign.mkdir(mode=0o755)
    private = foreign / "private"
    private.mkdir(mode=0o700)
    original_lstat = Path.lstat

    def mocked_lstat(path):
        info = original_lstat(path)
        if path == foreign:
            values = list(info)
            values[4] = os.getuid() + 10000
            return os.stat_result(values)
        return info

    monkeypatch.setattr(Path, "lstat", mocked_lstat)
    with pytest.raises(ValueError, match="owned by you or root") as failure:
        install(tmp_path / "missing-bundle", private / "application", tmp_path / "new-commands")

    assert str(foreign) in str(failure.value)
    assert list(private.iterdir()) == []
    assert not (tmp_path / "new-commands").exists()


def test_root_owned_sticky_temporary_ancestor_is_supported(tmp_path, trusted_system_ancestors):
    temporary = Path("/tmp").lstat()
    assert temporary.st_uid == 0 and temporary.st_mode & stat.S_ISVTX
    destination = tmp_path / "new-parent/private"

    validate_path(destination)
    create_private_directory(destination)

    assert stat.S_IMODE(destination.stat().st_mode) == 0o700
    assert stat.S_IMODE(destination.parent.stat().st_mode) == 0o700


@pytest.mark.parametrize("occupant", ["symlink", "writable-directory", "sticky-directory"])
def test_component_created_after_preflight_is_validated_before_descending(
    tmp_path, monkeypatch, occupant, trusted_system_ancestors,
):
    missing = tmp_path / "raced-component"
    destination = missing / "child"
    target = tmp_path / "unrelated"
    target.mkdir(mode=0o700)
    validate_path(destination)
    original_mkdir = Path.mkdir

    def raced_mkdir(path, *args, **kwargs):
        if path == missing:
            if occupant == "symlink":
                path.symlink_to(target, target_is_directory=True)
            else:
                original_mkdir(path, mode=0o700)
                path.chmod(0o777 | (stat.S_ISVTX if occupant == "sticky-directory" else 0))
        return original_mkdir(path, *args, **kwargs)

    monkeypatch.setattr(Path, "mkdir", raced_mkdir)
    with pytest.raises(ValueError, match="Symbolic link|not writable by other users"):
        create_private_directory(destination)

    assert list(target.iterdir()) == []
    assert not destination.exists()


def test_symlinked_ancestor_still_rejected_before_writes(tmp_path):
    target = tmp_path / "target"
    target.mkdir(mode=0o700)
    linked = tmp_path / "linked"
    linked.symlink_to(target, target_is_directory=True)

    with pytest.raises(ValueError, match="Symbolic link"):
        install(tmp_path / "missing-bundle", linked / "application", tmp_path / "commands")

    assert list(target.iterdir()) == []
    assert not (tmp_path / "commands").exists()
