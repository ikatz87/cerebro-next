"""Optional contextual linking over explicitly registered domain operations.

Only LINK and discovery without identity inference are enabled in TL-1's first
boundary. Domain creation requires a source-transaction request journal first.
"""

from dataclasses import dataclass

from cerebro.module_sdk import Graph, ModuleError, parse_reference, workspace
from cerebro.core.graph.relationships import list_types

from .operations import Effect, Operation, Parameter


@dataclass(frozen=True)
class ContextIntegration:
    module: str
    kind: str
    get: Operation
    search: Operation
    id_parameter: str
    preview_fields: tuple[str, ...] = ("title", "name", "status")


def contextual_link(root, integration, *, context_ref, mode="link", entity_ref=None, query=None,
                    relation_type="RELATED_TO"):
    """Validate under the shared workspace lock, delegate reads, and link once."""
    with workspace(root) as canonical:
        graph = Graph(canonical)
        context = graph.resolve(context_ref)
        if context["status"] != "active":
            raise ModuleError("Context must be active.", "graph_node_inactive")
        if relation_type not in {item["name"] for item in list_types(canonical)}:
            raise ModuleError("Discover registered Graph types first.", "relationship_type_not_found")
        if mode == "find_or_link" and entity_ref is None:
            if query is None:
                return {"outcome": "clarification_required", "required": ["query or entity_ref"]}
            arguments = {"query": query, "limit": 20}
            problem = integration.search.validate(arguments)
            if problem:
                raise ModuleError(problem, "invalid_arguments")
            candidates = integration.search.handler(canonical, **arguments)
            compact = []
            for candidate in candidates:
                fields = {key: candidate[key] for key in ("id", "entity_ref", *integration.preview_fields)
                          if key in candidate and candidate[key] is not None}
                clipped = [key for key, value in fields.items() if isinstance(value, str) and len(value) > 120]
                compact.append({**{key: value[:120] if key in clipped else value for key, value in fields.items()},
                                "truncated_fields": clipped})
            return {"outcome": "ambiguous" if len(candidates) > 1 else
                    "clarification_required" if candidates else "not_found", "candidates": compact,
                    "candidates_truncated": len(candidates) == 20,
                    "next_action": "Supply the selected entity_ref. Names alone never establish identity."}
        if mode not in ("link", "find_or_link") or entity_ref is None or query is not None:
            raise ModuleError("Supply an explicit entity_ref for linking, or a query for find_or_link.",
                              "invalid_arguments")
        module, kind, local_id = parse_reference(entity_ref)
        if (module, kind) != (integration.module, integration.kind):
            raise ModuleError("Target is outside this registered contextual integration.", "invalid_context_target")
        # The registered get operation defines the local ID and lifecycle contract.
        parameter = integration.get.parameters[integration.id_parameter]
        if parameter.type == "integer":
            if not local_id.isascii() or not local_id.isdecimal() or str(int(local_id)) != local_id:
                raise ModuleError("Expected a canonical positive local ID.", "invalid_entity_reference")
            local_id = int(local_id)
        arguments = {integration.id_parameter: local_id}
        problem = integration.get.validate(arguments)
        if problem:
            raise ModuleError(problem, "invalid_arguments")
        entity = integration.get.handler(canonical, **arguments)
        edge = graph.relate(context_ref, entity["entity_ref"], relation_type)
        return {"outcome": "linked", "context_ref": context_ref, "entity_ref": entity["entity_ref"],
                "relationship": edge}


def register_context(registry):
    integration = ContextIntegration("contacts", "contact", registry.get("cerebro_contacts_get"),
                                     registry.get("cerebro_contacts_search"), "contact_id", ("name", "surname", "city", "company"))
    registry.register(Operation(
        "cerebro_context_contacts", "Link a selected Contact to an explicit context. Name search returns candidates without mutation. Requires read and write grants.",
        "contacts", Effect.WRITE, lambda root, **arguments: contextual_link(root, integration, **arguments), {
            "context_ref": Parameter("string", "Active canonical context reference in this workspace.", max_length=6144),
            "mode": Parameter("string", "Defaults to link; find_or_link needs an explicit selected ref to mutate.",
                              choices=("link", "find_or_link")),
            "entity_ref": Parameter("string", "Selected contacts:contact:ID reference, never a name.", max_length=6144),
            "query": Parameter("string", "Delegate discovery to Contacts; even one name match needs selection.",
                               min_length=1, max_length=200),
            "relation_type": Parameter("string", "Context -> Contact for directed types; symmetric types normalize endpoints. Defaults to RELATED_TO. Discover types, directions and endpoint rules with cerebro_context_types.",
                                       min_length=1, max_length=64),
        }, ("context_ref",), required_effects=frozenset({Effect.READ}),
    ))
    registry.register(Operation(
        "cerebro_context_types", "Discover registered Graph types and directions; both endpoints must be active in available modules in this workspace. No entity-type pair restrictions in v1.",
        "contacts", Effect.READ, lambda root: {"types": list_types(root), "endpoint_constraints": {
            "same_workspace": True, "active": True, "available_modules": True, "entity_type_pairs": "unrestricted"}},
    ))
