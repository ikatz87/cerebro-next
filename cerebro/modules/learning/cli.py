"""Learning CLI presentation; all database access belongs to storage."""

import json
from pathlib import Path
from typing import Annotated

import typer

from cerebro.core.cli_common import JsonCommand, JsonGroup, module_error, resolve_workspace, select_name, select_query
from cerebro.core.profiles import ProfileError
from . import classification, concepts, progress, queries
from .areas_cli import app as areas_app
from .evidence_cli import app as evidence_app
from .service import learning_status, require_learning
from .sessions_cli import app as sessions_app
from .skill import read_skill


app = typer.Typer(cls=JsonGroup, no_args_is_help=True,
                  help="Manage concepts, Knowledge Areas, declared progress, sessions and evidence.")


@app.callback()
def options(
    directory: Annotated[Path | None, typer.Option("--directory", "-d", help="Exact workspace directory; defaults to CWD.")] = None,
):
    """Use the existing workspace selection; no automatic initialization."""


@app.command("status", cls=JsonCommand)
def status(
    json_output: Annotated[bool, typer.Option("--json", help="Emit the stable structured status contract.")] = False,
):
    """Check identity, schema history and SQLite integrity without changing data."""
    try:
        result = learning_status(resolve_workspace())
    except (ProfileError, OSError) as exc:
        module_error(str(exc), getattr(exc, "code", "operation_failed"), details=getattr(exc, "details", None))
    if json_output:
        typer.echo(json.dumps({"status": "success", **result}, ensure_ascii=False))
    else:
        typer.echo(f"Learning: available, initialized\nSchema: {result['schema_version']}\n"
                   f"Migrations: valid\nIntegrity: {result['integrity']}\nDatabase: {result['database']}")


@app.command("skill", cls=JsonCommand)
def skill():
    """Read this workspace's editable Learning Markdown instructions."""
    try:
        typer.echo(read_skill(require_learning(resolve_workspace())))
    except (ProfileError, OSError) as exc:
        module_error(str(exc), getattr(exc, "code", "operation_failed"))


concepts_app = typer.Typer(cls=JsonGroup, no_args_is_help=True, help="Manage workspace-local Learning concepts.")
app.add_typer(concepts_app, name="concepts")
app.add_typer(areas_app, name="areas")
app.add_typer(sessions_app, name="sessions")
app.add_typer(evidence_app, name="evidence")
progress_app = typer.Typer(cls=JsonGroup, no_args_is_help=True, help="Manage declared concept progress.")
app.add_typer(progress_app, name="progress")


def _concept_result(operation, action):
    try:
        data = action(resolve_workspace())
    except (concepts.GraphSyncPending, concepts.NameConflict) as exc:
        details = ({"committed": True, "id": exc.concept_id} if isinstance(exc, concepts.GraphSyncPending)
                   else {"conflicting_id": exc.concept_id})
        typer.echo(json.dumps({"status": "error", "code": exc.code, "error": str(exc), "message": str(exc),
                               **details}, ensure_ascii=False), err=True)
        raise typer.Exit(1) from exc
    except concepts.ContentRevisionConflict as exc:
        typer.echo(json.dumps({"status": "error", "code": exc.code, "error": str(exc), "message": str(exc),
                               **exc.details}, ensure_ascii=False), err=True)
        raise typer.Exit(1) from exc
    except (ProfileError, OSError) as exc:
        module_error(str(exc), getattr(exc, "code", "operation_failed"), details=getattr(exc, "details", None))
    if data is None:
        typer.echo(json.dumps({"status": "cancelled", "operation": operation}))
    else:
        typer.echo(json.dumps({"status": "success", "operation": operation, "data": data}, ensure_ascii=False))


