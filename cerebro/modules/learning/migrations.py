"""Small Learning-only, transactional, append-only SQLite migration history."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import sqlite3

from cerebro.core.profiles import ProfileError


LEDGER_SQL = (
    "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY CHECK (version > 0), "
    "name TEXT NOT NULL UNIQUE, checksum TEXT NOT NULL, applied_at TEXT NOT NULL)"
)
METADATA_SQL = (
    "CREATE TABLE learning_metadata (singleton INTEGER PRIMARY KEY CHECK (singleton = 1), "
    "database_id TEXT NOT NULL UNIQUE, profile_id TEXT NOT NULL, workspace_root TEXT NOT NULL, "
    "owner_uid INTEGER NOT NULL, created_at TEXT NOT NULL)"
)


CONCEPT_SCHEMA = {
    "concepts": (
        "CREATE TABLE concepts (id TEXT PRIMARY KEY NOT NULL, entity_uid TEXT NOT NULL UNIQUE, "
        "name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 200), "
        "name_key TEXT NOT NULL CHECK (length(name_key) BETWEEN 1 AND 600), "
        "namespace TEXT NOT NULL CHECK (length(namespace) BETWEEN 1 AND 64), "
        "description TEXT NOT NULL CHECK (length(description) <= 4000), "
        "created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT, "
        "version INTEGER NOT NULL CHECK (typeof(version) = 'integer' AND version >= 1))"
    ),
    "graph_outbox": (
        "CREATE TABLE graph_outbox (entity_uid TEXT PRIMARY KEY NOT NULL "
        "REFERENCES concepts(entity_uid) ON DELETE RESTRICT, revision TEXT NOT NULL CHECK (length(revision) > 0))"
    ),
    "concepts_active_name": (
        "CREATE UNIQUE INDEX concepts_active_name ON concepts(namespace, name_key) WHERE deleted_at IS NULL"
    ),
    "concepts_list_order": "CREATE INDEX concepts_list_order ON concepts(namespace, name_key, id)",
    "concepts_identity": (
        "CREATE TRIGGER concepts_identity BEFORE UPDATE OF id, entity_uid, created_at ON concepts "
        "WHEN NEW.id IS NOT OLD.id OR NEW.entity_uid IS NOT OLD.entity_uid OR NEW.created_at IS NOT OLD.created_at "
        "BEGIN SELECT RAISE(ABORT, 'Concept identity is immutable'); END"
    ),
    "concepts_retained": (
        "CREATE TRIGGER concepts_retained BEFORE DELETE ON concepts "
        "BEGIN SELECT RAISE(ABORT, 'Concepts must be retained'); END"
    ),
    **{
        f"concepts_outbox_{event}": (
            f"CREATE TRIGGER concepts_outbox_{event} AFTER {event.upper()} ON concepts BEGIN "
            "INSERT INTO graph_outbox VALUES (NEW.entity_uid, lower(hex(randomblob(16)))) "
            "ON CONFLICT(entity_uid) DO UPDATE SET revision=excluded.revision; END"
        )
        for event in ("insert", "update")
    },
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    statements: tuple[str, ...]
    risky: bool = False

    @property
    def checksum(self) -> str:
        content = "\x00".join((str(self.version), self.name, str(self.risky), *self.statements))
        return hashlib.sha256(content.encode("utf-8")).hexdigest()


MIGRATIONS = (
    Migration(1, "learning_foundation", (METADATA_SQL,)),
    Migration(2, "learning_concepts", tuple(CONCEPT_SCHEMA.values())),
)
SCHEMA_VERSION = MIGRATIONS[-1].version


def _invalid(message: str) -> None:
    raise ProfileError(message, "invalid_learning_schema")


def validate_history(connection: sqlite3.Connection, migrations=MIGRATIONS) -> int:
    """Require an exact known prefix; never repair or guess an unknown history."""
    if not migrations or [item.version for item in migrations] != list(range(1, len(migrations) + 1)):
        _invalid("Learning migrations must be numbered consecutively from one.")
    if len({item.name for item in migrations}) != len(migrations):
        _invalid("Learning migration names must be unique.")
    version = connection.execute("PRAGMA user_version").fetchone()[0]
    if version > migrations[-1].version:
        raise ProfileError("Learning database uses a newer unsupported schema; upgrade Cerebro.", "unsupported_learning_schema")
    ledger = connection.execute("SELECT sql FROM sqlite_schema WHERE name = 'schema_migrations'").fetchone()
    if ledger is None:
        if version or connection.execute("SELECT 1 FROM sqlite_schema LIMIT 1").fetchone():
            _invalid("Learning database has no valid migration history; no reset was attempted.")
        return 0
    if ledger[0] != LEDGER_SQL:
        _invalid("Learning migration ledger definition is invalid.")
    rows = connection.execute("SELECT version, name, checksum, applied_at FROM schema_migrations ORDER BY version").fetchall()
    if len(rows) != version:
        _invalid("Learning schema version and migration history disagree.")
    for row, migration in zip(rows, migrations):
        if tuple(row[:3]) != (migration.version, migration.name, migration.checksum) or not row[3]:
            _invalid("Learning migration history is unknown or has been modified.")
    return version


def check_integrity(connection: sqlite3.Connection) -> None:
    if ([row[0] for row in connection.execute("PRAGMA integrity_check")] != ["ok"]
            or connection.execute("PRAGMA foreign_key_check").fetchone() is not None):
        _invalid("Learning database integrity check failed.")


def migrate(
    connection: sqlite3.Connection,
    *,
    migrations=MIGRATIONS,
    initialize: Callable[[sqlite3.Connection], None] | None = None,
    validate: Callable[[sqlite3.Connection], None] | None = None,
    backup: Callable[[int], None] | None = None,
) -> int:
    """Apply all pending steps atomically; never use executescript's implicit commit.

    The caller holds the workspace lock. Risky upgrades require a verified SQLite
    backup before BEGIN. Backups are retained even if the migration rolls back.
    """
    if connection.in_transaction:
        _invalid("Learning migration requires a connection outside a transaction.")
    initial = validate_history(connection, migrations)
    check_integrity(connection)
    pending = migrations[initial:]
    if initial and any(item.risky for item in pending):
        if backup is None:
            raise ProfileError("A verified backup is required before this Learning migration.", "learning_backup_required")
        backup(initial)
    step = "validation"
    try:
        connection.execute("BEGIN IMMEDIATE")
        if validate_history(connection, migrations) != initial:
            _invalid("Learning migration history changed before the upgrade.")
        if initial == 0:
            connection.execute(LEDGER_SQL)
        for migration in pending:
            step = f"{migration.version}: {migration.name}"
            for statement in migration.statements:
                connection.execute(statement)
            connection.execute("INSERT INTO schema_migrations VALUES (?, ?, ?, ?)",
                               (migration.version, migration.name, migration.checksum, utc_now()))
            connection.execute(f"PRAGMA user_version = {migration.version}")
        if initial == 0 and initialize is not None:
            initialize(connection)
        validate_history(connection, migrations)
        if validate is not None:
            validate(connection)
        check_integrity(connection)
        connection.commit()
    except BaseException as exc:
        connection.rollback()
        if isinstance(exc, sqlite3.Error):
            raise ProfileError(f"Learning migration failed at {step}; all pending changes were rolled back.",
                               "learning_migration_failed") from exc
        raise
    return migrations[-1].version
