"""Calendar CLI, temporal, storage and Graph checks using disposable workspaces."""

from contextlib import closing
from datetime import UTC, datetime, timedelta
import json
from pathlib import Path
import socket
import sqlite3
import stat
import subprocess
from uuid import UUID, uuid4
import webbrowser

import pytest
from typer.testing import CliRunner

from cerebro.core.main_router import app
from cerebro.module_sdk import Graph, ModuleError
from cerebro.modules.calendar import temporal


DATABASE = Path(".cerebro/calendar/calendar.sqlite3")
GRAPH_DATABASE = Path(".cerebro/graph.sqlite3")


def _assert_error_code(payload, expected):
    diagnostic = payload["error"] if isinstance(payload.get("error"), dict) else payload
    expected_codes = {expected} if isinstance(expected, str) else expected
    if diagnostic["code"] == "mutation_partial_commit":
        assert diagnostic["original_code"] in expected_codes, payload
        assert diagnostic["domain_changes_may_be_committed"] is True, payload
        assert diagnostic["recovery_published"] is True, payload
        assert diagnostic["generation_id"], payload
    else:
        assert diagnostic["code"] in expected_codes, payload


@pytest.fixture
def cli(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)

    def invoke(*args, input="", error=None, status="success"):
        result = CliRunner().invoke(app, [str(arg) for arg in args], input=input)
        assert result.exit_code == (1 if error else 0), (args, result.output, result.exception)
        if error:
            assert not result.stdout
            response = json.loads(result.stderr.splitlines()[-1])
            diagnostic = response["error"] if isinstance(response["error"], dict) else response
            assert response["status"] == "error", response
            _assert_error_code(response, error)
            assert diagnostic["message"]
            return response
        response = json.loads(result.stdout)
        assert response["status"] == status, response
        return response

    return invoke


@pytest.fixture
def calendar(cli):
    cli("modules", "install", "calendar", "--yes")

    def invoke(*args, **kwargs):
        response = cli("calendar", *args, **kwargs)
        return response["data"] if response["status"] == "success" else response

    return invoke


@pytest.fixture
def set_clock(monkeypatch):
    def set_now(value):
        instant = datetime.fromisoformat(value)
        assert instant.tzinfo == UTC
        calls = []

        def read():
            calls.append(instant)
            return instant

        monkeypatch.setattr(temporal, "clock_now", read)
        return calls

    return set_now


def timed(calendar, title, start, end=None, *options):
    arguments = ["create", "--title", title, "--start-at", start, *options]
    if end is not None:
        arguments.extend(("--end-at", end))
    return calendar(*arguments)


def all_day(calendar, title, start, end=None, *options):
    arguments = ["create", "--title", title, "--all-day", "--start-date", start, *options]
    if end is not None:
        arguments.extend(("--end-date", end))
    return calendar(*arguments)


def titles(page):
    return [row["title"] for row in page["items"]]


def pending_events(root):
    with closing(sqlite3.connect(root / DATABASE)) as db:
        return dict(db.execute("SELECT entity_uid, revision FROM graph_outbox"))


def test_discovery_install_gate_and_schema(cli, tmp_path):
    def inventory():
        return next(row for row in cli("modules", "list", "--json")["modules"] if row["name"] == "calendar")

    record = inventory()
    assert record["status"] == "available"
    assert record["integration"]["module_version"] == "1.0.0"
    assert record["integration"]["graph_protocol"] == "1.0.0"
    assert record["integration"]["entity_types"] == ["event"]
    alternate = tmp_path / "alternate"
    alternate.mkdir(mode=0o700)
    cli("calendar", "list", error="workspace_not_registered")
    cli("modules", "install", "calendar", "-d", tmp_path, error="confirmation_required")
    cli("modules", "install", "calendar", "-d", tmp_path, input=f"D\n{alternate}\n", error="confirmation_required")
    cli("modules", "install", "calendar", input="n\n", status="cancelled")
    assert list(tmp_path.iterdir()) == [alternate]
    assert list(alternate.iterdir()) == []

    installed = cli("modules", "install", "calendar", "-d", tmp_path, input="yes\n")
    assert installed["installation"] == "installed" and installed["schema_version"] == 1
    assert inventory()["status"] == "installed"
    db_path = tmp_path / DATABASE
    assert stat.S_IMODE(db_path.stat().st_mode) == 0o600
    assert stat.S_IMODE(db_path.parent.stat().st_mode) == 0o700
    with closing(sqlite3.connect(db_path)) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (1,)
        assert db.execute("PRAGMA quick_check").fetchone() == ("ok",)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        columns = {column[1] for column in db.execute("PRAGMA table_info(events)")}
    assert columns == {
        "id", "title", "description", "event_type", "all_day", "start_at", "end_at", "start_date", "end_date",
        "timezone", "location", "created_at", "updated_at", "deleted_at",
    }
    assert cli("modules", "calendar", "list")["data"]["items"] == []
    markdown = cli("calendar", "skill")["data"]["markdown"]
    assert all(name in markdown for name in ("Calendar", "Tasks", "Bills", "Contacts"))
    before = db_path.read_bytes()
    assert cli("modules", "install", "calendar")["installation"] == "already_installed"
    assert db_path.read_bytes() == before


