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

QUALITY_COLUMNS = (
    "source_kind TEXT CHECK (source_kind IN ('user', 'ai', 'imported'))",
    "source_ref TEXT CHECK (length(source_ref) BETWEEN 1 AND 1024)",
    "content_revision INTEGER NOT NULL DEFAULT 1 "
    "CHECK (typeof(content_revision) = 'integer' AND content_revision >= 1)",
)
QUALITY_SCHEMA = {
    "concept_verifications": (
        "CREATE TABLE concept_verifications (event_id INTEGER PRIMARY KEY, concept_id TEXT NOT NULL "
        "REFERENCES concepts(id) ON DELETE RESTRICT, content_revision INTEGER NOT NULL "
        "CHECK (typeof(content_revision) = 'integer' AND content_revision >= 1), confirmed_at TEXT NOT NULL, "
        "declared_verifier TEXT NOT NULL CHECK (length(declared_verifier) BETWEEN 1 AND 200), "
        "note TEXT CHECK (length(note) BETWEEN 1 AND 4000))"
    ),
    "concept_verifications_history": (
        "CREATE INDEX concept_verifications_history ON concept_verifications(concept_id, event_id DESC)"
    ),
    "concept_verifications_current": (
        "CREATE INDEX concept_verifications_current ON concept_verifications(concept_id, content_revision, event_id DESC)"
    ),
    "concept_verifications_valid_revision": (
        "CREATE TRIGGER concept_verifications_valid_revision BEFORE INSERT ON concept_verifications "
        "WHEN NOT EXISTS (SELECT 1 FROM concepts WHERE id=NEW.concept_id "
        "AND content_revision=NEW.content_revision AND deleted_at IS NULL) "
        "BEGIN SELECT RAISE(ABORT, 'Verification requires an active current content revision'); END"
    ),
    **{
        f"concept_verifications_no_{event}": (
            f"CREATE TRIGGER concept_verifications_no_{event} BEFORE {event.upper()} ON concept_verifications "
            "BEGIN SELECT RAISE(ABORT, 'Verification history is append-only'); END"
        )
        for event in ("update", "delete")
    },
    "concept_create_requests": (
        "CREATE TABLE concept_create_requests (request_id TEXT PRIMARY KEY NOT NULL CHECK (length(request_id) = 36), "
        "fingerprint TEXT NOT NULL CHECK (length(fingerprint) = 64), "
        "concept_id TEXT NOT NULL UNIQUE REFERENCES concepts(id) ON DELETE RESTRICT)"
    ),
    "concepts_outbox_update": (
        "CREATE TRIGGER concepts_outbox_update AFTER UPDATE ON concepts "
        "WHEN NEW.name IS NOT OLD.name OR NEW.namespace IS NOT OLD.namespace "
        "OR NEW.description IS NOT OLD.description OR NEW.updated_at IS NOT OLD.updated_at "
        "OR NEW.deleted_at IS NOT OLD.deleted_at BEGIN "
        "INSERT INTO graph_outbox VALUES (NEW.entity_uid, lower(hex(randomblob(16)))) "
        "ON CONFLICT(entity_uid) DO UPDATE SET revision=excluded.revision; END"
    ),
}
CONCEPT_QUALITY_SCHEMA = {
    **CONCEPT_SCHEMA, **QUALITY_SCHEMA,
    "concepts": CONCEPT_SCHEMA["concepts"][:-1] + ", " + ", ".join(QUALITY_COLUMNS) + ")",
}

KNOWLEDGE_AREA_SCHEMA = {
    "knowledge_areas": (
        "CREATE TABLE knowledge_areas (id TEXT PRIMARY KEY NOT NULL CHECK (length(id) = 36), "
        "parent_id TEXT REFERENCES knowledge_areas(id) ON DELETE RESTRICT CHECK (parent_id <> id), "
        "name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 200), "
        "name_key TEXT NOT NULL CHECK (length(name_key) BETWEEN 1 AND 600), "
        "description TEXT NOT NULL CHECK (length(description) <= 4000), "
        "created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT, "
        "record_version INTEGER NOT NULL CHECK (typeof(record_version) = 'integer' AND record_version >= 1))"
    ),
    "knowledge_areas_active_siblings": (
        "CREATE UNIQUE INDEX knowledge_areas_active_siblings ON knowledge_areas(parent_id, name_key) "
        "WHERE deleted_at IS NULL"
    ),
    "knowledge_areas_active_roots": (
        "CREATE UNIQUE INDEX knowledge_areas_active_roots ON knowledge_areas(name_key) "
        "WHERE deleted_at IS NULL AND parent_id IS NULL"
    ),
    "knowledge_areas_list_order": (
        "CREATE INDEX knowledge_areas_list_order ON knowledge_areas(parent_id, name_key, id)"
    ),
    "knowledge_areas_identity": (
        "CREATE TRIGGER knowledge_areas_identity BEFORE UPDATE OF id, created_at ON knowledge_areas "
        "WHEN NEW.id IS NOT OLD.id OR NEW.created_at IS NOT OLD.created_at "
        "BEGIN SELECT RAISE(ABORT, 'Knowledge Area identity is immutable'); END"
    ),
    "knowledge_areas_retained": (
        "CREATE TRIGGER knowledge_areas_retained BEFORE DELETE ON knowledge_areas "
        "BEGIN SELECT RAISE(ABORT, 'Knowledge Areas must be retained'); END"
    ),
}


