"""Compact MCP navigation over existing authoritative retrieval services."""

from cerebro.core.entity import get_entity
from cerebro.core.search import search_entities
from cerebro.module_sdk import Graph

from .operations import Effect, Operation, Parameter


def _search(root, **arguments):
    return {**search_entities(root, **arguments), 'meaning': 'Search candidates; matches do not imply Graph relationships.'}


def _context(root, node, **arguments):
    from cerebro.core.entity import entity_reference
    from cerebro.core.graph.resolver import source_entities
    from cerebro.modules.graph_adapters import available_modules, entity_resolvers
    result = Graph(root).context(node, **arguments)
    lookup = source_entities(root, adapters=entity_resolvers(), available_modules=available_modules(root))
    for item in result['nodes']:
        source = lookup(item) if item['status'] != 'unavailable' else None
        if source is not None:
            item['entity_ref'] = entity_reference(item['module_key'], item['entity_type'], source.local_id)
        item['provenance'] = 'direct' if item['distance'] <= 1 else 'descendant'
    result['meaning'] = 'Explicit Graph relationships only. Use entity_ref with cerebro_entity_get for source records.'
    return result


def register_retrieval(registry):
    text = Parameter('string', 'Canonical source reference or Graph node UID; never a display name.', min_length=1, max_length=6144)
    registry.register(Operation('cerebro_search', 'Search authorized modules for compact candidates and authoritative references; then use cerebro_entity_get and cerebro_graph_context.',
        'retrieval', Effect.READ, _search, {
            'query': Parameter('string', 'Search text.', min_length=1, max_length=200),
            'modules': Parameter('array', 'Optional authorized module filter.', items=Parameter('string', 'Module key.', min_length=1), max_items=12),
            'entity_types': Parameter('array', 'Optional entity kind filter.', items=Parameter('string', 'Kind.', min_length=1), max_items=30),
            'limit': Parameter('integer', 'Maximum candidates; default 10.', minimum=1, maximum=50)}, ('query',)))
    registry.register(Operation('cerebro_entity_get', 'Read an exact authoritative source record by canonical reference, including non-Graph records. Search matches are candidates, not identities.',
        'retrieval', Effect.READ, get_entity, {'reference': Parameter('string', 'Canonical module:kind:local_id source reference; use search results, never a Graph node UID.', min_length=1, max_length=6144), 'include_deleted': Parameter('boolean', 'Include retained Trash.')}, ('reference',)))
    registry.register(Operation('cerebro_graph_context', 'Bounded explicit relationships across authorized modules: direction, type and direct/descendant provenance. Non-Graph records have no neighborhood; use entity_get. No inferred links.',
        'retrieval', Effect.READ, _context, {'node': text,
            'depth': Parameter('integer', 'Traversal hops; default 1.', minimum=0, maximum=5),
            'direction': Parameter('string', 'Edge direction; default both.', choices=('out', 'in', 'both')),
            'relation_type': Parameter('string', 'Optional exact registered type; discover with cerebro_context_types.', min_length=1, max_length=64),
            'limit': Parameter('integer', 'Node limit including root; default 50.', minimum=1, maximum=500),
            'include_inactive': Parameter('boolean', 'Include authorized inactive history.')}, ('node',)))
