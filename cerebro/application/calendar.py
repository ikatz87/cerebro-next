"""Native Calendar operations backed exclusively by existing services."""

from cerebro.modules.calendar import EVENT_TYPES, MAX_TITLE, MAX_DESCRIPTION, MAX_LOCATION, service, temporal
from .operations import Effect, Operation, Parameter
from .references import entity_references


def text(description, limit=None, nullable=False):
    return Parameter("string", description, nullable=nullable, max_length=limit)


STAMP = text("ISO-8601 timestamp with explicit offset or Z; stored as UTC.", nullable=True)
DAY = text("Inclusive query date, YYYY-MM-DD; interpreted in query timezone.")
VIEW = Parameter("string", "Response detail; get defaults full, relative search short, other search standard.",
                 choices=("short", "standard", "full"))

ZONE = text("IANA timezone. Query/now defaults to system timezone, then UTC; response reports source. For timed writes supplied offset must match this zone.")
FIELDS = {
    "title": Parameter("string", "Event title.", min_length=1, max_length=MAX_TITLE),
    "description": text("Description; null clears it.", MAX_DESCRIPTION, True),
    "location": text("Location; null clears it.", MAX_LOCATION, True),
    "event_type": Parameter("string", "Event type; defaults event.", choices=EVENT_TYPES),
    "all_day": Parameter("boolean", "Defaults false. Timed events require start_at. All-day events require start_date and no timestamps/timezone."),
    "start_at": STAMP, "end_at": STAMP,
    "start_date": text("All-day start YYYY-MM-DD, inclusive.", nullable=True),
    "end_date": text("All-day end YYYY-MM-DD, exclusive; create defaults next day.", nullable=True),
    "timezone": Parameter("string", ZONE.description, nullable=True),
}
IDENTITY = {"event_id": text("Calendar event UUIDv4 returned by create/search/get; never a title or Graph reference.")}


def _now(root, **arguments):
    return service.now(**arguments)


def register_calendar(registry):
    def add(name, description, effect, handler, fields, required=(), minimum=0, references=True):
        registry.register(Operation(f"cerebro_calendar_{name}", description, "calendar", effect,
            entity_references(handler, "calendar", "event") if references else handler,
            fields, required, minimum))
    add("now", "Read current date/time and timezone metadata; no Calendar installation required.", Effect.READ,
        _now, {"timezone": ZONE}, references=False)
    add("create", "Create timed or all-day event. Timed end is optional and must follow start; timestamps normalize to UTC.",
        Effect.WRITE, service.create_event, FIELDS, ("title",))
    add("get", "Retrieve event details by returned ID.", Effect.READ, service.get_event,
        {**IDENTITY, "include_deleted": Parameter("boolean", "Include Trash; defaults false."), "view": VIEW}, ("event_id",))
    add("update", "Update selected fields, preserving omitted fields. Mode conversion requires the new mode's start fields.",
        Effect.WRITE, service.update_event, {**IDENTITY, **FIELDS}, ("event_id",), 2)
    add("search", "Search/list events by literal title/description/location and overlapping date range in query timezone. Relative kinds include upcoming; response reports exact period. No timestamp-range argument exists in the domain service.",
        Effect.READ, service.list_events, {
        "kind": Parameter("string", "Defaults list. Relative kinds use current clock and ignore from_date/to_date; trash_list selects Trash.", choices=("list", "find", "trash_list", *temporal.RELATIVE_QUERIES)),
        "query": text("Literal case-insensitive title/description/location text.", MAX_TITLE),
        "event_type": FIELDS["event_type"], "all_day": Parameter("boolean", "Filter timed or all-day events; omit for both."),
        "from_date": DAY, "to_date": DAY, "timezone": ZONE,
        "days": Parameter("integer", "Horizon for upcoming/past; defaults 7 for upcoming, 30 for past. Other kinds ignore it.", minimum=1, maximum=temporal.MAX_DAYS),
        "limit": Parameter("integer", "Page size; defaults 50.", minimum=1, maximum=service.MAX_LIMIT),
        "offset": Parameter("integer", "Page offset; defaults 0.", minimum=0, maximum=service.MAX_OFFSET), "view": VIEW})
    add("delete", "Soft-delete event to Trash, preserving data.", Effect.WRITE, service.delete_event,
        {**IDENTITY, "expected_updated_at": text("Exact updated_at from get; optional concurrency guard.")}, ("event_id",))
    add("restore", "Restore event from Trash.", Effect.WRITE, service.restore_event, IDENTITY, ("event_id",))
