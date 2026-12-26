"""Structured CLI for Learning Evidence."""

import json
from typing import Annotated

import typer

from cerebro.core.cli_decisions import FLAG_HELP, decide, remove_membership, replace_link
from cerebro.core.cli_common import JsonCommand, JsonGroup, module_error, resolve_workspace
from cerebro.core.profiles import ProfileError

from . import evidence


app = typer.Typer(cls=JsonGroup, no_args_is_help=True, help="Record and inspect evidence of learning outcomes.")

AT_HELP = "ISO occurrence timestamp with an explicit timezone."
TYPE_HELP = "One of: " + ", ".join(evidence.EVIDENCE_TYPES)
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


@app.command("create", cls=JsonCommand)
def create(
    title: str,
    evidence_type: Annotated[str, typer.Option("--type", help=TYPE_HELP)],
    at: Annotated[str, typer.Option("--at", help=AT_HELP)],
    result: str | None = None,
    description: str | None = None,
    artifact_ref: Annotated[str | None, typer.Option(help="Opaque artifact reference.")] = None,
    session: Annotated[str | None, typer.Option(help="Active Learning session UUID.")] = None,
    actor_kind: Annotated[str | None, typer.Option(help="Declared actor: user, ai or imported.")] = None,
    actor_ref: Annotated[str | None, typer.Option(help="Opaque, unauthenticated actor reference.")] = None,
):
    """Record an outcome before or after creating its concepts."""
    _result("create", lambda root: evidence.create_evidence(
        root, title, evidence_type, at, result=result, description=description, artifact_ref=artifact_ref,
        session_id=session, actor_kind=actor_kind, actor_ref=actor_ref,
    ))


@app.command("update", cls=JsonCommand)
def update(
    evidence_id: str,
    title: str | None = None,
    evidence_type: Annotated[str | None, typer.Option("--type", help=TYPE_HELP)] = None,
    at: Annotated[str | None, typer.Option("--at", help=AT_HELP)] = None,
    result: Annotated[str | None, typer.Option(help="Pass empty text to clear.")] = None,
    description: Annotated[str | None, typer.Option(help="Pass empty text to clear.")] = None,
    artifact_ref: Annotated[str | None, typer.Option(help="Pass empty text to clear.")] = None,
    session: Annotated[str | None, typer.Option(help="Active session UUID. Pass empty text to clear.")] = None,
):
    """Edit active evidence while preserving its UUID, provenance and memberships."""
    def change(root):
        def apply():
            return evidence.update_evidence(
                root, evidence_id, title=title, evidence_type=evidence_type, occurred_at=at, result=result,
                description=description, artifact_ref=artifact_ref, session_id=session,
            )

        if session is None:
            return apply()
        return replace_link(root, f"evidence {evidence_id}", lambda: evidence.show_evidence(root, evidence_id),
                            "session_id", lambda: session or None, apply)

    _result("update", change)


@app.command("list", cls=JsonCommand)
def list_evidence(
    concept: Annotated[str | None, typer.Option(help="Filter by linked active concept UUID.")] = None,
    session: Annotated[str | None, typer.Option(help="Filter by linked active or retained session UUID.")] = None,
    limit: Limit = 50,
    offset: Offset = 0,
):
    """List active evidence by occurrence time, newest first."""
    _result("list", lambda root: evidence.list_evidence(
        root, concept_id=concept, session_id=session, limit=limit, offset=offset,
    ))


@app.command("show", cls=JsonCommand)
def show(evidence_id: str):
    """Read an active or retained evidence record."""
    _result("show", lambda root: evidence.show_evidence(root, evidence_id))


@app.command("add-concept", cls=JsonCommand)
def add_concept(evidence_id: str, concept_id: str):
    """Add or reactivate a membership between active evidence and a concept."""
    _result("add-concept", lambda root: evidence.change_membership(root, evidence_id, concept_id, add=True))


@app.command("remove-concept", cls=JsonCommand)
def remove_concept(evidence_id: str, concept_id: str):
    """Soft-delete a concept membership."""
    _result("remove-concept", lambda root: remove_membership(
        root, f"evidence {evidence_id}", f"concept {concept_id}", lambda: evidence.change_membership(root, evidence_id, concept_id, add=False),
    ))


@app.command("concepts", cls=JsonCommand)
def list_concepts(evidence_id: str, limit: Limit = 50, offset: Offset = 0):
    """List a bounded page of linked active concepts in UUID order."""
    _result("concepts", lambda root: evidence.list_concepts(root, evidence_id, limit=limit, offset=offset))


@app.command("delete", cls=JsonCommand)
def delete(
    evidence_id: str,
    yes: Annotated[bool, typer.Option("--yes", "-y", help=FLAG_HELP)] = False,
):
    """Move evidence to recoverable Trash."""
    def operation(root):
        decide(root, None, automation=yes)
        return evidence.set_deleted(root, evidence_id, deleted=True)

    _result("delete", operation)


@app.command("restore", cls=JsonCommand)
def restore(evidence_id: str):
    """Restore retained evidence and preserve its existing memberships and session reference."""
    _result("restore", lambda root: evidence.set_deleted(root, evidence_id, deleted=False))