def test_now_uses_host_clock_once_and_works_without_workspace(cli, set_clock, tmp_path):
    calls = set_clock("2021-01-03T23:30:45Z")
    record = cli("calendar", "now", "--timezone", "Europe/Belgrade")["data"]
    assert record == {
        "date": "2021-01-04", "time": "00:30:45", "datetime": "2021-01-04T00:30:45+01:00",
        "utc_datetime": "2021-01-03T23:30:45Z", "timezone": "Europe/Belgrade",
        "timezone_source": "explicit", "weekday": "monday", "weekday_number": 1, "week_number": 1,
        "week_year": 2021, "year": 2021, "month": 1, "day": 4, "is_weekend": False,
    }
    assert len(calls) == 1
    utc = cli("calendar", "now", "--timezone", "UTC")["data"]
    assert utc["date"] == "2021-01-03" and utc["week_year"] == 2020 and utc["week_number"] == 53
    assert utc["is_weekend"] is True and utc["weekday"] == "sunday" and utc["weekday_number"] == 7
    cli("calendar", "now", "--timezone", "Mars/Olympus_Mons", error="invalid_timezone")
    assert list(tmp_path.iterdir()) == []


def test_create_temporal_shapes_identity_and_unicode(calendar, tmp_path):
    birthday = all_day(calendar, "Rođendan 🎂", "2024-02-29", None, "--type", "birthday")
    second = all_day(calendar, birthday["title"], "2024-02-29")
    assert UUID(birthday["id"]).version == UUID(second["id"]).version == 4
    assert UUID(birthday["id"]) != UUID(second["id"])
    assert birthday["event_type"] == "birthday" and second["event_type"] == "event"
    assert birthday["all_day"] is True and birthday["end_date"] == "2024-03-01"
    assert birthday["start_at"] is birthday["end_at"] is birthday["timezone"] is None
    vacation = all_day(calendar, "Vacation", "2024-02-28", "2024-03-03", "--type", "vacation")
    assert vacation["start_date"] == "2024-02-28" and vacation["end_date"] == "2024-03-03"

    description = "Prvi red\nDrugi red\t📍"
    appointment = timed(
        calendar, "Appointment", "2024-03-31T03:30:00+02:00", "2024-04-01T12:30:00+02:00",
        "--type", "appointment", "--description", description, "--timezone", "Europe/Belgrade",
    )
    assert appointment["start_at"].endswith("Z") and appointment["end_at"].endswith("Z")
    assert datetime.fromisoformat(appointment["start_at"]) == datetime(2024, 3, 31, 1, 30, tzinfo=UTC)
    assert datetime.fromisoformat(appointment["end_at"]) == datetime(2024, 4, 1, 10, 30, tzinfo=UTC)
    assert appointment["timezone"] == "Europe/Belgrade" and appointment["description"] == description
    assert appointment["all_day"] is False and appointment["start_date"] is appointment["end_date"] is None
    assert "status" not in appointment and appointment["created_at"] == appointment["updated_at"]
    instant = timed(calendar, "Point", "2024-03-31T03:30Z")
    assert instant["end_at"] is None
    assert calendar("get", str(UUID(appointment["id"])).upper()) == appointment
    calendar("get", "not-a-uuid", error="invalid_uuid")
    calendar("get", str(uuid4()), error="event_not_found")
    with closing(sqlite3.connect(tmp_path / DATABASE)) as db:
        for statement, parameters in (
            ("UPDATE events SET id=? WHERE id=?", (str(uuid4()), appointment["id"])),
            ("UPDATE events SET created_at=? WHERE id=?", ("2020-01-01T00:00:00Z", appointment["id"])),
            ("DELETE FROM events WHERE id=?", (appointment["id"],)),
        ):
            with pytest.raises(sqlite3.IntegrityError):
                db.execute(statement, parameters)


