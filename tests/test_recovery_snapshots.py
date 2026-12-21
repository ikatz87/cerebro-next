"""Consistent generations over synthetic workspaces and injected failures."""

from dataclasses import asdict
import errno
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from uuid import uuid4

import pytest

from cerebro import recovery_snapshots as recovery
from cerebro import workspace_recovery as backup
from cerebro.core import modules, profiles
from cerebro.core.graph.relationships import create_relationship
from cerebro.recovery_storage import PendingOperation, RecoveryStorage, RecoveryStorageError
from cerebro.recovery_validation import database_paths
from cerebro.modules import contacts
from cerebro.modules.notes import service as notes


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    root = tmp_path / "workspace"
    root.mkdir(mode=0o700)
    profiles.register_profile(root)
    modules.install_module(root, "notes")
    return root


def source_bytes(root):
    return {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def extract(result, target):
    target.mkdir(mode=0o700)
    return backup._stage_backup(Path(result["path"]), target)[0]


def test_all_modules_disabled_data_relationships_and_source_preservation(workspace, tmp_path):
    registered_modules = tuple(modules._registrations())
    expected_databases = {*registered_modules, "graph"}
    expected_paths = {Path(".cerebro") / name / f"{name}.sqlite3" for name in registered_modules}
    expected_paths.add(Path(".cerebro/graph.sqlite3"))
    for name in registered_modules:
        modules.install_module(workspace, name)
    note = notes.create_note(workspace, title="Retained", content="Сачувано")
    from cerebro.modules.assets import service as assets, groups
    from cerebro.modules.bills import service as bills
    from cerebro.modules.calendar import service as calendar
    from cerebro.modules.companies import service as companies
    from cerebro.modules.learning.concepts import create_concept
    from cerebro.modules.links import service as links
    from cerebro.modules.projects import service as projects
    from cerebro.modules.shopping import service as shopping
    from cerebro.modules.tasks import service as tasks
    from cerebro.modules.timeline import service as timeline

    groups.create_group(workspace, "Office")
    assets.create_type(workspace, "Device")
    assets.create_asset(workspace, "Laptop", "Device", group="Office")
    bills.create_bill(workspace, "Rent", amount="100", currency="EUR", amount_kind="confirmed")
    calendar.create_event(workspace, title="Meeting", start_at="2026-12-04T12:00:00Z",
                          end_at="2026-12-04T13:00:00Z")
    companies.create_company(workspace, name="Synthetic company")
    create_concept(workspace, "Recovery")
    links.create_link(workspace, url="https://example.test/", title="Example")
    projects.create_project(workspace, name="Recovery test")
    shopping.create_list(workspace, name="Groceries")
    shopping.add_item(workspace, "Groceries", name="Coffee")
    tasks.create_task(workspace, title="Verify recovery")
    timeline.create(workspace, kind="timeline", title="Recovery history")
    contacts.create_contact(workspace, "Person")
    with sqlite3.connect(workspace / ".cerebro/graph.sqlite3") as db:
        nodes = dict(db.execute("SELECT owner_module,node_id FROM graph_nodes"))
    relationship = create_relationship(workspace, nodes["contacts"], nodes["notes"], "RELATED_TO")
    for name in registered_modules:
        modules.set_module_enabled(workspace, name, False)
    before = source_bytes(workspace)
    result = recovery.snapshot(workspace)
    assert result["state"] == "synchronized"
    assert source_bytes(workspace) == before
    restored = extract(result, tmp_path / "verification")
    assert {path.relative_to(restored) for path in restored.rglob("*.sqlite3")} == expected_paths
    for name, path in database_paths(restored).items():
        assert path.exists(), name
        with sqlite3.connect(path) as copied, sqlite3.connect(database_paths(workspace)[name]) as original:
            assert list(copied.iterdump()) == list(original.iterdump()), name
    with sqlite3.connect(restored / ".cerebro/notes/notes.sqlite3") as db:
        assert db.execute("SELECT id,content FROM notes").fetchone() == (note["id"], "Сачувано")
    with sqlite3.connect(restored / ".cerebro/graph.sqlite3") as db:
        assert db.execute("SELECT relationship_uid FROM graph_relationships").fetchone()[0] == relationship["relationship_uid"]
    generation = recovery.generations(result["workspace_id"])["valid"][0]
    assert generation["state"]["modules"]["notes"]["disabled"]
    assert set(generation["state"]["databases"]) == expected_databases


def test_pending_outbox_preserved_without_synchronizing(workspace, tmp_path, monkeypatch):
    def fail(*args, **kwargs):
        raise profiles.ProfileError("Injected Graph failure", "injected")

    with monkeypatch.context() as patch:
        patch.setattr("cerebro.modules.notes.service.Graph.sync", fail)
        # The module may report a committed domain mutation before failed delivery.
        try:
            notes.create_note(workspace, title="Pending", content="Durable domain")
        except backup.ModuleError:
            pass
    path = workspace / ".cerebro/notes/notes.sqlite3"
    with sqlite3.connect(path) as db:
        original = db.execute("SELECT * FROM graph_outbox").fetchall()
    assert original
    result = recovery.snapshot(workspace)
    assert result["state"] == "recoverable_pending"
    staged = extract(result, tmp_path / "verification")
    with sqlite3.connect(staged / ".cerebro/notes/notes.sqlite3") as db:
        assert db.execute("SELECT * FROM graph_outbox").fetchall() == original
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT * FROM graph_outbox").fetchall() == original


def test_missing_module_database_is_recoverable_incomplete(workspace):
    (workspace / ".cerebro/notes/notes.sqlite3").unlink()
    result = recovery.snapshot(workspace)
    assert result["state"] == "recoverable_incomplete"


def test_discovery_without_source_or_latest_and_never_overwrite(workspace):
    first = recovery.snapshot(workspace)
    second = recovery.snapshot(workspace)
    (Path(second["path"]).parent.parent / "latest.json").write_text("invalid pointer")
    with pytest.raises(FileExistsError):
        recovery.snapshot(workspace, generation_id=first["generation_id"])
    workspace.rename(workspace.with_name("preserved-source"))
    report = recovery.generations(first["workspace_id"])
    assert len(report["valid"]) == 2 and not report["invalid"]


def test_restore_latest_valid_then_explicit_generation_preserves_identity(workspace):
    note = notes.create_note(workspace, title="Saved", content="Original")
    older = recovery.snapshot(workspace)
    (workspace / "latest.txt").write_text("Saved later")
    latest = recovery.snapshot(workspace)
    corrupt = recovery.snapshot(workspace)
    (Path(corrupt["path"]) / backup.ARCHIVE).write_bytes(b"damaged")
    with sqlite3.connect(workspace / ".cerebro/graph.sqlite3") as db:
        graph = db.execute("SELECT node_id, entity_uid FROM graph_nodes").fetchall()
    workspace.rename(workspace.with_name("lost-source"))
    identity = latest["workspace_id"]
    assert recovery.generations(identity)["invalid"][0]["generation_id"] == corrupt["generation_id"]
    with pytest.raises(RecoveryStorageError, match="--yes"):
        recovery.restore(identity, offline=True)
    with pytest.raises(backup.RecoveryError, match="--offline"):
        recovery.restore(identity, yes=True)
    with pytest.raises(RecoveryStorageError, match="checksum"):
        recovery.restore(identity, generation_id=corrupt["generation_id"], yes=True, offline=True)
    assert not workspace.exists()
    current = recovery.restore(identity, yes=True, offline=True)
    assert current["generation_id"] == latest["generation_id"]
    assert profiles.require_registration(workspace)["profile_id"] == identity
    with sqlite3.connect(workspace / ".cerebro/notes/notes.sqlite3") as db:
        assert db.execute("SELECT id FROM notes").fetchone() == (note["id"],)
    with sqlite3.connect(workspace / ".cerebro/graph.sqlite3") as db:
        assert db.execute("SELECT node_id, entity_uid FROM graph_nodes").fetchall() == graph
    assert graph and (workspace / "latest.txt").read_text() == "Saved later"
    (workspace / "newer.txt").write_text("Preserve this edit too")
    expected = source_bytes(workspace)
    with pytest.raises(backup.RecoveryError, match="--replace"):
        recovery.restore(identity, generation_id=older["generation_id"], yes=True, offline=True)
    restored = recovery.restore(identity, generation_id=older["generation_id"],
                                yes=True, offline=True, replace=True)
    assert not (workspace / "latest.txt").exists()
    with sqlite3.connect(workspace / ".cerebro/graph.sqlite3") as db:
        assert db.execute("SELECT node_id, entity_uid FROM graph_nodes").fetchall() == graph
    assert source_bytes(Path(restored["original"])) == expected


@pytest.mark.parametrize("after_exchange", [False, True])
def test_replacement_survives_process_exit(workspace, after_exchange):
    (workspace / "version").write_text("saved")
    saved = recovery.snapshot(workspace)
    identity = saved["workspace_id"]
    (workspace / "version").write_text("current")
    interruption = """
import os
import sys
from cerebro import recovery_snapshots as recovery
from cerebro import workspace_recovery as backup

rename = backup._rename

def interrupt(source, destination, flags):
    if flags != 2:
        return rename(source, destination, flags)
    if sys.argv[2] == 'True':
        rename(source, destination, flags)
    os._exit(73)

backup._rename = interrupt
recovery.restore(sys.argv[1], generation_id=sys.argv[3], offline=True, replace=True, yes=True)
"""
    result = subprocess.run([sys.executable, "-c", interruption, identity, str(after_exchange),
                             saved["generation_id"]], timeout=20)
    assert result.returncode == 73
    stage, = workspace.parent.glob(".cerebro-restore-*")
    assert (workspace / "version").read_text() == ("saved" if after_exchange else "current")
    assert (stage / "original/version").read_text() == ("current" if after_exchange else "saved")
    recovery.restore(identity, generation_id=saved["generation_id"], offline=True, replace=True, yes=True)
    assert (workspace / "version").read_text() == "saved"


def test_revoked_mcp_binding_survives_restore(workspace, tmp_path, monkeypatch):
    from cerebro.integrations import mcp_bindings as bindings

    prefix = tmp_path / "installation"
    prefix.mkdir(mode=0o700)
    receipt = prefix / "next-installation.json"
    receipt.write_text(json.dumps({"prefix": str(prefix)}))
    receipt.chmod(0o600)
    binding = bindings.authorize(prefix, workspace, "test-client", ["notes"])
    enabled = recovery.snapshot(workspace)
    bindings.revoke(prefix, binding["id"])
    current = bindings.config_path().read_bytes()
    recovery.restore(enabled["workspace_id"], generation_id=enabled["generation_id"],
                     offline=True, replace=True, yes=True)
    assert bindings.config_path().read_bytes() == current
    with pytest.raises(profiles.ProfileError) as rejected, bindings.validated(prefix, binding["id"]):
        pytest.fail("Revoked binding was accepted")
    assert rejected.value.code == "binding_revoked"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(workspace / "config"))
    with pytest.raises(RecoveryStorageError, match="MCP authorization"):
        recovery.restore(enabled["workspace_id"], offline=True, replace=True, yes=True)


