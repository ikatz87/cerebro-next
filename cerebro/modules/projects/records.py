"""Structured, passive project memory and its independent Trash lifecycle."""

from datetime import date, datetime, time
from enum import StrEnum
import re
from uuid import uuid4

from cerebro.modules.text_search import register_text_rank
from cerebro.mutation import protect
from cerebro.module_sdk import ModuleError

from .fields import normalize_record_type, record_text
from .revision_storage import append_revision, current_revision
from .service import _fold, _get, _identifier, _timestamp
from .storage import transaction


DEFAULT_LIMIT = 50
MAX_LIMIT = 100
MAX_OFFSET = 1_000_000
PREVIEW_LENGTH = 512


class DateField(StrEnum):
    CREATED = "created"
    UPDATED = "updated"

    @property
    def column(self):
        return f"{self.value}_at"


class View(StrEnum):
    SHORT = "short"
    STANDARD = "standard"
    FULL = "full"


EDITABLE_FIELDS = ("record_type", "title", "content", "source")


def _active_project(db, project_id):
    project = _get(db, project_id, include_deleted=True)
    if project["deleted_at"] is not None:
        raise ModuleError("Parent project is in Trash. Restore it before accessing its records.", "project_deleted")


def _get_record(db, identifier, *, include_deleted=False, view=View.FULL):
    row = db.execute(
        f"SELECT {_projection(view)} FROM project_records WHERE id=?", (identifier,),
    ).fetchone()
    if row is None:
        raise ModuleError("Project record was not found in this workspace.", "record_not_found")
    _active_project(db, row["project_id"])
    if not include_deleted:
        _require_active_record(row)
    result = _project_row(row, view)
    if View(view) is View.FULL:
        result.update(current_revision(db, identifier))
    return result


def _require_active_record(record):
    if record["deleted_at"] is not None:
        raise ModuleError("Project record is in Trash. Use --include-deleted or restore it.", "record_deleted")


def change_metadata(changed_by, change_reason):
    return {field: record_text(value, field) if value is not None else None
            for field, value in {"changed_by": changed_by, "change_reason": change_reason}.items()}


def validate_expected_revision(expected_revision):
    if expected_revision is not None and (type(expected_revision) is not int or expected_revision < 1):
        raise ModuleError("Expected revision must be a positive integer.", "invalid_arguments")


def check_expected_revision(record, expected_revision):
    validate_expected_revision(expected_revision)
    actual = record["current_revision_number"]
    if expected_revision is not None and actual != expected_revision:
        raise ModuleError(
            "Project record revision changed. Read the current record and retry.",
            "revision_conflict",
            details={"record_id": record.get("record_id", record.get("id")), "expected_revision": expected_revision,
                     "actual_revision": actual, "current_revision_id": record["current_revision_id"]},
        )


def _normalize(field, value):
    if field == "record_type":
        return normalize_record_type(value)
    if value is None and field in {"source", "created_by"}:
        return None
    return record_text(value, field)


@protect
def create_record(root, *, project_id, record_type, title, content, source=None, created_by=None, change_reason=None):
    project_id = _identifier(project_id)
    fields = dict(record_type=record_type, title=title, content=content, source=source, created_by=created_by)
    data = {field: _normalize(field, value) for field, value in fields.items()}
    metadata = change_metadata(created_by, change_reason)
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
        append_revision(db, identifier, "create", **metadata)
        return _get_record(db, identifier)


def get_record(root, identifier, *, include_deleted=False, view=View.FULL):
    identifier = _identifier(identifier, "project record")
    with transaction(root) as db:
        return _get_record(db, identifier, include_deleted=include_deleted, view=view)


def _boundary(value, *, upper=False):
    if value is None:
        return None
    try:
        if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            stamp = datetime.combine(date.fromisoformat(value), time.max if upper else time.min)
        elif re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{1,6})?(Z|\+00:00)", value,
        ):
            stamp = datetime.fromisoformat(value).replace(tzinfo=None)
        else:
            raise ValueError(value)
    except (TypeError, ValueError) as exc:
        raise ModuleError("Use YYYY-MM-DD or a UTC timestamp YYYY-MM-DDTHH:MM:SS[.ffffff]Z.",
                          "invalid_arguments") from exc
    return stamp.isoformat(timespec="microseconds") + "Z"


