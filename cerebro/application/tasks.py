"""Native Tasks operations backed exclusively by existing services."""

from cerebro.modules.tasks import service, stats
from .operations import Effect, Operation, Parameter
from .references import entity_references


def text(description, limit=None, nullable=False):
    return Parameter("string", description, nullable=nullable, max_length=limit)


STAMP = text("ISO-8601 timestamp with explicit offset or Z; stored as UTC.", nullable=True)
DAY = text("Inclusive calendar date, YYYY-MM-DD.")
ZONE = text("IANA timezone, e.g. Europe/Belgrade. Statistics default to UTC.")
REVIEW_ZONE = text("IANA timezone for computing overdue, e.g. Europe/Belgrade. Omit to skip overdue.")
DUE_DAY_BOUND = text("Inclusive date-only deadline bound (YYYY-MM-DD). Cannot combine with due_after or due_before.")
VIEW = Parameter("string", "Response detail; get defaults full, search standard.", choices=("short", "standard", "full"))
FIELDS = {
    "title": Parameter("string", "Task title.", min_length=1, max_length=service.TITLE_LIMIT),
    "description": text("Description; null clears it.", service.DESCRIPTION_LIMIT, True),
    "priority": Parameter("string", "Priority; defaults normal.", choices=service._PRIORITIES),
    "activity_key": text("Free-form activity key: dot-separated lowercase segments starting with a letter; ASCII digits, _ and - allowed. Null clears it.", service.ACTIVITY_LIMIT, True),
    "due_at": STAMP,
    "due_date": text("Date-only deadline (YYYY-MM-DD). Set instead of due_at. Null clears the date.", nullable=True),
}
IDENTITY = {"task_id": text("Task UUIDv4 returned by create/search/get; never a title or Graph reference.")}


def register_tasks(registry):
    def add(name, description, effect, handler, fields, required=(), minimum=0, references=True):
        registry.register(Operation(f"cerebro_tasks_{name}", description, "tasks", effect,
            entity_references(handler, "tasks", "task") if references else handler,
            fields, required, minimum))
    add("create", "Create an active or finished task. Finished tasks default completion to now.", Effect.WRITE,
        service.create_task, {**FIELDS, "status": Parameter("string", "Initial status; defaults active.", choices=service._ACTIVE_FINISHED),
        "started_at": STAMP, "completed_at": STAMP}, ("title",))
    add("get", "Retrieve task details including existing start/completion history. No audit log is available.", Effect.READ,
        service.get_task, {**IDENTITY, "include_deleted": Parameter("boolean", "Include Trash; defaults false."),
        "view": VIEW, "timezone": REVIEW_ZONE}, ("task_id",))
    add("search", "List/search active or finished tasks and activity history. Defaults active, excludes Trash. Literal case-insensitive title/description query; stable pagination.", Effect.READ,
        service.list_tasks, {"status": Parameter("string", "Status; defaults active.", choices=(*service._ACTIVE_FINISHED, "all")),
        "priority": FIELDS["priority"], "activity_key": FIELDS["activity_key"], "query": text("Literal title/description text.", service.TITLE_LIMIT),
        "due_before": STAMP, "due_after": STAMP, "deleted": Parameter("boolean", "Select only Trash instead of live tasks."),
        "due_date_after": DUE_DAY_BOUND, "due_date_before": DUE_DAY_BOUND, "timezone": REVIEW_ZONE,
        "limit": Parameter("integer", "Page size; defaults 50.", minimum=1, maximum=service.MAX_LIMIT),
        "offset": Parameter("integer", "Page offset; defaults 0.", minimum=0, maximum=service.MAX_OFFSET), "view": VIEW})
    add("update", "Update selected fields; omitted fields are preserved.", Effect.WRITE, service.update_task,
        {**IDENTITY, **FIELDS}, ("task_id",), 2)
    for name, handler, extra in (
        ("start", service.start_task, {"started_at": STAMP}),
        ("finish", service.finish_task, {"completed_at": STAMP}),
        ("reopen", service.reopen_task, {}),
        ("delete", service.delete_task, {"expected_updated_at": text("Exact updated_at from get; optional concurrency guard.")}),
        ("restore", service.restore_task, {}),
    ):
        add(name, {"start": "Start an active task; defaults to now; repeat is a no-op.",
            "finish": "Finish a task; defaults to now; repeat is a no-op.",
            "reopen": "Reopen a finished task, clearing start and completion timestamps.",
            "delete": "Soft-delete to Trash; preserves data.", "restore": "Restore from Trash."}[name],
            Effect.WRITE, handler, {**IDENTITY, **extra}, ("task_id",))
    add("stats", "Existing completion/activity statistics excluding Trash. Date bounds filter completions inclusively in timezone; active count remains current.",
        Effect.READ, stats.task_stats, {"activity_key": FIELDS["activity_key"], "from_date": DAY, "to_date": DAY,
        "timezone": ZONE, "group_by": Parameter("string", "Optional grouping.", nullable=True, choices=("weekday", "hour", "activity"))}, references=False)
