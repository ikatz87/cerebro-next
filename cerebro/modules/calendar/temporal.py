"""Calendar date, instant, and timezone semantics."""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
import os
from pathlib import Path
import re
from zoneinfo import TZPATH, ZoneInfo, ZoneInfoNotFoundError

from cerebro.module_sdk import ModuleError

MAX_DAYS = 366
RELATIVE_QUERIES = ("today", "tomorrow", "week", "month", "upcoming", "past")
_DAY = timedelta(days=1)
_ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_ISO_TIMESTAMP = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]{1,6})?)?"
    r"(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)
_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def clock_now():
    return datetime.now(UTC)


def timestamp(value):
    return value.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def parse_date(value):
    try:
        if isinstance(value, str) and _ISO_DATE.fullmatch(value):
            return date.fromisoformat(value)
    except ValueError:
        pass
    raise ModuleError("Calendar dates must use YYYY-MM-DD.", "invalid_date")


def parse_timezone(name):
    if name == "UTC":
        return UTC
    try:
        if name.startswith(("posix/", "right/")) or name in {"localtime", "posixrules"}:
            raise ValueError
        return ZoneInfo(name)
    except (AttributeError, OSError, TypeError, ValueError, ZoneInfoNotFoundError) as exc:
        raise ModuleError("Provide a valid IANA timezone, such as UTC or Europe/Belgrade.",
                          "invalid_timezone") from exc


def _path_timezone(path):
    resolved = path.resolve(strict=True)
    for directory in TZPATH:
        if resolved.is_relative_to(directory):
            return parse_timezone(str(resolved.relative_to(directory)))
    return None


def _system_timezone():
    setting = os.environ.get("TZ")
    if setting is not None:
        name = setting.removeprefix(":")
        try:
            return _path_timezone(Path(name)) if name.startswith("/") else parse_timezone(name)
        except (ModuleError, OSError, RuntimeError):
            return None

    localtime = Path("/etc/localtime")
    try:
        zone = _path_timezone(localtime)
        if zone is not None:
            return zone
        # Some Linux distributions install a regular file and name it separately.
        name = Path("/etc/timezone").read_text(encoding="utf-8").strip()
        zone = parse_timezone(name)
        for directory in TZPATH:
            zonefile = Path(directory) / name
            if zonefile.is_file():
                return zone if zonefile.read_bytes() == localtime.read_bytes() else None
    except (ModuleError, OSError, RuntimeError, UnicodeError):
        pass
    return None


def effective_timezone(name):
    if name is not None:
        return parse_timezone(name), "explicit"
    zone = _system_timezone()
    return (zone, "system") if zone is not None else (UTC, "utc_fallback")


def timezone_name(zone):
    return getattr(zone, "key", "UTC")


def parse_instant(value, zone=None):
    message = "Event times must be ISO-8601 timestamps with an explicit UTC offset or Z."
    if not isinstance(value, str) or not _ISO_TIMESTAMP.fullmatch(value):
        raise ModuleError(message, "invalid_timestamp")
    try:
        supplied = datetime.fromisoformat(value)
        instant = supplied.astimezone(UTC)
        actual = instant.astimezone(zone) if zone is not None else supplied
    except (OverflowError, ValueError) as exc:
        raise ModuleError(message, "invalid_timestamp") from exc
    if supplied.replace(tzinfo=None) != actual.replace(tzinfo=None) or supplied.utcoffset() != actual.utcoffset():
        raise ModuleError("The timestamp's local time or offset does not match the event timezone.",
                          "invalid_timestamp")
    return timestamp(instant)


def now(timezone=None):
    reference = clock_now()
    zone, source = effective_timezone(timezone)
    local = reference.astimezone(zone)
    iso = local.isocalendar()
    return {
        "date": local.date().isoformat(), "time": local.time().isoformat(timespec="seconds"),
        "datetime": local.isoformat(timespec="seconds"),
        "utc_datetime": reference.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "timezone": timezone_name(zone), "timezone_source": source,
        "weekday": _WEEKDAYS[iso.weekday - 1], "weekday_number": iso.weekday,
        "week_number": iso.week, "week_year": iso.year, "year": local.year, "month": local.month,
        "day": local.day, "is_weekend": iso.weekday >= 6,
    }


def _wall_candidates(wall, zone):
    return sorted(wall.replace(tzinfo=zone, fold=fold).astimezone(UTC) for fold in (0, 1))