def test_history_deletion_requires_owner_and_respects_pending(workspace):
    saved = recovery.snapshot(workspace)
    identity = saved["workspace_id"]
    storage = RecoveryStorage()
    pending = PendingOperation(identity, str(uuid4()), saved["generation_id"], "mutation")
    with storage.workspace(identity) as catalog:
        catalog.begin(pending)
    with pytest.raises(RecoveryStorageError, match="pending"):
        recovery.delete_history(identity, yes=True)
    workspace.rename(workspace.with_name("preserved-source"))
    recovery.restore(identity, generation_id=saved["generation_id"], offline=True, yes=True)
    with storage.workspace(identity) as catalog:
        assert catalog.pending() is None
    workspace.rename(workspace.with_name("preserved-restore"))
    with pytest.raises(RecoveryStorageError, match="--yes"):
        recovery.delete_history(identity)
    assert Path(saved["path"]).is_dir()
    recovery.delete_history(identity, yes=True)
    recovery.delete_history(identity, yes=True)
    assert not Path(saved["path"]).exists()
    assert recovery.generations(identity) == {"valid": [], "invalid": []}
    assert (workspace.with_name("preserved-restore") / ".cerebro/profile.json").exists()


@pytest.mark.parametrize("failure", ["corrupt_db", "future_schema", "disk_full", "rename", "sync_after_rename"])
def test_failed_snapshot_preserves_last_valid_generation(workspace, monkeypatch, failure):
    first = recovery.snapshot(workspace)
    before = source_bytes(Path(first["path"]))
    path = workspace / ".cerebro/notes/notes.sqlite3"
    if failure == "corrupt_db":
        path.write_bytes(b"broken SQLite")
    elif failure == "future_schema":
        with sqlite3.connect(path) as db:
            db.execute("PRAGMA user_version=999")
    elif failure == "disk_full":
        def full(*args, **kwargs):
            raise OSError(errno.ENOSPC, "Synthetic disk full")
        monkeypatch.setattr(recovery, "_copy_database", full)
    elif failure == "rename":
        def fail(*args, **kwargs):
            raise OSError("Synthetic publication interruption")
        monkeypatch.setattr(backup, "_rename_new", fail)
    else:
        rename = backup._rename_new

        def fail(source, destination):
            rename(source, destination)
            raise OSError("Synthetic interruption before parent fsync")
        monkeypatch.setattr(backup, "_rename_new", fail)
    with pytest.raises((OSError, ValueError, sqlite3.Error, profiles.ProfileError, backup.ModuleError)):
        recovery.snapshot(workspace)
    assert source_bytes(Path(first["path"])) == before
    report = recovery.generations(first["workspace_id"])
    assert first["generation_id"] in {g["manifest"]["generation_id"] for g in report["valid"]}
    pointer = json.loads((Path(first["path"]).parent.parent / "latest.json").read_text())
    assert pointer["generation_id"] == first["generation_id"]


