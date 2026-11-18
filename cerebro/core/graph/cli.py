"""Workspace Graph diagnostics, node inspection and explicit recovery."""

import json
from pathlib import Path
from typing import Annotated

import typer

from cerebro.core.cli_common import JsonCommand, JsonGroup, resolve_workspace
from cerebro.core.profiles import ProfileError, _workspace_directory
from .storage import read_status
from .registry import list_entities, get_node
from cerebro.modules.graph_adapters import available_modules, sync_workspace


graph_app = typer.Typer(cls=JsonGroup, help="Inspect the current workspace Graph infrastructure.")


@graph_app.callback()
def options(directory: Annotated[Path | None, typer.Option("--directory", "-d")] = None):
    """Select the exact workspace; diagnostics never initialize storage."""


def _report(operation=None):
    try:
        with _workspace_directory(resolve_workspace()) as (root, _):
            data = read_status(root) if operation is None else operation(root)
    except (ProfileError, OSError, ValueError) as exc:
        typer.echo(json.dumps({"status": "error", "data": None,
                               "error": {"code": getattr(exc, "code", "graph_error"), "message": str(exc)},
                               "warnings": []}), err=True)
        raise typer.Exit(1)
    typer.echo(json.dumps({"status": "success", "data": data, "error": None,
                           "warnings": ["Typed relationships are not implemented in 0.4.1."]}))


@graph_app.command("status", cls=JsonCommand)
def status():
    """Read Graph identity, registry and schema without writes."""
    _report()


@graph_app.command("check", cls=JsonCommand)
def check():
    """Validate migration history, workspace identity, schema and SQLite integrity."""
    _report()


nodes_app = typer.Typer(cls=JsonGroup, help="Inspect registered module entities.")
graph_app.add_typer(nodes_app, name="nodes")


@nodes_app.command("list", cls=JsonCommand)
def nodes_list(
    module: Annotated[str | None, typer.Option("--module")] = None,
    entity_type: Annotated[str | None, typer.Option("--entity-type")] = None,
    status: Annotated[str, typer.Option("--status", help="active, soft_deleted, unavailable, or all")] = "active",
):
    """List active nodes by default; --status all includes retained identities."""
    _report(lambda root: list_entities(root, module_key=module, entity_type=entity_type,
                                      status=None if status == "all" else status,
                                      available_modules=available_modules(root)))


@nodes_app.command("get", cls=JsonCommand)
def nodes_get(node_uid: str):
    """Retrieve a retained node by its workspace-local identity."""
    _report(lambda root: get_node(root, node_uid, available_modules=available_modules(root)))


@graph_app.command("sync", cls=JsonCommand)
def sync():
    """Reconcile installed modules and recover durable pending deliveries."""
    _report(sync_workspace)
