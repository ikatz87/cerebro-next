"""Public Assets commands for the selected workspace."""

from enum import StrEnum
import json
from pathlib import Path
from typing import Annotated

import typer

from cerebro.core.cli_common import JsonCommand, JsonGroup, module_error, resolve_workspace, select_name, select_query
from cerebro.module_sdk import ModuleError

from . import groups as group_service
from . import service


app = typer.Typer(
    cls=JsonGroup,
    help="Manage physical items, types, groups, and properties. See skill for examples.",
)
types = typer.Typer(cls=JsonGroup, help="Create and inspect user-defined asset types.")
app.add_typer(types, name="types")
groups = typer.Typer(cls=JsonGroup, help="Organize physical assets. Use assets:group:UUID with Graph.")
app.add_typer(groups, name="groups")
group_trash = typer.Typer(cls=JsonGroup, help="Inspect groups in recoverable Trash.")
groups.add_typer(group_trash, name="trash")
fields = typer.Typer(cls=JsonGroup, help="Define and inspect custom fields for an Asset Type.")
types.add_typer(fields, name="fields")

AssetID = Annotated[str, typer.Argument(help="Full UUID of the asset.")]
TypeSelector = Annotated[str | None, typer.Option("--type", help="Type UUID or exact, case-insensitive type name.")]
GroupSelector = Annotated[str | None, typer.Option("--group", help="Group UUID, exact name or unique partial name.")]
GroupReference = Annotated[str, typer.Argument(help="Group UUID, exact name or unique partial name.")]
ExactGroupReference = Annotated[str, typer.Argument(help="Group UUID or exact name.")]
Ungrouped = Annotated[bool, typer.Option("--ungrouped", help="Only assets without a group.")]
Limit = Annotated[int | None, typer.Option(help="Maximum items to return (default 20, maximum 100).")]
Offset = Annotated[int | None, typer.Option(help="Skip this many matching items.")]
Last = Annotated[int | None, typer.Option(help="Return the N most recently updated matches.")]
Confirm = Annotated[bool, typer.Option("--yes", "-y", help="Explicitly confirm the move to Trash.")]
Manufacturer = Annotated[str | None, typer.Option(help="Manufacturer or brand.")]
Model = Annotated[str | None, typer.Option(help="Model name or number.")]
SerialNumber = Annotated[str | None, typer.Option(help="Serial number printed on this item.")]
Location = Annotated[str | None, typer.Option(help="Where the item is kept.")]
Description = Annotated[str | None, typer.Option(help="Optional description.")]

FieldTypeSelector = Annotated[str, typer.Argument(help="Asset Type UUID or exact, case-insensitive name.")]
FieldName = Annotated[str, typer.Argument(help="Lowercase field name, such as ram_gb.")]
PropertyValues = Annotated[list[str] | None, typer.Option(
    "--property", metavar="NAME=VALUE", help="Set a custom property. Repeat for multiple values.",
)]


class Lifecycle(StrEnum):
    ACTIVE = "active"
    DELETED = "soft_deleted"
    ALL = "all"


class View(StrEnum):
    SHORT = "short"
    STANDARD = "standard"
    FULL = "full"


class ClearField(StrEnum):
    MANUFACTURER = "manufacturer"
    MODEL = "model"
    SERIAL_NUMBER = "serial-number"
    LOCATION = "location"
    DESCRIPTION = "description"


@app.callback()
def assets_options(
    directory: Annotated[Path | None, typer.Option("--directory", "-d", help="Exact workspace directory; defaults to CWD.")] = None,
):
    """Select a workspace for Assets without initializing it."""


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


@types.command("create", cls=JsonCommand)
def type_create(
    name: Annotated[str, typer.Argument(help="Unique display name for the type.")],
    description: Description = None,
):
    """Create a type and return its UUID. Example: cerebro assets types create Server."""
    _result("type_create", service.create_type, name, description=description)


@types.command("list", cls=JsonCommand)
def type_list():
    """List the asset types defined in this workspace."""
    _result("type_list", service.list_types, items=True)


@types.command("get", cls=JsonCommand)
def type_get(type_id: Annotated[str, typer.Argument(help="Full UUID of the asset type.")]):
    """Read a single asset type."""
    _result("type_get", service.get_type, type_id)


@fields.command("add", cls=JsonCommand)
def field_add(
    asset_type: FieldTypeSelector,
    name: FieldName,
    data_type: Annotated[str, typer.Option("--type", help="One of text, integer, boolean, or date.")],
    description: Description = None,
):
    """Define a custom field. Definitions cannot be renamed, converted, or deleted."""
    _result("field_add", service.add_field, asset_type, name, data_type, description=description)


