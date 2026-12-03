"""Compact Timeline operations shared by Native Tools and MCP."""

from cerebro.modules.timeline import queries, service, validation as v

from .operations import ArgumentError, Effect, Operation, Parameter

ID = Parameter("string", "Canonical entity UUIDv4 from a Timeline result.", min_length=36, max_length=36)
TEXT = Parameter("string", "Text value.", min_length=1, max_length=200)
DATE = Parameter("string", "Historical YYYY-MM-DD date or timezone-qualified ISO timestamp.", nullable=True, max_length=40)
PAGING = {"limit": Parameter("integer", "Page size; default 50 (structure 500).", minimum=1, maximum=500),
          "offset": Parameter("integer", "Page offset; default 0.", minimum=0, maximum=1000000),
          "output_budget": Parameter("integer", "UTF-8 compact JSON data budget; default 16384 bytes.", minimum=2048, maximum=262144)}
FIELDS = {"title": TEXT, "description": Parameter("string", "Description; null clears.", nullable=True, max_length=10000),
          "status": Parameter("string", "Timeline-only lifecycle status.", choices=v.STATUSES),
          "started_at": DATE, "ended_at": DATE, "occurred_at": DATE,
          "parent_id": Parameter("string", "Parent Branch UUID; null means Timeline root.", nullable=True, max_length=36),
          "branch_id": Parameter("string", "Event Branch UUID; null attaches directly to Timeline.", nullable=True, max_length=36)}


def _create(root, **fields):
    if fields.get("kind") in {"branch", "event"} and "status" in fields:
        raise ArgumentError("status", "Only Timeline accepts status; omit it for Branch/Event.")
    return service.create(root, **fields)


def register_timeline(registry):
    def add(name, description, effect, handler, params, required=(), minimum=0):
        registry.register(Operation(f"cerebro_timeline_{name}", description, "timeline", effect,
                                    handler, params, required, minimum))

    add("create", "Create: timeline requires kind/title, forbids timeline_id/parent_id/branch_id/occurred_at. branch requires owning timeline_id; optional parent_id is a Branch UUID, forbids branch_id/occurred_at. event requires timeline_id and historical occurred_at; optional branch_id is a Branch UUID, forbids parent_id/status/start/end. Other domains retain ownership.",
        Effect.WRITE, _create, {"kind": Parameter("string", "Entity kind.", choices=v.KINDS),
                                     "timeline_id": ID, **FIELDS}, ("kind", "title"))
    add("get", "Read one Timeline entity including its description.", Effect.READ, service.get_entity,
        {"entity_id": ID, "include_deleted": Parameter("boolean", "Include Trash.")}, ("entity_id",))
    add("update", "Correct fields or move a Branch/Event inside its Timeline; identity is preserved.",
        Effect.WRITE, service.update, {"entity_id": ID, **FIELDS,
            "expected_updated_at": Parameter("string", "Optional optimistic concurrency timestamp.", max_length=40)},
        ("entity_id",), 2)
    add("lifecycle", "Soft delete or restore. Active children/events block deletion. Delete requires current updated_at; restore requires active ancestors.",
        Effect.WRITE, service.lifecycle, {"entity_id": ID,
            "action": Parameter("string", "Lifecycle action.", choices=("delete", "restore")),
            "expected_updated_at": Parameter("string", "Required current updated_at for deletion.", max_length=40)},
        ("entity_id", "action"))
    add("search", "Flat literal discovery with canonical references and full contextual paths. Defaults to listing Timelines.",
        Effect.READ, queries.list_entities, {**PAGING, "kind": Parameter("string", "Entity kind; default timeline.", choices=(*v.KINDS, "all")),
            "query": TEXT, "timeline_id": ID, "include_deleted": Parameter("boolean", "Include retained Trash.")})
    add("structure", "One flat parent-reference hierarchy page. Always inspect truncated and next_offset.", Effect.READ,
        queries.structure, {"timeline_id": ID, **PAGING}, ("timeline_id",))
    selection = {"entity_id": ID, "descendants": Parameter("boolean", "Include descendant branches/events; default false."), **PAGING}
    add("events", "Retrieve historical events chronologically, retaining date-only precision.", Effect.READ,
        queries.events, {**selection, "occurred_from": DATE, "occurred_to": DATE,
                         "recent": Parameter("boolean", "Newest first; default false.")}, ("entity_id",))
    add("context", "Explicit external Graph edges with direct/descendant provenance and compact authorized summaries. No neighborhood recursion. Max 100 sources and 100 edges/source; larger scopes return a limit error.",
        Effect.READ, queries.context, selection, ("entity_id",))
    add("overview", "Compact structure, event counts, recent history and explicit connected entity summaries in one call. Section pagination is independent.",
        Effect.READ, queries.overview, {key: value for key, value in selection.items() if key not in {"limit", "offset"}},
        ("entity_id",))