@app.command("search", cls=JsonCommand)
def search(
    query: Annotated[str | None, typer.Argument(help="Legacy positional search text.")] = None,
    area: Annotated[str | None, typer.Option(help="Direct active Knowledge Area UUID.")] = None,
    status: Annotated[str | None, typer.Option(help="Declared current progress status.")] = None,
    limit: int = 50,
    offset: int = 0,
    named_query: Annotated[str | None, typer.Option("--query", help="Search text.")] = None,
):
    """Search active concept names and descriptions. With a filter, QUERY may be empty."""
    query = select_query(named_query, query, "positional QUERY")
    if query is None:
        module_error("Supply --query TEXT or positional QUERY.", "invalid_arguments")
    _concept_result("search", lambda root: queries.search_concepts(
        root, query, area=area, status=status, limit=limit, offset=offset,
    ))


@app.command("context", cls=JsonCommand)
def context(
    concept_id: str,
    areas_limit: int = queries.AREAS_DEFAULT_LIMIT,
    areas_offset: int = 0,
    sessions_limit: int = queries.ACTIVITY_DEFAULT_LIMIT,
    sessions_offset: int = 0,
    evidence_limit: int = queries.ACTIVITY_DEFAULT_LIMIT,
    evidence_offset: int = 0,
):
    """Read one active concept and bounded pages of directly linked Learning records."""
    _concept_result("context", lambda root: queries.concept_context(
        root, concept_id, areas_limit=areas_limit, areas_offset=areas_offset,
        sessions_limit=sessions_limit, sessions_offset=sessions_offset,
        evidence_limit=evidence_limit, evidence_offset=evidence_offset,
    ))


@concepts_app.command("add-area", cls=JsonCommand)
def add_area(concept_id: str, area_id: str):
    """Add or reactivate a direct Knowledge Area membership."""
    _concept_result("add-area", lambda root: classification.add_area(root, concept_id, area_id))


@concepts_app.command("remove-area", cls=JsonCommand)
def remove_area(concept_id: str, area_id: str):
    """Soft-delete a direct Knowledge Area membership."""
    _concept_result("remove-area", lambda root: classification.remove_area(root, concept_id, area_id))


@concepts_app.command("areas", cls=JsonCommand)
def concept_areas(
    concept_id: str,
    limit: Annotated[int, typer.Option(min=1, max=200)] = 50,
    offset: Annotated[int, typer.Option(min=0)] = 0,
):
    """List a bounded page of a concept's active areas."""
    _concept_result("areas", lambda root: classification.list_concept_areas(root, concept_id,
                                                                           limit=limit, offset=offset))


@concepts_app.command("create", cls=JsonCommand)
def create(
    name: Annotated[str | None, typer.Argument(help="Legacy positional name.")] = None,
    namespace: str = concepts.DEFAULT_NAMESPACE,
    description: str = "",
    source_kind: Annotated[str | None, typer.Option(help="Declared origin: user, ai or imported.")] = None,
    source_ref: Annotated[str | None, typer.Option(help="Opaque source reference without credentials.")] = None,
    request_id: Annotated[str | None, typer.Option(help="Canonical UUID reused only for an identical create retry.")] = None,
    named: Annotated[str | None, typer.Option("--name", help="Display name.")] = None,
):
    """Create a concept and register its Graph identity."""
    name = select_name(name, named)
    _concept_result("create", lambda root: concepts.create_concept(
        root, name, namespace=namespace, description=description, source_kind=source_kind,
        source_ref=source_ref, request_id=request_id,
    ))


@concepts_app.command("list", cls=JsonCommand)
def list_concepts(
    namespace: str | None = None,
    include_deleted: bool = False,
    limit: Annotated[int, typer.Option(min=1, max=200)] = 50,
    offset: Annotated[int, typer.Option(min=0)] = 0,
):
    """List one bounded page of concepts in a stable order."""
    _concept_result("list", lambda root: concepts.list_concepts(root, namespace=namespace,
                                                                include_deleted=include_deleted,
                                                                limit=limit, offset=offset))


@concepts_app.command("get", cls=JsonCommand)
@concepts_app.command("show", cls=JsonCommand)
def show(concept_id: str):
    """Read one concept, including a retained concept, by its exact UUID."""
    _concept_result("show", lambda root: concepts.show_concept(root, concept_id))


