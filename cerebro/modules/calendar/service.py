"""Workspace-local Calendar event operations."""

from contextlib import contextmanager
from datetime import datetime, timedelta
import unicodedata
from uuid import UUID, uuid4

from cerebro.modules.text_search import text_rank
from cerebro.mutation import protect
from cerebro.module_sdk import Graph, ModuleError, workspace

from . import EVENT_TYPES, MAX_DESCRIPTION, MAX_LOCATION, MAX_TITLE, temporal
from .storage import database, graph_available
from .temporal import MAX_DAYS as MAX_DAYS, now as now

DEFAULT_LIMIT = 50
MAX_LIMIT = 100
MAX_OFFSET = 100_000
PREVIEW_LENGTH = 512

_SHORT_FIELDS = ("id", "title", "event_type", "all_day", "start_at", "end_at", "start_date", "end_date")
_EVENT_FIELDS = (*_SHORT_FIELDS, "description", "timezone", "location")
_TEMPORAL_FIELDS = ("all_day", "start_at", "end_at", "start_date", "end_date", "timezone")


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


def _event_type(value):
    if value not in EVENT_TYPES:
        raise ModuleError(f"Event type must be one of: {', '.join(EVENT_TYPES)}.", "invalid_arguments")
    return value


def _id(value):
    try:
        identifier = UUID(value)
        if identifier.version == 4:
            return str(identifier)
    except (AttributeError, TypeError, ValueError):
        pass
    raise ModuleError("A valid Calendar event UUIDv4 is required.", "invalid_uuid")


def _time_range(changes, current):
    fields = {field: changes.get(field, current.get(field)) for field in _TEMPORAL_FIELDS}
    if type(fields["all_day"]) is not bool:
        raise ModuleError("All-day mode must be a boolean.", "invalid_arguments")
    converting = bool(current) and fields["all_day"] != current["all_day"]
    if fields["all_day"]:
        for field in ("start_at", "end_at", "timezone"):
            if converting:
                fields[field] = changes.get(field)
            if fields[field] is not None:
                raise ModuleError("All-day events use calendar dates without timed fields or a timezone.",
                                  "invalid_arguments")
        start_date = changes.get("start_date") if converting else fields["start_date"]
        end_date = changes.get("end_date") if converting else fields["end_date"]
        if start_date is None:
            raise ModuleError("An all-day event requires a start date.", "invalid_arguments")
        first = temporal.parse_date(start_date)
        if end_date is None and (converting or not current):
            try:
                exclusive = first + timedelta(days=1)
            except OverflowError as exc:
                raise ModuleError("The exclusive end date exceeds the supported calendar.", "invalid_time_range") from exc
        else:
            exclusive = temporal.parse_date(end_date)
        if exclusive <= first:
            raise ModuleError("The exclusive end date must be after the start date.", "invalid_time_range")
        fields.update(start_date=first.isoformat(), end_date=exclusive.isoformat())
    else:
        for field in ("start_date", "end_date"):
            if converting:
                fields[field] = changes.get(field)
            if fields[field] is not None:
                raise ModuleError("Timed events use timestamps without all-day date fields.", "invalid_arguments")
        zone = temporal.parse_timezone(fields["timezone"]) if fields["timezone"] is not None else None
        if fields["start_at"] is None:
            raise ModuleError("A timed event requires a start timestamp.", "invalid_arguments")
        for field in ("start_at", "end_at"):
            if field in changes and fields[field] is not None:
                fields[field] = temporal.parse_instant(fields[field], zone)
        if fields["end_at"] is not None and fields["end_at"] <= fields["start_at"]:
            raise ModuleError("The end timestamp must be after the start timestamp.", "invalid_time_range")
    return fields


def _validate(changes, current):
    validated = _time_range(changes, current)
    if "title" in changes:
        validated["title"] = _text(changes["title"], "Title", MAX_TITLE)
    if "event_type" in changes:
        validated["event_type"] = _event_type(changes["event_type"])
    for field, limit in (("description", MAX_DESCRIPTION), ("location", MAX_LOCATION)):
        if field in changes:
            value = changes[field]
            validated[field] = _text(value, field.capitalize(), limit, multiline=True) if value is not None else None
    return validated


def _record(row):
    return {**row, "all_day": bool(row["all_day"])}


def _get(db, identifier, *, include_deleted=False):
    row = db.execute("SELECT * FROM events WHERE id=?", (identifier,)).fetchone()
    if row is None:
        raise ModuleError("Calendar event was not found in this workspace.", "event_not_found")
    if row["deleted_at"] is not None and not include_deleted:
        raise ModuleError("Calendar event is in Trash. Use --include-deleted or restore it.", "event_deleted")
    return _record(row)


def _check_view(view):
    if view not in {"short", "standard", "full"}:
        raise ModuleError("View must be short, standard, or full.", "invalid_arguments")


