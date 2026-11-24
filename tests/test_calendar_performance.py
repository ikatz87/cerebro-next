"""Calendar scale observations; run with pytest -s to display timings."""

from datetime import UTC, datetime, timedelta
from statistics import median, quantiles
from time import perf_counter
from unittest.mock import patch
from uuid import uuid4

import pytest

from cerebro.core.modules import install_module
from cerebro.core.profiles import register_profile
from cerebro.module_sdk import Graph
from cerebro.modules.calendar import service, temporal
from cerebro.modules.calendar.storage import database


CLOCK = datetime(2026, 11, 24, 11, tzinfo=UTC)
SAMPLES = 30
STAMP = temporal.timestamp(CLOCK)


def synthetic_events(size):
    """Spread records across a year with timed, all-day and point occurrences."""
    for index in range(size):
        start = CLOCK + timedelta(days=(index * 31 % 365) - 182, minutes=index % 360)
        all_day = index % 5 == 0
        point = index % 7 == 0
        duration = timedelta(days=3) if index % 11 == 0 else timedelta(minutes=45)
        title = f"Dentist event {index}" if index % 13 == 0 else f"Calendar event {index}"
        yield (
            str(uuid4()), title, "Sample line one\nSample line two", "meeting", all_day,
            temporal.timestamp(start) if not all_day else None,
            temporal.timestamp(start + duration) if not (all_day or point) else None,
            start.date().isoformat() if all_day else None,
            (start.date() + timedelta(days=index % 3 + 1)).isoformat() if all_day else None,
            None, "Local office", STAMP, STAMP,
        )


def timed(action, *args, **kwargs):
    started = perf_counter()
    result = action(*args, **kwargs)
    return (perf_counter() - started) * 1000, result


def summary(samples):
    return f"{median(samples):.2f}/{quantiles(samples, n=20)[18]:.2f}"


@pytest.mark.parametrize("size", [1000, 10000])
def test_calendar_scale(tmp_path, monkeypatch, size):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    monkeypatch.setattr(temporal, "clock_now", lambda: CLOCK)
    register_profile(tmp_path)
    install_module(tmp_path, "calendar")
    with database(tmp_path, write=True) as db:
        db.executemany(
            "INSERT INTO events (id, title, description, event_type, all_day, start_at, end_at, start_date, "
            "end_date, timezone, location, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            synthetic_events(size - SAMPLES),
        )
    create_times, update_times, identifiers = [], [], []
    # Keep storage, validation and outbox writes enabled. Deliver the outbox separately.
    with patch.object(Graph, "sync", return_value=None):
        for index in range(SAMPLES):
            elapsed, event = timed(
                service.create_event, tmp_path, title=f"Measured appointment {index}", event_type="appointment",
                start_at="2026-11-24T13:00:00+01:00", end_at="2026-11-24T14:00:00+01:00",
                timezone="Europe/Belgrade",
            )
            identifiers.append(event["id"])
            create_times.append(elapsed)
        for identifier in identifiers:
            elapsed, result = timed(service.update_event, tmp_path, identifier, location="New location")
            assert result["changed"] is True
            update_times.append(elapsed)
    assert service.list_events(tmp_path, timezone="Europe/Belgrade")["matching_count"] == size
    summaries = {"create": summary(create_times), "update": summary(update_times)}
    cases = {
        "today": {"kind": "today"},
        "week": {"kind": "week"},
        "month": {"kind": "month"},
        "date_range": {"from_date": "2026-11-01", "to_date": "2026-12-15"},
        "text_search": {"kind": "find", "query": "dentist"},
    }
    for name, filters in cases.items():
        samples = []
        for _ in range(SAMPLES):
            elapsed, page = timed(service.list_events, tmp_path, timezone="Europe/Belgrade", **filters)
            assert page["matching_count"] > 0
            assert page["returned_count"] == min(page["matching_count"], service.DEFAULT_LIMIT)
            samples.append(elapsed)
        summaries[name] = summary(samples)
    graph_elapsed, delivered = timed(Graph(tmp_path).sync, "calendar")
    assert delivered["entities"] == size and delivered["acknowledged"] == size
    with patch.object(Graph, "sync", return_value=None):
        service.update_event(tmp_path, identifiers[0], title="A final reschedule")
    graph_update_elapsed, refreshed = timed(Graph(tmp_path).sync, "calendar")
    assert refreshed["entities"] == size and refreshed["acknowledged"] == 1
    print(
        f"Calendar {size} events, {SAMPLES} samples median/p95 ms: "
        + ", ".join(f"{name} {value}" for name, value in summaries.items())
        + f"; Graph initial {graph_elapsed:.2f} ms, Graph single revision {graph_update_elapsed:.2f} ms",
    )