@pytest.mark.parametrize(("options", "error"), [
    (("--title", " ", "--start-at", "2024-01-01T09:00Z"), "invalid_arguments"),
    (("--type", "birthday_party", "--start-at", "2024-01-01T09:00Z"), "invalid_arguments"),
    (("--start-at", "2024-01-01T09:00"), "invalid_timestamp"),
    (("--start-at", "2024-01-01"), "invalid_timestamp"),
    (("--start-at", "2024-02-30T09:00Z"), "invalid_timestamp"),
    (("--start-at", "2024-03-31T02:30+01:00", "--timezone", "Europe/Belgrade"), "invalid_timestamp"),
    (("--start-at", "2024-03-31T04:30+03:00", "--timezone", "Europe/Belgrade"), "invalid_timestamp"),
    (("--start-at", "2024-03-31T01:30Z", "--timezone", "../Europe/Belgrade"), "invalid_timezone"),
    (("--start-at", "2024-01-01T09:00Z", "--end-at", "2024-01-01T10:00+01:00"), "invalid_time_range"),
    (("--start-at", "2024-01-01T09:00Z", "--end-at", "2024-01-01T08:59Z"), "invalid_time_range"),
    (("--all-day", "--start-date", "2023-02-29"), "invalid_date"),
    (("--all-day", "--start-date", "2024-02-29", "--end-date", "2024-02-29"), "invalid_time_range"),
])
def test_invalid_creation_is_atomic(calendar, tmp_path, options, error):
    before = (tmp_path / DATABASE).read_bytes()
    arguments = ("create", *(() if "--title" in options else ("--title", "Valid")), *options)
    calendar(*arguments, error=error)
    assert (tmp_path / DATABASE).read_bytes() == before


@pytest.mark.parametrize("options", [
    ("--start-date", "2024-02-29"),
    ("--end-at", "2024-01-01T09:00Z"),
    ("--all-day",),
    ("--all-day", "--start-date", "2024-02-29", "--start-at", "2024-01-01T09:00Z"),
    ("--all-day", "--start-date", "2024-02-29", "--end-at", "2024-01-01T09:00Z"),
    ("--start-at", "2024-01-01T09:00Z", "--end-date", "2024-02-29"),
])
def test_temporal_representations_cannot_be_mixed(calendar, options):
    calendar("create", "--title", "Invalid", *options, error="invalid_arguments")
    assert calendar("list")["items"] == []


def test_relative_periods_overlap_at_iso_week_month_and_year_boundaries(calendar, set_clock):
    timed(calendar, "ends-at-midnight", "2020-12-31T21:00Z", "2020-12-31T23:00Z")
    timed(calendar, "crosses-midnight", "2020-12-31T22:00Z", "2020-12-31T23:30Z")
    timed(calendar, "first-point", "2020-12-31T23:00Z")
    timed(calendar, "next-midnight", "2021-01-01T23:00Z")
    timed(calendar, "next-week", "2021-01-03T23:00Z")
    timed(calendar, "next-month", "2021-01-31T23:00Z")
    all_day(calendar, "overlapping vacation", "2020-12-30", "2021-01-03")
    all_day(calendar, "ended vacation", "2020-12-31", "2021-01-01")
    args = ("--timezone", "Europe/Belgrade")
    expectations = {
        "today": ("2021-01-01", "2021-01-02", {"crosses-midnight", "first-point", "overlapping vacation"}),
        "tomorrow": ("2021-01-02", "2021-01-03", {"next-midnight", "overlapping vacation"}),
        "week": ("2020-12-28", "2021-01-04", {
            "ends-at-midnight", "crosses-midnight", "first-point", "next-midnight", "overlapping vacation",
            "ended vacation",
        }),
        "month": ("2021-01-01", "2021-02-01", {
            "crosses-midnight", "first-point", "next-midnight", "next-week", "overlapping vacation",
        }),
    }
    for command, (start, end, expected) in expectations.items():
        calls = set_clock("2021-01-01T08:30:00Z")
        page = calendar(command, *args)
        assert len(calls) == 1
        assert page["reference_date"] == "2021-01-01"
        assert datetime.fromisoformat(page["reference_datetime"]) == calls[0]
        assert page["timezone"] == "Europe/Belgrade"
        assert page["period"]["start_date"] == start and page["period"]["end_date_exclusive"] == end
        assert set(titles(page)) == expected
        assert page["matching_count"] == page["returned_count"] == len(expected)
        assert page["offset"] == 0 and page["next_offset"] is None
        assert all("description" not in row and "description_preview" not in row for row in page["items"])


