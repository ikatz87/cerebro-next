"""Optional contextual linking over explicitly registered domain operations.

Creation delegates to a source-transaction request ledger. Graph linking is a
separate idempotent step; explicit replay reauthorizes both endpoints.
"""

from dataclasses import dataclass
from typing import Callable

from cerebro.module_sdk import Graph, ModuleError, parse_reference, workspace
from cerebro.core.graph.relationships import list_types

from .operations import ArgumentError, Effect, Operation, Parameter


@dataclass(frozen=True)
class ContextIntegration:
    module: str
    kind: str
    get: Operation
    search: Operation
    id_parameter: str
    create: Operation
    prepare_request: Callable
    sync: Callable
    preview_fields: tuple[str, ...] = ("title", "name", "status")


def contextual_link(root, integration, *, context_ref, mode="link", entity_ref=None, query=None,
                    relation_type="RELATED_TO", request_id=None, **fields):
    """Validate under the shared workspace lock, delegate reads, and link once."""
    with workspace(root) as canonical:
        graph = Graph(canonical)
        context = graph.resolve(context_ref)
        if context["status"] != "active":
            raise ModuleError("Context must be active.", "graph_node_inactive")
        definitions = {item["name"]: item for item in list_types(canonical)}
        if relation_type not in definitions:
            raise ModuleError("Discover registered Graph types first.", "relationship_type_not_found")
        definition = definitions[relation_type]
        expected = definition.get("source_constraint")
        if expected and (any(context[key] != value for key, value in expected.items())
                         or definition["target_constraint"] != {"module_key": integration.module, "entity_type": integration.kind}):
            raise ModuleError("This type does not allow the proposed context and target.", "invalid_relationship_endpoint")
        if mode in ("create", "find_or_create"):
            return contextual_create(canonical, integration, context_ref=context_ref, mode=mode,
                                     entity_ref=entity_ref, query=query, relation_type=relation_type,
                                     request_id=request_id, fields=fields)
        if request_id is not None or fields:
            raise ArgumentError("mode", "Creation fields and request_id require create or find_or_create; omit them for linking.")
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
                    "search_behavior": "Contacts query uses case-insensitive substring and fuzzy matching; results are candidates, not identities.",
                    "next_action": ("Call mode=link with context_ref and the selected entity_ref; omit query."
                                    if candidates else "Refine the query, or explicitly use create with request_id and contact fields.")}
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


def contextual_create(root, integration, *, context_ref, mode, entity_ref, query,
                      relation_type, request_id, fields):
    """Replay source-owned results before discovery; never retry writes internally."""
    from cerebro.core.operation_requests import validate_request_id

    if entity_ref is not None or (mode == "create" and query is not None):
        raise ArgumentError("mode", "Creation uses contact fields; use link with a selected entity_ref and omit query.")
    try:
        validate_request_id(request_id)
    except ModuleError as exc:
        raise ArgumentError("request_id", "Create/find_or_create requires 1..128 ASCII letters/digits/_.:-, starting with a letter or digit. Reuse identically only for explicit recovery.") from exc
    problem = integration.create.validate(fields)
    if problem:
        raise ModuleError(problem, "invalid_arguments")
    scope = {"context_ref": context_ref, "mode": mode, "query": query, "relation_type": relation_type}
    # Lookup also rejects request conflicts before discovery can change a decision.
    result = integration.prepare_request(root, request_id, request_scope=scope, **fields)
    if result is None and mode == "find_or_create":
        discovery = contextual_link(root, integration, context_ref=context_ref, mode="find_or_link",
                                    query=query or fields["name"], relation_type=relation_type)
        if discovery["outcome"] != "not_found":
            return {**discovery, "request_id": request_id, "domain_outcome": "not_started"}
    try:
        if result is None:
            result = integration.create.handler(root, request_id=request_id, request_scope=scope, **fields)
        entity_ref = result.get("entity_ref") or f"{integration.module}:{integration.kind}:{result['id']}"
        integration.sync(root)
        linked = contextual_link(root, integration, context_ref=context_ref, entity_ref=entity_ref,
                                 relation_type=relation_type)
        return {**linked, "request_id": request_id, "domain_outcome": "committed"}
    except Exception as exc:
        # An exception is never treated as evidence that the source rolled back.
        details = getattr(exc, "details", None) or {}
        committed_ref = (result.get("entity_ref") or f"{integration.module}:{integration.kind}:{result['id']}"
                         if result is not None else details.get("entity_ref"))
        if committed_ref is None and isinstance(exc, ModuleError) and exc.code in {
            "invalid_contact", "invalid_relation", "invalid_group", "group_not_found", "contact_not_found",
            "duplicate_contact", "request_conflict",
        }:
            raise
        outcome = {"outcome": "incomplete" if committed_ref else "uncertain", "request_id": request_id,
                "context_ref": context_ref, "entity_ref": committed_ref,
                "domain_outcome": "committed" if committed_ref else "unknown",
                "error": {"code": getattr(exc, "code", "execution_interrupted"), "message": "Execution did not complete; inspect state before an explicit identical retry."},
                "next_action": "Inspect workspace state, then explicitly retry the identical request_id and arguments. Do not issue a new create request."}
        raise ModuleError("Contextual operation did not complete.",
                          "context_incomplete" if committed_ref else "context_uncertain",
                          details={"result": outcome}) from exc


