"""Public Place commands."""

from enum import StrEnum
from functools import partial
from pathlib import Path
from typing import Annotated

import typer

from cerebro.core.cli_decisions import FLAG_HELP
from cerebro.core.cli_common import JsonCommand, JsonGroup, confirmed_trash, module_error, module_result

from . import service, storage

app = typer.Typer(cls=JsonGroup, help="Manage physical places, addresses and coordinates.")


@app.callback()
def options(directory: Annotated[Path | None, typer.Option("--directory", "-d")] = None):
    """Select the exact workspace directory."""


class ClearField(StrEnum):
    ADDRESS = "address"
    CITY = "city"
    COORDINATES = "coordinates"
    DESCRIPTION = "description"
    NOTES = "notes"


@app.command(cls=JsonCommand)
def create(name: Annotated[str, typer.Option()], address: str | None = None, city: str | None = None,
           latitude: float | None = None, longitude: float | None = None,
           description: str | None = None, notes: str | None = None):
    """Create a distinct Place, including one without an address."""
    module_result("create", service.create_place, name=name, address=address, city=city,
                  latitude=latitude, longitude=longitude, description=description, notes=notes)


@app.command(cls=JsonCommand)
def get(place_id: str, include_deleted: bool = False):
    """Retrieve one Place by its UUID."""
    module_result("get", service.get_place, place_id, include_deleted=include_deleted)


@app.command("list", cls=JsonCommand)
@app.command("search", cls=JsonCommand)
def search(context: typer.Context, query: str | None = None, name: str | None = None,
           address: str | None = None, city: str | None = None, include_deleted: bool = False,
           limit: int = 50, offset: int = 0):
    """List all matches using limit and offset."""
    module_result(context.info_name, service.list_places, query=query, name=name, address=address, city=city,
                  include_deleted=include_deleted, limit=limit, offset=offset)


@app.command(cls=JsonCommand)
def update(place_id: str, name: str | None = None, address: str | None = None, city: str | None = None,
           latitude: float | None = None, longitude: float | None = None,
           description: str | None = None, notes: str | None = None,
           clear: Annotated[list[ClearField] | None, typer.Option("--clear")] = None):
    """Update supplied fields. Set or clear the complete coordinate pair."""
    values = dict(name=name, address=address, city=city, latitude=latitude, longitude=longitude,
                  description=description, notes=notes)
    changes = {key: value for key, value in values.items() if value is not None}
    for field in set(clear or ()):
        keys = service.COORDINATES if field == ClearField.COORDINATES else (field.value,)
        if set(keys) & changes.keys():
            module_error("Cannot both supply and clear a Place field.", "invalid_arguments")
        changes.update(dict.fromkeys(keys))
    module_result("update", service.update_place, place_id, **changes)


@app.command(cls=JsonCommand)
def delete(place_id: str, yes: Annotated[bool, typer.Option("--yes", "-y", help=FLAG_HELP)] = False):
    """Move a Place to recoverable Trash."""
    module_result("delete", confirmed_trash, place_id, yes, service.get_place,
                  partial(service.set_deleted, deleted=True))


@app.command(cls=JsonCommand)
def restore(place_id: str):
    """Restore this Place with its original identity."""
    module_result("restore", service.set_deleted, place_id, deleted=False)


@app.command(cls=JsonCommand)
def skill():
    """Read the editable Places workspace instructions."""
    module_result("skill", lambda root: {"markdown": storage.read_skill(root)})