def _view(record, view):
    if view == "short":
        return {key: record[key] for key in _SHORT_FIELDS}
    if view == "standard":
        description = record.pop("description")
        record["description_preview"] = description[:PREVIEW_LENGTH] if description is not None else None
        record["description_truncated"] = description is not None and len(description) > PREVIEW_LENGTH
    return record


@contextmanager
def _write_event(root, identifier):
    with workspace(root) as canonical:
        result = {}
        with database(canonical, write=True) as db:
            yield db, result
            pending = db.execute("SELECT 1 FROM graph_outbox WHERE entity_uid=?", (identifier,)).fetchone()
        if pending:
            try:
                if graph_available(canonical):
                    Graph(canonical).sync("calendar")
            except Exception as exc:
                if isinstance(exc, ModuleError) and exc.code == "graph_not_initialized":
                    return
                raise ModuleError(
                    "The Calendar event committed. Graph synchronization is pending. Run cerebro graph sync.",
                    "graph_sync_pending", details={"id": identifier, "committed": True, "event": result},
                ) from exc


@protect
def create_event(root, *, title, event_type="event", description=None, location=None, all_day=False,
                 start_at=None, end_at=None, start_date=None, end_date=None, timezone=None):
    identifier = str(uuid4())
    event = _validate(
        dict(title=title, event_type=event_type, description=description, location=location, all_day=all_day,
             start_at=start_at, end_at=end_at, start_date=start_date, end_date=end_date, timezone=timezone),
        {},
    )
    with _write_event(root, identifier) as (db, result):
        stamp = temporal.timestamp(temporal.clock_now())
        db.execute(
            "INSERT INTO events (id, title, description, event_type, all_day, start_at, end_at, start_date, "
            "end_date, timezone, location, created_at, updated_at) VALUES (:id, :title, :description, "
            ":event_type, :all_day, :start_at, :end_at, :start_date, :end_date, :timezone, :location, :stamp, :stamp)",
            {**event, "id": identifier, "stamp": stamp},
        )
        result.update(_get(db, identifier))
    return result


def get_event(root, event_id, *, include_deleted=False, view="full"):
    identifier = _id(event_id)
    _check_view(view)
    with database(root) as db:
        return _view(_get(db, identifier, include_deleted=include_deleted), view)


def _later(previous):
    return temporal.timestamp(max(temporal.clock_now(), datetime.fromisoformat(previous) + datetime.resolution))


def _save(db, result, current, changes, reason="no_change"):
    effective = {field: value for field, value in changes.items() if current[field] != value}
    if not effective:
        result.update(current, changed=False, reason=reason)
        return
    if "updated_at" not in effective:
        effective["updated_at"] = _later(current["updated_at"])
    assignments = ", ".join(f"{field}=:{field}" for field in effective)
    db.execute(f"UPDATE events SET {assignments} WHERE id=:id", {**effective, "id": current["id"]})
    result.update(_record({**current, **effective}), changed=True)


@protect
def update_event(root, event_id, **changes):
    if not changes or not changes.keys() <= set(_EVENT_FIELDS) - {"id"}:
        raise ModuleError("Provide one or more supported Calendar event fields to update.", "invalid_arguments")
    identifier = _id(event_id)
    with _write_event(root, identifier) as (db, result):
        current = _get(db, identifier)
        _save(db, result, current, _validate(changes, current))
    return result


@protect
def delete_event(root, event_id, *, expected_updated_at=None):
    identifier = _id(event_id)
    with _write_event(root, identifier) as (db, result):
        current = _get(db, identifier, include_deleted=True)
        changes = {}
        if current["deleted_at"] is None:
            if expected_updated_at is not None and current["updated_at"] != expected_updated_at:
                raise ModuleError("Calendar event changed during confirmation. Review it and retry.", "event_changed")
            stamp = _later(current["updated_at"])
            changes = {"deleted_at": stamp, "updated_at": stamp}
        _save(db, result, current, changes, "already_deleted")
    return result


@protect
def restore_event(root, event_id):
    identifier = _id(event_id)
    with _write_event(root, identifier) as (db, result):
        current = _get(db, identifier, include_deleted=True)
        _save(db, result, current, {"deleted_at": None}, "already_restored")
    return result


def _timed_overlap(start, end):
    if start is not None and end is not None and start >= end:
        return "0", []
    conditions = []
    parameters = []
    if start is not None:
        lower = temporal.timestamp(start)
        conditions.append("(end_at>? OR (end_at IS NULL AND start_at>=?))")
        parameters.extend((lower, lower))
    if end is not None:
        conditions.append("start_at<?")
        parameters.append(temporal.timestamp(end))
    return " AND ".join(conditions) or "1", parameters


