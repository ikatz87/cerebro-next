"""Timeline CLI and shared contextual Contacts commands."""

from enum import StrEnum
import json
from pathlib import Path
from typing import Annotated

import typer

from cerebro.core.cli_decisions import FLAG_HELP, decide
from cerebro.core.cli_common import JsonCommand, JsonGroup, module_error, module_result
from cerebro.native_tools import Effect, NativeToolEngine

from . import storage

app = typer.Typer(cls=JsonGroup, help="Chronological history with optional branches and historical events.")
context_app = typer.Typer(cls=JsonGroup, help="Explicit context-aware linking through registered domain operations.")


class Kind(StrEnum):
    TIMELINE = "timeline"
    BRANCH = "branch"
    EVENT = "event"


class SearchKind(StrEnum):
    TIMELINE = "timeline"
    BRANCH = "branch"
    EVENT = "event"
    ALL = "all"


class Status(StrEnum):
    ACTIVE = "active"
    PAUSED = "paused"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class Mode(StrEnum):
    LINK = "link"
    FIND_OR_LINK = "find_or_link"
    CREATE = "create"
    FIND_OR_CREATE = "find_or_create"


Directory = Annotated[Path | None, typer.Option("--directory", "-d", help="Exact workspace; defaults to CWD.")]
Limit = Annotated[int, typer.Option(min=1, max=500)]
Offset = Annotated[int, typer.Option(min=0, max=1000000)]
Budget = Annotated[int, typer.Option(min=2048, max=262144, help="Compact JSON data budget in UTF-8 bytes.")]
Descendants = Annotated[bool, typer.Option(
    "--descendants/--no-descendants", help="Include substructure by default. An Event always selects itself."
)]


@app.callback()
def options(directory: Directory = None):
    """Select the Timeline workspace."""


@context_app.callback()
def context_options(directory: Directory = None):
    """Select the context workspace."""


def invoke(group, operation_name, **arguments):
    def execute(root):
        if group == "timeline" and operation_name == "update":
            from .service import require_update_access

            # Respect any caller scope before entering the local CLI engine.
            require_update_access()
        engine = NativeToolEngine(root, allowed_effects=(Effect.READ, Effect.WRITE))
        result = engine.execute(f"cerebro_{group}_{operation_name}", arguments)
        if result["status"] != "ok":
            error = result["error"]
            module_error(error["message"], error["code"], details={"result": result})
        return result["data"]

    module_result(operation_name, execute)


@app.command("create", cls=JsonCommand)
def create(title: str, kind: Kind = Kind.TIMELINE, description: str | None = None,
           timeline_id: str | None = None, parent_id: str | None = None, branch_id: str | None = None,
           status: Annotated[Status | None, typer.Option(
               help="Timeline-only lifecycle status; defaults to active. Omit for Branch/Event."
           )] = None, started_at: str | None = None, ended_at: str | None = None,
           occurred_at: str | None = None):
    """Create a Timeline (default), Branch or historical Event."""
    fields = {key: value for key, value in locals().items() if value is not None}
    fields["kind"] = kind.value
    if status is not None:
        fields["status"] = status.value
    invoke("timeline", "create", **fields)


@app.command("get", cls=JsonCommand)
def get(entity_id: str, include_deleted: bool = False):
    """Read a Timeline, Branch or Event UUID."""
    invoke("timeline", "get", entity_id=entity_id, include_deleted=include_deleted)


@app.command("list", cls=JsonCommand)
@app.command("search", cls=JsonCommand)
def search(kind: SearchKind = SearchKind.TIMELINE, query: str | None = None, timeline_id: str | None = None,
           include_deleted: bool = False, limit: Limit = 50, offset: Offset = 0, output_budget: Budget = 16384):
    """Flat discovery with full contextual paths; default lists Timelines."""
    fields = {key: value for key, value in locals().items() if value is not None}
    fields["kind"] = kind.value
    invoke("timeline", "search", **fields)


@app.command("structure", cls=JsonCommand)
def structure(timeline_id: str, limit: Limit = 500, offset: Offset = 0, output_budget: Budget = 16384,
              branch_id: str | None = None):
    """Page the hierarchy. With --branch-id, list only branches below that Branch."""
    invoke("timeline", "structure", **{key: value for key, value in locals().items() if value is not None})


