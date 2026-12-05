"""Workspace-scoped public Graph operations, independent of internal tables."""

from dataclasses import replace
from pathlib import Path

from cerebro.core.graph.protocol import ModuleAdapter

from cerebro.core.profiles import ProfileError as ModuleError
from .workspace import _inspect_workspace, workspace


def synchronize(root: Path, adapter: ModuleAdapter) -> dict:
    """Deliver a registered, available module's committed authoritative snapshot."""
    from cerebro.core.graph.registry import synchronize as deliver
    from cerebro.core.modules import available_module_keys
    from cerebro.modules.registration import get_module_registrations
    from .registration import validate_registration

    with workspace(root) as canonical:
        registration = get_module_registrations().get(adapter.module_key)
        if registration is None:
            raise ModuleError("Module has no trusted registration.", "invalid_module_declaration")
        validate_registration(replace(registration, adapter=adapter))
        if adapter.module_key not in available_module_keys(canonical):
            raise ModuleError("Module is unavailable in this workspace.", "graph_module_unavailable")
        return deliver(canonical, adapter)


class Graph:
    """Public operations use current inventory and source lifecycle on every call."""

    def __init__(self, root: Path):
        self.root = Path(root)

    def resolve(self, reference: str) -> dict:
        from cerebro.core.graph.resolver import resolve_reference
        from cerebro.modules.graph_adapters import entity_resolvers, available_modules
        with _inspect_workspace(self.root) as root:
            return resolve_reference(root, reference, adapters=entity_resolvers(),
                                     available_modules=available_modules(root))

    def relate(self, source: str, target: str, relation_type: str) -> dict:
        from cerebro.core.graph.resolver import resolve_endpoint
        from cerebro.core.graph.relationships import create_relationship
        from cerebro.modules.graph_adapters import entity_resolvers, available_modules
        with workspace(self.root) as root:
            available, adapters = available_modules(root), entity_resolvers()
            left = resolve_endpoint(root, source, adapters=adapters, available_modules=available)
            right = resolve_endpoint(root, target, adapters=adapters, available_modules=available)
            return create_relationship(root, left["node_uid"], right["node_uid"], relation_type,
                                       available_modules=available)

    def relations(self, *, node: str | None = None, relation_type: str | None = None,
                  include_inactive: bool = False, limit: int = 50, offset: int = 0) -> list[dict]:
        from cerebro.core.graph.registry import get_node
        from cerebro.core.graph.relationships import list_relationships
        from cerebro.core.graph.resolver import source_lifecycle
        from cerebro.modules.graph_adapters import entity_resolvers, available_modules
        with _inspect_workspace(self.root) as root:
            available, adapters = available_modules(root), entity_resolvers()
            uid = (self.resolve(node)["node_uid"] if ":" in node else
                   get_node(root, node, available_modules=available)["node_uid"]) if node is not None else None
            return list_relationships(root, node_uid=uid, relation_type=relation_type,
                                      include_inactive=include_inactive, limit=limit, offset=offset,
                                      available_modules=available,
                                      node_status=source_lifecycle(root, adapters=adapters,
                                                                   available_modules=available))

    def context(self, node: str, *, depth: int = 1, direction: str = "both",
                relation_type: str | None = None, limit: int = 50,
                include_inactive: bool = False) -> dict:
        from cerebro.core.graph.resolver import source_lifecycle
        from cerebro.core.graph.traversal import traverse
        from cerebro.modules.graph_adapters import entity_resolvers, available_modules
        with _inspect_workspace(self.root) as root:
            available, adapters = available_modules(root), entity_resolvers()
            uid = self.resolve(node)["node_uid"] if ":" in node else node
            return traverse(root, uid, depth=depth, direction=direction, relation_type=relation_type,
                            limit=limit, include_inactive=include_inactive, available_modules=available,
                            node_status=source_lifecycle(root, adapters=adapters, available_modules=available))

    def sync(self, module_key: str) -> dict:
        from cerebro.modules.registration import get_module_registrations
        registration = get_module_registrations().get(module_key)
        if registration is None:
            raise ModuleError("Module has no trusted registration.", "invalid_module_declaration")
        return synchronize(self.root, registration.adapter)

    def reconcile(self) -> dict:
        from cerebro.core.graph.reconcile import reconcile
        from cerebro.modules.graph_adapters import module_adapters, available_modules
        with _inspect_workspace(self.root) as root:
            return reconcile(root, adapters=module_adapters(), available_modules=available_modules(root))

    def repair(self, *, apply: bool = False) -> dict:
        from cerebro.core.graph.repair import repair
        from cerebro.modules.graph_adapters import module_adapters, available_modules
        with (workspace(self.root) if apply else _inspect_workspace(self.root)) as root:
            return repair(root, apply=apply, adapters=module_adapters(), available_modules=available_modules(root))
