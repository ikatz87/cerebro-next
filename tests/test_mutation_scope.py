"""Recovery gates around disposable explicit logical mutation scopes."""

import errno
from pathlib import Path
import subprocess
import sys

import pytest

from cerebro.core import profiles
from cerebro.mutation import (
    before_change, mutation_scope, protect, recovery_internal, reestablish_protection,
)
from cerebro.recovery_storage import RecoveryStorage
from cerebro import recovery_snapshots as recovery


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    root = tmp_path / "workspace"
    root.mkdir(mode=0o700)
    with recovery_internal():
        profiles.register_profile(root)
    return root


def reports(root):
    with recovery_internal():
        identity = profiles.require_registration(root)["profile_id"]
    storage = RecoveryStorage()
    return recovery.generations(identity, storage=storage)["valid"]


def test_read_and_prepared_noop_create_no_mutation_generation(root):
    with mutation_scope(root):
        assert (root / ".cerebro/profile.json").read_bytes()
    assert reports(root) == []
    with mutation_scope(root):
        before_change()
    assert len(reports(root)) == 1  # First baseline only.
    with mutation_scope(root):
        before_change()
    assert len(reports(root)) == 1
    with RecoveryStorage().workspace(profiles.require_registration(root)["profile_id"]) as catalog:
        assert catalog.pending() is None


def test_nested_mutation_publishes_one_generation_and_preserves_identity(root):
    original = (root / ".cerebro/profile.json").read_bytes()
    with mutation_scope(root):
        before_change()
        (root / "a.txt").write_text("first")
        with mutation_scope(root):
            before_change()
            (root / "b.txt").write_text("second")
    assert len(reports(root)) == 2  # baseline + one operation
    assert (root / ".cerebro/profile.json").read_bytes() == original


def test_before_intent_failure_rejects_without_domain_changes(root, monkeypatch):
    from cerebro.recovery_storage import WorkspaceRecovery

    def fail(*args):
        raise OSError(errno.ENOSPC, "Synthetic disk full")

    monkeypatch.setattr(WorkspaceRecovery, "begin", fail)
    with pytest.raises(OSError):
        with mutation_scope(root):
            before_change()
            (root / "unexpected.txt").write_text("should not execute")
    assert not (root / "unexpected.txt").exists()


def test_partial_operation_is_snapshotted_then_original_error_propagates(root):
    with pytest.raises(profiles.ProfileError) as failure:
        with mutation_scope(root):
            before_change()
            (root / "committed.txt").write_text("committed")
            raise RuntimeError("second record failed")
    assert failure.value.code == "mutation_partial_commit"
    assert failure.value.details["recovery_published"] is True
    assert failure.value.details["domain_changes_may_be_committed"] is True
    assert failure.value.details["original_error"] == "second record failed"
    assert isinstance(failure.value.__cause__, RuntimeError)
    assert (root / "committed.txt").read_text() == "committed"
    assert len(reports(root)) == 2


def test_after_commit_publication_failure_blocks_until_explicit_reestablishment(root, monkeypatch):
    with mutation_scope(root):
        before_change()  # baseline
    original = recovery._snapshot_locked

    def fail(*args, **kwargs):
        raise OSError(errno.ENOSPC, "Synthetic disk full after commit")

    monkeypatch.setattr(recovery, "_snapshot_locked", fail)
    with pytest.raises(profiles.ProfileError) as failure:
        with mutation_scope(root):
            before_change()
            (root / "committed.txt").write_text("committed")
    assert failure.value.code == "recovery_publication_failed"
    assert failure.value.details["domain_changes_may_be_committed"] is True
    assert len(reports(root)) == 1
    with pytest.raises(profiles.ProfileError) as blocked:
        with mutation_scope(root):
            before_change()
    assert blocked.value.code == "recovery_pending"
    with mutation_scope(root):  # Genuine reads are still permitted.
        assert (root / "committed.txt").read_text() == "committed"
    monkeypatch.setattr(recovery, "_snapshot_locked", original)
    reestablish_protection(root)
    with mutation_scope(root):
        before_change()
        (root / "next.txt").write_text("next")
    assert len(reports(root)) == 3


def test_protect_accepts_keyword_root_and_rejects_cross_workspace(root, tmp_path):
    @protect
    def operation(root, value):
        before_change()
        (Path(root) / "value").write_text(value)

    operation(root=root, value="done")
    assert len(reports(root)) == 2
    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    with mutation_scope(root):
        with pytest.raises(profiles.ProfileError, match="same workspace"):
            with mutation_scope(other):
                pass


