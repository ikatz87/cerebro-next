"""Deterministic migrations tested with synthetic future steps, never domain data."""

import sqlite3

import pytest

from cerebro.core.profiles import ProfileError
from cerebro.modules.learning.migrations import (
    MIGRATIONS as SHIPPED_MIGRATIONS, Migration, check_integrity, migrate as run_migrate, validate_history,
)


# Leave a free migration number after the real Phase 1 schema for fault injection.
MIGRATIONS = SHIPPED_MIGRATIONS[:1]


def migrate(db, *, migrations=MIGRATIONS, **kwargs):
    return run_migrate(db, migrations=migrations, **kwargs)


@pytest.fixture
def db():
    connection = sqlite3.connect(":memory:")
    connection.execute("PRAGMA foreign_keys=ON")
    yield connection
    connection.close()


def schema(db):
    return db.execute("SELECT type, name, sql FROM sqlite_schema ORDER BY name").fetchall()


def test_fresh_initialization_and_idempotent_restart(db):
    assert migrate(db) == 1
    before = schema(db)
    ledger = db.execute("SELECT * FROM schema_migrations").fetchall()
    assert migrate(db) == 1
    assert schema(db) == before
    assert db.execute("SELECT * FROM schema_migrations").fetchall() == ledger
    assert validate_history(db) == 1
    check_integrity(db)


def test_upgrade_applies_numbered_steps_once_and_preserves_existing_rows(db):
    migrate(db)
    db.execute("INSERT INTO learning_metadata VALUES (1, 'synthetic-id', 'profile', '/test', 1, 'time')")
    db.commit()
    future = (*MIGRATIONS, Migration(2, "test_only_extension", ("CREATE TABLE extension (id INTEGER PRIMARY KEY)",)))
    assert migrate(db, migrations=future) == 2
    assert migrate(db, migrations=future) == 2
    assert db.execute("SELECT version FROM schema_migrations ORDER BY version").fetchall() == [(1,), (2,)]
    assert db.execute("SELECT database_id FROM learning_metadata").fetchone() == ("synthetic-id",)
    check_integrity(db)


def test_failure_rolls_back_all_pending_ddl_data_and_ledger(db):
    migrate(db)
    before = schema(db)
    future = (*MIGRATIONS,
              Migration(2, "test_only_extension", ("CREATE TABLE extension (id INTEGER PRIMARY KEY)",)),
              Migration(3, "test_only_failure", ("INSERT INTO extension VALUES (1)", "INVALID SQL")))
    with pytest.raises(ProfileError) as exc:
        migrate(db, migrations=future)
    assert exc.value.code == "learning_migration_failed"
    assert "3: test_only_failure" in str(exc.value)
    assert schema(db) == before
    assert validate_history(db) == 1
    assert not db.in_transaction
    check_integrity(db)


def test_failed_initialization_rolls_back_entire_schema(db):
    def fail(connection):
        raise sqlite3.IntegrityError("Synthetic initialization error")
    with pytest.raises(ProfileError, match="rolled back"):
        migrate(db, initialize=fail)
    assert schema(db) == []
    assert db.execute("PRAGMA user_version").fetchone() == (0,)


def test_validation_failure_rolls_back_pending_changes(db):
    migrate(db)
    before = schema(db)
    future = (*MIGRATIONS, Migration(2, "test_only_extension", ("CREATE TABLE extension (id INTEGER)",)))
    def fail(connection):
        raise ProfileError("Synthetic validation failure")
    with pytest.raises(ProfileError, match="validation failure"):
        migrate(db, migrations=future, validate=fail)
    assert schema(db) == before
    assert validate_history(db) == 1


def test_newer_version_rejected_without_writes(db):
    migrate(db)
    db.execute("PRAGMA user_version=100")
    before = schema(db)
    with pytest.raises(ProfileError) as exc:
        migrate(db)
    assert exc.value.code == "unsupported_learning_schema"
    assert schema(db) == before
    assert db.execute("PRAGMA user_version").fetchone() == (100,)


@pytest.mark.parametrize("change", ["name", "checksum", "gap", "missing", "version"])
def test_modified_history_is_rejected_without_repair(db, change):
    migrate(db)
    if change in {"name", "checksum"}:
        db.execute(f"UPDATE schema_migrations SET {change}='modified'")
    elif change == "gap":
        db.execute("UPDATE schema_migrations SET version=2")
    elif change == "missing":
        db.execute("DELETE FROM schema_migrations")
    else:
        db.execute("PRAGMA user_version=0")
    db.commit()
    before = db.execute("SELECT * FROM schema_migrations").fetchall()
    with pytest.raises(ProfileError):
        migrate(db)
    assert db.execute("SELECT * FROM schema_migrations").fetchall() == before


@pytest.mark.parametrize("steps", [
    (Migration(2, "gap", ()),),
    (*MIGRATIONS, Migration(1, "duplicate_version", ())),
    (*MIGRATIONS, Migration(2, MIGRATIONS[0].name, ())),
])
def test_invalid_registry_rejected(db, steps):
    with pytest.raises(ProfileError):
        migrate(db, migrations=steps)
    assert schema(db) == []


def test_risky_upgrade_requires_verified_backup_before_ddl(db):
    migrate(db)
    future = (*MIGRATIONS, Migration(2, "test_only_risky", ("CREATE TABLE extension (id INTEGER)",), risky=True))
    with pytest.raises(ProfileError) as exc:
        migrate(db, migrations=future)
    assert exc.value.code == "learning_backup_required"
    assert validate_history(db) == 1
    seen = []
    def backup(version):
        assert not db.in_transaction
        assert "extension" not in {row[1] for row in schema(db)}
        seen.append(version)
    migrate(db, migrations=future, backup=backup)
    assert seen == [1]
    migrate(db, migrations=future, backup=backup)
    assert seen == [1]


def test_failed_backup_prevents_any_schema_change(db):
    migrate(db)
    before = schema(db)
    future = (*MIGRATIONS, Migration(2, "test_only_risky", ("CREATE TABLE extension (id INTEGER)",), risky=True))
    def backup(version):
        raise OSError("Synthetic disk failure")
    with pytest.raises(OSError, match="disk failure"):
        migrate(db, migrations=future, backup=backup)
    assert schema(db) == before
    assert validate_history(db) == 1


def test_foreign_key_failure_rolls_back_upgrade(db):
    migrate(db)
    future = (*MIGRATIONS, Migration(2, "test_only_fk", (
        "CREATE TABLE parent (id INTEGER PRIMARY KEY)",
        "CREATE TABLE child (id INTEGER PRIMARY KEY, parent_id INTEGER REFERENCES parent(id))",
        "INSERT INTO child VALUES (1, 999)",
    )))
    with pytest.raises(ProfileError) as exc:
        migrate(db, migrations=future)
    assert exc.value.code == "learning_migration_failed"
    assert validate_history(db) == 1
    check_integrity(db)


def test_unknown_database_is_not_adopted_or_reset(db):
    db.execute("CREATE TABLE unrelated (id INTEGER)")
    before = schema(db)
    with pytest.raises(ProfileError, match="no reset"):
        migrate(db)
    assert schema(db) == before