def _period_filter(period):
    ranges = period.timed_ranges or ((period.start, period.end),)
    timed = [_timed_overlap(start, end) for start, end in ranges]
    timed_conditions = " OR ".join(f"({condition})" for condition, _ in timed)
    timed_params = [value for _, parameters in timed for value in parameters]
    allday = ["all_day=1"]
    date_params = []
    if period.start_date is not None and period.end_date is not None and period.start_date >= period.end_date:
        allday.append("0")
    if period.start_date is not None:
        allday.append("end_date>?")
        date_params.append(period.start_date.isoformat())
    if period.end_date is not None:
        allday.append("start_date<?")
        date_params.append(period.end_date.isoformat())
    return f"all_day=0 AND ({timed_conditions})", timed_params, " AND ".join(allday), date_params


def _select_events(db, clauses, parameters, period, *, all_day, zone, kind, limit, offset, view, term):
    where = " AND ".join(clauses)
    if period.start_date is not None or period.end_date is not None:
        timed, timed_params, allday, date_params = _period_filter(period)
        # Separate indexed date and instant scans before sorting the combined page.
        branches = [(timed, timed_params)] if all_day is not True else []
        if all_day is not False:
            branches.append((allday, date_params))
    else:
        branches = [("1", [])]
    rank = "human_text_rank(title, description, location)"
    order = ""
    if term is not None:
        db.create_function("human_text_rank", 3, lambda *fields: text_rank(term, *fields), deterministic=True)
        where += f" AND {rank} IS NOT NULL"
        order = "search_rank, "
    count = sum(
        db.execute(f"SELECT count(*) FROM events WHERE {where} AND {condition}", (*parameters, *bounds)).fetchone()[0]
        for condition, bounds in branches
    )
    projection = ", ".join(_SHORT_FIELDS) if view == "short" else "*"
    if term is not None:
        projection += f", {rank} AS search_rank"
    queries = [f"SELECT {projection} FROM events WHERE {where} AND {condition}" for condition, _ in branches]
    arguments = [value for _, bounds in branches for value in (*parameters, *bounds)]
    direction = "DESC" if kind == "past" else "ASC"
    day_mode = "ASC" if kind == "past" else "DESC"
    db.create_function("calendar_local_date", 1, lambda value: temporal.local_start_date(value, zone),
                       deterministic=True)
    rows = db.execute(
        f"SELECT * FROM ({' UNION ALL '.join(queries)}) "
        f"ORDER BY {order}CASE WHEN all_day=1 THEN start_date ELSE calendar_local_date(start_at) END {direction}, "
        f"all_day {day_mode}, start_at {direction}, id ASC LIMIT ? OFFSET ?",
        (*arguments, limit, offset),
    ).fetchall()
    items = [_record(row) for row in rows]
    for item in items:
        item.pop("search_rank", None)
    return count, [_view(item, view) for item in items]


def list_events(root, *, kind="list", query=None, event_type=None, all_day=None, from_date=None, to_date=None,
                timezone=None, days=None, limit=DEFAULT_LIMIT, offset=0, view=None):
    relative = kind in temporal.RELATIVE_QUERIES
    reference = temporal.clock_now() if relative else None
    if kind not in (*temporal.RELATIVE_QUERIES, "list", "find", "trash_list"):
        raise ModuleError("Unsupported Calendar retrieval operation.", "invalid_arguments")
    if type(limit) is not int or type(offset) is not int or not 1 <= limit <= MAX_LIMIT or not 0 <= offset <= MAX_OFFSET:
        raise ModuleError(f"Limit must be 1–{MAX_LIMIT} and offset must be 0–{MAX_OFFSET}.", "invalid_arguments")
    if all_day is not None and type(all_day) is not bool:
        raise ModuleError("All-day filtering requires a boolean.", "invalid_arguments")
    if view is None:
        view = "short" if relative else "standard"
    _check_view(view)
    zone, source = temporal.effective_timezone(timezone)
    period = (temporal.relative_period(kind, reference, zone, days) if relative
              else temporal.date_period(from_date, to_date, zone))
    clauses = ["deleted_at IS NOT NULL" if kind == "trash_list" else "deleted_at IS NULL"]
    parameters = []
    if event_type is not None:
        clauses.append("event_type=?")
        parameters.append(_event_type(event_type))
    if all_day is not None:
        clauses.append("all_day=?")
        parameters.append(all_day)
    term = _text(query, "Query", MAX_TITLE) if query is not None else None
    with database(root) as db:
        count, items = _select_events(
            db, clauses, parameters, period, all_day=all_day, zone=zone, kind=kind,
            limit=limit, offset=offset, view=view, term=term,
        )
    next_offset = offset + limit
    response = {
        "items": items, "matching_count": count, "returned_count": len(items), "limit": limit, "offset": offset,
        "next_offset": next_offset if next_offset < count and next_offset <= MAX_OFFSET else None,
        "timezone": temporal.timezone_name(zone), "timezone_source": source, "period": period.as_dict(zone),
    }
    if relative:
        local = reference.astimezone(zone)
        response.update(reference_date=local.date().isoformat(), reference_datetime=local.isoformat())
    return response
