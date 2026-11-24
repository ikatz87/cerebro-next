"""Verify private Calendar storage and its Graph recovery snapshot."""

from contextlib import closing
import os
import shutil
import sqlite3
import stat
from uuid import uuid4

import pytest

from cerebro.core.modules import install_module
from cerebro.core.profiles import register_profile
from cerebro.module_sdk import ModuleError
from cerebro.modules.calendar.graph_adapter import CalendarAdapter
from cerebro.modules.calendar.storage import SCHEMA_VERSION, database


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    path = tmp_path / "workspace"
    path.mkdir(mode=0o700)
    register_profile(path)
    assert install_module(path, "calendar")["schema_version"] == SCHEMA_VERSION
    return path


def _storage(root):
    return root / ".cerebro/calendar/calendar.sqlite3"


def _insert_point(db):
    identifier = str(uuid4())
    timestamp = "2026-11-24T14:30:00.000000Z"
    db.execute(
        "INSERT INTO events (id, title, event_type, all_day, start_at, created_at, updated_at) "
        "VALUES (?, ?, 'event', 0, ?, ?, ?)",
        (identifier, "Point", timestamp, timestamp, timestamp),
    )
    return identifier


def test_schema_keeps_events_private_and_enforces_identity_and_temporal_invariants(workspace):
    assert stat.S_IMODE(_storage(workspace).stat().st_mode) == 0o600
    assert stat.S_IMODE(_storage(workspace).parent.stat().st_mode) == 0o700
    with database(workspace, write=True) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 1
        identifier = _insert_point(db)
        for statement, values in (
            ("UPDATE events SET id=?", (str(uuid4()),)),
            ("UPDATE events SET created_at=?", ("2026-11-25T12:00:00.000000Z",)),
            ("UPDATE events SET end_at=start_at", ()),
            ("UPDATE events SET start_date='2026-11-24'", ()),
            ("UPDATE events SET all_day=1", ()),
            ("DELETE FROM events", ()),
        ):
            with pytest.raises(sqlite3.IntegrityError):
                db.execute(statement, values)
        assert db.execute("SELECT id FROM events").fetchone()[0] == identifier
        assert db.execute("SELECT entity_uid FROM graph_outbox").fetchone()[0] == identifier


def test_workspace_binding_rejects_a_copied_calendar_without_modifying_it(workspace, tmp_path):
    foreign = tmp_path / "foreign"
    foreign.mkdir(mode=0o700)
    register_profile(foreign)
    install_module(foreign, "calendar")
    shutil.copyfile(_storage(workspace), _storage(foreign))
    before = _storage(foreign).read_bytes()
    with pytest.raises(ModuleError, match="another workspace") as failure:
        install_module(foreign, "calendar")
    assert failure.value.code == "calendar_profile_mismatch"
    assert _storage(foreign).read_bytes() == before


@pytest.mark.parametrize("unsafe", ["symlink", "hardlink", "permissions"])
def test_calendar_rejects_unsafe_database_files(workspace, tmp_path, unsafe):
    path = _storage(workspace)
    original = path
    if unsafe == "permissions":
        path.chmod(0o644)
    else:
        original = path.rename(tmp_path / "original.sqlite3")
        if unsafe == "symlink":
            path.symlink_to(original)
        else:
            os.link(original, path)
    before = original.read_bytes()
    with pytest.raises(ModuleError):
        install_module(workspace, "calendar")
    assert original.read_bytes() == before


def test_calendar_graph_backup_contains_authoritative_events_and_pending_revisions(workspace, tmp_path):
    with database(workspace, write=True) as db:
        identifier = _insert_point(db)
    backup_fd = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        with CalendarAdapter().read_session(workspace) as session:
            revision = session.pending()[identifier]
            filename = session.backup(backup_fd)
    finally:
        os.close(backup_fd)
    backup = tmp_path / filename
    assert stat.S_IMODE(backup.stat().st_mode) == 0o600
    with closing(sqlite3.connect(f"{backup.as_uri()}?mode=ro", uri=True)) as db:
        assert db.execute("SELECT id FROM events").fetchall() == [(identifier,)]
        assert db.execute("SELECT entity_uid, revision FROM graph_outbox").fetchall() == [(identifier, revision)]
