"""Structured CLI for Learning Knowledge Areas."""

import json
from typing import Annotated

import typer

from cerebro.core.cli_decisions import FLAG_HELP, decide, replace_link
from cerebro.core.cli_common import JsonCommand, JsonGroup, module_error, resolve_workspace
from cerebro.core.profiles import ProfileError

from . import areas, classification


app = typer.Typer(cls=JsonGroup, no_args_is_help=True, help="Manage workspace-local Knowledge Areas by full UUID.")


def _result(operation, action):
    try:
        data = action(resolve_workspace())
    except (ProfileError, OSError) as exc:
        module_error(str(exc), getattr(exc, "code", "operation_failed"), details=getattr(exc, "details", None))
    if data is None:
        typer.echo(json.dumps({"status": "cancelled", "operation": operation}))
    else:
        typer.echo(json.dumps({"status": "success", "operation": operation, "data": data}, ensure_ascii=False))


Parent = Annotated[str | None, typer.Option("--parent", help="Full UUID of the parent area.")]
ToRoot = Annotated[bool, typer.Option("--root", help="Place the area at the root of the hierarchy.")]


def _destination(parent, root, *, required):
    if (root and parent is not None) or (required and not root and parent is None):
        module_error("Select exactly one destination with --parent UUID or --root.", "invalid_arguments")
    if root or parent is not None:
        return parent
    return areas.KEEP_PARENT


@app.command("create", cls=JsonCommand)
def create(name: str, parent: Parent = None, description: str = ""):
    """Create a root or a direct child area."""
    _result("create", lambda root: areas.create_area(root, name, parent_id=parent, description=description))


@app.command("list", cls=JsonCommand)
def list_areas(
    parent: Parent = None,
    include_deleted: Annotated[bool, typer.Option(help="Include retained areas in this sibling page.")] = False,
    limit: Annotated[int, typer.Option(min=1, max=200)] = 50,
    offset: Annotated[int, typer.Option(min=0)] = 0,
):
    """List one page of roots or direct children in normalized name and UUID order."""
    _result("list", lambda root: areas.list_areas(root, parent_id=parent, include_deleted=include_deleted,
                                                  limit=limit, offset=offset))


@app.command("show", cls=JsonCommand)
def show(area_id: str):
    """Read one active or retained area by its full UUID."""
    _result("show", lambda root: areas.show_area(root, area_id))


@app.command("concepts", cls=JsonCommand)
def area_concepts(
    area_id: str,
    limit: Annotated[int, typer.Option(min=1, max=200)] = 50,
    offset: Annotated[int, typer.Option(min=0)] = 0,
):
    """List a bounded page of active concepts directly classified in an area."""
    _result("concepts", lambda root: classification.list_area_concepts(root, area_id, limit=limit, offset=offset))


@app.command("update", cls=JsonCommand)
def update(area_id: str, name: str | None = None, description: str | None = None):
    """Rename an active area or set its description. Pass empty text to clear the description."""
    _result("update", lambda root: areas.update_area(root, area_id, name=name, description=description))


@app.command("move", cls=JsonCommand)
def move(area_id: str, parent: Parent = None, root: ToRoot = False):
    """Move an active area and its subtree using --parent UUID or --root."""
    parent_id = _destination(parent, root, required=True)
    _result("move", lambda path: replace_link(
        path, f"area {area_id} and its subtree", lambda: areas.show_area(path, area_id),
        "parent_id", lambda: parent_id, lambda: areas.move_area(path, area_id, parent_id=parent_id),
    ))


@app.command("delete", cls=JsonCommand)
def delete(
    area_id: str,
    yes: Annotated[bool, typer.Option("--yes", "-y", help=FLAG_HELP)] = False,
):
    """Move an area with no active children or direct concepts to Trash."""
    def operation(root):
        current = areas.show_area(root, area_id)
        if current["deleted_at"] is None:
            decide(root, None, automation=yes)
        return areas.delete_area(root, area_id, expected_version=current["record_version"])

    _result("delete", operation)


@app.command("restore", cls=JsonCommand)
def restore(area_id: str, name: str | None = None, parent: Parent = None, root: ToRoot = False):
    """Restore a retained UUID, optionally supplying a name or destination."""
    parent_id = _destination(parent, root, required=False)

    def restore_at(path):
        def apply():
            return areas.restore_area(path, area_id, name=name, parent_id=parent_id)

        if parent_id is areas.KEEP_PARENT:
            return apply()
        return replace_link(path, f"restored area {area_id}", lambda: areas.show_area(path, area_id),
                            "parent_id", lambda: parent_id, apply)

    _result("restore", restore_at)
