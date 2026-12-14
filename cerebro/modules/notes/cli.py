"""Public Notes commands and workspace selection."""

from enum import StrEnum
from pathlib import Path
import sys
from typing import Annotated

import typer

from cerebro.core.cli_common import JsonCommand, JsonGroup, confirmed_trash, module_error, module_result
from cerebro.module_sdk import ModuleError

from . import queries, service, storage, validation

app = typer.Typer(cls=JsonGroup, help="Save and retrieve unstructured personal notes.")
trash = typer.Typer(cls=JsonGroup, help="Inspect recoverable deleted notes.")
app.add_typer(trash, name="trash")


class View(StrEnum):
    SHORT = "short"
    STANDARD = "standard"
    FULL = "full"


class ClearField(StrEnum):
    CATEGORY = "category"
    TAGS = "tags"


NoteID = Annotated[str, typer.Argument(help="UUID of the note.")]
Category = Annotated[str | None, typer.Option(help="Optional user-defined category.")]
Tags = Annotated[str | None, typer.Option(help="Comma-separated tags.")]
Content = Annotated[str | None, typer.Option(help="Literal note content, including line breaks.")]
ContentStdin = Annotated[bool, typer.Option(help="Read literal UTF-8 content from standard input instead of --content.")]
Pinned = Annotated[bool | None, typer.Option("--pinned/--unpinned", help="Select pinned or unpinned notes.")]
CreatedFrom = Annotated[str | None, typer.Option(help="First UTC creation date, inclusive (YYYY-MM-DD).")]
CreatedTo = Annotated[str | None, typer.Option(help="Last UTC creation date, inclusive (YYYY-MM-DD).")]
UpdatedFrom = Annotated[str | None, typer.Option(help="First UTC modification date, inclusive (YYYY-MM-DD).")]
UpdatedTo = Annotated[str | None, typer.Option(help="Last UTC modification date, inclusive (YYYY-MM-DD).")]
Limit = Annotated[int, typer.Option(min=1, max=queries.MAX_LIMIT, help="Maximum number of items to return.")]
Offset = Annotated[int, typer.Option(min=0, max=queries.MAX_OFFSET, help="Number of matching notes to skip.")]
ViewOption = Annotated[View, typer.Option(help="Amount of note detail to return.")]


def _tag_values(tags):
    return tags.split(",") if tags is not None else None


def _input_content(content, content_stdin, *, required):
    if content_stdin:
        if content is not None:
            raise ModuleError("Use either --content or --content-stdin.", "invalid_arguments")
        # Bound input bytes while retaining CRLF and preserving final newlines.
        maximum_bytes = 4 * validation.CONTENT_LIMIT
        try:
            raw = sys.stdin.buffer.read(maximum_bytes + 1)
            if len(raw) > maximum_bytes:
                raise ModuleError("Content exceeds the note size limit.", "invalid_arguments")
            return raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ModuleError("Content must be UTF-8.", "invalid_arguments") from exc
    if required and content is None:
        raise ModuleError("Provide --content or --content-stdin.", "invalid_arguments")
    return content


@app.callback()
def notes_options(
    directory: Annotated[Path | None, typer.Option("--directory", "-d", help="Exact workspace directory; defaults to CWD.")] = None,
):
    """Select a workspace for Notes."""


@app.command("create", cls=JsonCommand)
def create(
    title: Annotated[str, typer.Option(help="Required note title.")],
    content: Content = None,
    content_stdin: ContentStdin = False,
    category: Category = None,
    tags: Tags = None,
    pinned: Annotated[bool, typer.Option("--pinned", help="Pin this note on creation.")] = False,
):
    """Create a note with a title and exactly one of --content or --content-stdin.

    The body must contain a non-whitespace character."""
    def action(root):
        return service.create_note(
            root, title=title, content=_input_content(content, content_stdin, required=True),
            category=category, tags=_tag_values(tags), pinned=pinned,
        )

    module_result("create", action)


@app.command("get", cls=JsonCommand)
def get(
    note_id: NoteID,
    include_deleted: Annotated[bool, typer.Option(help="Also accept a UUID from Trash.")] = False,
    view: ViewOption = View.FULL,
):
    """Read one note by UUID. The default includes all content."""
    module_result("get", queries.get_note, note_id, include_deleted=include_deleted, view=view)


