"""Typed Place operations for the MCP registry."""

from cerebro.modules.places import service
from .operations import Effect, Operation, Parameter


def register_places(registry):
    text = Parameter("string", "Nonempty text.", min_length=1)
    optional = Parameter("string", "Nonempty text or null to clear.", min_length=1, nullable=True)
    key = Parameter("string", "Canonical Place UUID from search or create.", min_length=1)
    fields = {"name": text, **dict.fromkeys(("address", "city", "description", "notes"), optional),
              "latitude": Parameter("number", "Supply together with longitude.", nullable=True, minimum=-90, maximum=90),
              "longitude": Parameter("number", "Supply together with latitude.", nullable=True, minimum=-180, maximum=180)}

    def add(name, effect, description, handler, params, required=()):
        registry.register(Operation("cerebro_places_" + name, description, "places", effect, handler, params, required))

    add("create", Effect.WRITE, "Create an independent physical Place with a new UUID.",
        service.create_place, fields, ("name",))
    add("get", Effect.READ, "Get one Place by confirmed ID.", lambda root, place_id, **kw: service.get_place(root, place_id, **kw),
        {"place_id": key, "include_deleted": Parameter("boolean", "Include Trash.")}, ("place_id",))
    add("update", Effect.WRITE, "Update supplied fields and preserve identity.",
        lambda root, place_id, **kw: service.update_place(root, place_id, **kw), {"place_id": key, **fields}, ("place_id",))
    add("search", Effect.READ, "Search names, cities and addresses. Page through all matches.", service.list_places,
        {**dict.fromkeys(("query", "name", "city", "address"), text),
         "limit": Parameter("integer", "Page size.", minimum=1, maximum=500),
         "offset": Parameter("integer", "Number of prior matches.", minimum=0),
         "include_deleted": Parameter("boolean", "Include Trash.")})
    add("lifecycle", Effect.WRITE, "Move a Place to Trash or restore its original UUID.",
        lambda root, place_id, action, **kw: service.set_deleted(root, place_id, deleted=action == "delete", **kw),
        {"place_id": key, "action": Parameter("string", "Lifecycle action.", choices=("delete", "restore")),
         "expected_updated_at": text}, ("place_id", "action"))
