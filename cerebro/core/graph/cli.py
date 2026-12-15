"""Workspace Graph diagnostics, node inspection and explicit recovery."""

import json
from pathlib import Path
from typing import Annotated

import typer

from cerebro.core.cli_common import JsonCommand, JsonGroup, recovery_hint, resolve_workspace
from cerebro.core.profiles import ProfileError, _workspace_directory
from .cli_context import register_context
from .cli_navigation import node_navigation
from .integrity import check_graph
from .reconcile import reconcile as reconcile_graph
from .repair import repair as repair_graph
from .storage import read_status
from .registry import list_entities, get_node
from cerebro.modules.graph_adapters import available_modules, sync_workspace, entity_resolvers, module_adapters
from .resolver import resolve_reference, resolve_endpoint, source_entities, source_lifecycle
from .relationships import (
    list_types, get_type, create_type, create_relationship, list_relationships, get_relationship,
    delete_relationship, restore_relationship,
)


_CANCELLED = object()

graph_app = typer.Typer(cls=JsonGroup, help="Inspect the current workspace Graph infrastructure.")


@graph_app.callback()
def options(directory: Annotated[Path | None, typer.Option("--directory", "-d")] = None):
    """Select the exact workspace; diagnostics never initialize storage."""


def _report(operation=None, *, write=False, allow_incomplete=False):
    try:
        with _workspace_directory(resolve_workspace(allow_incomplete=allow_incomplete), write=write) as (root, _):
            data = read_status(root) if operation is None else operation(root)
    except (ProfileError, OSError, ValueError) as exc:
        code = getattr(exc, "code", "graph_error")
        error = {"code": code, "message": str(exc)}
        details = getattr(exc, "details", None) or {}
        if recovery := details.get("recovery") or recovery_hint(code):
            error["recovery"] = recovery
        typer.echo(json.dumps({"status": "error", "data": None, "error": error, "warnings": []}), err=True)
        raise typer.Exit(1)
    cancelled = data is _CANCELLED
    failed = isinstance(data, dict) and data.get("integrity") == "error"
    typer.echo(json.dumps({"status": "error" if failed else "cancelled" if cancelled else "success",
                           "data": None if cancelled else data,
                           "error": {"code": "graph_integrity_failed", "message": "Graph maintenance found errors."}
                           if failed else None, "warnings": []}))
    if failed:
        raise typer.Exit(1)


@graph_app.command("skill", cls=JsonCommand)
def skill():
    """Read the official Graph workflows (Markdown)."""
    from cerebro.core.discovery import print_skill
    print_skill("graph")


@graph_app.command("status", cls=JsonCommand)
def status():
    """Read Graph identity, registry and schema without writes."""
    _report()


@graph_app.command("check", cls=JsonCommand)
def check():
    """Check database, Graph and authoritative module consistency without writes."""
    _report(lambda root: check_graph(root, adapters=module_adapters(), available_modules=available_modules(root)),
            allow_incomplete=True)


@graph_app.command("reconcile", cls=JsonCommand)
def reconcile():
    """Report differences against authoritative module snapshots without applying changes."""
    _report(lambda root: reconcile_graph(root, adapters=module_adapters(),
                                        available_modules=available_modules(root)))


@graph_app.command("repair", cls=JsonCommand)
def repair(
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Preview safe repairs without writes.")] = False,
    apply: Annotated[bool, typer.Option("--apply", help="Explicitly authorize backed-up non-destructive repairs.")] = False,
):
    """Preview by default; --apply explicitly authorizes supported safe repairs."""
    def operation(root):
        if apply and dry_run:
            raise ProfileError("Choose --dry-run or --apply, not both.", "invalid_arguments")
        return repair_graph(root, apply=apply, adapters=module_adapters(),
                            available_modules=available_modules(root))
    _report(operation, write=apply and not dry_run)


nodes_app = typer.Typer(cls=JsonGroup, help="Inspect registered module entities.")
graph_app.add_typer(nodes_app, name="nodes")


@nodes_app.command("list", cls=JsonCommand)
def nodes_list(
    module: Annotated[str | None, typer.Option("--module")] = None,
    entity_type: Annotated[str | None, typer.Option("--entity-type")] = None,
    status: Annotated[str, typer.Option("--status", help="active, soft_deleted, unavailable, or all")] = "active",
):
    """List active nodes by default; --status all includes retained identities."""
    from cerebro.modules.names import module_owner, storage_entity_type
    _report(lambda root: list_entities(root, module_key=module_owner(module), entity_type=storage_entity_type(entity_type),
                                      status=None if status == "all" else status,
                                      available_modules=available_modules(root)))


@nodes_app.command("get", cls=JsonCommand)
def nodes_get(node_uid: str):
    """Retrieve a retained node by its workspace-local identity."""
    def operation(root):
        available = available_modules(root)
        node = get_node(root, node_uid, available_modules=available)
        lookup = source_entities(root, adapters=entity_resolvers(), available_modules=available)
        try:
            source = lookup(node) if node["status"] != "unavailable" else None
        except (ProfileError, OSError) as exc:
            node["navigation_error"] = {"code": getattr(exc, "code", "operation_failed"), "message": str(exc)}
            return node
        if source is not None:
            status = "soft_deleted" if source.entity.deleted_at is not None else "active"
            node_navigation()(node, source.local_id, status=status)
        return node
    _report(operation)