def test_process_exit_after_domain_change_retains_intent_and_baseline(root):
    child = """
import os, sys
from pathlib import Path
from cerebro.mutation import mutation_scope, before_change
root=Path(sys.argv[1])
with mutation_scope(root):
    before_change()
    (root/'committed.txt').write_text('committed')
    os._exit(79)
"""
    result = subprocess.run([sys.executable, "-c", child, str(root)], check=False)
    assert result.returncode == 79
    assert len(reports(root)) == 1
    with pytest.raises(profiles.ProfileError) as failure:
        with mutation_scope(root):
            before_change()
    assert failure.value.code == "recovery_pending"
    reestablish_protection(root)
    assert len(reports(root)) == 2


@pytest.fixture
def notes_root(root):
    from cerebro.core import modules
    with recovery_internal():
        modules.install_module(root, "notes")
    return root


def test_sql_authorizer_rejects_before_write_if_intent_publication_fails(notes_root, monkeypatch):
    from cerebro.mutation_sqlite import connect
    from cerebro.recovery_storage import WorkspaceRecovery

    def fail(*args):
        raise OSError(errno.ENOSPC, "Synthetic intent disk full")

    monkeypatch.setattr(WorkspaceRecovery, "begin", fail)
    path = notes_root / ".cerebro/notes/notes.sqlite3"
    before = path.read_bytes()
    with pytest.raises(OSError, match="intent disk full"):
        with mutation_scope(notes_root):
            with connect(path) as db:
                db.execute("UPDATE notes SET title='unexpected'")
    assert path.read_bytes() == before


def _insert_note(db, identity):
    from uuid import uuid4
    db.execute("INSERT INTO notes(id,title,content,tags,pinned,created_at,updated_at) "
               "VALUES(?, ?, 'Content', '[]', 0, '2026-12-05T00:00:00Z', '2026-12-05T00:00:00Z')",
               (str(uuid4()), identity))


def test_sql_explicit_commit_rollback_and_context_commit_track_durable_changes(notes_root):
    from contextlib import closing
    from cerebro.mutation_sqlite import connect

    path = notes_root / ".cerebro/notes/notes.sqlite3"
    # First write is authorized inside an already active read transaction. The
    # baseline must capture the old committed state without re-entering this DB.
    with mutation_scope(notes_root), closing(connect(path)) as db:
        db.execute("BEGIN")
        assert db.execute("SELECT count(*) FROM notes").fetchone()[0] == 0
        _insert_note(db, "rolled-back")
        db.rollback()
    assert len(reports(notes_root)) == 1  # baseline, no mutation generation
    with mutation_scope(notes_root), closing(connect(path)) as db:
        _insert_note(db, "explicit")
        db.commit()
        _insert_note(db, "rolled-back-second")
        db.rollback()
    assert len(reports(notes_root)) == 2
    with mutation_scope(notes_root), closing(connect(path)) as db, db:
        _insert_note(db, "context")
    assert len(reports(notes_root)) == 3
    with connect(path) as db:
        assert [row[0] for row in db.execute("SELECT title FROM notes ORDER BY title")] == ["context", "explicit"]


def test_process_exit_before_domain_write_leaves_durable_prepared_intent(root):
    child = """
import os, sys
from pathlib import Path
from cerebro.mutation import mutation_scope, before_change
with mutation_scope(Path(sys.argv[1])):
    before_change()
    os._exit(78)
"""
    result = subprocess.run([sys.executable, "-c", child, str(root)], check=False)
    assert result.returncode == 78
    with recovery_internal():
        identity = profiles.require_registration(root)["profile_id"]
    with RecoveryStorage().workspace(identity) as catalog:
        assert catalog.pending().phase == "prepared"
    assert len(reports(root)) == 1


def test_process_exit_after_sqlite_commit_keeps_baseline_and_committed_rows(notes_root):
    child = """
import os, sys
from pathlib import Path
from cerebro.mutation import mutation_scope
from cerebro.mutation_sqlite import connect
root=Path(sys.argv[1])
with mutation_scope(root):
    with connect(root/'.cerebro/notes/notes.sqlite3') as db:
        db.execute("INSERT INTO notes(id,title,content,tags,pinned,created_at,updated_at) VALUES('00000000-0000-4000-8000-000000000001','Synthetic','Content','[]',0,'2026-12-05T00:00:00Z','2026-12-05T00:00:00Z')")
    os._exit(77)
"""
    result = subprocess.run([sys.executable, "-c", child, str(notes_root)], check=False)
    assert result.returncode == 77
    assert len(reports(notes_root)) == 1
    with pytest.raises(profiles.ProfileError) as failure:
        with mutation_scope(notes_root):
            before_change()
    assert failure.value.code == "recovery_pending"
    reestablish_protection(notes_root)
    from cerebro.mutation_sqlite import connect
    with connect(notes_root / ".cerebro/notes/notes.sqlite3") as db:
        assert db.execute("SELECT id FROM notes").fetchone()[0] == "00000000-0000-4000-8000-000000000001"