@pytest.mark.parametrize(("day", "start", "end", "hours"), [
    ("2024-03-31", "2024-03-30T23:00:00Z", "2024-03-31T22:00:00Z", 23),
    ("2024-10-27", "2024-10-26T22:00:00Z", "2024-10-27T23:00:00Z", 25),
])
def test_local_days_have_variable_elapsed_hours(calendar, set_clock, day, start, end, hours):
    set_clock(f"{day}T12:00:00Z")
    lower = datetime.fromisoformat(start)
    upper = datetime.fromisoformat(end)
    for title, instant in (
        ("before", lower - timedelta(microseconds=1)), ("start", lower),
        ("last", upper - timedelta(microseconds=1)), ("after", upper),
    ):
        timed(calendar, title, instant.isoformat())
    all_day(calendar, "floating", day)
    page = calendar("today", "--timezone", "Europe/Belgrade")
    actual_start = datetime.fromisoformat(page["period"]["start"]).astimezone(UTC)
    actual_end = datetime.fromisoformat(page["period"]["end"]).astimezone(UTC)
    assert (actual_start, actual_end) == (lower, upper)
    assert actual_end - actual_start == timedelta(hours=hours)
    assert set(titles(page)) == {"start", "last", "floating"}


def test_repeated_dst_wall_times_require_and_accept_each_correct_offset(calendar):
    early = timed(calendar, "First 02:30", "2024-10-27T02:30:00+02:00", None, "--timezone", "Europe/Belgrade")
    late = timed(calendar, "Second 02:30", "2024-10-27T02:30:00+01:00", None, "--timezone", "Europe/Belgrade")
    assert datetime.fromisoformat(late["start_at"]) - datetime.fromisoformat(early["start_at"]) == timedelta(hours=1)
    assert titles(calendar("list", "--from", "2024-10-27", "--to", "2024-10-27")) == [
        "First 02:30", "Second 02:30",
    ]


def test_upcoming_and_past_use_local_days_current_inclusion_and_reverse_order(calendar, set_clock):
    calls = set_clock("2024-03-31T09:00:00Z")
    timed(calendar, "past-point", "2024-03-30T10:00Z")
    timed(calendar, "current-point", "2024-03-31T09:00Z")
    timed(calendar, "ongoing", "2024-03-31T08:00Z", "2024-03-31T10:00Z")
    timed(calendar, "expired", "2024-03-31T07:00Z", "2024-03-31T09:00Z")
    timed(calendar, "future-before-end", "2024-04-01T08:59:59Z")
    timed(calendar, "future-at-end", "2024-04-01T09:00Z")
    all_day(calendar, "today's date", "2024-03-31")
    all_day(calendar, "tomorrow's date", "2024-04-01")
    base_calls = len(calls)
    args = ("--days", "1", "--timezone", "Europe/Belgrade")
    future = calendar("upcoming", *args)
    past = calendar("past", *args)
    assert len(calls) - base_calls == 2
    assert titles(future) == ["today's date", "ongoing", "current-point", "tomorrow's date", "future-before-end"]
    assert titles(past) == ["ongoing", "expired", "today's date", "past-point"]
    assert datetime.fromisoformat(future["period"]["start"]) == calls[0]
    assert datetime.fromisoformat(future["period"]["end"]) == datetime(2024, 4, 1, 9, tzinfo=UTC)
    assert datetime.fromisoformat(past["period"]["start"]) == datetime(2024, 3, 30, 10, tzinfo=UTC)
    assert datetime.fromisoformat(past["period"]["end"]) == calls[0]
    assert calendar("upcoming", "--timezone", "UTC")["period"]["end_date_exclusive"] == "2024-04-08"
    for command, days in (("upcoming", 0), ("past", 367), ("past", -1)):
        calendar(command, "--days", days, error="invalid_arguments")


