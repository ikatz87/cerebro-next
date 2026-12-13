"""Fixtures for Engine installation tests on ordinary and namespaced Linux."""

import os
from pathlib import Path
import stat

import pytest

from scripts.install_cli import validate_path


@pytest.fixture
def remove_bills_v4_schema():
    """Return a populated disposable Bills database to its exact v3 schema."""
    from cerebro.modules.bills import migrations

    def remove(db):
        db.execute("DROP TRIGGER payments_immutable_request")
        db.execute("DROP INDEX payments_unique_idempotency_key")
        db.execute("DROP INDEX payments_unique_details")
        db.execute("ALTER TABLE payments DROP COLUMN idempotency_request")
        db.execute("ALTER TABLE payments DROP COLUMN idempotency_key")
        db.execute(migrations.SCHEMA_V4["payments_unique_details"])
        db.execute("DELETE FROM schema_migrations WHERE version=5")
        for name, sql in reversed(migrations.INDEXES_AND_TRIGGERS_V4.items()):
            db.execute(f"DROP {sql.split()[1]} {name}")
        for table, columns in migrations.COLUMNS_V4.items():
            for definition in reversed(columns):
                db.execute(f"ALTER TABLE {table} DROP COLUMN {definition.split()[0]}")
        db.execute("DROP TABLE providers")
        db.execute("DELETE FROM schema_migrations WHERE version=4")
        db.execute("PRAGMA user_version=3")
        assert migrations.validate_schema(db) == 3

    return remove


@pytest.fixture
def mapped_system_ancestors(tmp_path):
    """Recognize unmapped owners only at the known system ancestors of scratch paths."""
    uid_map = Path("/proc/self/uid_map").read_text(encoding="ascii").splitlines()
    if any(line.split()[0] == "0" for line in uid_map):
        return ()
    candidates = {Path("/"), Path("/tmp"), Path("/home"), Path("/var"), Path("/var/tmp")}
    identities = []
    for path in tmp_path.parents:
        if path in candidates:
            info = path.lstat()
            if info.st_uid == 65534 and stat.S_ISDIR(info.st_mode):
                identities.append((path, info.st_dev, info.st_ino))
    return tuple(identities)


@pytest.fixture
def installer_path_rejection(tmp_path, mapped_system_ancestors):
    """Return the real preflight error only for an unmapped system ancestor."""
    try:
        validate_path(tmp_path)
    except ValueError as exc:
        if any(str(exc).endswith(f": {path}") for path, _, _ in mapped_system_ancestors):
            return str(exc)
    return None


@pytest.fixture
def model_system_ancestor_ownership(monkeypatch, mapped_system_ancestors):
    """Exercise deeper branches with system metadata modeled in-process only."""
    if not mapped_system_ancestors:
        return
    original_lstat = Path.lstat
    identities = {path: (device, inode) for path, device, inode in mapped_system_ancestors}

    def modeled_lstat(path):
        info = original_lstat(path)
        if identities.get(path) == (info.st_dev, info.st_ino) and info.st_uid == 65534:
            fields = list(info)
            fields[4] = 0
            return os.stat_result(fields)
        return info

    monkeypatch.setattr(Path, "lstat", modeled_lstat)


@pytest.fixture(autouse=True)
def isolated_recovery_state(tmp_path_factory, monkeypatch):
    """Automatic recovery must never touch the developer's personal state."""
    home = tmp_path_factory.mktemp("cerebro-home")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(home / ".local/share"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path_factory.mktemp("recovery-state")))
