"""On-demand statistics from authoritative, non-deleted Tasks records."""

from datetime import UTC, date, datetime, time, timedelta
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from cerebro.module_sdk import ModuleError

from .service import format_timestamp, validate_activity_key
from .storage import database

DEFAULT_TIMEZONE = "UTC"
_ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_HOURS = tuple(f"{hour:02d}" for hour in range(24))
_DAY = timedelta(days=1)
_RULES = {
    "active": "Current non-deleted tasks without a completion timestamp. Only the activity filter applies.",
    "finished": "Non-deleted tasks with a completion timestamp. Activity and local completion-date filters apply.",
    "duration": "UTC elapsed seconds between known start and completion. Only records with both times contribute.",
    "grouping": "Local completion weekdays and hours use the selected timezone. Repeated hours share a bucket.",
}


def _day(value):
    if value is None:
        return None
    try:
        if isinstance(value, str) and _ISO_DATE.fullmatch(value):
            return date.fromisoformat(value)
    except ValueError:
        pass
    raise ModuleError("Completion period dates must use YYYY-MM-DD.", "invalid_stats_period")


def _timezone(name):
    try:
        return ZoneInfo(name)
    except (TypeError, ValueError, ZoneInfoNotFoundError) as exc:
        raise ModuleError("Provide a valid IANA timezone, such as UTC or Europe/Belgrade.", "invalid_timezone") from exc


def _local_parts(value, zone):
    instant = datetime.fromisoformat(value)
    try:
        local = instant.astimezone(zone)
        return local.toordinal(), local.hour
    except OverflowError:
        # An offset can carry an extreme UTC date outside datetime's calendar.
        # Shift by one day to read its local offset and recover its day ordinal.
        shift = 1 if instant.year == date.min.year else -1
        local = (instant + shift * _DAY).astimezone(zone)
        return local.toordinal() - shift, local.hour


def _utc_boundary(day, zone, *, latest=False):
    if day is None:
        return None
    midnight = datetime.combine(day, time.min)
    try:
        earlier, later = sorted(midnight.replace(tzinfo=zone, fold=fold).astimezone(UTC) for fold in (0, 1))
    except OverflowError:
        # No representable UTC lower bound for the first local calendar date.
        return None
    if earlier == later or earlier.astimezone(zone).replace(tzinfo=None) == midnight:
        return format_timestamp(later if latest else earlier)

    # A skipped midnight rounds to opposite sides of an offset change. Find
    # the first instant on or after the desired local date, even if a jump
    # began on the previous date or skipped the full calendar day.
    while later - earlier > datetime.resolution:
        middle = earlier + (later - earlier) // 2
        if middle.astimezone(zone).date() < day:
            earlier = middle
        else:
            later = middle
    return format_timestamp(later)


def _elapsed_seconds(start, finish):
    if start is None:
        return None
    return (datetime.fromisoformat(finish) - datetime.fromisoformat(start)).total_seconds()


def _finished_period(db, conditions, params, start, end, start_utc, end_utc, zone):
    where = [*conditions, "completed_at IS NOT NULL"]
    values = list(params)
    if start is not None or end is not None:
        # UTC range lookups keep indexes usable. Compare exact local dates as
        # well, since clocks can move backwards across a date boundary.
        db.create_function("local_day", 1, lambda stamp: _local_parts(stamp, zone)[0], deterministic=True)
        for clause, bound in (
            ("completed_at>=?", start_utc),
            ("completed_at<?", end_utc),
            ("local_day(completed_at)>=?", start.toordinal() if start is not None else None),
            ("local_day(completed_at)<=?", end.toordinal() if end is not None else None),
        ):
            if bound is not None:
                where.append(clause)
                values.append(bound)
    return " AND ".join(where), values


def _group_counts(db, group_by, zone, where, values, by_activity):
    if group_by == "activity":
        return by_activity
    if group_by is None:
        return None
    labels = _WEEKDAYS if group_by == "weekday" else _HOURS

    def bucket(stamp):
        ordinal, hour = _local_parts(stamp, zone)
        return (ordinal - 1) % 7 if group_by == "weekday" else hour

    db.create_function("completion_bucket", 1, bucket, deterministic=True)
    counts = dict(db.execute(
        f"SELECT completion_bucket(completed_at) AS bucket, count(*) FROM tasks WHERE {where} GROUP BY bucket",
        values,
    ))
    return {label: counts.get(index, 0) for index, label in enumerate(labels)}


def task_stats(root, *, activity_key=None, from_date=None, to_date=None, timezone=DEFAULT_TIMEZONE, group_by=None):
    activity_key = validate_activity_key(activity_key)
    start, end = _day(from_date), _day(to_date)
    if start is not None and end is not None and start > end:
        raise ModuleError("Completion period end date must be at or after its start date.", "invalid_stats_period")
    zone = _timezone(timezone)
    if group_by not in (None, "weekday", "hour", "activity"):
        raise ModuleError("Group must be weekday, hour, or activity.", "invalid_arguments")
    start_utc = _utc_boundary(start, zone)
    end_utc = _utc_boundary(end + _DAY, zone, latest=True) if end is not None and end < date.max else None

    conditions = ["deleted_at IS NULL"]
    params = []
    if activity_key is not None:
        conditions.append("activity_key=?")
        params.append(activity_key)
    with database(root) as db:
        active_where = " AND ".join(conditions)
        active = db.execute(
            f"SELECT count(*) FROM tasks WHERE {active_where} AND completed_at IS NULL", params,
        ).fetchone()[0]
        where, values = _finished_period(db, conditions, params, start, end, start_utc, end_utc, zone)
        db.create_function("elapsed_seconds", 2, _elapsed_seconds, deterministic=True)
        finished, known, average, earliest, latest = db.execute(
            f"SELECT count(*), count(started_at), avg(elapsed_seconds(started_at, completed_at)), "
            f"min(completed_at), max(completed_at) FROM tasks WHERE {where}", values,
        ).fetchone()
        by_activity = dict(db.execute(
            f"SELECT activity_key, count(*) FROM tasks WHERE {where} GROUP BY activity_key ORDER BY activity_key",
            values,
        ))
        unclassified = by_activity.pop(None, 0)
        groups = _group_counts(db, group_by, zone, where, values, by_activity)

    return {
        "active_count": active,
        "finished_count": finished,
        "known_duration_count": known,
        "unknown_duration_count": finished - known,
        "average_elapsed_seconds": average,
        "finished_by_activity": by_activity,
        "unclassified_finished_count": unclassified,
        "filters": {"activity_key": activity_key, "from": from_date, "to": to_date},
        "timezone": zone.key,
        "period": {"start_utc": start_utc, "end_utc_exclusive": end_utc},
        "counting_rules": dict(_RULES),
        "coverage": {"earliest_completed_at": earliest, "latest_completed_at": latest},
        "duration_unit": "seconds",
        "group_by": group_by,
        "groups": groups,
    }
