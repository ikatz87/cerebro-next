"""Context command composition: universal resolution and current source lifecycle."""

from typing import Annotated

import typer

from cerebro.core.cli_common import JsonCommand
from cerebro.modules.graph_adapters import available_modules, entity_resolvers
from .cli_navigation import node_navigation
from .resolver import resolve_reference, source_entities, source_lifecycle
from .traversal import MAX_DEPTH, MAX_NODES, traverse


def register_context(graph_app, report):
    @graph_app.command("context", cls=JsonCommand)
    def context(
        node: Annotated[str, typer.Option("--node")],
        depth: Annotated[int, typer.Option("--depth", min=0, max=MAX_DEPTH)] = 1,
        direction: Annotated[str, typer.Option("--direction", help="out, in, or both")] = "both",
        relation_type: Annotated[str | None, typer.Option("--type")] = None,
        limit: Annotated[int, typer.Option("--limit", min=1, max=MAX_NODES)] = 50,
        include_inactive: Annotated[bool, typer.Option("--include-inactive")] = False,
    ):
        """Read bounded BFS context; node limit includes root, history is explicit."""
        def operation(root):
            available, adapters = available_modules(root), entity_resolvers()
            uid = (resolve_reference(root, node, adapters=adapters, available_modules=available)["node_uid"]
                   if ":" in node else node)
            lookup = source_entities(root, adapters=adapters, available_modules=available)
            data = traverse(root, uid, depth=depth, direction=direction, relation_type=relation_type,
                            limit=limit, include_inactive=include_inactive, available_modules=available,
                            node_status=source_lifecycle(root, adapters=adapters, available_modules=available,
                                                         lookup=lookup))
            enrich = node_navigation()
            for record in data["nodes"]:
                source = lookup(record) if record["status"] != "unavailable" else None
                if source is not None:
                    enrich(record, source.local_id)
            return data
        report(operation)
