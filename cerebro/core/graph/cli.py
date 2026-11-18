"""Read-only Graph diagnostics with a stable JSON envelope."""

import json
from pathlib import Path
from typing import Annotated

import typer

from cerebro.core.cli_common import JsonCommand, JsonGroup, resolve_workspace
from cerebro.core.profiles import ProfileError
from .storage import read_status


graph_app = typer.Typer(cls=JsonGroup, help="Inspect the current workspace Graph infrastructure.")


@graph_app.callback()
def options(directory: Annotated[Path | None, typer.Option("--directory", "-d")] = None):
    """Select the exact workspace; diagnostics never initialize storage."""


def _report():
    try:
        data = read_status(resolve_workspace())
    except (ProfileError, OSError) as exc:
        typer.echo(json.dumps({"status": "error", "data": None,
                               "error": {"code": getattr(exc, "code", "graph_error"), "message": str(exc)},
                               "warnings": []}), err=True)
        raise typer.Exit(1)
    typer.echo(json.dumps({"status": "success", "data": data, "error": None,
                           "warnings": ["Foundation only: entity adapters and synchronization are not implemented."]}))


@graph_app.command("status", cls=JsonCommand)
def status():
    """Read Graph identity, registry and schema without writes."""
    _report()


@graph_app.command("check", cls=JsonCommand)
def check():
    """Validate migration history, workspace identity, schema and SQLite integrity."""
    _report()
