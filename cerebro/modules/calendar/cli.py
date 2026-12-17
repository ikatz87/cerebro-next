"""Public Calendar commands and workspace selection."""

from enum import StrEnum
from pathlib import Path
from typing import Annotated

import typer

from cerebro.core.cli_common import JsonCommand, JsonGroup, confirmed_trash, module_error, module_result

from . import service, storage

app = typer.Typer(cls=JsonGroup, help="Read the current time and manage scheduled events.")
trash = typer.Typer(cls=JsonGroup, help="Inspect events in recoverable Trash.")
app.add_typer(trash, name="trash")


class EventType(StrEnum):
    BIRTHDAY = "birthday"
    ANNIVERSARY = "anniversary"
    APPOINTMENT = "appointment"
    MEETING = "meeting"
    HOLIDAY = "holiday"
    WORK_SHIFT = "work_shift"
    VACATION = "vacation"
    EVENT = "event"


class View(StrEnum):
    SHORT = "short"
    STANDARD = "standard"
    FULL = "full"


class ClearField(StrEnum):
    DESCRIPTION = "description"
    LOCATION = "location"
    END_AT = "end-at"
    TIMEZONE = "timezone"


EventID = Annotated[str, typer.Argument(help="Full UUID of the event.")]
EventTypeOption = Annotated[EventType | None, typer.Option("--type", help="Calendar event classification.")]
Description = Annotated[str | None, typer.Option(help="Optional literal event description.")]
Location = Annotated[str | None, typer.Option(help="Optional literal event location.")]
StartAt = Annotated[str | None, typer.Option(help="ISO-8601 start timestamp with an explicit UTC offset.")]
EndAt = Annotated[str | None, typer.Option(help="ISO-8601 end timestamp with an explicit UTC offset.")]
StartDate = Annotated[str | None, typer.Option(help="First all-day date (YYYY-MM-DD).")]
EndDate = Annotated[str | None, typer.Option(help="Exclusive all-day end date (YYYY-MM-DD).")]
EventTimezone = Annotated[str | None, typer.Option(help="Event IANA timezone, such as Europe/Belgrade.")]
Timezone = Annotated[str | None, typer.Option(help="IANA timezone for interpreting query dates or the current time.")]
FromDate = Annotated[str | None, typer.Option("--from", help="First date of the query period (YYYY-MM-DD).")]
ToDate = Annotated[str | None, typer.Option("--to", help="Inclusive last date of the query period (YYYY-MM-DD).")]
AllDayFilter = Annotated[bool | None, typer.Option("--all-day/--timed", help="Return only all-day or only timed events.")]
Query = Annotated[str | None, typer.Option(help="Literal case-insensitive substring in title, description, or location.")]
RequiredQuery = Annotated[str, typer.Option(help="Literal case-insensitive substring in title, description, or location.")]
ViewOption = Annotated[View, typer.Option(help="Amount of event detail to return.")]
Limit = Annotated[int, typer.Option(min=1, max=service.MAX_LIMIT, help="Maximum result count.")]
Offset = Annotated[int, typer.Option(min=0, max=service.MAX_OFFSET, help="Number of results to skip.")]
Days = Annotated[int, typer.Option(min=1, max=service.MAX_DAYS, help="Number of local calendar days in the period.")]


@app.callback()
def calendar_options(
    directory: Annotated[Path | None, typer.Option("--directory", "-d", help="Exact workspace directory; defaults to CWD.")] = None,
):
    """Select a workspace for Calendar events."""


@app.command("now", cls=JsonCommand)
def now(timezone: Timezone = None):
    """Read the host clock without opening a workspace or a Calendar database."""
    module_result("now", service.now, timezone=timezone, workspace_required=False)


@app.command("create", cls=JsonCommand)
def create(
    title: Annotated[str, typer.Option(help="Title of the event.")],
    event_type: Annotated[EventType, typer.Option("--type", help="Calendar event classification.")] = EventType.EVENT,
    description: Description = None,
    location: Location = None,
    all_day: Annotated[bool, typer.Option("--all-day", help="Use calendar dates instead of timed instants.")] = False,
    start_at: StartAt = None,
    end_at: EndAt = None,
    start_date: StartDate = None,
    end_date: EndDate = None,
    timezone: EventTimezone = None,
):
    """Create a timed event with --start-at and optional --end-at. Omit the end for an instant.

    For an all-day event use --all-day and --start-date, with an optional --end-date."""
    module_result(
        "create", service.create_event, title=title, event_type=event_type, description=description,
        location=location, all_day=all_day, start_at=start_at, end_at=end_at,
        start_date=start_date, end_date=end_date, timezone=timezone,
    )


@app.command("get", cls=JsonCommand)
def get(
    event_id: EventID,
    include_deleted: Annotated[bool, typer.Option(help="Also accept a UUID from Trash.")] = False,
    view: ViewOption = View.FULL,
):
    """Read one event by UUID."""
    module_result("get", service.get_event, event_id, include_deleted=include_deleted, view=view)


@app.command("list", cls=JsonCommand)
def list_calendar(
    query: Query = None,
    event_type: EventTypeOption = None,
    all_day: AllDayFilter = None,
    from_date: FromDate = None,
    to_date: ToDate = None,
    timezone: Timezone = None,
    limit: Limit = service.DEFAULT_LIMIT,
    offset: Offset = 0,
    view: ViewOption = View.STANDARD,
):
    """List events outside Trash by scheduled start."""
    module_result(
        "list", service.list_events, kind="list", query=query, event_type=event_type, all_day=all_day,
        from_date=from_date, to_date=to_date, timezone=timezone, limit=limit, offset=offset, view=view,
    )


