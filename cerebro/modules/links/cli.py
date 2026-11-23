"""Public workspace-local bookmark commands."""

from enum import StrEnum
import json
from pathlib import Path
from typing import Annotated

import typer

from cerebro.core.cli_common import JsonCommand, JsonGroup, module_error, resolve_workspace
from cerebro.module_sdk import ModuleError

from . import service, storage

app = typer.Typer(cls=JsonGroup, help="Manage workspace-local bookmarks offline. See skill for examples.")

LinkID = Annotated[str, typer.Argument(help="Full UUID of the saved Link.")]
URL = Annotated[str, typer.Option(help="HTTP or HTTPS URL, saved exactly as supplied.")]
Title = Annotated[str, typer.Option(help="Display title for the Link.")]
Description = Annotated[str | None, typer.Option(help="Optional description.")]
Category = Annotated[str | None, typer.Option(help="Optional user-defined category.")]


class Lifecycle(StrEnum):
    ACTIVE = "active"
    DELETED = "soft_deleted"
    ALL = "all"


class ClearField(StrEnum):
    DESCRIPTION = "description"
    CATEGORY = "category"
    TAGS = "tags"


@app.callback()
def links_options(
    directory: Annotated[Path | None, typer.Option("--directory", "-d", help="Exact workspace directory; defaults to CWD.")] = None,
):
    """Select a workspace for Links."""


def _result(operation, action, *args, items=False, **kwargs):
    try:
        data = action(resolve_workspace(), *args, **kwargs)
    except (ModuleError, OSError) as exc:
        module_error(str(exc), getattr(exc, "code", "operation_failed"), details=getattr(exc, "details", None))
    if data is None:
        payload = {"status": "cancelled", "operation": operation}
    else:
        payload = {"status": "success", "operation": operation, "data": {"items": data} if items else data}
    typer.echo(json.dumps(payload, ensure_ascii=False))


@app.command("create", cls=JsonCommand)
def link_create(
    url: URL,
    title: Title,
    description: Description = None,
    category: Category = None,
    tag: Annotated[list[str] | None, typer.Option(help="Tag to assign. Repeat to assign multiple tags.")] = None,
):
    """Save a new URL. An existing URL returns its Link UUID without changing it."""
    _result("create", service.create_link, url=url, title=title, description=description, category=category, tags=tag)


@app.command("get", cls=JsonCommand)
def link_get(
    link_id: LinkID,
    include_deleted: Annotated[bool, typer.Option(help="Also accept a UUID from Trash.")] = False,
):
    """Read a saved Link by UUID."""
    _result("get", service.get_link, link_id, include_deleted=include_deleted)


@app.command("list", cls=JsonCommand, help="List Links newest first. Combine filters with AND.")
@app.command("find", cls=JsonCommand, help="Find Links using case-insensitive filters combined with AND.")
def link_list(
    context: typer.Context,
    url: Annotated[str | None, typer.Option(help="Case-insensitive URL substring.")] = None,
    title: Annotated[str | None, typer.Option(help="Case-insensitive title substring.")] = None,
    description: Annotated[str | None, typer.Option(help="Case-insensitive description substring.")] = None,
    category: Annotated[str | None, typer.Option(help="Exact category, ignoring case.")] = None,
    tag: Annotated[list[str] | None, typer.Option(help="Exact normalized tag. Repeat to require all tags.")] = None,
    status: Annotated[Lifecycle, typer.Option(help="Select active Links, Trash, or both.")] = Lifecycle.ACTIVE,
):
    _result(context.info_name, service.list_links, items=True, url=url, title=title, description=description,
            category=category, tags=tag, status=status.value)


@app.command("update", cls=JsonCommand)
def link_update(
    link_id: LinkID,
    url: Annotated[str | None, typer.Option(help="New HTTP or HTTPS URL.")] = None,
    title: Annotated[str | None, typer.Option(help="New display title.")] = None,
    description: Description = None,
    category: Category = None,
    tag: Annotated[list[str] | None, typer.Option(help="Replace all tags with the supplied tags. Repeat as needed.")] = None,
    clear: Annotated[list[ClearField] | None, typer.Option(help="Clear description, category, or tags. Repeat as needed.")] = None,
):
    """Change supplied fields atomically. Omitted fields are retained."""
    fields = {"url": url, "title": title, "description": description, "category": category, "tags": tag}
    changes = {field: value for field, value in fields.items() if value is not None}
    for option in dict.fromkeys(clear or ()):
        if option.value in changes:
            module_error(f"Cannot set and clear {option.value} in the same update.", "invalid_arguments")
        changes[option.value] = None
    _result("update", service.update_link, link_id, **changes)


def _delete(root, link_id, yes):
    from cerebro.core.main_router import confirm_operation

    if yes:
        return service.delete_link(root, link_id)
    record = service.get_link(root, link_id, include_deleted=True)
    if record["deleted_at"] is not None or confirm_operation(
        "Move this Link to recoverable Trash? [y/N]", {"y", "Y", "yes", "YES"},
        require_input=True, nonblocking=True, record={"id": record["id"], "title": record["title"]},
    ):
        return service.delete_link(root, link_id, expected_updated_at=record["updated_at"])
    return None


@app.command("delete", cls=JsonCommand)
def link_delete(
    link_id: LinkID,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Explicitly confirm the move to Trash.")] = False,
):
    """Move a Link to recoverable Trash after confirmation."""
    _result("delete", _delete, link_id, yes)


@app.command("restore", cls=JsonCommand)
def link_restore(link_id: LinkID):
    """Restore a Link from Trash with its original UUID and metadata."""
    _result("restore", service.restore_link, link_id)


@app.command("skill", cls=JsonCommand)
def link_skill():
    """Read the editable Links instructions for the selected workspace."""
    _result("skill", lambda root: {"markdown": storage.read_skill(root)})
