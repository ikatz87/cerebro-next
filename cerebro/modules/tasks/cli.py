"""Public Tasks commands for the selected workspace."""

from enum import StrEnum
from pathlib import Path
from typing import Annotated

import typer

from cerebro.core.cli_common import JsonCommand, JsonGroup, confirmed_trash, module_error, module_result

from . import service, stats, storage


app = typer.Typer(cls=JsonGroup, help="Manage planned tasks and completed activities in this workspace.")
trash = typer.Typer(cls=JsonGroup, help="Inspect tasks in recoverable Trash.")
app.add_typer(trash, name="trash")


class TaskStatus(StrEnum):
    ACTIVE = "active"
    FINISHED = "finished"


class ListStatus(StrEnum):
    ACTIVE = "active"
    FINISHED = "finished"
    ALL = "all"


class Priority(StrEnum):
    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"


class View(StrEnum):
    SHORT = "short"
    STANDARD = "standard"
    FULL = "full"


class ClearField(StrEnum):
    DESCRIPTION = "description"
    ACTIVITY_KEY = "activity-key"
    DUE_AT = "due-at"


class GroupBy(StrEnum):
    WEEKDAY = "weekday"
    HOUR = "hour"
    ACTIVITY = "activity"


TaskID = Annotated[str, typer.Argument(help="Full UUID of the task.")]
Description = Annotated[str | None, typer.Option(help="Optional literal task description.")]
PriorityOption = Annotated[Priority | None, typer.Option(help="Task priority.")]
ActivityKey = Annotated[str | None, typer.Option(help="At most 64 ASCII characters, e.g. shopping.yogurt. Dot-separated lowercase segments start with a letter and may include digits, underscores or hyphens.")]
DueAt = Annotated[str | None, typer.Option(help="Deadline as an ISO-8601 timestamp with explicit timezone.")]
StartedAt = Annotated[str | None, typer.Option(help="Actual start as an ISO-8601 timestamp with explicit timezone.")]
CompletedAt = Annotated[str | None, typer.Option(help="Actual completion as an ISO-8601 timestamp with explicit timezone.")]
DueBefore = Annotated[str | None, typer.Option(help="Include deadlines at or before this timezone-explicit timestamp.")]
DueAfter = Annotated[str | None, typer.Option(help="Include deadlines at or after this timezone-explicit timestamp.")]
ListStatusOption = Annotated[ListStatus, typer.Option(help="Select active tasks, finished tasks, or both.")]
Query = Annotated[str | None, typer.Option(help="Literal case-insensitive substring in title or description.")]
ViewOption = Annotated[View, typer.Option(help="Fields to return. Standard previews descriptions up to 512 characters.")]
Limit = Annotated[int, typer.Option(min=1, max=service.MAX_LIMIT, help="Maximum result count.")]
Offset = Annotated[int, typer.Option(min=0, max=service.MAX_OFFSET, help="Number of results to skip.")]


@app.callback()
def tasks_options(
    directory: Annotated[Path | None, typer.Option("--directory", "-d", help="Exact workspace directory; defaults to CWD.")] = None,
):
    """Select a workspace for Tasks."""


@app.command("create", cls=JsonCommand)
def create(
    title: Annotated[str, typer.Option(help="Title of the task.")],
    description: Description = None,
    priority: Annotated[Priority, typer.Option(help="Task priority.")] = Priority.NORMAL,
    activity_key: ActivityKey = None,
    due_at: DueAt = None,
    status: Annotated[TaskStatus, typer.Option(help="Create a planned task or record a completed activity.")] = TaskStatus.ACTIVE,
    started_at: StartedAt = None,
    completed_at: CompletedAt = None,
):
    """Create one task. Finished creation uses the present time if completion time is omitted."""
    module_result("create", service.create_task, title=title, description=description, priority=priority,
                  activity_key=activity_key, due_at=due_at, status=status, started_at=started_at,
                  completed_at=completed_at)


@app.command("get", cls=JsonCommand)
def get(
    task_id: TaskID,
    include_deleted: Annotated[bool, typer.Option(help="Also accept a UUID from Trash.")] = False,
    view: ViewOption = View.FULL,
):
    """Read one task by UUID."""
    module_result("get", service.get_task, task_id, include_deleted=include_deleted, view=view)


@app.command("list", cls=JsonCommand)
def list_tasks(
    status: ListStatusOption = ListStatus.ACTIVE,
    priority: PriorityOption = None,
    activity_key: ActivityKey = None,
    query: Query = None,
    due_before: DueBefore = None,
    due_after: DueAfter = None,
    limit: Limit = service.DEFAULT_LIMIT,
    offset: Offset = 0,
    view: ViewOption = View.STANDARD,
):
    """List tasks outside Trash by creation time, newest first."""
    module_result("list", service.list_tasks, status=status, priority=priority, activity_key=activity_key,
                  query=query, due_before=due_before, due_after=due_after, limit=limit, offset=offset, view=view)