@app.command("search", cls=JsonCommand, help="Search records using the same filters as find.")
@app.command("find", cls=JsonCommand)
def find(
    query: RequiredQuery,
    event_type: EventTypeOption = None,
    all_day: AllDayFilter = None,
    from_date: FromDate = None,
    to_date: ToDate = None,
    timezone: Timezone = None,
    limit: Limit = service.DEFAULT_LIMIT,
    offset: Offset = 0,
    view: ViewOption = View.STANDARD,
):
    """Find events outside Trash by literal text."""
    module_result(
        "find", service.list_events, kind="find", query=query, event_type=event_type, all_day=all_day,
        from_date=from_date, to_date=to_date, timezone=timezone, limit=limit, offset=offset, view=view,
    )


@trash.command("list", cls=JsonCommand)
def list_trash(
    query: Query = None,
    event_type: EventTypeOption = None,
    all_day: AllDayFilter = None,
    from_date: FromDate = None,
    to_date: ToDate = None,
    timezone: Timezone = None,
    limit: Limit = service.DEFAULT_LIMIT,
    offset: Offset = 0,
    view: ViewOption = View.STANDARD,
):
    """List recoverable events in Trash."""
    module_result(
        "trash_list", service.list_events, kind="trash_list", query=query, event_type=event_type, all_day=all_day,
        from_date=from_date, to_date=to_date, timezone=timezone, limit=limit, offset=offset, view=view,
    )


@app.command("today", cls=JsonCommand, help="List events overlapping the current local date. Human output uses the view timezone.")
@app.command("tomorrow", cls=JsonCommand, help="List events overlapping the next local date.")
@app.command("week", cls=JsonCommand, help="List events overlapping the current ISO week (Monday through Sunday).")
@app.command("month", cls=JsonCommand, help="List events overlapping the current local calendar month.")
def calendar_period(
    context: typer.Context,
    timezone: Timezone = None,
    limit: Limit = service.DEFAULT_LIMIT,
    offset: Offset = 0,
    view: ViewOption = View.SHORT,
):
    kind = context.info_name
    module_result(kind, service.list_events, kind=kind, timezone=timezone, limit=limit, offset=offset, view=view)


@app.command("upcoming", cls=JsonCommand)
def upcoming(
    days: Days = 7,
    timezone: Timezone = None,
    limit: Limit = service.DEFAULT_LIMIT,
    offset: Offset = 0,
    view: ViewOption = View.SHORT,
):
    """List overlapping events starting from the current instant, including ongoing events."""
    module_result("upcoming", service.list_events, kind="upcoming", days=days,
                  timezone=timezone, limit=limit, offset=offset, view=view)


@app.command("past", cls=JsonCommand)
def past(
    days: Days = 30,
    timezone: Timezone = None,
    limit: Limit = service.DEFAULT_LIMIT,
    offset: Offset = 0,
    view: ViewOption = View.SHORT,
):
    """List events overlapping the period up to the current instant, newest scheduled start first."""
    module_result("past", service.list_events, kind="past", days=days,
                  timezone=timezone, limit=limit, offset=offset, view=view)


@app.command("update", cls=JsonCommand)
def update(
    event_id: EventID,
    title: Annotated[str | None, typer.Option(help="New title.")] = None,
    event_type: EventTypeOption = None,
    description: Description = None,
    location: Location = None,
    all_day: Annotated[bool | None, typer.Option("--all-day/--timed", help="Explicitly select a temporal representation.")] = None,
    start_at: StartAt = None,
    end_at: EndAt = None,
    start_date: StartDate = None,
    end_date: EndDate = None,
    timezone: EventTimezone = None,
    clear: Annotated[list[ClearField] | None, typer.Option(help="Clear an optional field. Repeat as needed.")] = None,
):
    """Update selected fields. To convert an event, supply the new start timestamp or date."""
    fields = {
        "title": title, "event_type": event_type, "description": description, "location": location,
        "all_day": all_day, "start_at": start_at, "end_at": end_at, "start_date": start_date,
        "end_date": end_date, "timezone": timezone,
    }
    changes = {field: value for field, value in fields.items() if value is not None}
    for option in dict.fromkeys(clear or ()):
        field = option.value.replace("-", "_")
        if field in changes:
            module_error(f"Cannot set and clear {option.value} in the same update.", "invalid_arguments")
        changes[field] = None
    module_result("update", service.update_event, event_id, **changes)


@app.command("delete", cls=JsonCommand)
def delete(
    event_id: EventID,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Explicitly confirm the move to Trash.")] = False,
):
    """Move one event to recoverable Trash after confirmation."""
    module_result("delete", confirmed_trash, event_id, yes, service.get_event, service.delete_event, "event", "title")


@app.command("restore", cls=JsonCommand)
def restore(event_id: EventID):
    """Restore an event from Trash with its existing identity and schedule."""
    module_result("restore", service.restore_event, event_id)


@app.command("skill", cls=JsonCommand)
def skill():
    """Read the workspace's editable Calendar instructions."""
    module_result("skill", lambda root: {"markdown": storage.read_skill(root)})
