"""Structured CLI for Learning Sessions."""

import json
import re
import sys
from typing import Annotated

import typer

from cerebro.core.cli_common import JsonCommand, JsonGroup, module_error, resolve_workspace
from cerebro.core.profiles import ProfileError
from cerebro.module_sdk import ModuleError

from . import sessions


app = typer.Typer(cls=JsonGroup, no_args_is_help=True, help="Record and inspect completed learning activities.")

ActivityAt = Annotated[str, typer.Option("--at", help="ISO activity timestamp with an explicit timezone.")]
Limit = Annotated[int, typer.Option(min=1, max=200)]
Offset = Annotated[int, typer.Option(min=0)]


def _result(operation, action):
    try:
        data = action(resolve_workspace())
    except (ProfileError, OSError) as exc:
        module_error(str(exc), getattr(exc, "code", "operation_failed"), details=getattr(exc, "details", None))
    if data is None:
        typer.echo(json.dumps({"status": "cancelled", "operation": operation}))
    else:
        typer.echo(json.dumps({"status": "success", "operation": operation, "data": data}, ensure_ascii=False))


def _parse_duration(value):
    if not re.fullmatch(r"[0-9]{1,19}", value):
        raise ModuleError("Duration must be a positive integer in minutes.", "invalid_duration_minutes")
    return int(value)


@app.command("create", cls=JsonCommand)
def create(
    title: str,
    at: ActivityAt,
    duration_minutes: Annotated[str | None, typer.Option(help="Optional positive integer minutes.")] = None,
    description: str | None = None,
    notes: str | None = None,
    actor_kind: Annotated[str | None, typer.Option(help="Declared actor: user, ai or imported.")] = None,
    actor_ref: Annotated[str | None, typer.Option(help="Opaque, unauthenticated actor reference.")] = None,
):
    """Record a completed activity, with or without concepts."""
    _result("create", lambda root: sessions.create_session(
        root, title, at, duration_minutes=_parse_duration(duration_minutes) if duration_minutes is not None else None,
        description=description, notes=notes, actor_kind=actor_kind, actor_ref=actor_ref,
    ))


@app.command("update", cls=JsonCommand)
def update(
    session_id: str,
    title: str | None = None,
    at: ActivityAt | None = None,
    duration_minutes: Annotated[str | None, typer.Option(help="Positive integer minutes. Pass empty text to clear.")] = None,
    description: Annotated[str | None, typer.Option(help="Pass empty text to clear.")] = None,
    notes: Annotated[str | None, typer.Option(help="Pass empty text to clear.")] = None,
):
    """Edit an active session while preserving its UUID and concept memberships."""
    def operation(root):
        duration = sessions.KEEP_DURATION
        if duration_minutes is not None:
            duration = _parse_duration(duration_minutes) if duration_minutes else None
        return sessions.update_session(root, session_id, title=title, activity_at=at, duration_minutes=duration,
                                       description=description, notes=notes)

    _result("update", operation)


@app.command("list", cls=JsonCommand)
def list_sessions(
    concept: Annotated[str | None, typer.Option(help="Filter by linked active concept UUID.")] = None,
    limit: Limit = 50,
    offset: Offset = 0,
):
    """List active sessions by activity time, newest first."""
    _result("list", lambda root: sessions.list_sessions(root, concept_id=concept, limit=limit, offset=offset))


@app.command("show", cls=JsonCommand)
def show(session_id: str):
    """Read an active or retained session and up to 50 linked active concept UUIDs."""
    _result("show", lambda root: sessions.show_session(root, session_id))


@app.command("add-concept", cls=JsonCommand)
def add_concept(session_id: str, concept_id: str):
    """Add or reactivate a membership between an active session and concept."""
    _result("add-concept", lambda root: sessions.change_membership(root, session_id, concept_id, add=True))


@app.command("remove-concept", cls=JsonCommand)
def remove_concept(session_id: str, concept_id: str):
    """Soft-delete a concept membership."""
    _result("remove-concept", lambda root: sessions.change_membership(root, session_id, concept_id, add=False))


@app.command("concepts", cls=JsonCommand)
def list_concepts(session_id: str, limit: Limit = 50, offset: Offset = 0):
    """List a bounded page of directly linked active concepts in UUID order."""
    _result("concepts", lambda root: sessions.list_session_concepts(root, session_id, limit=limit, offset=offset))


@app.command("delete", cls=JsonCommand)
def delete(
    session_id: str,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Explicitly confirm moving this session to Trash.")] = False,
):
    """Move the session to recoverable Trash after confirmation."""
    def operation(root):
        from cerebro.core.main_router import confirm_operation

        if not yes:
            if not sys.stdin.isatty():
                raise ModuleError("Non-interactive session deletion requires --yes.", "confirmation_required")
            current = sessions.show_session(root, session_id)
            if current["deleted_at"] is None and not confirm_operation(
                "Move this session to recoverable Trash? [y/N]", {"y", "Y", "yes", "YES"},
                require_input=True, session={field: current[field] for field in ("id", "title")},
            ):
                return None
        return sessions.set_session_deleted(root, session_id, deleted=True)

    _result("delete", operation)


@app.command("restore", cls=JsonCommand)
def restore(session_id: str):
    """Restore a retained session and preserve its existing membership state."""
    _result("restore", lambda root: sessions.set_session_deleted(root, session_id, deleted=False))