@fields.command("list", cls=JsonCommand)
def field_list(asset_type: FieldTypeSelector):
    """List custom field definitions for one Asset Type."""
    _result("field_list", service.list_fields, asset_type, items=True)


@fields.command("get", cls=JsonCommand)
def field_get(asset_type: FieldTypeSelector, name: FieldName):
    """Read one custom field definition."""
    _result("field_get", service.get_field, asset_type, name)


@app.command("create", cls=JsonCommand)
def asset_create(
    asset_type: TypeSelector,
    name: Annotated[str | None, typer.Argument(help="Legacy positional name.")] = None,
    group: GroupSelector = None,
    manufacturer: Manufacturer = None,
    model: Model = None,
    serial_number: SerialNumber = None,
    location: Location = None,
    description: Description = None,
    property_values: PropertyValues = None,
    named: Annotated[str | None, typer.Option("--name", help="Display name.")] = None,
):
    """Record one item. Example: cerebro assets create "Raspberry Pi 5" --type Server."""
    name = select_name(name, named)
    _result("create", service.create_asset, name, asset_type, group=group, manufacturer=manufacturer,
            model=model, serial_number=serial_number, location=location, description=description,
            property_options=property_values or ())


@app.command("get", cls=JsonCommand)
def asset_get(
    asset_id: AssetID,
    include_deleted: Annotated[bool, typer.Option("--include-deleted", help="Also accept a UUID from Trash.")] = False,
):
    """Read an asset by UUID. Resolve its Graph node with graph nodes resolve assets:asset:UUID."""
    _result("get", service.get_asset, asset_id, include_deleted=include_deleted)


@app.command("list", cls=JsonCommand, help="List assets. Combine any filters with AND.")
@app.command("search", cls=JsonCommand, help="Search assets with the same filters as find.")
@app.command("find", cls=JsonCommand, help='Find assets. Example: cerebro assets find --name "Raspberry" --type Server.')
def asset_list(
    context: typer.Context,
    name: Annotated[str | None, typer.Option(help="Case-insensitive substring of the asset name.")] = None,
    asset_type: TypeSelector = None,
    manufacturer: Annotated[str | None, typer.Option(help="Case-insensitive substring of the manufacturer.")] = None,
    model: Annotated[str | None, typer.Option(help="Case-insensitive substring of the model.")] = None,
    location: Annotated[str | None, typer.Option(help="Case-insensitive substring of the location.")] = None,
    property_filters: Annotated[list[str] | None, typer.Option(
        "--property", metavar="NAME=VALUE", help="Match a custom property exactly. Repeated filters use AND.",
    )] = None,
    status: Annotated[Lifecycle, typer.Option(help="Select active items, Trash, or both.")] = Lifecycle.ACTIVE,
    query: Annotated[str | None, typer.Option(help="Search the asset name or match a complete serial number.")] = None,
    group: GroupSelector = None,
    ungrouped: Ungrouped = False,
    limit: Limit = None,
    offset: Offset = None,
    last: Last = None,
    view: View = View.SHORT,
):
    select_query(query, name, "--name")
    _result(context.info_name, service.list_assets, query=query, name=name, asset_type=asset_type,
            manufacturer=manufacturer, model=model, location=location, status=status.value,
            property_options=property_filters or (), group=group, ungrouped=ungrouped,
            limit=limit, offset=offset, last=last, view=view.value)


@app.command("update", cls=JsonCommand)
def asset_update(
    asset_id: AssetID,
    name: Annotated[str | None, typer.Option(help="New display name.")] = None,
    asset_type: TypeSelector = None,
    group: GroupSelector = None,
    clear_group: Annotated[bool, typer.Option("--clear-group", help="Remove this asset from its group.")] = False,
    manufacturer: Manufacturer = None,
    model: Model = None,
    serial_number: SerialNumber = None,
    location: Location = None,
    description: Description = None,
    property_values: PropertyValues = None,
    clear_property: Annotated[list[str] | None, typer.Option(
        "--clear-property", metavar="NAME", help="Clear a custom value. Repeat as needed. Unset values are ignored.",
    )] = None,
    clear: Annotated[list[ClearField] | None, typer.Option("--clear", help="Clear an optional field; repeat as needed.")] = None,
):
    """Change fields and custom properties atomically. Clear saved properties before changing type."""
    fields = {
        "name": name,
        "asset_type": asset_type,
        "manufacturer": manufacturer,
        "model": model,
        "serial_number": serial_number,
        "location": location,
        "description": description,
    }
    changes = {field: value for field, value in fields.items() if value is not None}
    for option in dict.fromkeys(clear or ()):
        field = option.value.replace("-", "_")
        if field in changes:
            module_error(f"Cannot set and clear {option.value} in the same update.", "invalid_arguments")
        changes[field] = None
    _result("update", service.update_asset, asset_id, property_options=property_values or (),
            clear_properties=clear_property or (), group=group, clear_group=clear_group, **changes)