def _filters(*, record_type=None, types=None, query=None, from_date=None, to_date=None,
             date_field=DateField.CREATED):
    if record_type is not None and types is not None:
        raise ModuleError("Use either --type or --types.", "invalid_arguments")
    if types is not None:
        record_types = list(dict.fromkeys(normalize_record_type(value.strip()) for value in types.split(",")))
    else:
        record_types = [] if record_type is None else [normalize_record_type(record_type)]
    lower = _boundary(from_date)
    upper = _boundary(to_date, upper=True)
    if lower is not None and upper is not None and lower > upper:
        raise ModuleError("--from must be at or before --to.", "invalid_arguments")
    return {
        "types": record_types, "query": None if query is None else record_text(query, "query"),
        "from": lower, "to": upper, "date_field": DateField(date_field).value,
    }


def _selection(db, project_id, filters, *, include_deleted=False, trash=False):
    if project_id is None:
        conditions = ["project_id IN (SELECT id FROM projects WHERE deleted_at IS NULL)"]
        parameters = []
    else:
        conditions = ["project_id = ?"]
        parameters = [project_id]
    if trash:
        conditions.append("deleted_at IS NOT NULL")
    elif not include_deleted:
        conditions.append("deleted_at IS NULL")
    if types := filters["types"]:
        placeholders = ", ".join("?" for _ in types)
        conditions.append(f"record_type IN ({placeholders})")
        parameters.extend(types)
    rank, rank_parameters = None, ()
    if filters["query"] is not None:
        register_text_rank(db)
        db.create_function("fold", 1, _fold, deterministic=True)
        rank_parameters = (_fold(filters["query"]), filters["query"])
        rank = "CASE WHEN instr(fold(COALESCE(source, '')), ?) > 0 THEN 0 "
        rank += "ELSE human_text_rank(?, title, content) END"
        conditions.append(f"({rank}) IS NOT NULL")
        parameters.extend(rank_parameters)
    column = DateField(filters["date_field"]).column
    for boundary, operator in (("from", ">="), ("to", "<=")):
        if filters[boundary] is not None:
            conditions.append(f"{column} {operator} ?")
            parameters.append(filters[boundary])
    return " AND ".join(conditions), parameters, rank, rank_parameters


def _projection(view):
    view = View(view)
    if view is View.FULL:
        return "project_records.*"
    short = "project_records.id, project_id, record_type, title, deleted_at"
    if view is View.SHORT:
        return short
    return (f"{short}, substr(content, 1, {PREVIEW_LENGTH}) AS content_preview, "
            f"length(content) > {PREVIEW_LENGTH} AS content_truncated, "
            "source, created_by, created_at, updated_at")


def _project_row(row, view):
    result = dict(row)
    if View(view) is View.STANDARD:
        result["content_truncated"] = bool(result["content_truncated"])
    return result


def _select_records(db, selection, *, limit, offset=0, sort=DateField.CREATED, view=View.FULL):
    where, parameters, rank, rank_parameters = selection
    column = DateField(sort).column
    relevance = f", ({rank}) AS relevance" if rank is not None else ""
    rank_order = "relevance, " if rank is not None else ""
    # Select the ordered page before projecting record text.
    rows = db.execute(
        f"WITH page AS (SELECT id, {column} AS stamp{relevance} FROM project_records WHERE {where} "
        f"ORDER BY {rank_order}{column} DESC, id ASC LIMIT ? OFFSET ?) "
        f"SELECT {_projection(view)} FROM page JOIN project_records ON project_records.id = page.id "
        f"ORDER BY {rank_order}page.stamp DESC, page.id ASC",
        (*rank_parameters, *parameters, limit, offset),
    )
    return (_project_row(row, view) for row in rows)


def _validate_page(limit, offset=0):
    if type(limit) is not int or type(offset) is not int or not 1 <= limit <= MAX_LIMIT or not 0 <= offset <= MAX_OFFSET:
        raise ModuleError(f"Limit must be 1–{MAX_LIMIT} and offset must be 0–{MAX_OFFSET}.", "invalid_arguments")


