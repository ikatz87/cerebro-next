"""Small Graph-only, transactional, append-only SQLite migration history."""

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
    "CREATE TABLE graph_meta (singleton INTEGER PRIMARY KEY CHECK (singleton = 1), "
    "database_id TEXT NOT NULL UNIQUE, profile_id TEXT NOT NULL, workspace_root TEXT NOT NULL, "
    "owner_uid INTEGER NOT NULL, created_at TEXT NOT NULL)"
)
REGISTRY_SQL = (
    "CREATE TABLE graph_modules (module_name TEXT PRIMARY KEY, module_schema_version INTEGER NOT NULL, "
    "status TEXT NOT NULL CHECK (status IN ('installed', 'unavailable')), "
    "registered_at TEXT NOT NULL, updated_at TEXT NOT NULL)"
)
NODES_SQL = (
    "CREATE TABLE graph_nodes (node_id TEXT PRIMARY KEY NOT NULL, "
    "owner_module TEXT NOT NULL REFERENCES graph_modules(module_name), entity_type TEXT NOT NULL, "
    "entity_uid TEXT NOT NULL, status TEXT NOT NULL CHECK (status IN ('active','soft_deleted','unavailable')), "
    "label_cache TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT, "
    "UNIQUE(owner_module, entity_type, entity_uid))"
)
NODE_INDEX_SQL = "CREATE INDEX graph_nodes_status ON graph_nodes(status)"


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


IDENTITY_SQL = (
    "CREATE TRIGGER graph_node_identity BEFORE UPDATE OF node_id, owner_module, entity_type, entity_uid "
    "ON graph_nodes WHEN NEW.node_id IS NOT OLD.node_id OR NEW.owner_module IS NOT OLD.owner_module "
    "OR NEW.entity_type IS NOT OLD.entity_type OR NEW.entity_uid IS NOT OLD.entity_uid "
    "BEGIN SELECT RAISE(ABORT, 'Graph node identity is immutable'); END"
)
RETAIN_SQL = ("CREATE TRIGGER graph_node_retained BEFORE DELETE ON graph_nodes "
              "BEGIN SELECT RAISE(ABORT, 'Graph nodes must be retained'); END")
BUILTIN_TYPES = (
    ("RELATED_TO", True), ("KNOWS", True), ("TEACHES", False), ("MENTORS", False),
    ("PART_OF", False), ("DEPENDS_ON", False), ("USES", False), ("OWNS", False),
    ("ASSIGNED_TO", False), ("PURCHASED_FOR", False),
)
RELATIONSHIP_SCHEMA = {
    "graph_relationship_types": (
        "CREATE TABLE graph_relationship_types (name TEXT PRIMARY KEY NOT NULL "
        "CHECK (length(name) BETWEEN 1 AND 64 AND name NOT GLOB '*[^A-Z0-9_]*' AND name GLOB '[A-Z]*'), "
        "symmetric INTEGER NOT NULL CHECK (symmetric IN (0, 1)), "
        "builtin INTEGER NOT NULL CHECK (builtin IN (0, 1)), created_at TEXT NOT NULL)"
    ),
    "graph_relationships": (
        "CREATE TABLE graph_relationships (relationship_uid TEXT PRIMARY KEY NOT NULL, "
        "source_node_uid TEXT NOT NULL REFERENCES graph_nodes(node_id), "
        "target_node_uid TEXT NOT NULL REFERENCES graph_nodes(node_id), "
        "relation_type TEXT NOT NULL REFERENCES graph_relationship_types(name), "
        "status TEXT NOT NULL CHECK (status IN ('active', 'soft_deleted')), "
        "created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT, "
        "CHECK ((status='active' AND deleted_at IS NULL) OR (status='soft_deleted' AND deleted_at IS NOT NULL)), "
        "UNIQUE(source_node_uid, relation_type, target_node_uid))"
    ),
    "graph_relationships_source": (
        "CREATE INDEX graph_relationships_source ON graph_relationships(source_node_uid, relation_type, status)"
    ),
    "graph_relationships_target": (
        "CREATE INDEX graph_relationships_target ON graph_relationships(target_node_uid, relation_type, status)"
    ),
    "graph_relationship_identity": (
        "CREATE TRIGGER graph_relationship_identity BEFORE UPDATE OF relationship_uid, source_node_uid, "
        "target_node_uid, relation_type, created_at ON graph_relationships "
        "WHEN NEW.relationship_uid IS NOT OLD.relationship_uid OR NEW.source_node_uid IS NOT OLD.source_node_uid "
        "OR NEW.target_node_uid IS NOT OLD.target_node_uid OR NEW.relation_type IS NOT OLD.relation_type "
        "OR NEW.created_at IS NOT OLD.created_at "
        "BEGIN SELECT RAISE(ABORT, 'Graph relationship identity is immutable'); END"
    ),
    "graph_relationship_retained": (
        "CREATE TRIGGER graph_relationship_retained BEFORE DELETE ON graph_relationships "
        "BEGIN SELECT RAISE(ABORT, 'Graph relationships must be retained'); END"
    ),
    "graph_relationship_symmetric": (
        "CREATE TRIGGER graph_relationship_symmetric BEFORE INSERT ON graph_relationships "
        "WHEN (SELECT symmetric FROM graph_relationship_types WHERE name=NEW.relation_type)=1 "
        "AND NEW.source_node_uid > NEW.target_node_uid "
        "BEGIN SELECT RAISE(ABORT, 'Symmetric endpoints must be canonical'); END"
    ),
    "graph_relationship_type_immutable": (
        "CREATE TRIGGER graph_relationship_type_immutable BEFORE UPDATE ON graph_relationship_types "
        "BEGIN SELECT RAISE(ABORT, 'Graph relationship type definitions are immutable'); END"
    ),
    "graph_relationship_type_retained": (
        "CREATE TRIGGER graph_relationship_type_retained BEFORE DELETE ON graph_relationship_types "
        "BEGIN SELECT RAISE(ABORT, 'Graph relationship types must be retained'); END"
    ),
}
TYPE_DESCRIPTION_COLUMN = "description TEXT"
TYPE_SCHEMA_WITH_DESCRIPTION = (
    RELATIONSHIP_SCHEMA["graph_relationship_types"][:-1] + f", {TYPE_DESCRIPTION_COLUMN})"
)
_TYPE_SEEDS = tuple(
    "INSERT INTO graph_relationship_types VALUES "
    f"('{name}', {int(symmetric)}, 1, strftime('%Y-%m-%dT%H:%M:%f+00:00', 'now'))"
    for name, symmetric in BUILTIN_TYPES
)
MIGRATIONS = (
    Migration(1, "graph_foundation", (METADATA_SQL, REGISTRY_SQL, NODES_SQL, NODE_INDEX_SQL)),
    Migration(2, "entity_registry", (IDENTITY_SQL, RETAIN_SQL)),
    Migration(3, "typed_relationships", (*RELATIONSHIP_SCHEMA.values(), *_TYPE_SEEDS)),
    Migration(4, "relationship_type_descriptions",
              (f"ALTER TABLE graph_relationship_types ADD COLUMN {TYPE_DESCRIPTION_COLUMN}",)),
)
SCHEMA_VERSION = MIGRATIONS[-1].version


