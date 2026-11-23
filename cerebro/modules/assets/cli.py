"""Public Assets commands for the selected workspace."""

from enum import StrEnum
import json
from pathlib import Path
from typing import Annotated

import typer

from cerebro.core.cli_common import JsonCommand, JsonGroup, module_error, resolve_workspace
from cerebro.module_sdk import ModuleError

from . import service


app = typer.Typer(
    cls=JsonGroup,
    help="Manage individual physical items and their types. Use skill for more examples.",
)
types = typer.Typer(cls=JsonGroup, help="Create and inspect user-defined asset types.")
app.add_typer(types, name="types")

AssetID = Annotated[str, typer.Argument(help="Full UUID of the asset.")]
TypeSelector = Annotated[str, typer.Option("--type", help="Type UUID or exact, case-insensitive type name.")]
Manufacturer = Annotated[str | None, typer.Option(help="Manufacturer or brand.")]
Model = Annotated[str | None, typer.Option(help="Model name or number.")]
SerialNumber = Annotated[str | None, typer.Option(help="Serial number printed on this item.")]
Location = Annotated[str | None, typer.Option(help="Where the item is kept.")]
Description = Annotated[str | None, typer.Option(help="Optional description.")]


class Lifecycle(StrEnum):
    ACTIVE = "active"
    DELETED = "soft_deleted"
    ALL = "all"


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


@app.command("create", cls=JsonCommand)
def asset_create(
    name: Annotated[str, typer.Argument(help="Display name for this individual physical item.")],
    asset_type: TypeSelector,
    manufacturer: Manufacturer = None,
    model: Model = None,
    serial_number: SerialNumber = None,
    location: Location = None,
    description: Description = None,
):
    """Record one item. Example: cerebro assets create "Raspberry Pi 5" --type Server."""
    _result("create", service.create_asset, name, asset_type, manufacturer=manufacturer,
            model=model, serial_number=serial_number, location=location, description=description)


@app.command("get", cls=JsonCommand)
def asset_get(
    asset_id: AssetID,
    include_deleted: Annotated[bool, typer.Option("--include-deleted", help="Also accept a UUID from Trash.")] = False,
):
    """Read an asset by its UUID."""
    _result("get", service.get_asset, asset_id, include_deleted=include_deleted)


@app.command("list", cls=JsonCommand, help="List assets. Combine any filters with AND.")
@app.command("find", cls=JsonCommand, help='Find assets. Example: cerebro assets find --name "Raspberry" --type Server.')
def asset_list(
    context: typer.Context,
    name: Annotated[str | None, typer.Option(help="Case-insensitive substring of the asset name.")] = None,
    asset_type: Annotated[str | None, typer.Option("--type", help="Type UUID or exact, case-insensitive type name.")] = None,
    manufacturer: Annotated[str | None, typer.Option(help="Case-insensitive substring of the manufacturer.")] = None,
    model: Annotated[str | None, typer.Option(help="Case-insensitive substring of the model.")] = None,
    location: Annotated[str | None, typer.Option(help="Case-insensitive substring of the location.")] = None,
    status: Annotated[Lifecycle, typer.Option(help="Select active items, Trash, or both.")] = Lifecycle.ACTIVE,
):
    _result(context.info_name, service.list_assets, items=True, name=name, asset_type=asset_type,
            manufacturer=manufacturer, model=model, location=location, status=status.value)


@app.command("update", cls=JsonCommand)
def asset_update(
    asset_id: AssetID,
    name: Annotated[str | None, typer.Option(help="New display name.")] = None,
    asset_type: TypeSelector = None,
    manufacturer: Manufacturer = None,
    model: Model = None,
    serial_number: SerialNumber = None,
    location: Location = None,
    description: Description = None,
    clear: Annotated[list[ClearField] | None, typer.Option("--clear", help="Clear an optional field; repeat as needed.")] = None,
):
    """Change supplied fields. Example: cerebro assets update ASSET_ID --location Office."""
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
    _result("update", service.update_asset, asset_id, **changes)


def _delete(root, asset_id, yes):
    from cerebro.core.main_router import confirm_operation

    if yes:
        return service.delete_asset(root, asset_id)
    record = service.get_asset(root, asset_id, include_deleted=True)
    if record["deleted_at"] is not None:
        return record
    if confirm_operation(
        "Move this asset to recoverable Trash? [y/N]", {"y", "Y", "yes", "YES"},
        require_input=True, nonblocking=True, record={"id": record["id"], "name": record["name"]},
    ):
        return service.delete_asset(root, asset_id, expected_updated_at=record["updated_at"])
    return None


@app.command("delete", cls=JsonCommand)
def asset_delete(
    asset_id: AssetID,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Explicitly confirm the move to Trash.")] = False,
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
