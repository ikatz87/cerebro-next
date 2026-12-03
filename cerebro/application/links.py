"""MCP-only Links workflows; URLs are stored data and are never fetched."""

from cerebro.module_sdk import ModuleError
from cerebro.modules.links import observations, service
from .operations import ArgumentError, Effect, Operation, Parameter
from .references import entity_references


def text(description, nullable=False):
    return Parameter("string", description, nullable=nullable, max_length=16384)


def choice(description, *values):
    return Parameter("string", description, choices=values)


PAGE = {
    "limit": Parameter("integer", "Page size; defaults 50.", minimum=1, maximum=100),
    "offset": Parameter("integer", "Page offset; defaults 0.", minimum=0, maximum=100000),
}
LINK_FIELDS = {
    "url": text("HTTP(S) URL; required for create; never fetched."),
    "title": text("Title; required for create."),
    "description": text("Description; null clears it.", True),
    "category": text("Category; null clears it.", True),
    "tags": Parameter("array", "Tags; empty list clears them.", items=text("Tag."), max_items=100),
}
OBSERVATION_FIELDS = {
    "content": text("Observation text, up to 16 KiB UTF-8; required for create."),
    "observed_at": text("ISO-8601 timestamp with explicit offset or Z; create defaults now."),
}


def required(fields, *names):
    for name in names:
        if fields.get(name) is None:
            raise ArgumentError(name, "Required for the selected action.")


def only(fields, allowed):
    if unexpected := fields.keys() - set(allowed):
        name = min(unexpected)
        raise ArgumentError(name, "Forbidden for the selected action; omit it.")


def page(items, limit, offset):
    records = items[offset:offset + limit]
    return {"items": records, "matching_count": len(items), "returned_count": len(records), "limit": limit,
            "offset": offset, "next_offset": offset + len(records) if offset + len(records) < len(items) else None}


def query(root, *, action="list", **fields):
    if action == "get":
        only(fields, ("link_id", "include_deleted"))
        required(fields, "link_id")
        return service.get_link(root, **fields)
    only(fields, (*LINK_FIELDS, "status", "limit", "offset"))
    limit, offset = fields.pop("limit", 50), fields.pop("offset", 0)
    return page(service.list_links(root, **fields), limit, offset)


def save(root, *, action, **fields):
    if action == "create":
        only(fields, LINK_FIELDS)
        required(fields, "url", "title")
        return service.create_link(root, **fields)
    required(fields, "link_id")
    if len(fields) == 1:
        raise ModuleError("Supply at least one field to update.", "invalid_arguments")
    return service.update_link(root, **fields)


def lifecycle(root, *, action, link_id, expected_updated_at=None):
    if action == "delete":
        return service.delete_link(root, link_id, expected_updated_at=expected_updated_at)
    if expected_updated_at is not None:
        raise ArgumentError("expected_updated_at", "Allowed only for delete; omit for restore.")
    return service.restore_link(root, link_id)


def observation_query(root, *, action="list", **fields):
    if action == "get":
        only(fields, ("observation_id", "include_deleted"))
        required(fields, "observation_id")
        return observations.get_observation(root, **fields)
    only(fields, ("link_id", "text", "limit", "offset"))
    limit, offset = fields.pop("limit", 50), fields.pop("offset", 0)
    return page(observations.list_observations(root, **fields), limit, offset)


def observation_save(root, *, action, **fields):
    if action == "create":
        only(fields, ("link_id", *OBSERVATION_FIELDS))
        required(fields, "link_id", "content")
        return observations.create_observation(root, **fields)
    only(fields, ("observation_id", *OBSERVATION_FIELDS))
    required(fields, "observation_id")
    if len(fields) == 1:
        raise ModuleError("Supply content or observed_at to update.", "invalid_arguments")
    return observations.update_observation(root, **fields)


def observation_lifecycle(root, *, action, observation_id, expected_updated_at=None):
    if action == "delete":
        return observations.delete_observation(root, observation_id, expected_updated_at=expected_updated_at)
    if expected_updated_at is not None:
        raise ArgumentError("expected_updated_at", "Allowed only for delete; omit for restore.")
    return observations.restore_observation(root, observation_id)


def register_links(registry):
    def add(name, description, effect, handler, fields, required=(), graph=False):
        registry.register(Operation(f"cerebro_links_{name}", description, "links", effect,
            entity_references(handler, "links", "link") if graph else handler, fields, required))
    add("query", "Get a saved Link by UUID or list/search Links without a query. Stable bounded pagination. Stored URLs are never fetched.", Effect.READ, query,
        {"action": choice("Defaults list. Get requires link_id and accepts only include_deleted.", "get", "list"),
         "link_id": text("Link UUID; required for get."), "include_deleted": Parameter("boolean", "Include Trash in get."),
         **LINK_FIELDS, "status": choice("List status; defaults active.", "active", "soft_deleted", "all"), **PAGE}, graph=True)
    add("save", "Create or update a saved Link. Create requires url and title; update requires link_id plus changed fields. No network access.", Effect.WRITE, save,
        {"action": choice("Create or update.", "create", "update"), "link_id": text("Link UUID; update only."), **LINK_FIELDS}, ("action",), True)
    add("lifecycle", "Soft-delete or restore a Link while preserving its data, observations and Graph identity.", Effect.WRITE, lifecycle,
        {"action": choice("Lifecycle action.", "delete", "restore"), "link_id": text("Link UUID."),
         "expected_updated_at": text("Delete only: exact updated_at concurrency guard.")}, ("action", "link_id"), True)
    add("observations", "Get a Link observation or list/search active observations of active Links. Observations are source records, not Graph nodes. Stable bounded pages.", Effect.READ, observation_query,
        {"action": choice("Defaults list. Get requires observation_id and accepts only include_deleted.", "get", "list"),
         "observation_id": text("Observation UUID; get only."), "include_deleted": Parameter("boolean", "Include Trash in get."),
         "link_id": text("Optional owning Link UUID filter; list only."), "text": text("Literal observation content filter; list only."), **PAGE})
    add("observation_save", "Create or update a Link observation. Create requires link_id and content; update requires observation_id and content or observed_at.", Effect.WRITE, observation_save,
        {"action": choice("Create or update.", "create", "update"), "link_id": text("Owning active Link UUID; create only."),
         "observation_id": text("Observation UUID; update only."), **OBSERVATION_FIELDS}, ("action",))
    add("observation_lifecycle", "Soft-delete or restore a Link observation; preserve its source identity and owning Link.", Effect.WRITE, observation_lifecycle,
        {"action": choice("Lifecycle action.", "delete", "restore"), "observation_id": text("Observation UUID."),
         "expected_updated_at": text("Delete only: exact updated_at concurrency guard.")}, ("action", "observation_id"))