CONCEPT_AREA_SCHEMA = {
    "concept_areas": (
        "CREATE TABLE concept_areas (concept_id TEXT NOT NULL REFERENCES concepts(id) ON DELETE RESTRICT, "
        "area_id TEXT NOT NULL REFERENCES knowledge_areas(id) ON DELETE RESTRICT, "
        "created_at TEXT NOT NULL, deleted_at TEXT, PRIMARY KEY (concept_id, area_id))"
    ),
    "concept_areas_active_by_concept": (
        "CREATE INDEX concept_areas_active_by_concept ON concept_areas(concept_id, area_id) "
        "WHERE deleted_at IS NULL"
    ),
    "concept_areas_active_by_area": (
        "CREATE INDEX concept_areas_active_by_area ON concept_areas(area_id, concept_id) "
        "WHERE deleted_at IS NULL"
    ),
    "concept_areas_retained": (
        "CREATE TRIGGER concept_areas_retained BEFORE DELETE ON concept_areas "
        "BEGIN SELECT RAISE(ABORT, 'Concept classifications must be retained'); END"
    ),
}


PROGRESS_STATUSES = ("not_started", "planned", "learning", "practicing", "familiar", "proficient")
PROGRESS_ACTORS = ("user", "ai", "imported")
PROGRESS_SCHEMA = {
    "progress_events": (
        "CREATE TABLE progress_events (id TEXT PRIMARY KEY NOT NULL CHECK (length(id) = 36), "
        "concept_id TEXT NOT NULL REFERENCES concepts(id) ON DELETE RESTRICT, "
        "sequence INTEGER NOT NULL CHECK (typeof(sequence) = 'integer' AND sequence >= 1), "
        f"from_status TEXT NOT NULL CHECK (from_status IN {PROGRESS_STATUSES}), "
        f"to_status TEXT NOT NULL CHECK (to_status IN {PROGRESS_STATUSES} AND to_status <> from_status), "
        "recorded_at TEXT NOT NULL, "
        f"actor_kind TEXT CHECK (actor_kind IN {PROGRESS_ACTORS}), "
        "actor_ref TEXT CHECK (length(actor_ref) BETWEEN 1 AND 1024), "
        "reason TEXT CHECK (length(reason) BETWEEN 1 AND 4000), "
        "UNIQUE (concept_id, sequence), UNIQUE (concept_id, id))"
    ),
    "concept_progress": (
        "CREATE TABLE concept_progress (concept_id TEXT PRIMARY KEY NOT NULL "
        "REFERENCES concepts(id) ON DELETE RESTRICT, "
        f"status TEXT NOT NULL CHECK (status IN {PROGRESS_STATUSES}), "
        "last_event_id TEXT NOT NULL, updated_at TEXT NOT NULL, "
        "FOREIGN KEY (concept_id, last_event_id) REFERENCES progress_events(concept_id, id) ON DELETE RESTRICT)"
    ),
    **{
        f"progress_events_no_{event}": (
            f"CREATE TRIGGER progress_events_no_{event} BEFORE {event.upper()} ON progress_events "
            "BEGIN SELECT RAISE(ABORT, 'Progress history is append-only'); END"
        )
        for event in ("update", "delete")
    },
}