def list_records(root, *, project_id, record_type=None, types=None, query=None, include_deleted=False,
                 trash=False, limit=DEFAULT_LIMIT, offset=0, from_date=None, to_date=None,
                 date_field=DateField.CREATED, sort=DateField.CREATED, view=View.FULL):
    project_id = _identifier(project_id)
    _validate_page(limit, offset)
    filters = _filters(record_type=record_type, types=types, query=query, from_date=from_date,
                       to_date=to_date, date_field=date_field)
    with transaction(root) as db:
        _active_project(db, project_id)
        selection = _selection(db, project_id, filters, include_deleted=include_deleted, trash=trash)
        return list(_select_records(db, selection, limit=limit, offset=offset, sort=sort, view=view))


def search_records(root, query, *, limit):
    """Search structured memory across active projects in this workspace."""
    _validate_page(limit)
    filters = _filters(query=query)
    with transaction(root) as db:
        selection = _selection(db, None, filters)
        return list(_select_records(db, selection, limit=limit, view=View.STANDARD))


def _apply_content(db, current, changes, operation, **revision_metadata):
    if all(current[field] == value for field, value in changes.items()):
        return current
    identifier = current["id"]
    assignments = ", ".join(f"{field}=:{field}" for field in changes)
    db.execute(f"UPDATE project_records SET {assignments}, updated_at=:updated_at WHERE id=:id",
               changes | {"id": identifier, "updated_at": _timestamp(current["updated_at"])})
    append_revision(db, identifier, operation, **revision_metadata)
    return _get_record(db, identifier)


@protect
def update_record(root, identifier, *, expected_revision=None, changed_by=None, change_reason=None, **fields):
    identifier = _identifier(identifier, "project record")
    if not fields:
        raise ModuleError("Supply at least one record field to set or clear.", "invalid_arguments")
    if fields.keys() - set(EDITABLE_FIELDS):
        raise ModuleError("Only record_type, title, content, and source can be updated.", "invalid_arguments")
    changes = {field: _normalize(field, value) for field, value in fields.items()}
    metadata = change_metadata(changed_by, change_reason)
    with transaction(root, write=True) as db:
        current = _get_record(db, identifier, include_deleted=True)
        check_expected_revision(current, expected_revision)
        _require_active_record(current)
        return _apply_content(db, current, changes, "update", **metadata)


@protect
def delete_record(root, identifier, *, expected_updated_at=None, expected_revision=None,
                  changed_by=None, change_reason=None):
    return _set_deleted(root, identifier, deleted=True, expected_updated_at=expected_updated_at,
                        expected_revision=expected_revision, changed_by=changed_by, change_reason=change_reason)


@protect
def restore_record(root, identifier, *, expected_revision=None, changed_by=None, change_reason=None):
    return _set_deleted(root, identifier, deleted=False, expected_revision=expected_revision,
                        changed_by=changed_by, change_reason=change_reason)


def _set_deleted(root, identifier, *, deleted, expected_revision, changed_by, change_reason, expected_updated_at=None):
    identifier = _identifier(identifier, "project record")
    metadata = change_metadata(changed_by, change_reason)
    with transaction(root, write=True) as db:
        current = _get_record(db, identifier, include_deleted=True)
        check_expected_revision(current, expected_revision)
        if deleted and current["deleted_at"] is not None:
            raise ModuleError("Project record is already in Trash.", "record_deleted")
        if not deleted and current["deleted_at"] is None:
            raise ModuleError("Project record is not in Trash.", "record_not_deleted")
        if expected_updated_at is not None and current["updated_at"] != expected_updated_at:
            raise ModuleError("Project record changed during confirmation. Review it and retry.", "record_changed")
        stamp = _timestamp(current["updated_at"])
        db.execute("UPDATE project_records SET deleted_at=?, updated_at=? WHERE id=?",
                   (stamp if deleted else None, stamp, identifier))
        append_revision(db, identifier, "delete" if deleted else "restore", **metadata)
        return _get_record(db, identifier, include_deleted=True)
