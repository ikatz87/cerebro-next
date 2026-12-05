"""Recovery uses disposable registered workspaces and never edits their source data."""

import errno
import fcntl
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import sqlite3
import stat
import subprocess
import sys
import tarfile

import pytest
from typer.testing import CliRunner

from cerebro import workspace_recovery as recovery
from cerebro.core import profiles
from cerebro.core.main_router import app
from cerebro.core.modules import install_module
from cerebro.core.profiles import register_profile
from cerebro.modules.bills import payments, service
from cerebro.modules import contacts


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    root = tmp_path / "workspace"
    root.mkdir(mode=0o750)
    register_profile(root)
    return root


def _cli(root, *args):
    result = CliRunner().invoke(app, [args[0], "-d", str(root), *args[1:]])
    assert result.exit_code == 0, (args, result.output, result.exception)
    return json.loads(result.stdout)


def _snapshot(root):
    return {
        str(path.relative_to(root)): (stat.S_IMODE(path.stat().st_mode), path.read_bytes() if path.is_file() else None)
        for path in (root, *root.rglob("*"))
    }


def test_restore_complete_workspace_at_isolated_original_path(workspace):
    for name in ("contacts", "learning", "bills"):
        install_module(workspace, name)
    _cli(workspace, "contacts", "create", "--name", "Marko")
    _cli(workspace, "contacts", "create", "--name", "Petar")
    concept = _cli(workspace, "learning", "concepts", "create", "Recovery")["data"]
    relation = _cli(workspace, "graph", "relate", "create", "--from", "contacts:person:1",
                    "--to", "contacts:person:2", "--type", "KNOWS")["data"]
    bill = service.create_bill(workspace, "Rent", amount="100", currency="EUR", amount_kind="confirmed")
    active = payments.add_payment(workspace, bill["id"], amount="10", payment_date="2026-01-10", note="legacy")
    retired = payments.add_payment(workspace, bill["id"], amount="20", payment_date="2026-01-11",
                                   idempotency_key="retained-key")
    payments.change_payment_lifecycle(workspace, retired["id"], deleted=True)
    history = payments.list_payments(workspace, bill["id"], status="all")
    notes = workspace / "folder" / "č.txt"
    notes.parent.mkdir(mode=0o750)
    notes.write_text("Workspace-local file\n", encoding="utf-8")
    notes.chmod(0o640)
    saved = _snapshot(workspace)
    profile_path = workspace / ".cerebro/profile.json"
    os.utime(profile_path, ns=(1_000_000_000, profile_path.stat().st_mtime_ns))
    profile_stat = profile_path.stat()
    output = workspace.parent / "backup"
    result = recovery.backup(workspace, output, offline=True)
    assert profile_path.stat().st_atime_ns == profile_stat.st_atime_ns
    assert saved == _snapshot(workspace)
    archive_digest = sha256((output / recovery.ARCHIVE).read_bytes()).hexdigest()
    assert result["sha256"] == archive_digest
    assert (output / recovery.CHECKSUM).read_text() == f"{archive_digest}  workspace.tar\n"
    assert stat.S_IMODE(output.stat().st_mode) == 0o700
    assert all(stat.S_IMODE(path.stat().st_mode) == 0o600 for path in output.iterdir())

    workspace.rename(workspace.with_name("original-test-copy"))
    restored = recovery.restore(workspace, output, offline=True)
    assert restored["original"] is None and restored["sha256"] == archive_digest
    assert _snapshot(workspace) == saved
    assert payments.list_payments(workspace, bill["id"], status="all") == history
    by_id = {row["id"]: row for row in history["items"]}
    assert active["id"] in by_id
    assert by_id[retired["id"]]["idempotency_key"] == "retained-key" and by_id[retired["id"]]["deleted_at"]
    assert _cli(workspace, "contacts", "list")["contacts"][0]["name"] == "Marko"
    assert _cli(workspace, "learning", "concepts", "show", concept["id"])["data"]["id"] == concept["id"]
    assert _cli(workspace, "graph", "relations", "get", relation["relationship_uid"])["data"] == relation