def test_inclusive_date_range_uses_query_timezone_and_all_day_floats(calendar):
    all_day(calendar, "February 29", "2024-02-29", None, "--type", "holiday")
    timed(calendar, "UTC Feb 28", "2024-02-28T23:30Z")
    timed(calendar, "UTC Feb 29", "2024-02-29T23:30Z")
    timed(calendar, "overlap", "2024-02-28T22:00Z", "2024-02-29T01:00Z")
    window = ("list", "--from", "2024-02-29", "--to", "2024-02-29", "--timezone")
    assert set(titles(calendar(*window, "UTC"))) == {"February 29", "UTC Feb 29", "overlap"}
    assert set(titles(calendar(*window, "Europe/Belgrade"))) == {"February 29", "UTC Feb 28", "overlap"}
    assert titles(calendar(*window, "Pacific/Kiritimati", "--all-day")) == ["February 29"]
    assert set(titles(calendar(*window, "UTC", "--timed"))) == {"UTC Feb 29", "overlap"}
    calendar("list", "--from", "2024-02-30", error="invalid_date")
    calendar("list", "--from", "2024-03-01", "--to", "2024-02-29", error="invalid_time_range")


def test_text_filters_uuid_tiebreak_and_views(calendar):
    title = "Straße Čaj"
    description = "First\nline %_\n" + "x" * 700
    day = "2024-11-02"
    first = all_day(calendar, title, day, None, "--type", "meeting", "--description", description)
    second = all_day(calendar, "Second", day, None, "--type", "meeting", "--location", "On the STRASSE")
    third = timed(calendar, "Third", "2024-11-02T10:00Z", None, "--description", "Also on the Straße")
    page = calendar("find", "--query", "strasse", "--limit", "1", "--type", "meeting")
    next_page = calendar("find", "--query", "strasse", "--limit", "1", "--type", "meeting", "--offset", 1)
    assert [candidate["items"][0]["id"] for candidate in (page, next_page)] == sorted([first["id"], second["id"]])
    assert page["matching_count"] == next_page["matching_count"] == 2
    assert page["returned_count"] == next_page["returned_count"] == 1
    assert page["next_offset"] == 1 and next_page["next_offset"] is None
    assert [row["id"] for row in calendar("find", "--query", "STRASSE", "--timed")["items"]] == [third["id"]]
    assert titles(calendar("find", "--query", "%_")) == [title]
    assert titles(calendar("find", "--query", "ČAJ")) == [title]
    for view in ("short", "standard", "full"):
        event = calendar("get", first["id"], "--view", view)
        assert {"id", "title", "event_type", "all_day", "start_date", "end_date"} <= event.keys()
        if view == "short":
            assert not {"description", "description_preview", "location"} & event.keys()
        if view == "standard":
            assert event["description_truncated"] is True
            assert 0 < len(event["description_preview"]) < len(description)
            assert description.startswith(event["description_preview"])
        if view == "full":
            assert event["description"] == description
    for arguments in (("--limit", 101), ("--limit", 0), ("--offset", -1), ("--view", "raw")):
        calendar("list", *arguments, error="invalid_arguments")
    calendar("find", "--query", " ", error="invalid_arguments")


