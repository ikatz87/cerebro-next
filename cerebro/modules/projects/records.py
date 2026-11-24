"""Structured, passive project memory and its independent Trash lifecycle."""

from uuid import uuid4

from cerebro.module_sdk import ModuleError

from .fields import normalize_record_type, record_text
from .service import _fold, _get, _identifier, _timestamp
from .storage import transaction


DEFAULT_LIMIT = 50
MAX_LIMIT = 100
MAX_OFFSET = 1_000_000
_EDITABLE_FIELDS = {"record_type", "title", "content", "source"}


def _active_project(db, project_id):
    project = _get(db, project_id, include_deleted=True)
    if project["deleted_at"] is not None:
        raise ModuleError("Parent project is in Trash. Restore it before accessing its records.", "project_deleted")


def _get_record(db, identifier, *, include_deleted=False):
    row = db.execute("SELECT * FROM project_records WHERE id=?", (identifier,)).fetchone()
    if row is None:
        raise ModuleError("Project record was not found in this workspace.", "record_not_found")
    _active_project(db, row["project_id"])
    if row["deleted_at"] is not None and not include_deleted:
        raise ModuleError("Project record is in Trash. Use --include-deleted or restore it.", "record_deleted")
    return dict(row)


def _normalize(field, value):
    if field == "record_type":
        return normalize_record_type(value)
    if value is None and field in {"source", "created_by"}:
        return None
    return record_text(value, field)


def create_record(root, *, project_id, record_type, title, content, source=None, created_by=None):
    project_id = _identifier(project_id)
    fields = dict(record_type=record_type, title=title, content=content, source=source, created_by=created_by)
    data = {field: _normalize(field, value) for field, value in fields.items()}
    identifier = str(uuid4())
    with transaction(root, write=True) as db:
        _active_project(db, project_id)
        stamp = _timestamp()
        db.execute(
            "INSERT INTO project_records "
            "(id, project_id, record_type, title, content, source, created_by, created_at, updated_at) "
            "VALUES (:id, :project_id, :record_type, :title, :content, :source, :created_by, :stamp, :stamp)",
            data | {"id": identifier, "project_id": project_id, "stamp": stamp},
        )
        return _get_record(db, identifier)


def get_record(root, identifier, *, include_deleted=False):
    identifier = _identifier(identifier, "project record")
    with transaction(root) as db:
        return _get_record(db, identifier, include_deleted=include_deleted)


def list_records(root, *, project_id, record_type=None, query=None, include_deleted=False, trash=False,
                 limit=DEFAULT_LIMIT, offset=0):
    project_id = _identifier(project_id)
    if type(limit) is not int or type(offset) is not int or not 1 <= limit <= MAX_LIMIT or not 0 <= offset <= MAX_OFFSET:
        raise ModuleError(f"Limit must be 1–{MAX_LIMIT} and offset must be 0–{MAX_OFFSET}.", "invalid_arguments")
    conditions = ["project_id = ?"]
    parameters = [project_id]
    if trash:
        conditions.append("deleted_at IS NOT NULL")
    elif not include_deleted:
        conditions.append("deleted_at IS NULL")
    if record_type is not None:
        conditions.append("record_type = ?")
        parameters.append(normalize_record_type(record_type))
    if query is not None:
        conditions.append("(instr(fold(title), ?) > 0 OR instr(fold(content), ?) > 0 "
                          "OR instr(fold(COALESCE(source, '')), ?) > 0)")
        folded_query = _fold(record_text(query, "query"))
        parameters.extend([folded_query] * 3)
    where = " AND ".join(conditions)
    with transaction(root) as db:
        _active_project(db, project_id)
        if query is not None:
            db.create_function("fold", 1, _fold, deterministic=True)
        return [
            dict(row) for row in db.execute(
                f"SELECT * FROM project_records WHERE {where} ORDER BY created_at DESC, id ASC LIMIT ? OFFSET ?",
                (*parameters, limit, offset),
            )
        ]


def update_record(root, identifier, **fields):
    identifier = _identifier(identifier, "project record")
    if not fields:
        raise ModuleError("Supply at least one record field to set or clear.", "invalid_arguments")
    if fields.keys() - _EDITABLE_FIELDS:
        raise ModuleError("Only record_type, title, content, and source can be updated.", "invalid_arguments")
    changes = {field: _normalize(field, value) for field, value in fields.items()}
    with transaction(root, write=True) as db:
        current = _get_record(db, identifier)
        if all(current[field] == value for field, value in changes.items()):
            return current
        assignments = ", ".join(f"{field}=:{field}" for field in changes)
        db.execute(f"UPDATE project_records SET {assignments}, updated_at=:updated_at WHERE id=:id",
                   changes | {"id": identifier, "updated_at": _timestamp(current["updated_at"])})
        return _get_record(db, identifier)


def delete_record(root, identifier, *, expected_updated_at=None):
    return _set_deleted(root, identifier, deleted=True, expected_updated_at=expected_updated_at)


def restore_record(root, identifier):
    return _set_deleted(root, identifier, deleted=False)


def _set_deleted(root, identifier, *, deleted, expected_updated_at=None):
    identifier = _identifier(identifier, "project record")
    with transaction(root, write=True) as db:
        current = _get_record(db, identifier, include_deleted=True)
        if deleted and current["deleted_at"] is not None:
            raise ModuleError("Project record is already in Trash.", "record_deleted")
        if not deleted and current["deleted_at"] is None:
            raise ModuleError("Project record is not in Trash.", "record_not_deleted")
        if expected_updated_at is not None and current["updated_at"] != expected_updated_at:
            raise ModuleError("Project record changed during confirmation. Review it and retry.", "record_changed")
        stamp = _timestamp(current["updated_at"])
        db.execute("UPDATE project_records SET deleted_at=?, updated_at=? WHERE id=?",
                   (stamp if deleted else None, stamp, identifier))
        return _get_record(db, identifier, include_deleted=True)
