"""Public CLI for structured project records."""

from typing import Annotated

import typer

from cerebro.core.cli_common import JsonCommand, JsonGroup, confirmed_trash, module_error, module_result

from . import records, retrieval
from .fields import RecordOptionalField, RecordType


app = typer.Typer(cls=JsonGroup, help="Manage structured records belonging to a project.")
trash = typer.Typer(cls=JsonGroup, help="Inspect individually deleted project records.")
app.add_typer(trash, name="trash")

ProjectID = Annotated[str, typer.Option("--project-id", help="Parent project UUID.")]
RecordID = Annotated[str, typer.Argument(help="Project record UUID.")]
Type = Annotated[RecordType, typer.Option("--type", help="Record type.")]
TypeFilter = Annotated[RecordType | None, typer.Option("--type", help="Record type.")]
TypesFilter = Annotated[str | None, typer.Option("--types", help=f"Comma-separated types: {', '.join(RecordType)}.")]
QueryFilter = Annotated[str | None, typer.Option(help="Literal case-insensitive substring in title, content, or source.")]
FromDate = Annotated[str | None, typer.Option("--from", help="Inclusive lower bound: YYYY-MM-DD or ISO UTC timestamp.")]
ToDate = Annotated[str | None, typer.Option("--to", help="Inclusive upper bound: UTC calendar day or ISO UTC timestamp.")]
DateField = Annotated[records.DateField, typer.Option(help="Timestamp used for date filters.")]
Sort = Annotated[records.DateField, typer.Option(help="Timestamp to sort descending, then UUID ascending.")]
View = Annotated[records.View, typer.Option(help="Record fields to return. Standard previews up to 512 characters.")]
IncludeDeleted = Annotated[bool, typer.Option(help="Also include individually deleted records.")]
Limit = Annotated[int, typer.Option(min=1, max=records.MAX_LIMIT, help="Maximum result count.")]
Offset = Annotated[int, typer.Option(min=0, max=records.MAX_OFFSET, help="Number of results to skip.")]


@app.command("create", cls=JsonCommand)
def create(
    project_id: ProjectID,
    record_type: Type,
    title: Annotated[str, typer.Option(help="Record title.")],
    content: Annotated[str, typer.Option(help="Record content. Stored as literal text.")],
    source: Annotated[str | None, typer.Option(help="Optional source text.")] = None,
    created_by: Annotated[str | None, typer.Option(help="Original declared author.")] = None,
):
    """Create a record under an active project."""
    module_result("create", records.create_record, project_id=project_id, record_type=record_type,
                  title=title, content=content, source=source, created_by=created_by)


@app.command("list", cls=JsonCommand)
def list_records(
    project_id: ProjectID,
    record_type: TypeFilter = None,
    include_deleted: IncludeDeleted = False,
    limit: Limit = records.DEFAULT_LIMIT,
    offset: Offset = 0,
    types: TypesFilter = None,
    from_date: FromDate = None,
    to_date: ToDate = None,
    date_field: DateField = records.DateField.CREATED,
    view: View = records.View.FULL,
):
    """List project records by creation time, newest first."""
    module_result("list", records.list_records, items=True, project_id=project_id, record_type=record_type,
                  include_deleted=include_deleted, limit=limit, offset=offset, types=types,
                  from_date=from_date, to_date=to_date, date_field=date_field, view=view)


@app.command("get", cls=JsonCommand)
def get(record_id: RecordID, include_deleted: IncludeDeleted = False, view: View = records.View.FULL):
    """Read a project record by UUID."""
    module_result("get", records.get_record, record_id, include_deleted=include_deleted, view=view)


@app.command("find", cls=JsonCommand)
def find(
    project_id: ProjectID,
    query: Annotated[str, typer.Option(help="Literal case-insensitive substring in title, content, or source.")],
    record_type: TypeFilter = None,
    include_deleted: IncludeDeleted = False,
    limit: Limit = records.DEFAULT_LIMIT,
    offset: Offset = 0,
    types: TypesFilter = None,
    from_date: FromDate = None,
    to_date: ToDate = None,
    date_field: DateField = records.DateField.CREATED,
    view: View = records.View.FULL,
):
    """Find matching project records by creation time, newest first."""
    module_result("find", records.list_records, items=True, project_id=project_id, query=query, record_type=record_type,
                  include_deleted=include_deleted, limit=limit, offset=offset, types=types,
                  from_date=from_date, to_date=to_date, date_field=date_field, view=view)


@app.command("recent", cls=JsonCommand)
def recent(
    project_id: ProjectID,
    record_type: TypeFilter = None,
    types: TypesFilter = None,
    sort: Sort = records.DateField.UPDATED,
    limit: Limit = retrieval.RECENT_LIMIT,
    view: View = records.View.STANDARD,
):
    """Return current active records ordered by a persisted timestamp."""
    module_result("recent", records.list_records, items=True, project_id=project_id, record_type=record_type,
                  types=types, sort=sort, limit=limit, view=view)


@app.command("update", cls=JsonCommand)
def update(
    record_id: RecordID,
    record_type: TypeFilter = None,
    title: Annotated[str | None, typer.Option(help="New record title.")] = None,
    content: Annotated[str | None, typer.Option(help="New record content.")] = None,
    source: Annotated[str | None, typer.Option(help="New source text.")] = None,
    clear: Annotated[list[RecordOptionalField] | None, typer.Option(help="Clear the optional source field.")] = None,
):
    """Set or clear supplied fields on an active record."""
    fields = dict(record_type=record_type, title=title, content=content, source=source)
    changes = {field: value for field, value in fields.items() if value is not None}
    if clear:
        if source is not None:
            module_error("Cannot set and clear source in the same update.", "invalid_arguments")
        changes["source"] = None
    module_result("update", records.update_record, record_id, **changes)


@app.command("delete", cls=JsonCommand)
def delete(
    record_id: RecordID,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Explicitly confirm the move to Trash.")] = False,
):
    """Move a project record to recoverable Trash after confirmation."""
    module_result("delete", confirmed_trash, record_id, yes,
                  records.get_record, records.delete_record, "project record", "title")


@app.command("restore", cls=JsonCommand)
def restore(record_id: RecordID):
    """Restore a deleted record under an active project."""
    module_result("restore", records.restore_record, record_id)


@trash.command("list", cls=JsonCommand)
def list_trash(project_id: ProjectID, limit: Limit = records.DEFAULT_LIMIT, offset: Offset = 0,
               view: View = records.View.FULL):
    """List individually deleted records by creation time, newest first."""
    module_result("list", records.list_records, items=True, project_id=project_id, trash=True,
                  limit=limit, offset=offset, view=view)
