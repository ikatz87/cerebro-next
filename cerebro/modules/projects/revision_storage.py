"""Append-only full snapshots of individual project records."""

from datetime import UTC, datetime
from uuid import uuid4

from cerebro.module_sdk import ModuleError

from .fields import RecordType


REVISION_SCHEMA = {
    "project_record_revisions": (
        "CREATE TABLE project_record_revisions ("
        "id TEXT PRIMARY KEY NOT NULL CHECK (length(id) = 36 AND instr(id, char(0)) = 0 "
        "AND substr(id, 9, 1) = '-' AND substr(id, 14, 1) = '-' "
        "AND substr(id, 19, 1) = '-' AND substr(id, 24, 1) = '-' "
        "AND substr(id, 15, 1) = '4' AND substr(id, 20, 1) IN ('8', '9', 'a', 'b') "
        "AND length(replace(id, '-', '')) = 32 AND replace(id, '-', '') NOT GLOB '*[^0-9a-f]*'), "
        "record_id TEXT NOT NULL REFERENCES project_records(id), "
        "revision_number INTEGER NOT NULL CHECK (typeof(revision_number) = 'integer' AND revision_number > 0), "
        f"record_type TEXT NOT NULL CHECK (record_type IN ({', '.join(repr(value.value) for value in RecordType)})), "
        "title TEXT NOT NULL CHECK (title <> ''), content TEXT NOT NULL CHECK (content <> ''), "
        "source TEXT, changed_by TEXT, change_reason TEXT, "
        "operation TEXT NOT NULL CHECK (operation IN ('migration_baseline', 'create', 'update', 'delete', 'restore', "
        "'rollback')), created_at TEXT NOT NULL, record_updated_at TEXT NOT NULL, record_deleted_at TEXT, "
        "restored_from_revision_id TEXT REFERENCES project_record_revisions(id), "
        "CHECK ((operation = 'rollback') = (restored_from_revision_id IS NOT NULL)), "
        "UNIQUE (record_id, revision_number))"
    ),
    "project_record_revisions_validate_insert": (
        "CREATE TRIGGER project_record_revisions_validate_insert BEFORE INSERT ON project_record_revisions "
        "BEGIN "
        "SELECT RAISE(ABORT, 'Revision numbers must be sequential') "
        "WHERE NEW.revision_number <> COALESCE((SELECT MAX(revision_number) FROM project_record_revisions "
        "WHERE record_id = NEW.record_id), 0) + 1; "
        "SELECT RAISE(ABORT, 'Rollback source must be a previous revision of the same record') "
        "WHERE NEW.restored_from_revision_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM project_record_revisions "
        "WHERE id = NEW.restored_from_revision_id AND record_id = NEW.record_id "
        "AND revision_number < NEW.revision_number); END"
    ),
    "project_record_revisions_prevent_update": (
        "CREATE TRIGGER project_record_revisions_prevent_update BEFORE UPDATE ON project_record_revisions "
        "BEGIN SELECT RAISE(ABORT, 'Project record revisions are immutable'); END"
    ),
    "project_record_revisions_prevent_delete": (
        "CREATE TRIGGER project_record_revisions_prevent_delete BEFORE DELETE ON project_record_revisions "
        "BEGIN SELECT RAISE(ABORT, 'Project record revisions are immutable'); END"
    ),
}


def append_revision(db, record_id, operation, *, changed_by=None, change_reason=None,
                    restored_from_revision_id=None, created_at=None):
    """Snapshot the materialized record inside the caller's write transaction."""
    created_at = created_at or datetime.now(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")
    row = db.execute(
        "INSERT INTO project_record_revisions (id, record_id, revision_number, record_type, title, content, source, "
        "changed_by, change_reason, operation, created_at, record_updated_at, record_deleted_at, "
        "restored_from_revision_id) "
        "SELECT ?, id, COALESCE((SELECT MAX(revision_number) FROM project_record_revisions WHERE record_id = ?), 0) + 1, "
        "record_type, title, content, source, ?, ?, ?, ?, updated_at, deleted_at, ? "
        "FROM project_records WHERE id = ? RETURNING id, revision_number",
        (str(uuid4()), record_id, changed_by, change_reason, operation, created_at, restored_from_revision_id, record_id),
    ).fetchone()
    return _revision_identity(row)


def current_revision(db, record_id):
    row = db.execute(
        "SELECT id, revision_number FROM project_record_revisions WHERE record_id = ? "
        "ORDER BY revision_number DESC LIMIT 1", (record_id,),
    ).fetchone()
    return _revision_identity(row)


def _revision_identity(row):
    if row is None:
        raise ModuleError("Project record is missing its current revision.", "projects_database_error")
    return {"current_revision_id": row[0], "current_revision_number": row[1]}