@pytest.mark.parametrize("name", ["workspace.tar", "SHA256SUMS", "manifest.json", "state.json", "metadata.sha256"])
def test_checksum_failure_does_not_hide_previous_generation(workspace, name):
    first = recovery.snapshot(workspace)
    second = recovery.snapshot(workspace)
    (Path(second["path"]) / name).write_bytes(b"corrupt")
    report = recovery.generations(first["workspace_id"])
    assert len(report["valid"]) == len(report["invalid"]) == 1
    assert report["valid"][0]["manifest"]["generation_id"] == first["generation_id"]


def test_unpublished_staging_is_not_discovered(workspace, monkeypatch):
    identity = RecoveryStorage().register(workspace)
    generation = str(uuid4())
    def fail(*args, **kwargs):
        raise OSError("Capture interrupted")
    monkeypatch.setattr(recovery, "_copy_database", fail)
    with pytest.raises(RecoveryStorageError):
        recovery.snapshot(workspace, generation_id=generation)
    assert not recovery.generations(identity)["valid"]
    assert (RecoveryStorage().root / identity / "staging" / generation).is_dir()


def test_central_pending_intent_is_preserved(workspace):
    storage = RecoveryStorage()
    identity = storage.register(workspace)
    pending = PendingOperation(identity, str(uuid4()), str(uuid4()), "mutation")
    with storage.workspace(identity) as catalog:
        catalog.begin(pending)
    result = recovery.snapshot(workspace)
    generation = recovery.generations(identity)["valid"][0]
    assert result["state"] == "recoverable_pending"
    assert generation["state"]["central_pending"] == asdict(pending)