@app.command("list", cls=JsonCommand)
def list_command(
    category: Category = None,
    tags: Tags = None,
    pinned: Pinned = None,
    created_from: CreatedFrom = None,
    created_to: CreatedTo = None,
    updated_from: UpdatedFrom = None,
    updated_to: UpdatedTo = None,
    limit: Annotated[int | None, typer.Option(min=1, max=queries.MAX_LIMIT, help="Maximum items (default 20).")] = None,
    offset: Annotated[int | None, typer.Option(min=0, max=queries.MAX_OFFSET, help="Matching notes to skip (default 0).")] = None,
    last: Annotated[int | None, typer.Option(min=1, max=queries.MAX_LIMIT, help="Return N most recently updated notes.")] = None,
    view: ViewOption = View.SHORT,
):
    """Page through active notes in most recently updated order. Use --last by itself for the first N."""
    if last is not None and (limit is not None or offset is not None):
        module_error("--last cannot be combined with --limit or --offset.", "invalid_arguments")
    page_size = last if last is not None else limit
    module_result(
        "list", queries.list_notes, category=category, tags=_tag_values(tags), pinned=pinned,
        created_from=created_from, created_to=created_to, updated_from=updated_from, updated_to=updated_to,
        limit=queries.DEFAULT_LIMIT if page_size is None else page_size,
        offset=0 if offset is None else offset, view=view,
    )


@app.command("search", cls=JsonCommand, help="Search records using the same filters as find.")
@app.command("find", cls=JsonCommand)
def find(
    query: Annotated[str | None, typer.Option(help="Literal Unicode substring in titles, content, categories, or tags.")] = None,
    category: Category = None,
    tags: Tags = None,
    pinned: Pinned = None,
    created_from: CreatedFrom = None,
    created_to: CreatedTo = None,
    updated_from: UpdatedFrom = None,
    updated_to: UpdatedTo = None,
    limit: Limit = queries.DEFAULT_LIMIT,
    offset: Offset = 0,
    view: ViewOption = View.SHORT,
):
    """Find active notes using literal text, metadata filters, or both."""
    module_result(
        "find", queries.list_notes, query=query, category=category, tags=_tag_values(tags), pinned=pinned,
        created_from=created_from, created_to=created_to, updated_from=updated_from, updated_to=updated_to,
        limit=limit, offset=offset, view=view, require_filter=True,
    )


@app.command("recent", cls=JsonCommand)
def recent(limit: Limit = 10, view: ViewOption = View.SHORT):
    """Read recently updated active notes."""
    module_result("recent", queries.list_notes, limit=limit, view=view)


@app.command("update", cls=JsonCommand)
def update(
    note_id: NoteID,
    title: Annotated[str | None, typer.Option(help="Replacement title.")] = None,
    content: Content = None,
    content_stdin: ContentStdin = False,
    category: Category = None,
    tags: Tags = None,
    pinned: Annotated[bool | None, typer.Option("--pinned/--unpinned", help="Set or clear the pin.")] = None,
    clear: Annotated[list[ClearField] | None, typer.Option(help="Clear category or tags. Repeat to clear both.")] = None,
):
    """Replace provided fields; use append to add to the existing content."""
    def action(root):
        values = {"title": title, "content": _input_content(content, content_stdin, required=False),
                  "category": category, "tags": _tag_values(tags), "pinned": pinned}
        changes = {field: value for field, value in values.items() if value is not None}
        for field in dict.fromkeys(clear or ()):
            if field.value in changes:
                raise ModuleError(f"Cannot set and clear {field.value} in the same update.", "invalid_arguments")
            changes[field.value] = None
        return service.update_note(root, note_id, **changes)

    module_result("update", action)


@app.command("append", cls=JsonCommand)
def append(note_id: NoteID, content: Content = None, content_stdin: ContentStdin = False):
    """Append literal content after two newlines in one transaction."""
    def action(root):
        return service.append_note(root, note_id, content=_input_content(content, content_stdin, required=True))

    module_result("append", action)


@app.command("pin", cls=JsonCommand)
def pin(note_id: NoteID):
    """Pin an active note."""
    module_result("pin", service.update_note, note_id, pinned=True)


@app.command("unpin", cls=JsonCommand)
def unpin(note_id: NoteID):
    """Unpin an active note."""
    module_result("unpin", service.update_note, note_id, pinned=False)


@app.command("stats", cls=JsonCommand)
def stats(limit: Limit = queries.MAX_LIMIT):
    """Count active notes and report bounded category and tag distributions."""
    module_result("stats", queries.statistics, limit=limit)


@app.command("delete", cls=JsonCommand)
def delete(
    note_id: NoteID,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Explicitly confirm the move to Trash.")] = False,
):
    """Move a note to recoverable Trash after confirmation."""
    module_result("delete", confirmed_trash, note_id, yes, queries.get_note, service.delete_note, "note", "title")


@app.command("restore", cls=JsonCommand)
def restore(note_id: NoteID):
    """Restore a note from Trash with its original identity."""
    module_result("restore", service.restore_note, note_id)


@trash.command("list", cls=JsonCommand)
def list_trash(limit: Limit = queries.DEFAULT_LIMIT, offset: Offset = 0, view: ViewOption = View.STANDARD):
    """Page through notes in recoverable Trash."""
    module_result("list", queries.list_notes, trash=True, limit=limit, offset=offset, view=view)


@app.command("skill", cls=JsonCommand)
def skill():
    """Read the Notes instructions for the selected workspace."""
    module_result("skill", lambda root: {"markdown": storage.read_skill(root)})