def _delete(root, asset_id, yes):
    from cerebro.core.main_router import confirm_operation

    if yes:
        return service.delete_asset(root, asset_id)
    record = service.get_asset(root, asset_id, include_deleted=True)
    if record["deleted_at"] is not None:
        return service.delete_asset(root, asset_id, expected_updated_at=record["updated_at"])
    if confirm_operation(
        "Move this asset to recoverable Trash? [y/N]", {"y", "Y", "yes", "YES"},
        require_input=True, nonblocking=True, record={"id": record["id"], "name": record["name"]},
    ):
        return service.delete_asset(root, asset_id, expected_updated_at=record["updated_at"])
    return None


@app.command("delete", cls=JsonCommand)
def asset_delete(
    asset_id: AssetID,
    yes: Confirm = False,
):
    """Move an asset to recoverable Trash after confirmation."""
    _result("delete", _delete, asset_id, yes)


@app.command("restore", cls=JsonCommand)
def asset_restore(asset_id: AssetID):
    """Restore an asset from Trash with its original UUID."""
    _result("restore", service.restore_asset, asset_id)


@app.command("skill", cls=JsonCommand)
def asset_skill():
    """Read the selected workspace's editable Assets instructions."""
    _result("skill", lambda root: {"markdown": service.skill(root)})


@groups.command("create", cls=JsonCommand)
def group_create(
    name: Annotated[str, typer.Option("--name", "-n", help="Unique display name for the group.")],
    description: Description = None,
):
    """Create a group and return its UUID."""
    _result("group_create", group_service.create_group, name, description=description)


@groups.command("list", cls=JsonCommand)
def group_list(limit: Limit = None, offset: Offset = None, last: Last = None, view: View = View.SHORT):
    """List active groups."""
    _result("group_list", group_service.list_groups, limit=limit, offset=offset, last=last, view=view.value)


@groups.command("get", cls=JsonCommand)
def group_get(reference: GroupReference):
    """Read a group and its active asset count."""
    _result("group_get", group_service.get_group, reference)


@groups.command("find", cls=JsonCommand)
def group_find(
    query: Annotated[str, typer.Option(help="Literal case-insensitive substring of the name or description.")],
    limit: Limit = None,
    offset: Offset = None,
    last: Last = None,
    view: View = View.SHORT,
):
    """Find groups by name or description."""
    _result("group_find", group_service.list_groups, query=query, limit=limit, offset=offset, last=last,
            view=view.value)


@groups.command("update", cls=JsonCommand)
def group_update(
    reference: ExactGroupReference,
    name: Annotated[str | None, typer.Option("--name", "-n", help="New display name.")] = None,
    description: Description = None,
):
    """Rename a group or update its description. Use an empty description to clear it."""
    _result("group_update", group_service.update_group, reference, name=name, description=description)


def _group_delete(root, reference, yes):
    from cerebro.core.main_router import confirm_operation

    if yes:
        return group_service.delete_group(root, reference)
    group = group_service.deletion_preview(root, reference)
    if group["deleted_at"] is not None or confirm_operation(
        "Move this group to recoverable Trash? [y/N]", {"y", "Y", "yes", "YES"},
        require_input=True, nonblocking=True, record={"id": group["id"], "name": group["name"]},
    ):
        return group_service.delete_group(root, group["id"], expected_updated_at=group["updated_at"])
    return None


@groups.command("delete", cls=JsonCommand)
def group_delete(reference: ExactGroupReference, yes: Confirm = False):
    """Move a group to recoverable Trash after confirmation. Move its active assets first."""
    _result("group_delete", _group_delete, reference, yes)


@groups.command("restore", cls=JsonCommand)
def group_restore(reference: ExactGroupReference):
    """Restore a group with its original UUID."""
    _result("group_restore", group_service.restore_group, reference)


@group_trash.command("list", cls=JsonCommand)
def group_trash_list(limit: Limit = None, offset: Offset = None, last: Last = None, view: View = View.SHORT):
    """List groups in Trash."""
    _result("group_trash_list", group_service.list_groups, trash=True, limit=limit, offset=offset, last=last,
            view=view.value)


@groups.command("stats", cls=JsonCommand)
def group_stats(group: GroupSelector = None, limit: Limit = None, offset: Offset = None):
    """Count active groups and assets, or show the type breakdown for a group."""
    _result("group_stats", group_service.statistics, group=group, limit=limit, offset=offset)