def test_uuid_lock_contention_with_independent_process(workspace):
    storage = RecoveryStorage()
    identity = storage.register(workspace)
    with storage.workspace(identity):
        process = subprocess.run([sys.executable, "-m", "cerebro.recovery_snapshots", "snapshot",
                                  "--workspace", str(workspace)], capture_output=True, text=True, timeout=10)
    assert process.returncode == 1
    assert "busy" in process.stderr


def test_workspace_lock_held_during_every_sqlite_backup(workspace, monkeypatch):
    from cerebro.recovery_storage import _ACTIVE
    copy = recovery._copy_database
    seen = []

    def checked(source, destination):
        assert profiles._ACTIVE_WORKSPACE_LOCKS.get()
        assert len(_ACTIVE.get()) == 1
        seen.append(True)
        copy(source, destination)
    monkeypatch.setattr(recovery, "_copy_database", checked)
    recovery.snapshot(workspace)
    assert len(seen) == 2


def test_unsafe_sidecar_is_rejected_without_source_changes(workspace):
    path = workspace / ".cerebro/notes/notes.sqlite3-wal"
    path.write_bytes(b"retained for investigation")
    before = source_bytes(workspace)
    with pytest.raises(RecoveryStorageError, match="sidecar"):
        recovery.snapshot(workspace)
    assert source_bytes(workspace) == before


def test_pointer_failure_preserves_durably_published_generation(workspace, monkeypatch):
    original = modules._publish_file

    def fail(fd, name, *args, **kwargs):
        if name == "latest.json":
            raise OSError("Synthetic pointer failure")
        return original(fd, name, *args, **kwargs)
    monkeypatch.setattr(modules, "_publish_file", fail)
    result = recovery.snapshot(workspace)
    assert "pointer_error" in result
    assert len(recovery.generations(result["workspace_id"])["valid"]) == 1


def test_destination_directory_fsync_failure_keeps_previous_generation(workspace, monkeypatch):
    import os

    first = recovery.snapshot(workspace)
    sync = os.fsync

    def fail(fd):
        if os.readlink(f"/proc/self/fd/{fd}").endswith("/generations"):
            raise OSError("Synthetic destination parent fsync failure")
        return sync(fd)

    monkeypatch.setattr(os, "fsync", fail)
    with pytest.raises(OSError, match="destination parent"):
        recovery.snapshot(workspace)
    report = recovery.generations(first["workspace_id"])
    assert first["generation_id"] in {item["manifest"]["generation_id"] for item in report["valid"]}
    assert json.loads((Path(first["path"]).parent.parent / "latest.json").read_text())["generation_id"] == first["generation_id"]