def test_fingerprint_failure_preserves_pending_and_blocks_mutations(root, monkeypatch):
    from cerebro import mutation

    fingerprint = mutation._fingerprint
    calls = 0

    def failing(path):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("Synthetic source scan failure")
        return fingerprint(path)

    monkeypatch.setattr(mutation, "_fingerprint", failing)
    with pytest.raises(profiles.ProfileError) as failure:
        with mutation_scope(root):
            pass
    assert failure.value.code == "recovery_publication_failed"
    with pytest.raises(profiles.ProfileError) as blocked:
        with mutation_scope(root):
            before_change()
    assert blocked.value.code == "recovery_pending"


def test_completion_publication_failure_before_rename_retains_pending(root, monkeypatch):
    from cerebro.core import modules

    publish = modules._publish_file

    def fail_completion(fd, name, data, **kwargs):
        if name == "completion.json":
            raise OSError(errno.ENOSPC, "Synthetic completion disk full before rename")
        return publish(fd, name, data, **kwargs)

    monkeypatch.setattr(modules, "_publish_file", fail_completion)
    with pytest.raises(profiles.ProfileError) as failure:
        with mutation_scope(root):
            before_change()
            (root / "committed.txt").write_text("committed")
    assert failure.value.code == "recovery_publication_failed"
    with recovery_internal():
        identity = profiles.require_registration(root)["profile_id"]
    with RecoveryStorage().workspace(identity) as catalog:
        assert catalog.pending().phase == "generation_published"
    assert len(reports(root)) == 2
    with pytest.raises(profiles.ProfileError) as blocked:
        with mutation_scope(root):
            before_change()
    assert blocked.value.code == "recovery_pending"


def test_completion_after_rename_requires_successful_sync_before_reuse(root, monkeypatch):
    import json
    import os

    real_fsync = os.fsync
    armed = False
    failed = False
    with recovery_internal():
        identity = profiles.require_registration(root)["profile_id"]
    catalog_path = RecoveryStorage().root / identity

    def fail_completion_sync(fd):
        nonlocal failed
        path = Path(os.readlink(f"/proc/self/fd/{fd}"))
        if armed and path == catalog_path and (path / "completion.json").exists():
            pending = json.loads((path / "pending.json").read_text())
            completed = json.loads((path / "completion.json").read_text())
            if pending == completed:
                failed = True
                raise OSError("Synthetic completion rename directory sync failure")
        return real_fsync(fd)

    monkeypatch.setattr(os, "fsync", fail_completion_sync)
    with pytest.raises(profiles.ProfileError) as failure:
        with mutation_scope(root):
            before_change()
            (root / "committed.txt").write_text("committed")
            armed = True
    assert failed
    assert failure.value.code == "recovery_publication_failed"
    # A visible completion marker is insufficient while directory fsync fails.
    with RecoveryStorage().workspace(identity) as catalog:
        with pytest.raises(OSError, match="completion rename"):
            catalog.pending()
    assert (catalog_path / "pending.json").is_file()
    assert (root / "committed.txt").read_text() == "committed"
    # Re-observation must first establish durable completion. It can then safely
    # permit a new operation without replaying the previous domain change.
    monkeypatch.setattr(os, "fsync", real_fsync)
    with RecoveryStorage().workspace(identity) as catalog:
        assert catalog.pending() is None
    assert len(reports(root)) == 2
    with mutation_scope(root):
        before_change()
        (root / "next.txt").write_text("next")
    assert len(reports(root)) == 3


@pytest.mark.parametrize("boundary", ["after_rename", "after_publication"])
def test_process_exit_during_publication_keeps_prior_generation_and_blocks(root, boundary):
    with mutation_scope(root):
        before_change()  # Baseline must already exist before injected exit.
    previous = reports(root)[0]["manifest"]["generation_id"]
    child = """
import os, sys
from pathlib import Path
from cerebro import mutation, workspace_recovery as backup
root=Path(sys.argv[1])
if sys.argv[2] == 'after_rename':
    original=backup._rename_new
    def interrupted(source, destination):
        original(source, destination)
        os._exit(76)
    backup._rename_new=interrupted
else:
    def interrupted(scope):
        os._exit(76)
    mutation._clear_pending=interrupted
with mutation.mutation_scope(root):
    mutation.before_change()
    (root/'committed.txt').write_text('committed')
"""
    result = subprocess.run([sys.executable, "-c", child, str(root), boundary], check=False)
    assert result.returncode == 76
    assert previous in {item["manifest"]["generation_id"] for item in reports(root)}
    assert len(reports(root)) == 2
    with pytest.raises(profiles.ProfileError) as failure:
        with mutation_scope(root):
            before_change()
    assert failure.value.code == "recovery_pending"
