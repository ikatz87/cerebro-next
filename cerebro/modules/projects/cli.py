"""Public commands for the workspace-local project registry."""

from pathlib import Path
from typing import Annotated

import typer

from cerebro.core.cli_decisions import FLAG_HELP
from cerebro.core.cli_common import JsonCommand, JsonGroup, confirmed_trash, module_error, module_result, select_query

from . import records, retrieval, service, storage
from .fields import OptionalField, ProjectStatus, ProjectType
from .records_cli import DateField, FromDate, Limit, QueryFilter, Sort, ToDate, TypeFilter, TypesFilter, View
from .records_cli import app as records_app


app = typer.Typer(cls=JsonGroup, help="Register and manage projects in the selected workspace.")
trash = typer.Typer(cls=JsonGroup, help="Inspect recoverably deleted projects.")
app.add_typer(trash, name="trash")
app.add_typer(records_app, name="records")

ProjectID = Annotated[str, typer.Argument(help="Project UUID.")]
Name = Annotated[str, typer.Option(help="Project name. Multiple projects may share a name.")]
Description = Annotated[str | None, typer.Option(help="Project description.")]
Classification = Annotated[ProjectType | None, typer.Option("--type", help="Project classification.")]
Status = Annotated[ProjectStatus | None, typer.Option(help="Project work status.")]
LocalPath = Annotated[str | None, typer.Option(help="Local project path to store as a reference.")]
RepositoryURL = Annotated[str | None, typer.Option(help="HTTP or HTTPS repository URL.")]
DocumentationPath = Annotated[str | None, typer.Option(help="Documentation path to store as a reference.")]
Goal = Annotated[str | None, typer.Option(help="What the project is intended to achieve.")]
Notes = Annotated[str | None, typer.Option(help="Short project-level context.")]


@app.callback()
def projects_options(
    directory: Annotated[Path | None, typer.Option("--directory", "-d", help="Exact workspace directory; defaults to CWD.")] = None,
):
    """Select a workspace for Projects."""


@app.command("create", cls=JsonCommand)
def create(
    name: Name,
    description: Description = None,
    project_type: Classification = None,
    status: Status = ProjectStatus.PLANNED,
    local_path: LocalPath = None,
    repository_url: RepositoryURL = None,
    documentation_path: DocumentationPath = None,
    goal: Goal = None,
    notes: Notes = None,
):
    """Register a project with its own UUID."""
    module_result("create", service.create_project, name=name, description=description,
                  project_type=project_type, status=status, local_path=local_path,
                  repository_url=repository_url, documentation_path=documentation_path, goal=goal, notes=notes)


@app.command("list", cls=JsonCommand)
def list_projects():
    """List projects outside Trash, newest first."""
    module_result("list", service.list_projects, items=True)


@app.command("get", cls=JsonCommand)
def get(
    project_id: ProjectID,
    include_deleted: Annotated[bool, typer.Option(help="Also accept a project in Trash.")] = False,
):
    """Read a project by UUID."""
    module_result("get", service.get_project, project_id, include_deleted=include_deleted)


@app.command("search", cls=JsonCommand, help="Search records using the same filters as find.")
@app.command("find", cls=JsonCommand)
def find(
    name: Annotated[str | None, typer.Option(help="Legacy project name substring.")] = None,
    query: Annotated[str | None, typer.Option(help="Case-insensitive project name substring.")] = None,
):
    """Find projects outside Trash by name."""
    name = select_query(query, name, "--name")
    if name is None:
        module_error("Supply --query TEXT or --name NAME.", "invalid_arguments")
    module_result("find", service.list_projects, items=True, name=name)


@app.command("summary", cls=JsonCommand)
def summary(project_id: ProjectID):
    """Show project metadata and compact counts of active and deleted records."""
    module_result("summary", retrieval.summary, project_id)


@app.command("stats", cls=JsonCommand)
def stats(project_id: ProjectID):
    """Count project records by type and Trash state and report timestamp ranges."""
    module_result("stats", retrieval.stats, project_id)


@app.command("context", cls=JsonCommand)
def context(
    project_id: ProjectID,
    record_type: TypeFilter = None,
    types: TypesFilter = None,
    query: QueryFilter = None,
    from_date: FromDate = None,
    to_date: ToDate = None,
    date_field: DateField = records.DateField.CREATED,
    sort: Sort = records.DateField.UPDATED,
    limit: Limit = retrieval.CONTEXT_LIMIT,
    view: View = records.View.STANDARD,
    max_chars: Annotated[int, typer.Option(
        min=1, max=retrieval.MAX_CHARS, help="Maximum Unicode characters across returned record text fields.",
    )] = retrieval.DEFAULT_MAX_CHARS,
):
    """Return bounded active records with matching and returned counts plus truncation totals."""
    module_result("context", retrieval.context, project_id, record_type=record_type, types=types, query=query,
                  from_date=from_date, to_date=to_date, date_field=date_field, sort=sort, limit=limit,
                  view=view, max_chars=max_chars)


@app.command("update", cls=JsonCommand)
def update(
    project_id: ProjectID,
    name: Annotated[str | None, typer.Option(help="New project name.")] = None,
    description: Description = None,
    project_type: Classification = None,
    status: Status = None,
    local_path: LocalPath = None,
    repository_url: RepositoryURL = None,
    documentation_path: DocumentationPath = None,
    goal: Goal = None,
    notes: Notes = None,
    clear: Annotated[list[OptionalField] | None, typer.Option(help="Clear an optional field. Repeat as needed.")] = None,
):
    """Set or clear supplied fields atomically."""
    fields = dict(name=name, description=description, project_type=project_type, status=status,
                  local_path=local_path, repository_url=repository_url, documentation_path=documentation_path,
                  goal=goal, notes=notes)
    changes = {field: value for field, value in fields.items() if value is not None}
    for field in dict.fromkeys(clear or ()):
        if field.value in changes:
            module_error(f"Cannot set and clear {field.value} in the same update.", "invalid_arguments")
        changes[field.value] = None
    module_result("update", service.update_project, project_id, **changes)


@app.command("delete", cls=JsonCommand)
def delete(
    project_id: ProjectID,
    yes: Annotated[bool, typer.Option("--yes", "-y", help=FLAG_HELP)] = False,
):
    """Move a project to recoverable Trash."""
    def dependents(root, record):
        count = retrieval.stats(root, record["id"])["total_records"]
        if count:
            return (f"Move project {record['id']} to Trash. Its {count} records and their history "
                    "will be hidden until the project is restored.")

    module_result("delete", confirmed_trash, project_id, yes, service.get_project, service.delete_project,
                  dependents=dependents)


@app.command("restore", cls=JsonCommand)
def restore(project_id: ProjectID):
    """Restore a project with its original UUID and work status."""
    module_result("restore", service.restore_project, project_id)


@trash.command("list", cls=JsonCommand)
def list_trash():
    """List deleted projects, most recently deleted first."""
    module_result("list", service.list_projects, items=True, trash=True)


@app.command("skill", cls=JsonCommand)
def skill():
    """Read the editable Projects instructions for the selected workspace."""
    module_result("skill", lambda root: {"markdown": storage.read_skill(root)})
