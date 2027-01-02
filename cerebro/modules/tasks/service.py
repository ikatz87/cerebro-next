"""Validate task inputs and apply workspace-local lifecycle operations."""

from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
import re
import unicodedata
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from cerebro.modules.text_search import bind_text_rank, register_text_rank
from cerebro.mutation import protect
from cerebro.module_sdk import Graph, ModuleError, workspace

from .storage import database

DEFAULT_LIMIT = 50
MAX_LIMIT = 100
MAX_OFFSET = 1_000_000
PREVIEW_LENGTH = 512
TITLE_LIMIT = 200
DESCRIPTION_LIMIT = 4000
ACTIVITY_LIMIT = 64

_PRIORITIES = ("low", "normal", "high")
_ACTIVE_FINISHED = ("active", "finished")
_ACTIVITY_KEY = re.compile(r"[a-z][a-z0-9_-]*(?:\.[a-z][a-z0-9_-]*)*")
_ISO_TIMESTAMP = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]{1,6})?)?"
    r"(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)
_SHORT_FIELDS = ("id", "title", "priority", "status", "due_at", "deleted_at")


def _text(value, field, limit, *, multiline=False):
    if (not isinstance(value, str) or len(value) > limit
            or any(unicodedata.category(char) in {"Cc", "Cs"} and (not multiline or char not in "\n\r\t")
                   for char in value)):
        raise ModuleError(f"{field} must be valid text of at most {limit} characters.", "invalid_arguments")
    if not multiline:
        value = value.strip()
        if not value:
            raise ModuleError(f"{field} must not be empty.", "invalid_arguments")
    return value


def _title(value):
    return _text(value, "Title", TITLE_LIMIT)


def _description(value):
    return None if value is None else _text(value, "Description", DESCRIPTION_LIMIT, multiline=True)


def _priority(value):
    if value not in _PRIORITIES:
        raise ModuleError("Priority must be low, normal, or high.", "invalid_arguments")
    return value


def validate_activity_key(value):
    if value is None:
        return None
    if not isinstance(value, str) or len(value) > ACTIVITY_LIMIT or not _ACTIVITY_KEY.fullmatch(value):
        raise ModuleError(
            "Activity key must be at most 64 characters, with dot-separated lowercase segments starting with a letter. "
            "Segments may contain ASCII letters, digits, underscores, and hyphens.",
            "invalid_arguments",
        )
    return value


def format_timestamp(value):
    return value.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _parse_timestamp(value, field):
    if value is None:
        return None
    message = f"{field} must be an ISO-8601 timestamp with an explicit UTC offset or Z."
    if not isinstance(value, str) or not _ISO_TIMESTAMP.fullmatch(value):
        raise ModuleError(message, "invalid_timestamp")
    try:
        return format_timestamp(datetime.fromisoformat(value))
    except (OverflowError, ValueError) as exc:
        raise ModuleError(message, "invalid_timestamp") from exc


def _validate_deadline_choice(due_at, due_date):
    if due_at is not None and due_date is not None:
        raise ModuleError("Provide either due_date or due_at, not both.", "invalid_arguments")


def _due_at(value):
    return _parse_timestamp(value, "Deadline")