SESSION_SCHEMA = {
    "learning_sessions": (
        "CREATE TABLE learning_sessions (id TEXT PRIMARY KEY NOT NULL CHECK (length(id) = 36), "
        "title TEXT NOT NULL CHECK (length(trim(title)) BETWEEN 1 AND 200), activity_at TEXT NOT NULL, "
        "duration_minutes INTEGER CHECK (duration_minutes IS NULL OR "
        "(typeof(duration_minutes) = 'integer' AND duration_minutes > 0)), "
        "description TEXT CHECK (length(description) BETWEEN 1 AND 4000), "
        "notes TEXT CHECK (length(notes) BETWEEN 1 AND 4000), "
        f"actor_kind TEXT CHECK (actor_kind IN {PROGRESS_ACTORS}), "
        "actor_ref TEXT CHECK (length(actor_ref) BETWEEN 1 AND 1024), "
        "created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT)"
    ),
    "session_concepts": (
        "CREATE TABLE session_concepts (session_id TEXT NOT NULL REFERENCES learning_sessions(id) ON DELETE RESTRICT, "
        "concept_id TEXT NOT NULL REFERENCES concepts(id) ON DELETE RESTRICT, "
        "created_at TEXT NOT NULL, deleted_at TEXT, PRIMARY KEY (session_id, concept_id))"
    ),
    "learning_sessions_active_order": (
        "CREATE INDEX learning_sessions_active_order ON learning_sessions(activity_at DESC, id) "
        "WHERE deleted_at IS NULL"
    ),
    "session_concepts_active_by_session": (
        "CREATE INDEX session_concepts_active_by_session ON session_concepts(session_id, concept_id) "
        "WHERE deleted_at IS NULL"
    ),
    "session_concepts_by_concept": (
        "CREATE INDEX session_concepts_by_concept ON session_concepts(concept_id, deleted_at, session_id)"
    ),
    **{
        f"{table}_retained": (
            f"CREATE TRIGGER {table}_retained BEFORE DELETE ON {table} "
            "BEGIN SELECT RAISE(ABORT, 'Learning sessions and memberships must be retained'); END"
        )
        for table in ("learning_sessions", "session_concepts")
    },
}


EVIDENCE_TYPES = ("practical_task", "project", "test_result", "demonstration", "explanation", "other")
EVIDENCE_SCHEMA = {
    "learning_evidence": (
        "CREATE TABLE learning_evidence (id TEXT PRIMARY KEY NOT NULL CHECK (length(id) = 36), "
        "title TEXT NOT NULL CHECK (length(trim(title)) BETWEEN 1 AND 200), "
        f"evidence_type TEXT NOT NULL CHECK (evidence_type IN {EVIDENCE_TYPES}), "
        "result TEXT CHECK (length(result) BETWEEN 1 AND 1000), "
        "description TEXT CHECK (length(description) BETWEEN 1 AND 4000), "
        "artifact_ref TEXT CHECK (length(artifact_ref) BETWEEN 1 AND 2048), "
        "occurred_at TEXT NOT NULL, session_id TEXT REFERENCES learning_sessions(id) ON DELETE RESTRICT, "
        f"actor_kind TEXT CHECK (actor_kind IN {PROGRESS_ACTORS}), "
        "actor_ref TEXT CHECK (length(actor_ref) BETWEEN 1 AND 1024), "
        "created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT)"
    ),
    "evidence_concepts": (
        "CREATE TABLE evidence_concepts (evidence_id TEXT NOT NULL REFERENCES learning_evidence(id) ON DELETE RESTRICT, "
        "concept_id TEXT NOT NULL REFERENCES concepts(id) ON DELETE RESTRICT, "
        "created_at TEXT NOT NULL, deleted_at TEXT, PRIMARY KEY (evidence_id, concept_id))"
    ),
    "learning_evidence_active_order": (
        "CREATE INDEX learning_evidence_active_order ON learning_evidence(occurred_at DESC, id) "
        "WHERE deleted_at IS NULL"
    ),
    "learning_evidence_by_session": (
        "CREATE INDEX learning_evidence_by_session ON learning_evidence(session_id, deleted_at, occurred_at DESC, id)"
    ),
    "evidence_concepts_active_by_evidence": (
        "CREATE INDEX evidence_concepts_active_by_evidence ON evidence_concepts(evidence_id, concept_id) "
        "WHERE deleted_at IS NULL"
    ),
    "evidence_concepts_by_concept": (
        "CREATE INDEX evidence_concepts_by_concept ON evidence_concepts(concept_id, deleted_at, evidence_id)"
    ),
    **{
        f"{table}_retained": (
            f"CREATE TRIGGER {table}_retained BEFORE DELETE ON {table} "
            "BEGIN SELECT RAISE(ABORT, 'Learning evidence and memberships must be retained'); END"
        )
        for table in ("learning_evidence", "evidence_concepts")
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
    Migration(3, "learning_concept_quality", (
        *(f"ALTER TABLE concepts ADD COLUMN {column}" for column in QUALITY_COLUMNS),
        "DROP TRIGGER concepts_outbox_update",
        *QUALITY_SCHEMA.values(),
    )),
    Migration(4, "learning_knowledge_areas", tuple(KNOWLEDGE_AREA_SCHEMA.values())),
    Migration(5, "learning_concept_areas", tuple(CONCEPT_AREA_SCHEMA.values())),
    Migration(6, "learning_declared_progress", tuple(PROGRESS_SCHEMA.values())),
    Migration(7, "learning_sessions", tuple(SESSION_SCHEMA.values())),
    Migration(8, "learning_evidence", tuple(EVIDENCE_SCHEMA.values())),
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
        raise ProfileError(
            "Learning database uses a newer unsupported schema; upgrade Cerebro.", "unsupported_learning_schema",
            details={"schema_version": version, "supported_schema_version": migrations[-1].version},
        )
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