@graph_app.command("sync", cls=JsonCommand)
def sync():
    """Reconcile installed modules and recover durable pending deliveries."""
    _report(sync_workspace, write=True)


@nodes_app.command("resolve", cls=JsonCommand)
def nodes_resolve(reference: str):
    """Resolve module:entity_type:local_id through its read-only module adapter."""
    def operation(root):
        node = resolve_reference(root, reference, adapters=entity_resolvers(), available_modules=available_modules(root))
        return node_navigation()(node, node["local_id"])
    _report(operation)


types_app = typer.Typer(cls=JsonGroup, help="Inspect and register immutable relationship types.")
relate_app = typer.Typer(cls=JsonGroup, help="Create a relationship using entity references or node UIDs.")
relations_app = typer.Typer(cls=JsonGroup, help="Inspect and manage retained Graph relationships.")
graph_app.add_typer(types_app, name="types")
graph_app.add_typer(relate_app, name="relate")
graph_app.add_typer(relations_app, name="relations")


@types_app.command("list", cls=JsonCommand)
def types_list():
    """List built-in and custom relationship types in the selected workspace."""
    _report(list_types)


@types_app.command("get", cls=JsonCommand)
def types_get(name: str):
    """Retrieve a built-in or custom relationship type by name."""
    _report(lambda root: get_type(root, name))


@types_app.command("create", cls=JsonCommand)
def types_create(
    name: str,
    symmetric: Annotated[bool, typer.Option("--symmetric", help="Use symmetric endpoints instead of a directed type.")] = False,
    description: Annotated[str | None, typer.Option("--description", help="Describe what the relationship means.")] = None,
):
    """Register an immutable type matching [A-Z][A-Z0-9_]{0,63}. Directed by default."""
    _report(lambda root: create_type(root, name, symmetric=symmetric, description=description), write=True)


@relate_app.command("create", cls=JsonCommand)
def relate_create(
    source: Annotated[str, typer.Option("--from")],
    target: Annotated[str, typer.Option("--to")],
    relation_type: Annotated[str, typer.Option("--type")],
):
    """Resolve both authoritative entities and idempotently create a typed link."""
    def operation(root):
        available, adapters = available_modules(root), entity_resolvers()
        left = resolve_endpoint(root, source, adapters=adapters, available_modules=available)
        right = resolve_endpoint(root, target, adapters=adapters, available_modules=available)
        return create_relationship(root, left["node_uid"], right["node_uid"], relation_type,
                                   available_modules=available)
    _report(operation, write=True)


@relations_app.command("list", cls=JsonCommand)
def relations_list(
    node: Annotated[str | None, typer.Option("--node")] = None,
    relation_type: Annotated[str | None, typer.Option("--type")] = None,
    include_inactive: Annotated[bool, typer.Option("--include-inactive")] = False,
    limit: Annotated[int, typer.Option("--limit", min=1, max=500)] = 50,
    offset: Annotated[int, typer.Option("--offset", min=0)] = 0,
):
    """List usable links; history requires --include-inactive (default limit 50)."""
    def operation(root):
        available = available_modules(root)
        node_uid = None
        if node is not None:
            if ":" in node:
                node_uid = resolve_reference(root, node, adapters=entity_resolvers(),
                                             available_modules=available)["node_uid"]
            else:
                node_uid = get_node(root, node, available_modules=available)["node_uid"]
        return list_relationships(root, node_uid=node_uid, relation_type=relation_type,
                                  include_inactive=include_inactive, limit=limit, offset=offset,
                                  available_modules=available,
                                  node_status=source_lifecycle(root, adapters=entity_resolvers(),
                                                               available_modules=available))
    _report(operation)


@relations_app.command("get", cls=JsonCommand)
def relations_get(
    relationship_uid: str,
    include_inactive: Annotated[bool, typer.Option("--include-inactive")] = False,
):
    def operation(root):
        available = available_modules(root)
        return get_relationship(root, relationship_uid, include_inactive=include_inactive,
                                available_modules=available,
                                node_status=source_lifecycle(root, adapters=entity_resolvers(),
                                                             available_modules=available))
    _report(operation)


@relations_app.command("delete", cls=JsonCommand)
def relations_delete(relationship_uid: str):
    """Soft delete after the existing y/yes recoverable-deletion confirmation."""
    def operation(root):
        from cerebro.core.main_router import confirm_operation
        available = available_modules(root)
        preview = get_relationship(root, relationship_uid, include_inactive=True, available_modules=available)
        if preview["status"] == "soft_deleted":
            return preview
        if not confirm_operation("Move this Graph relationship to recoverable Trash? [y/N]",
                                 {"y", "Y", "yes", "YES"}, require_input=True, nonblocking=True,
                                 relationship=preview):
            return _CANCELLED
        return delete_relationship(root, relationship_uid, expected=preview, available_modules=available)
    _report(operation, write=True)


@relations_app.command("restore", cls=JsonCommand)
def relations_restore(relationship_uid: str):
    """Restore the original relationship after validating both authoritative entities."""
    def operation(root):
        available, adapters = available_modules(root), entity_resolvers()
        relationship = get_relationship(root, relationship_uid, include_inactive=True, available_modules=available)
        for field in ("source_node_uid", "target_node_uid"):
            resolve_endpoint(root, relationship[field], adapters=adapters, available_modules=available)
        return restore_relationship(root, relationship_uid, available_modules=available)
    _report(operation, write=True)


register_context(graph_app, _report)