def test_partial_update_validates_complete_state_and_preserves_identity(calendar, set_clock):
    set_clock("2024-04-01T06:00:00Z")
    original = timed(
        calendar, "At the office", "2024-04-02T09:00+02:00", "2024-04-02T10:00+02:00",
        "--timezone", "Europe/Belgrade", "--location", "Office", "--description", "First\nSecond",
    )
    identifier = original["id"]
    calendar("update", identifier, error="invalid_arguments")
    calendar("update", identifier, "--description", "New", "--clear", "description", error="invalid_arguments")
    calendar("update", identifier, "--title", "Discard", "--start-at", "2024-04-02T11:00+02:00",
             error="invalid_time_range")
    assert calendar("get", identifier) == original

    timezone_only = calendar("update", identifier, "--timezone", "America/New_York")
    assert (timezone_only["start_at"], timezone_only["end_at"]) == (original["start_at"], original["end_at"])
    assert timezone_only["timezone"] == "America/New_York"
    assert datetime.fromisoformat(timezone_only["updated_at"]) > datetime.fromisoformat(original["updated_at"])
    unchanged = calendar("update", identifier, "--timezone", "America/New_York", "--title", original["title"])
    assert unchanged["updated_at"] == timezone_only["updated_at"] and unchanged["changed"] is False

    updated = calendar(
        "update", identifier, "--title", "Rescheduled", "--type", "meeting", "--start-at", "2024-04-03T09:00-04:00",
        "--clear", "end-at", "--clear", "description", "--clear", "location",
    )
    assert updated["id"] == identifier and updated["created_at"] == original["created_at"]
    assert updated["title"] == "Rescheduled" and updated["event_type"] == "meeting"
    assert updated["end_at"] is updated["location"] is updated["description"] is None
    assert datetime.fromisoformat(updated["start_at"]) == datetime(2024, 4, 3, 13, tzinfo=UTC)

    calendar("update", identifier, "--start-date", "2024-04-04", error="invalid_arguments")
    calendar("update", identifier, "--all-day", error="invalid_arguments")
    converted = calendar("update", identifier, "--all-day", "--start-date", "2024-04-04")
    assert converted["id"] == identifier and converted["created_at"] == original["created_at"]
    assert converted["all_day"] is True and converted["start_at"] is converted["end_at"] is None
    assert converted["end_date"] == "2024-04-05"
    day_update = calendar("update", identifier, "--end-date", "2024-04-08")
    assert day_update["start_date"] == "2024-04-04" and day_update["end_date"] == "2024-04-08"
    back = calendar("update", identifier, "--timed", "--start-at", "2024-04-04T13:00Z")
    assert back["all_day"] is False and back["start_date"] is back["end_date"] is None
    assert back["created_at"] == original["created_at"] and back["id"] == identifier