def test_concurrent_writer_waits_for_coherent_capture(workspace, tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    original = recovery._copy_database
    started = Event()
    futures = []

    def writer():
        started.set()
        from cerebro.mutation import recovery_internal
        with recovery_internal():
            return notes.create_note(workspace, title="After capture", content="Concurrent writer")

    with ThreadPoolExecutor(max_workers=1) as executor:
        def copy(source, destination):
            if not futures:
                futures.append(executor.submit(writer))
                assert started.wait(timeout=5)
                assert not futures[0].done()
            original(source, destination)
        monkeypatch.setattr(recovery, "_copy_database", copy)
        result = recovery.snapshot(workspace)
        futures[0].result(timeout=10)
    copied = extract(result, tmp_path / "verification")
    with sqlite3.connect(copied / ".cerebro/notes/notes.sqlite3") as db:
        assert db.execute("SELECT count(*) FROM notes").fetchone()[0] == 0
    assert result["state"] == "synchronized"
    with sqlite3.connect(workspace / ".cerebro/notes/notes.sqlite3") as db:
        assert db.execute("SELECT count(*) FROM notes").fetchone()[0] == 1


def test_assets_group_and_shopping_typed_outboxes_preserved(workspace, tmp_path):
    from cerebro.modules.assets.groups import create_group
    from cerebro.modules.shopping import service as shopping

    modules.install_module(workspace, "assets")
    modules.install_module(workspace, "shopping")
    create_group(workspace, "Office")
    shopping.create_list(workspace, name="Groceries")
    shopping.add_item(workspace, "Groceries", name="Coffee")
    with sqlite3.connect(workspace / ".cerebro/assets/assets.sqlite3") as db:
        db.execute("UPDATE asset_groups SET description='Pending description'")
    with sqlite3.connect(workspace / ".cerebro/shopping/shopping.sqlite3") as db:
        db.execute("UPDATE lists SET description='Pending description'")
        db.execute("UPDATE items SET note='Pending note'")
    result = recovery.snapshot(workspace)
    assert result["state"] == "recoverable_pending"
    copied = extract(result, tmp_path / "verification")
    for module, table in (("assets", "group_graph_outbox"), ("shopping", "graph_outbox")):
        relative = f".cerebro/{module}/{module}.sqlite3"
        with sqlite3.connect(workspace / relative) as source, sqlite3.connect(copied / relative) as target:
            assert source.execute(f"SELECT * FROM {table}").fetchall() == target.execute(f"SELECT * FROM {table}").fetchall()
            assert source.execute(f"SELECT count(*) FROM {table}").fetchone()[0] > 0


def test_process_death_after_rename_preserves_previous_generation(workspace):
    first = recovery.snapshot(workspace)
    script = """
import os, sys
from pathlib import Path
from cerebro import recovery_snapshots, workspace_recovery
rename = workspace_recovery._rename_new
def interrupted(source, destination):
    rename(source, destination)
    os._exit(71)
workspace_recovery._rename_new = interrupted
recovery_snapshots.snapshot(Path(sys.argv[1]))
"""
    result = subprocess.run([sys.executable, "-c", script, str(workspace)], capture_output=True, timeout=15)
    assert result.returncode == 71, result.stderr
    report = recovery.generations(first["workspace_id"])
    assert first["generation_id"] in {item["manifest"]["generation_id"] for item in report["valid"]}
    assert json.loads((Path(first["path"]).parent.parent / "latest.json").read_text())["generation_id"] == first["generation_id"]


def test_workspace_inode_replacement_is_rejected(workspace, monkeypatch):
    from contextlib import contextmanager

    original = backup._open_dir
    identity = RecoveryStorage().register(workspace)

    @contextmanager
    def replaced(path, **kwargs):
        if path == workspace and kwargs.get("noatime"):
            workspace.rename(workspace.with_name("preserved-source"))
            workspace.mkdir(mode=0o700)
        with original(path, **kwargs) as fd:
            yield fd

    monkeypatch.setattr(backup, "_open_dir", replaced)
    with pytest.raises(RecoveryStorageError, match="directory changed"):
        recovery.snapshot(workspace)
    assert not recovery.generations(identity)["valid"]


@pytest.fixture(autouse=True)
def explicit_recovery_layer():
    """Exercise explicit REC-1/2 contracts independently of automatic REC-3 hooks."""
    from cerebro.mutation import recovery_internal
    with recovery_internal():
        yield