@concepts_app.command("update", cls=JsonCommand)
def update(
    concept_id: str,
    name: str | None = None,
    description: str | None = None,
    namespace: str | None = None,
    source_kind: Annotated[str | None, typer.Option(help="Declared origin: user, ai or imported.")] = None,
    source_ref: Annotated[str | None, typer.Option(help="Opaque source reference. Pass empty text to clear it.")] = None,
):
    """Update concept content or provenance without changing its identifiers."""
    _concept_result("update", lambda root: concepts.change_concept(
        root, concept_id, operation="update", name=name, namespace=namespace, description=description,
        source_kind=source_kind, source_ref=source_ref,
    ))


@concepts_app.command("verify", cls=JsonCommand)
def verify(
    concept_id: str,
    expected_revision: Annotated[int, typer.Option(help="Exact content_revision that was reviewed.")],
    verifier: Annotated[str, typer.Option(help="Declared verifier label. This identity is unauthenticated.")],
    note: str | None = None,
):
    """Explicitly record verification of the reviewed revision without prompting."""
    _concept_result("verify", lambda root: concepts.verify_concept(
        root, concept_id, expected_revision=expected_revision, verifier=verifier, note=note,
    ))


@concepts_app.command("verification-history", cls=JsonCommand)
def verification_history(
    concept_id: str,
    limit: Annotated[int, typer.Option(min=1, max=200)] = 50,
    offset: Annotated[int, typer.Option(min=0)] = 0,
):
    """List a bounded page of verification events, newest first."""
    _concept_result("verification-history", lambda root: concepts.verification_history(
        root, concept_id, limit=limit, offset=offset,
    ))


@concepts_app.command("delete", cls=JsonCommand)
def delete(
    concept_id: str,
    yes: Annotated[bool, typer.Option("--yes", help="Explicitly confirm moving this concept to Trash.")] = False,
):
    """Move a concept to recoverable Trash after confirmation."""
    def operation(root):
        from cerebro.core.main_router import confirm_operation

        current = concepts.show_concept(root, concept_id)
        if current["deleted_at"] is not None:
            return current
        if not yes and not confirm_operation(
            "Move this concept to recoverable Trash? [y/N]", {"y", "Y", "yes", "YES"},
            require_input=True, nonblocking=True,
            concept={field: current[field] for field in ("id", "name", "namespace")},
        ):
            return None
        return concepts.change_concept(root, concept_id, operation="delete", expected_version=current["version"])

    _concept_result("delete", operation)


@concepts_app.command("restore", cls=JsonCommand)
def restore(concept_id: str, name: str | None = None):
    """Restore the original concept and optionally supply a new name to resolve a conflict."""
    _concept_result("restore", lambda root: concepts.change_concept(root, concept_id, operation="restore", name=name))


@progress_app.command("show", cls=JsonCommand)
def show_progress(concept_id: str):
    """Read the declared status of an active or retained concept."""
    _concept_result("show", lambda root: progress.show_progress(root, concept_id))


@progress_app.command("set", cls=JsonCommand)
def set_progress(
    concept_id: str,
    status: str,
    actor_kind: Annotated[str | None, typer.Option(help="Declared actor: user, ai or imported.")] = None,
    actor_ref: Annotated[str | None, typer.Option(help="Opaque, unauthenticated actor reference.")] = None,
    reason: str | None = None,
):
    """Declare a status, or explicitly reset to not_started."""
    _concept_result("set", lambda root: progress.set_progress(
        root, concept_id, status, actor_kind=actor_kind, actor_ref=actor_ref, reason=reason,
    ))


@progress_app.command("history", cls=JsonCommand)
def progress_history(
    concept_id: str,
    limit: int = 50,
    before_sequence: Annotated[int | None, typer.Option(help="Only events below this sequence.")] = None,
):
    """Read a bounded page of declared status changes, newest first."""
    _concept_result("history", lambda root: progress.progress_history(
        root, concept_id, limit=limit, before_sequence=before_sequence,
    ))
