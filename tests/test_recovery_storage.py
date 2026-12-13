"""REC-1 uses synthetic workspaces and isolated per-user state."""

from dataclasses import FrozenInstanceError, asdict
import json
import os
import shutil
from uuid import uuid4

import pytest

from cerebro.core import profiles
from cerebro.recovery_storage import (
    GenerationManifest, PendingOperation, RecoveryStorage, RecoveryStorageError,
)


@pytest.fixture
def storage(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    return RecoveryStorage()


@pytest.fixture
def source(tmp_path):
    source = tmp_path / "workspace"
    source.mkdir(mode=0o700)
    profiles.register_profile(source)
    return source


def test_catalog_survives_source_deletion(storage, source):
    original = (source / ".cerebro/profile.json").read_bytes()
    identity = storage.register(source)
    assert storage.register(source) == identity
    assert (source / ".cerebro/profile.json").read_bytes() == original
    shutil.rmtree(source)  # Disposable test data only.
    assert storage.catalog()[0]["workspace_id"] == identity
    with storage.workspace(identity) as workspace:
        assert workspace.entry["workspace_path"] == str(source)
        assert workspace.pending() is None
        pending = PendingOperation(identity, str(uuid4()), str(uuid4()), "mutation")
        workspace.begin(pending)
    with storage.workspace(identity) as workspace:
        assert workspace.pending() == pending
        with pytest.raises(RecoveryStorageError, match="already exists"):
            workspace.begin(pending)
    for path in (storage.root, *storage.root.rglob("*")):
        assert path.stat().st_mode & 0o777 == (0o700 if path.is_dir() else 0o600)


def test_unknown_uuid_does_not_create_storage(storage):
    with pytest.raises(FileNotFoundError):
        with storage.workspace(str(uuid4())):
            pass
    assert not storage.root.exists()


@pytest.mark.parametrize("value", ["../escape", "", "A" * 36, str(uuid4()).upper()])
def test_invalid_uuid(storage, value):
    with pytest.raises(ValueError):
        with storage.workspace(value):
            pass
    assert not storage.root.exists()


def test_overlap_rejected_before_writes(storage, tmp_path):
    with pytest.raises(RecoveryStorageError, match="overlap"):
        storage.register(tmp_path)
    assert not storage.root.exists()


def test_symlink_state_rejected(tmp_path, monkeypatch):
    target = tmp_path / "target"
    target.mkdir()
    alias = tmp_path / "alias"
    alias.symlink_to(target, target_is_directory=True)
    monkeypatch.setenv("XDG_STATE_HOME", str(alias))
    with pytest.raises(profiles.ProfileError):
        RecoveryStorage()
    assert list(target.iterdir()) == []


def test_unsafe_existing_root_is_not_chmodded(storage, source):
    storage.root.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    storage.root.mkdir(parents=True, mode=0o700)
    storage.root.chmod(0o755)
    with pytest.raises(profiles.ProfileError):
        storage.register(source)
    assert storage.root.stat().st_mode & 0o777 == 0o755
    assert list(storage.root.iterdir()) == []


def test_format_and_catalog_fail_closed(storage, source):
    identity = storage.register(source)
    path = storage.root / "format.json"
    path.write_text('{"format_version": 2, "uid": %d}' % os.getuid())
    with pytest.raises(RecoveryStorageError, match="format"):
        with storage.workspace(identity):
            pass


@pytest.mark.parametrize("attack", ["symlink", "hardlink", "public", "corrupt", "foreign_uuid"])
def test_pending_attacks(storage, source, tmp_path, attack):
    identity = storage.register(source)
    pending = PendingOperation(identity, str(uuid4()), str(uuid4()), "snapshot")
    path = storage.root / identity / "pending.json"
    if attack in ("symlink", "hardlink"):
        target = tmp_path / "target.json"
        target.write_text(json.dumps(asdict(pending)))
        target.chmod(0o600)
        if attack == "symlink":
            path.symlink_to(target)
        else:
            os.link(target, path)
    else:
        record = asdict(pending)
        if attack == "foreign_uuid":
            record["workspace_id"] = str(uuid4())
        path.write_text("{" if attack == "corrupt" else json.dumps(record))
        path.chmod(0o644 if attack == "public" else 0o600)
    before = path.lstat()
    with storage.workspace(identity) as workspace:
        with pytest.raises((ValueError, OSError, profiles.ProfileError)):
            workspace.begin(pending)
    assert path.lstat() == before


def test_lock_order_and_nested_lock_rejected(storage, source):
    identity = storage.register(source)
    with storage.workspace(identity):
        with pytest.raises(RecoveryStorageError, match="order"):
            with storage.workspace(identity):
                pass
    with profiles._workspace_directory(source):
        with pytest.raises(RecoveryStorageError):
            storage.register(source)
        with pytest.raises(RecoveryStorageError):
            with storage.workspace(identity):
                pass
    with storage.workspace(identity):
        with profiles._workspace_directory(source):
            pass


def test_process_lock_contention_and_release(storage, source):
    import subprocess
    import sys

    identity = storage.register(source)
    script = """
import sys
from cerebro.recovery_storage import RecoveryStorage, RecoveryStorageError
try:
    with RecoveryStorage().workspace(sys.argv[1]):
        pass
except RecoveryStorageError:
    sys.exit(23)
"""
    with storage.workspace(identity):
        result = subprocess.run([sys.executable, "-c", script, identity], check=False)
        assert result.returncode == 23
    assert subprocess.run([sys.executable, "-c", script, identity], check=False).returncode == 0


def test_manifest_is_immutable_and_strict(source):
    manifest = GenerationManifest(str(uuid4()), str(uuid4()), str(source), "a" * 64, 123)
    assert GenerationManifest(**json.loads(json.dumps(asdict(manifest)))) == manifest
    with pytest.raises(FrozenInstanceError):
        manifest.archive_size = 4
    for change in ({"archive_size": True}, {"format_version": True}, {"archive": "../payload"},
                   {"archive_sha256": "bad"}, {"parent_generation": manifest.generation_id}):
        with pytest.raises(RecoveryStorageError):
            GenerationManifest(**(asdict(manifest) | change))


def test_pending_contract_rejects_unknown_versions_and_phases():
    record = dict(workspace_id=str(uuid4()), operation_id=str(uuid4()), generation_id=str(uuid4()), kind="mutation")
    for change in ({"phase": "acknowledged"}, {"format_version": 2}, {"kind": "unknown"}):
        with pytest.raises(RecoveryStorageError):
            PendingOperation(**(record | change))


@pytest.mark.parametrize("name", ["format.json", "catalog.json", "pending.json"])
def test_null_metadata_is_preserved(storage, source, name):
    identity = storage.register(source)
    path = (storage.root if name == "format.json" else storage.root / identity) / name
    path.write_text("null\n")
    path.chmod(0o600)
    with pytest.raises(RecoveryStorageError):
        if name == "pending.json":
            with storage.workspace(identity) as workspace:
                workspace.begin(PendingOperation(identity, str(uuid4()), str(uuid4()), "mutation"))
        else:
            storage.register(source)
    assert path.read_bytes() == b"null\n"


def test_context_cannot_escape_its_lock(storage, source):
    identity = storage.register(source)
    with storage.workspace(identity) as workspace:
        with pytest.raises(TypeError):
            workspace.entry["workspace_id"] = str(uuid4())
    with pytest.raises(RecoveryStorageError):
        workspace.pending()


def test_physical_overlap_check_precedes_storage_writes(storage, source, monkeypatch):
    from cerebro import workspace_recovery
    check = workspace_recovery._check_external_destination

    def alias(source_fd, destination, mount_id):
        # Simulate a destination aliasing the source inode, without mount privileges.
        check(source_fd, os.fstat(source_fd), mount_id)

    monkeypatch.setattr(workspace_recovery, "_check_external_destination", alias)
    with pytest.raises(workspace_recovery.RecoveryError, match="aliases"):
        storage.register(source)
    assert not storage.root.exists()


def test_uuid_binding_collision_is_preserved(storage, source, tmp_path):
    identity = storage.register(source)
    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    profiles.register_profile(other)
    path = other / ".cerebro/profile.json"
    record = json.loads(path.read_text())
    record["profile_id"] = identity
    path.write_text(json.dumps(record))
    with pytest.raises(RecoveryStorageError, match="another workspace"):
        storage.register(other)
    assert storage.catalog()[0]["workspace_path"] == str(source)


def test_pending_file_sync_failure_is_not_acknowledged(storage, source, monkeypatch):
    identity = storage.register(source)
    pending = PendingOperation(identity, str(uuid4()), str(uuid4()), "mutation")

    def failed(fd):
        raise OSError("synthetic fsync failure")

    with storage.workspace(identity) as workspace:
        with monkeypatch.context() as patch:
            patch.setattr(os, "fsync", failed)
            with pytest.raises(OSError, match="fsync failure"):
                workspace.begin(pending)
        assert workspace.pending() is None


def test_killed_process_releases_uuid_lock(storage, source):
    import subprocess
    import sys

    identity = storage.register(source)
    script = """
import sys
from cerebro.recovery_storage import RecoveryStorage
with RecoveryStorage().workspace(sys.argv[1]):
    print('locked', flush=True)
    sys.stdin.read()
"""
    with subprocess.Popen([sys.executable, "-c", script, identity], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, text=True) as child:
        try:
            assert child.stdout.readline() == "locked\n"
            child.kill()
            child.wait(timeout=5)
            with storage.workspace(identity):
                pass
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=5)


def test_register_rejects_boolean_catalog_version(storage, source):
    identity = storage.register(source)
    path = storage.root / identity / "catalog.json"
    record = json.loads(path.read_text())
    record["format_version"] = True
    path.write_text(json.dumps(record))
    before = path.read_bytes()
    with pytest.raises(RecoveryStorageError, match="catalog"):
        storage.register(source)
    assert path.read_bytes() == before


@pytest.fixture(autouse=True)
def explicit_recovery_layer():
    """Exercise explicit REC-1/2 contracts independently of automatic REC-3 hooks."""
    from cerebro.mutation import recovery_internal
    with recovery_internal():
        yield