def test_schema8_recovery_preserves_data_graph_and_explicit_migration(workspace):
    install_module(workspace, "contacts")
    _cli(workspace, "contacts", "create", "--name", "Čedomir", "--notes", "Historical backup\nUnicode č")
    _cli(workspace, "contacts", "create", "--name", "Ana")
    edge = _cli(workspace, "graph", "relate", "create", "--from", "contacts:contact:1",
                "--to", "contacts:contact:2", "--type", "KNOWS")["data"]
    database = workspace / ".cerebro/contacts/contacts.sqlite3"
    # Disposable historical fixture: v8 differs only by the absence of the v9 ledger.
    with sqlite3.connect(database) as db:
        db.execute("DROP TABLE operation_requests")
        db.execute("UPDATE profile SET schema_version=8")
        db.row_factory = sqlite3.Row
        contacts._validate_profile(db, workspace, contacts.SCHEMA_V8, 8)
        rows = db.execute("SELECT * FROM contacts ORDER BY id").fetchall()
        records = [tuple(row) for row in rows]
    saved = _snapshot(workspace)
    output = workspace.parent / "schema8-backup"
    recovery.backup(workspace, output, offline=True)
    assert _snapshot(workspace) == saved
    (workspace / "later.txt").write_text("Retain the replaced workspace", encoding="utf-8")
    previous = _snapshot(workspace)
    restored = recovery.restore(workspace, output, offline=True, replace=True)
    assert _snapshot(Path(restored["original"])) == previous
    assert _snapshot(workspace) == saved
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT schema_version FROM profile").fetchone() == (8,)
    # Recovery is byte preserving; only an authorized application operation migrates.
    install_module(workspace, "contacts")
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT schema_version FROM profile").fetchone() == (9,)
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert db.execute("SELECT * FROM contacts ORDER BY id").fetchall() == records
    assert list(database.parent.glob("contacts-before-v9-*.sqlite3"))
    assert _cli(workspace, "graph", "relations", "get", edge["relationship_uid"])["data"] == edge


@pytest.mark.parametrize("version", [8, 10])
def test_recovery_rejects_mislabeled_or_future_contacts_schema(workspace, version):
    install_module(workspace, "contacts")
    database = workspace / ".cerebro/contacts/contacts.sqlite3"
    with sqlite3.connect(database) as db:
        db.execute("UPDATE profile SET schema_version=?", (version,))
    before = _snapshot(workspace)
    output = workspace.parent / "invalid-backup"
    with pytest.raises(profiles.ProfileError if version == 8 else recovery.RecoveryError):
        recovery.backup(workspace, output, offline=True)
    assert _snapshot(workspace) == before
    assert not output.exists()


@pytest.mark.parametrize("target", [".", ".cerebro/modules"])
def test_cli_reports_workspace_contention_without_installing(workspace, monkeypatch, target):
    install_module(workspace, "contacts")
    before = _snapshot(workspace)
    monkeypatch.setattr(profiles, "_WORKSPACE_LOCK_TIMEOUT", 0.05)
    with recovery._open_dir(workspace / target) as fd:
        fcntl.flock(fd, fcntl.LOCK_EX)
        attempt = CliRunner().invoke(app, ["modules", "install", "bills", "-d", str(workspace), "--yes"])
        assert attempt.exit_code == 1, attempt.output
        error = json.loads(attempt.stderr)
        assert error["code"] == "workspace_busy"
        assert "retry" in error["message"]
        assert _snapshot(workspace) == before

    result = CliRunner().invoke(app, ["modules", "install", "bills", "-d", str(workspace), "--yes"])
    assert result.exit_code == 0, result.output


def test_operator_confirmation_and_lock(workspace):
    output = workspace.parent / "backup"
    with pytest.raises(recovery.RecoveryError, match="--offline"):
        recovery.backup(workspace, output)
    with recovery._open_dir(workspace) as fd:
        fcntl.flock(fd, fcntl.LOCK_EX)
        with pytest.raises(recovery.RecoveryError, match="busy"):
            recovery.backup(workspace, output, offline=True)
    assert not output.exists()

    recovery.backup(workspace, output, offline=True)
    later = workspace / "after-backup.txt"
    later.write_text("retain me", encoding="utf-8")
    original = _snapshot(workspace)
    with pytest.raises(recovery.RecoveryError, match="--replace"):
        recovery.restore(workspace, output, offline=True)
    assert _snapshot(workspace) == original
    result = recovery.restore(workspace, output, offline=True, replace=True)
    assert not later.exists()
    assert _snapshot(Path(result["original"])) == original
    with pytest.raises(recovery.RecoveryError, match="outside"):
        recovery.backup(workspace, workspace / "nested", offline=True)


