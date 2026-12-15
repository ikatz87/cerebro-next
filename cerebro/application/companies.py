"""Native Companies operations using public domain and Graph services."""

from cerebro.core.graph.relationships import list_types
from cerebro.module_sdk import Graph
from cerebro.modules.companies import service

from .references import entity_references
from .operations import ArgumentError, Effect, Operation, Parameter


_ID = Parameter("string", "Company UUID, never a company name.", min_length=1)
_TEXT = Parameter("string", "Text value.", min_length=1)
_FIELDS = {key: Parameter("string", "Text; null clears optional fields.", nullable=key != "name", min_length=1)
           for key in ("name", "organization_type", "website", "address", "working_hours", "description", "notes")}
_FIELDS.update({key: Parameter("array", "Replace all values; empty list clears.", items=_TEXT, nullable=True)
                for key in ("roles", "phones", "emails")})


def _search(root, limit=50, **filters):
    return [{key: item[key] for key in ("id", "name", "organization_type", "roles", "updated_at", "deleted_at")}
            for item in service.list_companies(root, limit=limit, **filters)]


def _get(root, company_id, include_deleted=False):
    return service.get_company(root, company_id, include_deleted=include_deleted)


def _update(root, company_id, **fields):
    return service.update_company(root, company_id, **fields)


def _lifecycle(root, company_id, action, expected_updated_at=None):
    if action == "restore":
        return service.restore_company(root, company_id)
    if expected_updated_at is None:
        raise ArgumentError("expected_updated_at", "Supply current updated_at from get before deleting.", code="company_changed")
    return service.delete_company(root, company_id, expected_updated_at=expected_updated_at)


def _relationships(root, company_id, target=None, relation_type=None, include_inactive=False, detail="relationships"):
    record = service.get_company(root, company_id, include_deleted=include_inactive)
    reference = f"companies:company:{record['id']}"
    if detail == "types":
        types = list_types(root)
        constraint = "Any active Graph entity in an available module in this workspace; canonical entity_ref or node UID."
        constraint += (" Check each registered type for endpoint constraints." if any("source_constraint" in t for t in types)
                       else " No per-type entity restrictions.")
        return {"source_ref": reference,
                "source_constraint": "This company; active for creation.",
                "target_constraint": constraint,
                "direction": "Directed types: company source -> target. Symmetric types: either endpoint order; Graph normalizes storage.",
                "types": [{key: item[key] for key in ("name", "symmetric", "directed", "description",
                                                     "source_constraint", "target_constraint") if key in item}
                          for item in types]}
    if target is not None:
        return Graph(root).relate(reference, target, relation_type)
    return Graph(root).relations(node=reference, include_inactive=include_inactive)


def _relate(root, company_id, target, relation_type):
    return _relationships(root, company_id, target=target, relation_type=relation_type)


def register_companies(registry, *, mcp=False):
    def add(name, description, effect, handler, parameters, required=(), minimum=0):
        if name in {"create", "get", "search", "update", "lifecycle"}:
            handler = entity_references(handler, "companies", "company")
        registry.register(Operation(f"cerebro_companies_{name}", description, "companies", effect,
                                    handler, parameters, required, minimum))

    add("search", "Find companies using combined literal filters; shared names remain separate candidates.",
        Effect.READ, _search, {**{key: _TEXT for key in
            ("name", "organization_type", "phone", "email", "website", "address")},
            "roles": _FIELDS["roles"],
            "status": Parameter("string", "Lifecycle filter; defaults to active.", choices=("active", "soft_deleted", "all")),
            "limit": Parameter("integer", "Maximum results; defaults to 50.", minimum=1, maximum=1000)})
    add("get", "Read full company details by UUID.", Effect.READ, _get,
        {"company_id": _ID, "include_deleted": Parameter("boolean", "Include Trash.")}, ("company_id",))
    add("create", "Create a company with a new UUID. Names need not be unique.", Effect.WRITE,
        service.create_company, _FIELDS, ("name",))
    add("update", "Update supplied company fields by UUID; omitted fields stay unchanged.", Effect.WRITE, _update,
        {"company_id": _ID, **_FIELDS}, ("company_id",), 2)
    add("lifecycle", "Move to Trash or restore. Delete requires updated_at from get; never permanently deletes.",
        Effect.WRITE, _lifecycle, {"company_id": _ID, "expected_updated_at": _TEXT,
            "action": Parameter("string", "Lifecycle action.", choices=("delete", "restore"))}, ("company_id", "action"))
    add("relationships", "List company Graph relationships, or discover registered types and endpoint constraints with detail=types.", Effect.READ, _relationships,
        {"company_id": _ID, "include_inactive": Parameter("boolean", "Include inactive Graph relationships."),
         "detail": Parameter("string", "Defaults to relationships; types discovers workspace-registered names, symmetry and endpoint constraints.", choices=("relationships", "types"))},
        ("company_id",))
    help_text = ("Use cerebro_companies_branch_link for branch metadata and identity." if mcp else
                 "No built-in employment type.")
    add("relate", "Create Graph link: this active company -> active target in this workspace. Directed types preserve this direction; symmetric types normalize order. Discover types via cerebro_companies_relationships detail=types. " + help_text,
        Effect.WRITE, _relate, {"company_id": _ID, "target": Parameter("string", "Reuse returned entity_ref (for example contacts:contact:1) or Graph node UID; never construct contact:1. Any active Graph entity in an available workspace module.", min_length=1),
            "relation_type": Parameter("string", "Exact registered uppercase name matching [A-Z][A-Z0-9_]{0,63}. Dynamic registry: discover via cerebro_companies_relationships detail=types. Do not guess employment labels.", min_length=1, max_length=64)},
        ("company_id", "target", "relation_type"))
