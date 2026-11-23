"""Public workspace-local bookmark commands."""

from enum import StrEnum
import json
from pathlib import Path
from typing import Annotated

import typer

from cerebro.core.cli_common import JsonCommand, JsonGroup, module_error, resolve_workspace
from cerebro.module_sdk import ModuleError

from . import observations, service, storage

app = typer.Typer(
    cls=JsonGroup,
    help="Manage bookmarks and observations offline. See skill for Graph reference examples.",
)
observations_app = typer.Typer(cls=JsonGroup, help="Record and search timestamped findings about saved Links.")
app.add_typer(observations_app, name="observations")

LinkID = Annotated[str, typer.Argument(help="Full UUID of the saved Link.")]
ObservationID = Annotated[str, typer.Argument(help="Full UUID of the observation.")]
ParentLink = Annotated[str, typer.Option("--link", help="Full UUID of the parent Link.")]
Content = Annotated[str, typer.Option(help="Finding in UTF-8 text, up to 16 KiB. Line breaks are supported.")]
ObservedAt = Annotated[str | None, typer.Option(help="ISO 8601 time with Z or an offset, e.g. 2026-11-22T15:30:00Z.")]
ConfirmTrash = Annotated[bool, typer.Option("--yes", "-y", help="Explicitly confirm the move to Trash.")]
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
    """Read a saved Link by UUID. Use graph nodes resolve for its Graph node."""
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


def _delete(root, record_id, yes, get_record, delete_record, label, preview_field):
    from cerebro.core.main_router import confirm_operation

    if yes:
        return delete_record(root, record_id)
    record = get_record(root, record_id, include_deleted=True)
    if record["deleted_at"] is not None or confirm_operation(
        f"Move this {label} to recoverable Trash? [y/N]", {"y", "Y", "yes", "YES"},
        require_input=True, nonblocking=True, record={"id": record["id"], preview_field: record[preview_field]},
    ):
        return delete_record(root, record_id, expected_updated_at=record["updated_at"])
    return None


@app.command("delete", cls=JsonCommand)
def link_delete(
    link_id: LinkID,
    yes: ConfirmTrash = False,
):
    """Move a Link to recoverable Trash after confirmation."""
    _result("delete", _delete, link_id, yes, service.get_link, service.delete_link, "Link", "title")


@app.command("restore", cls=JsonCommand)
def link_restore(link_id: LinkID):
    """Restore a Link from Trash with its original UUID and metadata."""
    _result("restore", service.restore_link, link_id)


@app.command("skill", cls=JsonCommand)
def link_skill():
    """Read the editable Links instructions for the selected workspace."""
    _result("skill", lambda root: {"markdown": storage.read_skill(root)})


@observations_app.command("create", cls=JsonCommand)
def observation_create(link: ParentLink, content: Content, observed_at: ObservedAt = None):
    """Record a finding about an active Link. The observation time defaults to save time."""
    _result("create", observations.create_observation, link_id=link, content=content, observed_at=observed_at)


@observations_app.command("list", cls=JsonCommand)
def observation_list(link: ParentLink):
    """List active observations for a Link, newest observation time first."""
    _result("list", observations.list_observations, items=True, link_id=link)


@observations_app.command("get", cls=JsonCommand)
def observation_get(
    observation_id: ObservationID,
    include_deleted: Annotated[bool, typer.Option(help="Also accept an observation in Trash for an active Link.")] = False,
):
    """Read a complete observation by UUID."""
    _result("get", observations.get_observation, observation_id, include_deleted=include_deleted)


@observations_app.command("update", cls=JsonCommand)
def observation_update(
    observation_id: ObservationID,
    content: Annotated[str | None, typer.Option(help="Replacement finding, up to 16 KiB of UTF-8 text.")] = None,
    observed_at: ObservedAt = None,
):
    """Change supplied fields atomically while preserving the original Link and UUID."""
    _result("update", observations.update_observation, observation_id, content=content, observed_at=observed_at)


@observations_app.command("delete", cls=JsonCommand)
def observation_delete(observation_id: ObservationID, yes: ConfirmTrash = False):
    """Move an observation to recoverable Trash after confirmation."""
    _result("delete", _delete, observation_id, yes,
            observations.get_observation, observations.delete_observation, "observation", "link_id")


@observations_app.command("restore", cls=JsonCommand)
def observation_restore(observation_id: ObservationID):
    """Restore an observation for an active Link and preserve its UUID."""
    _result("restore", observations.restore_observation, observation_id)


@observations_app.command("find", cls=JsonCommand)
def observation_find(
    text: Annotated[str, typer.Option(help="Case-insensitive content substring.")],
    link: Annotated[str | None, typer.Option("--link", help="Restrict matching observations to this Link UUID.")] = None,
):
    """Search active observations, optionally within one Link."""
    _result("find", observations.list_observations, items=True, link_id=link, text=text)
