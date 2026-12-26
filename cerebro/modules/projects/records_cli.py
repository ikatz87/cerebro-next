"""Public CLI for structured project records."""

from functools import partial
from typing import Annotated

import typer

from cerebro.core.cli_decisions import FLAG_HELP, reviewed_change
from cerebro.core.cli_common import JsonCommand, JsonGroup, confirmed_trash, module_error, module_result

from . import records, retrieval, revisions
from .fields import RecordOptionalField, RecordType


app = typer.Typer(cls=JsonGroup, help="Manage structured records belonging to a project.")
trash = typer.Typer(cls=JsonGroup, help="Inspect individually deleted project records.")
revision_commands = typer.Typer(cls=JsonGroup, help="Read immutable project record snapshots.")
app.add_typer(trash, name="trash")
app.add_typer(revision_commands, name="revisions")

ProjectID = Annotated[str, typer.Option("--project-id", help="Parent project UUID.")]
RecordID = Annotated[str, typer.Argument(help="Project record UUID.")]
RevisionID = Annotated[str, typer.Argument(help="Project record revision UUID.")]
Type = Annotated[RecordType, typer.Option("--type", help="Record type.")]
TypeFilter = Annotated[RecordType | None, typer.Option("--type", help="Record type.")]
TypesFilter = Annotated[str | None, typer.Option("--types", help=f"Comma-separated types: {', '.join(RecordType)}.")]
QueryFilter = Annotated[str | None, typer.Option(help="Literal case-insensitive substring in title, content, or source.")]
FromDate = Annotated[str | None, typer.Option("--from", help="Inclusive lower bound: YYYY-MM-DD or ISO UTC timestamp.")]
ToDate = Annotated[str | None, typer.Option("--to", help="Inclusive upper bound: UTC calendar day or ISO UTC timestamp.")]
DateField = Annotated[records.DateField, typer.Option(help="Timestamp used for date filters.")]
Sort = Annotated[records.DateField, typer.Option(help="Timestamp to sort descending, then UUID ascending.")]
View = Annotated[records.View, typer.Option(help="Record fields to return. Standard previews up to 512 characters.")]
RevisionView = Annotated[records.View, typer.Option(help="Snapshot fields to return. Standard previews up to 512 characters.")]
IncludeDeleted = Annotated[bool, typer.Option(help="Also include individually deleted records.")]
Limit = Annotated[int, typer.Option(min=1, max=records.MAX_LIMIT, help="Maximum result count.")]
Offset = Annotated[int, typer.Option(min=0, max=records.MAX_OFFSET, help="Number of results to skip.")]
ChangedBy = Annotated[str | None, typer.Option(help="Declared change author (unauthenticated).")]
ChangeReason = Annotated[str | None, typer.Option(help="Declared reason for the change.")]
ExpectedRevision = Annotated[int | None, typer.Option(
    min=1, metavar="REVISION_NUMBER", help="Reject the change unless this revision number is current.",
)]


@app.command("create", cls=JsonCommand)
def create(
    project_id: ProjectID,
    record_type: Type,
    title: Annotated[str, typer.Option(help="Record title.")],
    content: Annotated[str, typer.Option(help="Record content. Stored as literal text.")],
    source: Annotated[str | None, typer.Option(help="Optional source text.")] = None,
    created_by: Annotated[str | None, typer.Option(help="Original declared author.")] = None,
    change_reason: ChangeReason = None,
):
    """Create a record under an active project."""
    module_result("create", records.create_record, project_id=project_id, record_type=record_type,
                  title=title, content=content, source=source, created_by=created_by, change_reason=change_reason)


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


@app.command("search", cls=JsonCommand)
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


@app.command("history", cls=JsonCommand)
def history(
    record_id: RecordID,
    limit: Limit = 10,
    offset: Offset = 0,
    view: RevisionView = records.View.STANDARD,
    include_deleted: IncludeDeleted = False,
):
    """List a record's historical snapshots, newest revision first."""
    module_result("history", revisions.history, record_id, limit=limit, offset=offset,
                  view=view, include_deleted=include_deleted)


@revision_commands.command("get", cls=JsonCommand)
def get_revision(revision_id: RevisionID, view: RevisionView = records.View.FULL, include_deleted: IncludeDeleted = False):
    """Read a historical snapshot by revision UUID."""
    module_result("get", revisions.get_revision, revision_id, view=view, include_deleted=include_deleted)