def _due_date(value):
    if value is None:
        return None
    if isinstance(value, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        try:
            return date.fromisoformat(value).isoformat()
        except ValueError:
            pass
    raise ModuleError("Use a valid calendar date in YYYY-MM-DD format.", "invalid_date")


def _now():
    return format_timestamp(datetime.now(UTC))


def _later(previous):
    return format_timestamp(max(datetime.now(UTC), datetime.fromisoformat(previous) + timedelta(microseconds=1)))


def _validate_times(started_at, completed_at):
    if started_at is not None and completed_at is not None and completed_at < started_at:
        raise ModuleError("Completion time must be at or after start time.", "invalid_time_range")


def _uuid(value):
    try:
        identifier = UUID(value)
        if identifier.version == 4:
            return str(identifier)
    except (AttributeError, TypeError, ValueError):
        pass
    raise ModuleError("A valid Task UUIDv4 is required.", "invalid_uuid")


def _record(row):
    record = dict(row)
    record["status"] = "active" if record["completed_at"] is None else "finished"
    return record


def _get(db, identifier, *, include_deleted=False):
    row = db.execute("SELECT * FROM tasks WHERE id=?", (identifier,)).fetchone()
    if row is None:
        raise ModuleError("Task was not found in this workspace.", "task_not_found")
    if row["deleted_at"] is not None and not include_deleted:
        raise ModuleError("Task is in Trash. Use --include-deleted or restore it.", "task_deleted")
    return _record(row)


def _validate_view(view):
    if view not in ("short", "standard", "full"):
        raise ModuleError("View must be short, standard, or full.", "invalid_arguments")


def _review_time(timezone, *, local=False):
    if timezone is not None:
        try:
            zone = ZoneInfo(timezone)
        except (TypeError, ValueError, ZoneInfoNotFoundError) as exc:
            raise ModuleError("Provide a valid IANA timezone, such as UTC or Europe/Belgrade.", "invalid_timezone") from exc
    elif local:
        from cerebro.modules.calendar import temporal

        zone, source = temporal.effective_timezone(None)
        if source == "utc_fallback":
            return None
    else:
        return None
    return datetime.now(UTC).astimezone(zone)


def _is_overdue(record, review_time):
    if record["status"] != "active":
        return False
    if record.get("due_date") is not None:
        return date.fromisoformat(record["due_date"]) < review_time.date()
    return record["due_at"] is not None and datetime.fromisoformat(record["due_at"]) < review_time


def local_review(data):
    """Add local overdue indicators to a human task or page unless already reviewed."""
    records = data.get("items", [data])
    if not records or "overdue" in records[0]:
        return data
    review_time = _review_time(None, local=True)
    if review_time is None:
        return data
    reviewed = [{**record, "overdue": _is_overdue(record, review_time)} for record in records]
    return {**data, "items": reviewed} if "items" in data else reviewed[0]


def _view(record, view, review_time):
    if view == "short":
        fields = _SHORT_FIELDS
        if review_time is not None or record["due_date"] is not None:
            fields += ("due_date",)
        record = {key: record[key] for key in fields}
    elif view == "standard":
        description = record.pop("description")
        record["description_preview"] = description[:PREVIEW_LENGTH] if description is not None else None
        record["description_truncated"] = description is not None and len(description) > PREVIEW_LENGTH
    if review_time is not None:
        record["overdue"] = _is_overdue(record, review_time)
    return record


@contextmanager
def _write_task(root, identifier):
    with workspace(root) as canonical:
        result = {}
        with database(canonical, write=True) as db:
            yield db, result
            pending = db.execute("SELECT 1 FROM graph_outbox WHERE entity_uid=?", (identifier,)).fetchone()
        if pending:
            try:
                Graph(canonical).sync("tasks")
            except Exception as exc:
                raise ModuleError(
                    "The task record committed. Graph synchronization is pending. Run cerebro graph sync. "
                    "If Graph is uninitialized, run cerebro modules install tasks.",
                    "graph_sync_pending", details={"id": identifier, "committed": True, "task": result},
                ) from exc


@protect
def create_task(root, *, title, description=None, priority="normal", activity_key=None, due_at=None, due_date=None,
                status="active", started_at=None, completed_at=None):
    _validate_deadline_choice(due_at, due_date)
    if status not in _ACTIVE_FINISHED:
        raise ModuleError("Create status must be active or finished.", "invalid_arguments")
    if status == "active" and completed_at is not None:
        raise ModuleError("An active task cannot have a completion timestamp.", "invalid_time_range")
    record = {
        "id": str(uuid4()), "title": _title(title), "description": _description(description),
        "priority": _priority(priority), "activity_key": validate_activity_key(activity_key), "due_at": _due_at(due_at),
        "due_date": _due_date(due_date),
        "started_at": _parse_timestamp(started_at, "Start time"),
        "completed_at": _parse_timestamp(completed_at, "Completion time"),
    }
    with _write_task(root, record["id"]) as (db, result):
        stamp = _now()
        if status == "finished" and record["completed_at"] is None:
            record["completed_at"] = stamp
        _validate_times(record["started_at"], record["completed_at"])
        db.execute(
            "INSERT INTO tasks (id, title, description, priority, activity_key, due_at, due_date, started_at, "
            "completed_at, created_at, updated_at) VALUES (:id, :title, :description, :priority, :activity_key, "
            ":due_at, :due_date, :started_at, :completed_at, :stamp, :stamp)", {**record, "stamp": stamp},
        )
        result.update(_get(db, record["id"]))
    return result


def get_task(root, task_id, *, include_deleted=False, view="full", timezone=None):
    identifier = _uuid(task_id)
    _validate_view(view)
    review_time = _review_time(timezone)
    with database(root) as db:
        record = _get(db, identifier, include_deleted=include_deleted)
    return _view(record, view, review_time)


def list_tasks(root, *, status="active", priority=None, activity_key=None, query=None, due_before=None,
               due_after=None, due_date_before=None, due_date_after=None, deleted=False,
               limit=DEFAULT_LIMIT, offset=0, view="standard", timezone=None):
    if status not in (*_ACTIVE_FINISHED, "all"):
        raise ModuleError("Status must be active, finished, or all.", "invalid_arguments")
    if type(limit) is not int or type(offset) is not int or not 1 <= limit <= MAX_LIMIT or not 0 <= offset <= MAX_OFFSET:
        raise ModuleError(f"Limit must be 1–{MAX_LIMIT} and offset must be 0–{MAX_OFFSET}.", "invalid_arguments")
    _validate_view(view)
    review_time = _review_time(timezone)
    if (due_before is not None or due_after is not None) and (due_date_before is not None or due_date_after is not None):
        raise ModuleError("Cannot combine date-only and timestamp deadline bounds.", "invalid_arguments")
    due_before = _parse_timestamp(due_before, "Upper deadline bound")
    due_after = _parse_timestamp(due_after, "Lower deadline bound")
    due_date_before = _due_date(due_date_before)
    due_date_after = _due_date(due_date_after)
    for lower, upper in ((due_after, due_before), (due_date_after, due_date_before)):
        if lower is not None and upper is not None and upper < lower:
            raise ModuleError("Upper deadline bound must be at or after the lower bound.", "invalid_time_range")

    clauses = ["deleted_at IS NOT NULL" if deleted else "deleted_at IS NULL"]
    if status != "all":
        clauses.append("completed_at IS NULL" if status == "active" else "completed_at IS NOT NULL")
    parameters = []
    for clause, value in (
        ("priority=?", _priority(priority) if priority is not None else None),
        ("activity_key=?", validate_activity_key(activity_key)),
        ("due_at<=?", due_before),
        ("due_at>=?", due_after),
        ("due_date<=?", due_date_before),
        ("due_date>=?", due_date_after),
    ):
        if value is not None:
            clauses.append(clause)
            parameters.append(value)
    order = "created_at DESC, id ASC"
    if query is not None:
        term = _text(query, "Query", TITLE_LIMIT)
        rank = bind_text_rank(parameters, term, "title", "description")
        parameters.append(term)
        clauses.append(f"{rank} IS NOT NULL")
        order = f"{rank}, {order}"
    parameters.extend((limit + 1, offset))
    with database(root) as db:
        if query is not None:
            register_text_rank(db)
        rows = db.execute("SELECT * FROM tasks WHERE " + " AND ".join(clauses)
                          + f" ORDER BY {order} LIMIT ? OFFSET ?", parameters).fetchall()
    return {"items": [_view(_record(row), view, review_time) for row in rows[:limit]], "limit": limit, "offset": offset,
            "next_offset": offset + limit if len(rows) > limit and offset + limit <= MAX_OFFSET else None}


def _save(db, result, current, changes, *, reason="no_change"):
    effective = {field: value for field, value in changes.items() if current[field] != value}
    if not effective:
        result.update(current, changed=False, reason=reason)
        return
    if "updated_at" not in effective:
        effective["updated_at"] = _later(current["updated_at"])
    assignments = ", ".join(f"{field}=:{field}" for field in effective)
    db.execute(f"UPDATE tasks SET {assignments} WHERE id=:id", {**effective, "id": current["id"]})
    result.update(_record({**current, **effective}), changed=True)


_UPDATE_VALIDATORS = {"title": _title, "description": _description, "priority": _priority,
                      "activity_key": validate_activity_key, "due_at": _due_at, "due_date": _due_date}


@protect
def update_task(root, task_id, **changes):
    if not changes or not changes.keys() <= _UPDATE_VALIDATORS.keys():
        raise ModuleError("Provide one or more supported task fields to update.", "invalid_arguments")
    _validate_deadline_choice(changes.get("due_at"), changes.get("due_date"))
    validated = {field: _UPDATE_VALIDATORS[field](value) for field, value in changes.items()}
    if validated.get("due_at") is not None:
        validated["due_date"] = None
    elif validated.get("due_date") is not None:
        validated["due_at"] = None
    identifier = _uuid(task_id)
    with _write_task(root, identifier) as (db, result):
        _save(db, result, _get(db, identifier), validated)
    return result


@protect
def start_task(root, task_id, *, started_at=None):
    identifier = _uuid(task_id)
    stamp = _parse_timestamp(started_at, "Start time")
    with _write_task(root, identifier) as (db, result):
        current = _get(db, identifier)
        if current["completed_at"] is not None:
            raise ModuleError("Only active tasks can be started. Reopen the task first.", "task_finished")
        changes = {"started_at": stamp or _now()} if current["started_at"] is None else {}
        _save(db, result, current, changes, reason="already_started")
    return result


@protect
def finish_task(root, task_id, *, completed_at=None):
    identifier = _uuid(task_id)
    stamp = _parse_timestamp(completed_at, "Completion time")
    with _write_task(root, identifier) as (db, result):
        current = _get(db, identifier)
        changes = {}
        if current["completed_at"] is None:
            stamp = stamp or _now()
            _validate_times(current["started_at"], stamp)
            changes["completed_at"] = stamp
        _save(db, result, current, changes, reason="already_finished")
    return result


@protect
def reopen_task(root, task_id):
    identifier = _uuid(task_id)
    with _write_task(root, identifier) as (db, result):
        current = _get(db, identifier)
        changes = {"started_at": None, "completed_at": None} if current["completed_at"] is not None else {}
        _save(db, result, current, changes, reason="already_active")
    return result


@protect
def delete_task(root, task_id, *, expected_updated_at=None):
    identifier = _uuid(task_id)
    with _write_task(root, identifier) as (db, result):
        current = _get(db, identifier, include_deleted=True)
        changes = {}
        if current["deleted_at"] is None:
            if expected_updated_at is not None and current["updated_at"] != expected_updated_at:
                raise ModuleError("Task changed during confirmation. Review it and retry.", "task_changed")
            stamp = _later(current["updated_at"])
            changes = {"deleted_at": stamp, "updated_at": stamp}
        _save(db, result, current, changes, reason="already_deleted")
    return result


@protect
def restore_task(root, task_id):
    identifier = _uuid(task_id)
    with _write_task(root, identifier) as (db, result):
        _save(db, result, _get(db, identifier, include_deleted=True), {"deleted_at": None}, reason="already_restored")
    return result