def test_backup_bound_to_original_path_and_profile(workspace):
    output = workspace.parent / "backup"
    read_only = workspace / "read-only"
    read_only.mkdir(mode=0o700)
    (read_only / "note.txt").write_text("readable", encoding="utf-8")
    read_only.chmod(0o500)
    recovery.backup(workspace, output, offline=True)
    elsewhere = workspace.with_name("elsewhere")
    with pytest.raises(recovery.profiles.ProfileError, match="different workspace"):
        recovery.restore(elsewhere, output, offline=True)
    assert not elsewhere.exists()
    assert not list(workspace.parent.glob(".cerebro-restore-*"))
    workspace.rename(elsewhere)
    workspace.mkdir(mode=0o700)
    register_profile(workspace)
    before = _snapshot(workspace)
    with pytest.raises(recovery.RecoveryError, match="different profile identities"):
        recovery.restore(workspace, output, offline=True, replace=True)
    assert _snapshot(workspace) == before


def test_backup_destination_cannot_be_a_mount_alias_of_source_content(workspace):
    nested = workspace / "data"
    nested.mkdir()
    with recovery._open_dir(workspace, noatime=True) as fd:
        with pytest.raises(recovery.RecoveryError, match="aliases"):
            recovery._check_external_destination(fd, nested.stat(), recovery._mount_id(fd))


def test_damage_and_forged_archive_paths_leave_existing_workspace_unchanged(workspace):
    output = workspace.parent / "backup"
    recovery.backup(workspace, output, offline=True)
    archive_path = output / recovery.ARCHIVE
    before = _snapshot(workspace)
    archive_path.write_bytes(archive_path.read_bytes()[:-6])
    profile_path = workspace / ".cerebro/profile.json"
    os.utime(profile_path, ns=(1_000_000_000, profile_path.stat().st_mtime_ns))
    profile_stat = profile_path.stat()
    with pytest.raises(recovery.RecoveryError, match="checksum"):
        recovery.restore(workspace, output, offline=True, replace=True)
    assert profile_path.stat().st_atime_ns == profile_stat.st_atime_ns
    with tarfile.open(archive_path, "w") as archive:
        entry = tarfile.TarInfo("workspace/../../outside.txt")
        entry.size = 7
        archive.addfile(entry, io.BytesIO(b"outside"))
    digest = sha256(archive_path.read_bytes()).hexdigest()
    (output / recovery.CHECKSUM).write_text(f"{digest}  workspace.tar\n", encoding="ascii")
    with pytest.raises(recovery.RecoveryError, match="Unsafe"):
        recovery.restore(workspace, output, offline=True, replace=True)
    assert not (workspace.parent / "outside.txt").exists()
    assert _snapshot(workspace) == before


@pytest.mark.parametrize("kind", ["symlink", "hardlink", "fifo"])
def test_backup_refuses_unsafe_file_types(workspace, kind):
    external = workspace.parent / "external"
    external.write_text("local secret", encoding="utf-8")
    entry = workspace / "external"
    if kind == "symlink":
        entry.symlink_to(external)
    elif kind == "hardlink":
        os.link(external, entry)
    else:
        os.mkfifo(entry)
    output = workspace.parent / "backup"
    with pytest.raises(recovery.RecoveryError, match="Unsupported workspace entry"):
        recovery.backup(workspace, output, offline=True)
    assert not output.exists()


def test_backup_rejects_wal_without_touching_source(workspace):
    install_module(workspace, "bills")
    db_path = workspace / ".cerebro/bills/bills.sqlite3"
    with sqlite3.connect(db_path) as db:
        assert db.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
    db.close()
    assert not db_path.with_name(db_path.name + "-wal").exists()
    output = workspace.parent / "backup"
    before = _snapshot(workspace)
    with pytest.raises(recovery.RecoveryError, match="DELETE-journal"):
        recovery.backup(workspace, output, offline=True)
    assert _snapshot(workspace) == before
    sidecar = db_path.with_name(db_path.name + "-wal")
    sidecar.write_bytes(b"simulated retained WAL")
    with pytest.raises(recovery.RecoveryError, match="sidecar remains"):
        recovery.backup(workspace, output, offline=True)
    assert sidecar.read_bytes() == b"simulated retained WAL"
    assert not output.exists()