@app.command("update", cls=JsonCommand)
def update(
    record_id: RecordID,
    record_type: TypeFilter = None,
    title: Annotated[str | None, typer.Option(help="New record title.")] = None,
    content: Annotated[str | None, typer.Option(help="New record content.")] = None,
    source: Annotated[str | None, typer.Option(help="New source text.")] = None,
    clear: Annotated[list[RecordOptionalField] | None, typer.Option(help="Clear the optional source field.")] = None,
    expected_revision: ExpectedRevision = None,
    changed_by: ChangedBy = None,
    change_reason: ChangeReason = None,
):
    """Set or clear supplied fields on an active record."""
    fields = dict(record_type=record_type, title=title, content=content, source=source)
    changes = {field: value for field, value in fields.items() if value is not None}
    if clear:
        if source is not None:
            module_error("Cannot set and clear source in the same update.", "invalid_arguments")
        changes["source"] = None
    module_result("update", records.update_record, record_id, expected_revision=expected_revision,
                  changed_by=changed_by, change_reason=change_reason, **changes)


@app.command("delete", cls=JsonCommand)
def delete(
    record_id: RecordID,
    yes: Annotated[bool, typer.Option("--yes", "-y", help=FLAG_HELP)] = False,
    expected_revision: ExpectedRevision = None,
    changed_by: ChangedBy = None,
    change_reason: ChangeReason = None,
):
    """Move a project record to recoverable Trash."""
    def get_for_confirmation(root, identifier, *, include_deleted):
        record = records.get_record(root, identifier, include_deleted=include_deleted)
        records.check_expected_revision(record, expected_revision)
        return record

    delete_record = partial(records.delete_record, expected_revision=expected_revision,
                            changed_by=changed_by, change_reason=change_reason)
    module_result("delete", confirmed_trash, record_id, yes,
                  get_for_confirmation, delete_record)


@app.command("restore", cls=JsonCommand)
def restore(
    record_id: RecordID,
    expected_revision: ExpectedRevision = None,
    changed_by: ChangedBy = None,
    change_reason: ChangeReason = None,
):
    """Restore a deleted record under an active project."""
    module_result("restore", records.restore_record, record_id, expected_revision=expected_revision,
                  changed_by=changed_by, change_reason=change_reason)


def _confirmed_rollback(root, record_id, *, dry_run, yes, to_revision, expected_revision, changed_by, change_reason):
    options = dict(to_revision=to_revision, expected_revision=expected_revision,
                   changed_by=changed_by, change_reason=change_reason)
    if dry_run:
        return revisions.preview_rollback(root, record_id, **options)
    revisions.validate_rollback_arguments(expected_revision, change_reason)

    def inspect():
        preview = revisions.preview_rollback(root, record_id, **options)
        records.check_expected_revision(preview, expected_revision)
        return preview

    def describe(preview):
        fields = ", ".join(preview["changes"])
        if fields:
            return (f"Replace {fields} of project record {record_id} at revision {expected_revision} "
                    f"with revision {preview['target_revision_number']} ({to_revision}). History remains.")

    return reviewed_change(root, inspect, describe, lambda _: revisions.rollback(root, record_id, **options),
                           automation=yes)


@app.command("rollback", cls=JsonCommand)
def rollback(
    record_id: RecordID,
    to_revision: Annotated[str, typer.Option(metavar="REVISION_UUID", help="Historical snapshot to copy.")],
    dry_run: Annotated[bool, typer.Option(help="Preview the proposed changes without writing.")] = False,
    expected_revision: ExpectedRevision = None,
    changed_by: ChangedBy = None,
    change_reason: ChangeReason = None,
    yes: Annotated[bool, typer.Option("--yes", "-y", help=FLAG_HELP)] = False,
):
    """Preview or restore historical content. Execution requires an expected revision, reason, and confirmation."""
    module_result("rollback", _confirmed_rollback, record_id, dry_run=dry_run, yes=yes, to_revision=to_revision,
                  expected_revision=expected_revision, changed_by=changed_by, change_reason=change_reason)


@trash.command("list", cls=JsonCommand)
def list_trash(project_id: ProjectID, limit: Limit = records.DEFAULT_LIMIT, offset: Offset = 0,
               view: View = records.View.FULL):
    """List individually deleted records by creation time, newest first."""
    module_result("list", records.list_records, items=True, project_id=project_id, trash=True,
                  limit=limit, offset=offset, view=view)