def _invalid(message: str) -> None:
    raise ProfileError(message, "invalid_graph_schema")


def validate_history(connection: sqlite3.Connection, migrations=MIGRATIONS) -> int:
    """Require an exact known prefix; never repair or guess an unknown history."""
    if not migrations or [item.version for item in migrations] != list(range(1, len(migrations) + 1)):
        _invalid("Graph migrations must be numbered consecutively from one.")
    if len({item.name for item in migrations}) != len(migrations):
        _invalid("Graph migration names must be unique.")
    version = connection.execute("PRAGMA user_version").fetchone()[0]
    if version > migrations[-1].version:
        raise ProfileError("Graph database uses a newer unsupported schema; upgrade Cerebro.", "unsupported_graph_schema")
    ledger = connection.execute("SELECT sql FROM sqlite_schema WHERE name = 'schema_migrations'").fetchone()
    if ledger is None:
        if version or connection.execute("SELECT 1 FROM sqlite_schema LIMIT 1").fetchone():
            _invalid("Graph database has no valid migration history; no reset was attempted.")
        return 0
    if ledger[0] != LEDGER_SQL:
        _invalid("Graph migration ledger definition is invalid.")
    rows = connection.execute("SELECT version, name, checksum, applied_at FROM schema_migrations ORDER BY version").fetchall()
    if len(rows) != version:
        _invalid("Graph schema version and migration history disagree.")
    for row, migration in zip(rows, migrations):
        if tuple(row[:3]) != (migration.version, migration.name, migration.checksum) or not row[3]:
            _invalid("Graph migration history is unknown or has been modified.")
    return version


def check_integrity(connection: sqlite3.Connection) -> None:
    if ([row[0] for row in connection.execute("PRAGMA integrity_check")] != ["ok"]
            or connection.execute("PRAGMA foreign_key_check").fetchone() is not None):
        _invalid("Graph database integrity check failed.")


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
        _invalid("Graph migration requires a connection outside a transaction.")
    initial = validate_history(connection, migrations)
    check_integrity(connection)
    pending = migrations[initial:]
    if initial and any(item.risky for item in pending):
        if backup is None:
            raise ProfileError("A verified backup is required before this Graph migration.", "graph_backup_required")
        backup(initial)
    step = "validation"
    try:
        connection.execute("BEGIN IMMEDIATE")
        if validate_history(connection, migrations) != initial:
            _invalid("Graph migration history changed before the upgrade.")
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
            raise ProfileError(f"Graph migration failed at {step}; all pending changes were rolled back.",
                               "graph_migration_failed") from exc
        raise
    return migrations[-1].version