@app.command("search", cls=JsonCommand, help="Search records using the same filters as find.")
@app.command("find", cls=JsonCommand)
def find(
    query: Annotated[str, typer.Option(help="Literal case-insensitive substring in title or description.")],
    status: ListStatusOption = ListStatus.ACTIVE,
    priority: PriorityOption = None,
    activity_key: ActivityKey = None,
    due_before: DueBefore = None,
    due_after: DueAfter = None,
    limit: Limit = service.DEFAULT_LIMIT,
    offset: Offset = 0,
    view: ViewOption = View.STANDARD,
):
    """Find matching tasks outside Trash by creation time, newest first."""
    module_result("find", service.list_tasks, status=status, priority=priority, activity_key=activity_key,
                  query=query, due_before=due_before, due_after=due_after, limit=limit, offset=offset, view=view)


@trash.command("list", cls=JsonCommand)
def list_trash(
    status: ListStatusOption = ListStatus.ALL,
    priority: PriorityOption = None,
    activity_key: ActivityKey = None,
    query: Query = None,
    due_before: DueBefore = None,
    due_after: DueAfter = None,
    limit: Limit = service.DEFAULT_LIMIT,
    offset: Offset = 0,
    view: ViewOption = View.STANDARD,
):
    """List recoverable Trash by creation time, newest first."""
    module_result("trash_list", service.list_tasks, status=status, priority=priority, activity_key=activity_key,
                  query=query, due_before=due_before, due_after=due_after, limit=limit, offset=offset, view=view,
                  deleted=True)


@app.command("update", cls=JsonCommand)
def update(
    task_id: TaskID,
    title: Annotated[str | None, typer.Option(help="New title.")] = None,
    description: Description = None,
    priority: PriorityOption = None,
    activity_key: ActivityKey = None,
    due_at: DueAt = None,
    clear: Annotated[list[ClearField] | None, typer.Option(help="Clear an optional field. Repeat as needed.")] = None,
):
    """Update selected task fields without changing task lifecycle."""
    fields = {"title": title, "description": description, "priority": priority,
              "activity_key": activity_key, "due_at": due_at}
    changes = {field: value for field, value in fields.items() if value is not None}
    for option in dict.fromkeys(clear or ()):
        field = option.value.replace("-", "_")
        if field in changes:
            module_error(f"Cannot set and clear {option.value} in the same update.", "invalid_arguments")
        changes[field] = None
    module_result("update", service.update_task, task_id, **changes)


@app.command("start", cls=JsonCommand)
def start(task_id: TaskID, started_at: StartedAt = None):
    """Record the start of an active task. Defaults to the present time."""
    module_result("start", service.start_task, task_id, started_at=started_at)


@app.command("finish", cls=JsonCommand)
def finish(task_id: TaskID, completed_at: CompletedAt = None):
    """Record confirmed completion. Defaults to the present time."""
    module_result("finish", service.finish_task, task_id, completed_at=completed_at)


@app.command("reopen", cls=JsonCommand)
def reopen(task_id: TaskID):
    """Return a finished task to active and clear its previous start and completion."""
    module_result("reopen", service.reopen_task, task_id)


@app.command("delete", cls=JsonCommand)
def delete(
    task_id: TaskID,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Explicitly confirm the move to Trash.")] = False,
):
    """Move one task to recoverable Trash after confirmation."""
    module_result("delete", confirmed_trash, task_id, yes, service.get_task, service.delete_task, "task", "title")


@app.command("restore", cls=JsonCommand)
def restore(task_id: TaskID):
    """Restore a task from Trash with its existing identity and activity times."""
    module_result("restore", service.restore_task, task_id)


@app.command("stats", cls=JsonCommand)
def task_stats(
    activity_key: ActivityKey = None,
    from_date: Annotated[str | None, typer.Option("--from", help="First local completion date (YYYY-MM-DD).")] = None,
    to_date: Annotated[str | None, typer.Option("--to", help="Last local completion date (YYYY-MM-DD).")] = None,
    timezone: Annotated[str, typer.Option(help="IANA timezone for date bounds and time buckets.")] = "UTC",
    group_by: Annotated[GroupBy | None, typer.Option(help="Group finished tasks by completion weekday, hour, or activity.")] = None,
):
    """Count current tasks and summarize elapsed durations from known activity times."""
    module_result("stats", stats.task_stats, activity_key=activity_key, from_date=from_date, to_date=to_date,
                  timezone=timezone, group_by=group_by)


@app.command("skill", cls=JsonCommand)
def skill():
    """Read the workspace's editable Tasks instructions."""
    module_result("skill", lambda root: {"markdown": storage.read_skill(root)})