@app.command("events", cls=JsonCommand)
def events(entity_id: str, descendants: Descendants = True, limit: Limit = 50, offset: Offset = 0,
           output_budget: Budget = 16384,
           occurred_from: Annotated[str | None, typer.Option(help="Inclusive UTC date or zoned instant. Future bounds allowed.")] = None,
           occurred_to: Annotated[str | None, typer.Option(help="Through the whole UTC date or exact zoned instant. Future bounds allowed.")] = None,
           recent: bool = False):
    """Read history oldest first. Use --recent for newest first or --no-descendants for direct events."""
    invoke("timeline", "events", **{key: value for key, value in locals().items() if value is not None})


@app.command("context", cls=JsonCommand)
def context(entity_id: str, descendants: Descendants = True, limit: Limit = 50, offset: Offset = 0,
            output_budget: Budget = 16384):
    """Page external edges only with --offset. Continue the repeated history preview via events --recent."""
    invoke("timeline", "context", **locals())


@app.command("update", cls=JsonCommand)
def update(entity_id: str, changes: Annotated[str, typer.Option(help="JSON object of changed fields; null clears optional fields.")],
           expected_updated_at: Annotated[str | None, typer.Option(
               help="Current updated_at from get, required when changing or clearing parent_id or branch_id."
           )] = None):
    """Correct one record inside its Timeline. A placement change requires --expected-updated-at."""
    try:
        if len(changes) > 50000:
            raise ValueError
        fields = json.loads(changes)
        if type(fields) is not dict or {"entity_id", "expected_updated_at", "group", "operation_name"} & fields.keys():
            raise ValueError
    except (ValueError, RecursionError):
        module_error("Supply a JSON object containing editable fields only.", "invalid_arguments")
    if expected_updated_at is not None:
        fields["expected_updated_at"] = expected_updated_at
    invoke("timeline", "update", entity_id=entity_id, **fields)


@app.command("overview", cls=JsonCommand)
def overview(entity_id: str, descendants: Descendants = True, output_budget: Budget = 16384):
    """Read structure, history and connections. Check complete and follow each section's continuations."""
    invoke("timeline", "overview", **locals())


@app.command("delete", cls=JsonCommand)
def delete(entity_id: str, expected_updated_at: str,
           yes: Annotated[bool, typer.Option("--yes", "-y", help=FLAG_HELP)] = False):
    """Move one empty entity to Trash after checking its revision."""
    from cerebro.core.cli_common import resolve_workspace
    from cerebro.core.profiles import ProfileError

    try:
        decide(resolve_workspace(), None, automation=yes)
    except ProfileError as exc:
        module_error(str(exc), exc.code)
    invoke("timeline", "lifecycle", entity_id=entity_id, action="delete", expected_updated_at=expected_updated_at)


@app.command("restore", cls=JsonCommand)
def restore(entity_id: str):
    """Restore with original identity; ancestors must be active."""
    invoke("timeline", "lifecycle", entity_id=entity_id, action="restore")


@context_app.command("contacts", cls=JsonCommand)
def contacts(context_ref: str, mode: Mode = Mode.LINK, entity_ref: str | None = None,
             query: str | None = None, relation_type: str = "RELATED_TO",
             request_id: str | None = None, name: str | None = None, surname: str | None = None,
             phone: str | None = None, email: str | None = None, fields_json: str | None = None):
    """Link a selected Contact or discover candidates without identity inference."""
    fields = {key: value for key, value in locals().items() if value is not None}
    fields.pop("fields_json", None)
    if fields_json is not None:
        from cerebro.application.contacts import _FIELDS

        try:
            extra = json.loads(fields_json)
            if not isinstance(extra, dict) or (extra.keys() - _FIELDS.keys() or extra.keys() & fields.keys()):
                raise ValueError("Expected contact fields without duplicate command arguments.")
        except ValueError as exc:
            module_error(str(exc), "invalid_arguments")
        fields.update(extra)
    fields["mode"] = mode.value
    invoke("context", "contacts", **fields)


@context_app.command("types", cls=JsonCommand)
def types():
    """Discover actual Graph types, direction and endpoint constraints."""
    invoke("context", "types")


@app.command("skill", cls=JsonCommand)
def skill():
    """Read the editable Timeline instructions installed in this workspace."""
    module_result("skill", lambda root: {"markdown": storage.read_skill(root)})