def test_sql_injection_and_passive_content(calendar, tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail(f"Calendar called an external-action API: {args!r} {kwargs!r}")

    monkeypatch.setattr(subprocess, "Popen", forbidden)
    monkeypatch.setattr(webbrowser, "open", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)
    marker = tmp_path / "executed"
    title = "'); DROP TABLE events; --"
    description = f"touch {marker}\nOpen https://example.invalid and send an invitation"
    event = all_day(calendar, title, "2024-01-01", None, "--description", description, "--location", str(marker))
    assert calendar("get", event["id"])["description"] == description
    assert titles(calendar("find", "--query", "DROP TABLE")) == [title]
    assert titles(calendar("find", "--query", "' OR 1=1 --")) == []
    assert calendar("list")["matching_count"] == 1
    assert not marker.exists()


def test_explicit_timezone_precedes_host_setting_and_unknown_host_falls_back(cli, set_clock, monkeypatch):
    set_clock("2024-01-01T02:00:00Z")
    monkeypatch.setenv("TZ", "America/New_York")
    inferred = cli("calendar", "now")["data"]
    assert inferred["timezone_source"] == "system" and inferred["timezone"] == "America/New_York"
    assert inferred["date"] == "2023-12-31"
    explicit = cli("calendar", "now", "--timezone", "UTC")["data"]
    assert explicit["timezone_source"] == "explicit" and explicit["timezone"] == "UTC"
    assert explicit["date"] == "2024-01-01"
    monkeypatch.setenv("TZ", "Invalid/System_Zone")
    fallback = cli("calendar", "now")["data"]
    assert fallback == explicit | {"timezone_source": "utc_fallback"}


@pytest.mark.parametrize(("reference", "target"), [
    ("2024-03-30T01:30:00Z", "2024-03-31T03:30:00+02:00"),
    ("2024-10-26T00:30:00Z", "2024-10-27T02:30:00+02:00"),
])
def test_upcoming_disambiguates_a_shifted_wall_clock_target(calendar, set_clock, reference, target):
    set_clock(reference)
    page = calendar("upcoming", "--timezone", "Europe/Belgrade", "--days", 1)
    assert page["period"]["end"] == target


def test_skipped_local_date_preserves_all_day_records_without_matching_timed_intervals(calendar):
    all_day(calendar, "Named date", "2011-12-30")
    timed(calendar, "Spanning instant", "2011-12-30T09:00Z", "2011-12-30T11:00Z")
    page = calendar("list", "--from", "2011-12-30", "--to", "2011-12-30", "--timezone", "Pacific/Apia")
    assert titles(page) == ["Named date"]
    assert page["period"]["start"] == page["period"]["end"]


def test_confirmed_delete_restore_and_reinstall_preserve_graph_relationship(cli, calendar, tmp_path):
    cli("modules", "install", "contacts")
    contact = cli("contacts", "create", "--name", "Test", "--surname", "Person")["contact"]
    original = all_day(
        calendar, "Birthday", "2024-01-01", None, "--type", "birthday",
        "--description", "Celebrate\nWith the family", "--location", "At home",
    )
    identifier = original["id"]
    reference = f"calendar:event:{identifier}"
    contact_reference = f"contacts:contact:{contact['id']}"
    node = cli("graph", "nodes", "resolve", reference)["data"]
    assert node["local_id"] == node["entity_uid"] == identifier
    assert node["module_key"] == "calendar" and node["entity_type"] == "event"
    assert node["created_at"] == original["created_at"] and node["status"] == "active"
    assert cli("graph", "relations", "list", "--node", reference)["data"] == []
    relationship = cli(
        "graph", "relate", "create", "--from", reference, "--to", contact_reference, "--type", "RELATED_TO",
    )["data"]
    update = calendar("update", identifier, "--start-date", "2024-01-02", "--end-date", "2024-01-03")
    scheduled = calendar("get", identifier)
    assert update["changed"] is True and scheduled["start_date"] == "2024-01-02"
    assert cli("graph", "nodes", "resolve", reference)["data"] == node | {"updated_at": update["updated_at"]}
    assert cli("graph", "relations", "list", "--node", contact_reference)["data"] == [relationship]

    calendar("delete", identifier, error="confirmation_required")
    calendar("delete", identifier, input="yes\n", error="confirmation_required")
    assert calendar("get", identifier) == scheduled
    deleted = calendar("delete", identifier, "-y")
    trash_record = calendar("get", identifier, "--include-deleted")
    assert trash_record == scheduled | {"updated_at": deleted["updated_at"], "deleted_at": deleted["deleted_at"]}
    assert trash_record["deleted_at"] is not None
    calendar("get", identifier, error="event_deleted")
    assert calendar("find", "--query", "Birthday")["items"] == []
    assert calendar("trash", "list", "--view", "full")["items"] == [trash_record]
    assert cli("graph", "nodes", "resolve", reference)["data"]["status"] == "soft_deleted"
    assert cli("graph", "relations", "list", "--node", reference)["data"] == []
    inactive, = cli("graph", "relations", "list", "--node", reference, "--include-inactive")["data"]
    assert inactive["relationship_uid"] == relationship["relationship_uid"] and not inactive["usable"]

    second = timed(calendar, "Keep active during reinstall", "2024-01-02T11:00Z")
    before = (tmp_path / DATABASE).read_bytes()
    assert cli("modules", "uninstall", "calendar", "-d", tmp_path, input="DELETE\n")["data_preserved"]
    assert (tmp_path / DATABASE).read_bytes() == before
    calendar("get", identifier, "--include-deleted", error="module_not_installed")
    assert cli("graph", "nodes", "get", node["node_uid"])["data"]["status"] == "unavailable"
    cli("modules", "install", "calendar", "-d", tmp_path)
    assert (tmp_path / DATABASE).read_bytes() == before
    assert calendar("get", identifier, "--include-deleted") == trash_record
    assert calendar("get", second["id"]) == second
    calendar("restore", identifier, "--yes", error="invalid_arguments")
    restored = calendar("restore", identifier)
    assert calendar("get", identifier) == scheduled | {"updated_at": restored["updated_at"]}
    assert calendar("trash", "list")["items"] == []
    assert cli("graph", "nodes", "resolve", reference)["data"]["node_uid"] == node["node_uid"]
    assert cli("graph", "relations", "list", "--node", reference)["data"] == [relationship]


def test_pending_graph_delivery_is_recoverable_and_absent_graph_allows_calendar(cli, calendar, tmp_path, monkeypatch):
    graph = tmp_path / GRAPH_DATABASE
    saved_graph = graph.with_suffix(".saved")
    graph.rename(saved_graph)
    record = timed(calendar, "Available without Graph", "2024-01-01T11:00Z")
    assert not graph.exists()
    assert set(pending_events(tmp_path)) == {record["id"]}
    assert calendar("get", record["id"]) == record
    saved_graph.rename(graph)
    cli("graph", "sync")
    assert pending_events(tmp_path) == {}

    def fail_sync(*_args):
        raise ModuleError("Injected delivery failure", "graph_error")

    with monkeypatch.context() as patch:
        patch.setattr(Graph, "sync", fail_sync)
        failure = calendar("update", record["id"], "--title", "Committed before delivery", error="graph_sync_pending")
    assert failure["id"] == record["id"] and failure["committed"] is True
    updated = calendar("get", record["id"])
    assert failure["event"] == updated | {"changed": True}
    assert updated["title"] == "Committed before delivery"
    ref = f"calendar:event:{record['id']}"
    resolved = cli("graph", "nodes", "resolve", ref)["data"]
    assert resolved["updated_at"] == record["updated_at"]
    pending = pending_events(tmp_path)
    assert set(pending) == {record["id"]}
    cli("modules", "uninstall", "calendar", input="DELETE\n")
    assert pending_events(tmp_path) == pending
    cli("modules", "install", "calendar")
    assert pending_events(tmp_path) == {}
    refreshed = cli("graph", "nodes", "resolve", ref)["data"]
    assert refreshed["node_uid"] == resolved["node_uid"]
    assert refreshed["entity_uid"] == record["id"] and refreshed["updated_at"] == updated["updated_at"]
    assert calendar("get", record["id"]) == updated


def test_calendar_events_are_workspace_local(cli, calendar, tmp_path):
    current = all_day(calendar, "Separate profile A", "2024-01-01")
    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    cli("modules", "install", "calendar", "-d", other, "--yes")
    selected = ("calendar", "-d", other)
    assert cli(*selected, "list")["data"]["items"] == []
    cli(*selected, "get", current["id"], error="event_not_found")
    copy = cli(*selected, "create", "--title", "Separate profile B", "--all-day", "--start-date", "2024-01-01")["data"]
    assert copy["id"] != current["id"]
    calendar("get", copy["id"], error="event_not_found")
    assert titles(calendar("list")) == [current["title"]]
    assert titles(cli(*selected, "list")["data"]) == [copy["title"]]


def test_date_query_handles_clock_rollback_across_midnight(calendar, set_clock):
    set_clock("2008-11-02T13:00:00Z")
    timed(calendar, "Before first midnight", "2008-11-02T02:29:59Z")
    timed(calendar, "First midnight", "2008-11-02T02:30:00Z")
    timed(calendar, "After rollback", "2008-11-02T02:31:00Z")
    timed(calendar, "Second midnight", "2008-11-02T03:30:00Z")
    timed(calendar, "Spans both midnights", "2008-11-02T02:29:59Z", "2008-11-02T03:31:00Z")
    zone = ("--timezone", "America/St_Johns")
    today = calendar("today", *zone)
    assert titles(today) == ["Spans both midnights", "First midnight", "Second midnight"]
    assert today["matching_count"] == 3
    assert len(today["period"]["timed_ranges"]) == 2

    yesterday = calendar("list", "--from", "2008-11-01", "--to", "2008-11-01", *zone)
    assert set(titles(yesterday)) == {"Before first midnight", "After rollback", "Spans both midnights"}
    assert yesterday["matching_count"] == 3
    assert len(yesterday["period"]["timed_ranges"]) == 2
