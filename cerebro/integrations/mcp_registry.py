"""MCP-only composition; Native manifests retain their accepted operation set."""

from cerebro.application.operations import Effect, Operation
from cerebro.native_tools import _production_registry, ToolRegistry


def production_registry():
    registry = _production_registry()
    from cerebro.application.contacts import register_contacts
    from cerebro.application.notes import register_notes
    overrides = ToolRegistry()
    register_contacts(overrides, mcp=True)
    register_notes(overrides, mcp=True)
    for operation in overrides.list():
        if registry.get(operation.name) is not None or (operation.name == 'cerebro_notes_lifecycle' and registry.get('cerebro_notes_get')):
            registry._operations[operation.name] = operation
    from cerebro.application.assets import register_assets
    from cerebro.application.bills import register_bills
    from cerebro.application.links import register_links
    from cerebro.application.shopping import register_shopping
    register_assets(registry)
    register_bills(registry)
    register_links(registry)
    register_shopping(registry)
    registry.register(Operation('cerebro_capabilities',
        'Inspect effective permissions, available authorized modules and recovery guidance. Check before changes.',
        'capabilities', Effect.READ, lambda root: {}))
    from cerebro.application.retrieval import register_retrieval
    register_retrieval(registry)
    return registry