def _first_change(earlier, later, condition):
    while later - earlier > datetime.resolution:
        middle = earlier + (later - earlier) // 2
        if condition(middle):
            later = middle
        else:
            earlier = middle
    return later


def _date_boundary(day, zone):
    if day is None:
        return None, None
    wall = datetime.combine(day, time.min)
    try:
        earlier, later = _wall_candidates(wall, zone)
    except OverflowError:
        return None, None
    if earlier == later:
        return earlier, None

    def previous_date(instant):
        return instant.astimezone(zone).date() < day

    if earlier.astimezone(zone).replace(tzinfo=None) == wall:
        # A backward jump after midnight can briefly return to the previous date.
        before_later = later - datetime.resolution
        repeated = (_first_change(earlier, before_later, previous_date), later) if previous_date(before_later) else None
        return earlier, repeated
    # A forward jump can skip midnight or even an entire calendar date.
    return _first_change(earlier, later, lambda instant: not previous_date(instant)), None


def _shift(reference, days, zone):
    wall = reference.replace(tzinfo=None) + timedelta(days=days)
    earlier, later = _wall_candidates(wall, zone)
    return earlier if earlier.astimezone(zone).replace(tzinfo=None) == wall else later


@dataclass(frozen=True)
class Period:
    start: datetime | None
    end: datetime | None
    start_date: date | None
    end_date: date | None
    timed_ranges: tuple = ()

    def as_dict(self, zone):
        def local(instant):
            return instant.astimezone(zone).isoformat() if instant is not None else None

        result = {
            "start": local(self.start), "end": local(self.end),
            "start_date": self.start_date.isoformat() if self.start_date is not None else None,
            "end_date_exclusive": self.end_date.isoformat() if self.end_date is not None else None,
        }
        if self.timed_ranges:
            result["timed_ranges"] = [{"start": local(start), "end": local(end)}
                                      for start, end in self.timed_ranges]
        return result


def _calendar_period(first, exclusive, zone):
    start, start_repeat = _date_boundary(first, zone)
    end, end_repeat = _date_boundary(exclusive, zone)
    if start_repeat is None and end_repeat is None:
        return Period(start, end, first, exclusive)
    midpoint = start
    ranges = []
    if start_repeat is not None:
        repeat_start, midpoint = start_repeat
        ranges.append((start, repeat_start))
    ranges.append((midpoint, end))
    if end_repeat is not None:
        ranges.append(end_repeat)
        end = end_repeat[1]
    return Period(start, end, first, exclusive, tuple(ranges))


def date_period(from_date, to_date, zone):
    first = parse_date(from_date) if from_date is not None else None
    last = parse_date(to_date) if to_date is not None else None
    if first is not None and last is not None and first > last:
        raise ModuleError("The end date must be at or after the start date.", "invalid_time_range")
    exclusive = last + _DAY if last is not None and last < date.max else None
    return _calendar_period(first, exclusive, zone)


def relative_period(kind, reference, zone, days):
    local = reference.astimezone(zone)
    day = local.date()
    if kind in {"upcoming", "past"}:
        if days is None:
            days = 7 if kind == "upcoming" else 30
        if type(days) is not int or not 1 <= days <= MAX_DAYS:
            raise ModuleError(f"Days must be between 1 and {MAX_DAYS}.", "invalid_arguments")
        if kind == "upcoming":
            start, end = reference, _shift(local, days, zone)
        else:
            start, end = _shift(local, -days, zone), reference
        if start == end:
            return Period(start, end, local.date(), local.date())
        return Period(start, end, start.astimezone(zone).date(),
                      (end - datetime.resolution).astimezone(zone).date() + _DAY)
    if kind == "week":
        first = day - timedelta(days=day.weekday())
        exclusive = first + timedelta(days=7)
    elif kind == "month":
        first = day.replace(day=1)
        exclusive = (first.replace(day=28) + timedelta(days=4)).replace(day=1)
    else:
        first = day + _DAY if kind == "tomorrow" else day
        exclusive = first + _DAY
    return _calendar_period(first, exclusive, zone)


def local_start_date(value, zone):
    instant = datetime.fromisoformat(value)
    try:
        return instant.astimezone(zone).date().isoformat()
    except OverflowError:
        return date.min.isoformat() if instant.year == date.min.year else date.max.isoformat()