def test_backup_rejects_missing_installed_database(workspace):
    install_module(workspace, "bills")
    database = workspace / ".cerebro/bills/bills.sqlite3"
    database.rename(workspace.parent / "preserved.sqlite3")
    with pytest.raises(recovery.RecoveryError, match="Installed database is missing: bills"):
        recovery.backup(workspace, workspace.parent / "backup", offline=True)


def test_backup_rejects_financial_corruption(workspace):
    install_module(workspace, "bills")
    bill = service.create_bill(workspace, "Rent", amount="100", currency="EUR", amount_kind="confirmed")
    payments.add_payment(workspace, bill["id"], amount="90", payment_date="2026-01-10")
    database = workspace / ".cerebro/bills/bills.sqlite3"
    with sqlite3.connect(database) as db:
        db.execute("UPDATE bills SET amount=?", (500_000,))
    db.close()
    with pytest.raises(recovery.RecoveryError, match="FIN-004"):
        recovery.backup(workspace, workspace.parent / "backup", offline=True)


def test_backup_rejects_world_writable_parent(workspace):
    shared = workspace.parent / "shared"
    shared.mkdir()
    shared.chmod(0o777)
    with pytest.raises(recovery.profiles.ProfileError) as failure:
        recovery.backup(workspace, shared / "backup", offline=True)
    assert failure.value.code == "unsafe_permissions"


def test_backup_rejects_invalid_installed_skills_directory(workspace):
    install_module(workspace, "bills")
    (workspace / "skills").write_text("Blocks the configured skills directory", encoding="utf-8")
    with pytest.raises(recovery.RecoveryError, match="Skills path components must be directories"):
        recovery.backup(workspace, workspace.parent / "backup", offline=True)


def test_moved_backup_parent_cannot_redirect_publication(workspace, monkeypatch):
    output_parent = workspace.parent / "destination"
    output_parent.mkdir(mode=0o700)
    moved_parent = workspace.parent / "moved-destination"
    validate = recovery._validate_workspace

    def move_parent(*args):
        output_parent.rename(moved_parent)
        output_parent.mkdir(mode=0o700)
        return validate(*args)

    monkeypatch.setattr(recovery, "_validate_workspace", move_parent)
    with pytest.raises(recovery.RecoveryError, match="path changed"):
        recovery.backup(workspace, output_parent / "backup", offline=True)
    assert not list(output_parent.iterdir()) and not list(moved_parent.iterdir())


@pytest.mark.parametrize("error", [OSError(errno.ENOSPC, "Simulated disk full"), KeyboardInterrupt()])
def test_failed_capture_never_publishes_backup(workspace, monkeypatch, error):
    before_entries = set(workspace.parent.iterdir())
    output = workspace.parent / "backup"

    def fail(*args):
        raise error

    monkeypatch.setattr(recovery, "_capture", fail)
    with pytest.raises(type(error)):
        recovery.backup(workspace, output, offline=True)
    assert set(workspace.parent.iterdir()) == before_entries


def test_interruption_between_renames_preserves_original_for_recovery(workspace):
    output = workspace.parent / "backup"
    recovery.backup(workspace, output, offline=True)
    note = workspace / "later.txt"
    note.write_text("precious recent data", encoding="utf-8")
    before = _snapshot(workspace)
    interruption = """
import os
from pathlib import Path
import sys
from cerebro import workspace_recovery as recovery

rename = recovery._rename_new

def exit_after_move(source, destination):
    rename(source, destination)
    if destination.name == 'original':
        os._exit(73)

recovery._rename_new = exit_after_move
recovery.restore(Path(sys.argv[1]), Path(sys.argv[2]), offline=True, replace=True)
"""
    result = subprocess.run([sys.executable, "-c", interruption, str(workspace), str(output)], timeout=20)
    assert result.returncode == 73
    assert not workspace.exists()
    stage, = workspace.parent.glob(".cerebro-restore-*")
    original = stage / "original"
    assert _snapshot(original) == before
    original.rename(workspace)
    assert _snapshot(workspace) == before
    assert (stage / recovery.ARCHIVE_ROOT / ".cerebro/profile.json").exists()
