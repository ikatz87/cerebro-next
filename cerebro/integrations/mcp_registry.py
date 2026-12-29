"""MCP-only composition; Native manifests retain their accepted operation set."""

from cerebro.application.operations import Effect, Operation
from cerebro.native_tools import _production_registry, ToolRegistry


def production_registry():
    registry = _production_registry()
    from cerebro.application.companies import register_companies
    from cerebro.application.context import register_context
    from cerebro.application.contacts import register_contact_relationships, register_contacts
    from cerebro.application.notes import register_notes
    overrides = ToolRegistry()
    register_contacts(overrides, mcp=True)
    register_notes(overrides, mcp=True)
    register_companies(overrides, mcp=True)
    register_context(overrides, mcp=True)
    for operation in overrides.list():
        if registry.get(operation.name) is not None or (operation.name == 'cerebro_notes_lifecycle' and registry.get('cerebro_notes_get')):
            registry._operations[operation.name] = operation
    if registry.get("cerebro_contacts_get") is not None:
        register_contact_relationships(registry)
    from cerebro.application.assets import register_assets
    from cerebro.application.bills import register_bills
    from cerebro.application.links import register_links
    from cerebro.application.shopping import register_shopping
    from cerebro.application.directory import register_directory
    from cerebro.application.places import register_places
    register_directory(registry)
    register_places(registry)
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