def _context_types(root):
    types = list_types(root)
    pairs = "See each registered type for constraints." if any("source_constraint" in t for t in types) else "unrestricted"
    return {"types": types, "endpoint_constraints": {
        "same_workspace": True, "active": True, "available_modules": True, "entity_type_pairs": pairs}}


def register_context(registry, *, mcp=False):
    from cerebro.modules.contacts import prepare_contact_request
    from cerebro.modules.graph_adapters import sync_contacts

    integration = ContextIntegration("contacts", "contact", registry.get("cerebro_contacts_get"),
                                     registry.get("cerebro_contacts_search"), "contact_id", registry.get("cerebro_contacts_create"), prepare_contact_request, sync_contacts, ("name", "surname", "city", "company"))
    registry.register(Operation(
        "cerebro_context_contacts", "Link: entity_ref, no query. Find-or-link: query, then select via link. Create: request_id and name/contact fields. Find-or-create: search first, require selection for any match; create only if none. Identical request replay recovers committed identity/link. Requires read and write grants.",
        "contacts", Effect.WRITE, lambda root, **arguments: contextual_link(root, integration, **arguments), {
            **integration.create.parameters,
            "request_id": Parameter("string", "Required for create/find_or_create; stable caller ID for identical explicit retries. Conflicting reuse is rejected.", min_length=1, max_length=128),
            "context_ref": Parameter("string", "Active canonical context reference in this workspace.", max_length=6144),
            "mode": Parameter("string", "Defaults to link. Discovery never selects a name match; follow up with link and omit query.",
                              choices=("link", "find_or_link", "create", "find_or_create")),
            "entity_ref": Parameter("string", "Selected contacts:contact:ID reference, never a name.", max_length=6144),
            "query": Parameter("string", "Delegate discovery to Contacts; even one name match needs selection.",
                               min_length=1, max_length=200),
            "relation_type": Parameter("string", "Context -> Contact for directed types; symmetric types normalize endpoints. Defaults to RELATED_TO. Discover types, directions and endpoint rules with cerebro_context_types.",
                                       min_length=1, max_length=64),
        }, ("context_ref",), required_effects=frozenset({Effect.READ}),
    ))
    constraints = ("Directory types declare directed source and target constraints." if mcp
                   else "No entity-type pair restrictions in v1.")
    registry.register(Operation(
        "cerebro_context_types", "Discover registered Graph types and directions; both endpoints must be active in available modules in this workspace. " + constraints,
        "contacts", Effect.READ, _context_types,
    ))
