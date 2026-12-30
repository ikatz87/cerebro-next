"""Compact Timeline operations shared by Native Tools and MCP."""

from functools import wraps

from cerebro.module_sdk import ModuleError
from cerebro.modules.timeline import queries, service, validation as v

from .operations import ArgumentError, Effect, Operation, Parameter

ID = Parameter("string", "Canonical entity UUIDv4 from a Timeline result.", min_length=36, max_length=36)
TEXT = Parameter("string", "Text value.", min_length=1, max_length=200)
DATE = Parameter("string", "Historical YYYY-MM-DD date or timezone-qualified ISO timestamp.", nullable=True, max_length=40)
BOUND = Parameter("string", "Inclusive UTC calendar date or exact zoned ISO instant. Future bounds are valid. "
                  "An upper date includes that entire UTC day.", nullable=True, max_length=40)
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


def _guided(registry, handler):
    """Preserve actionable Timeline validation without changing shared deletion guidance."""
    @wraps(handler)
    def invoke(root, **fields):
        try:
            data = handler(root, **fields)
        except ModuleError as exc:
            field = (exc.details or {}).get("field")
            if exc.code == "timeline_entity_changed" and handler is service.update:
                raise ArgumentError("expected_updated_at", "Read the latest updated_at with get and review the "
                                    "change. Moving or clearing a placement requires that revision.", code=exc.code) from exc
            if exc.code == "invalid_timeline_date" and field in {"occurred_from", "occurred_to"}:
                raise ArgumentError(field, str(exc), code=exc.code) from exc
            if exc.code == "timeline_output_budget":
                raise ArgumentError("output_budget", str(exc), code=exc.code) from exc
            if isinstance(exc, queries.ConnectionLimit):
                raise ArgumentError("entity_id", str(exc), code=exc.code) from exc
            raise
        for step in data.get("continuations", {}).values():
            target = registry.get(step["operation"])
            if target is None or target.effect is not Effect.READ or target.validate(step["arguments"]):
                raise RuntimeError("Timeline continuation does not match its registered read operation.")
        return data

    return invoke


def register_timeline(registry):
    def add(name, description, effect, handler, params, required=(), minimum=0):
        if name in {"events", "structure", "context", "overview", "update"}:
            handler = _guided(registry, handler)
        registry.register(Operation(f"cerebro_timeline_{name}", description, "timeline", effect,
                                    handler, params, required, minimum))

    add("create", "Create: timeline requires kind/title, forbids timeline_id/parent_id/branch_id/occurred_at. branch requires owning timeline_id; optional parent_id is a Branch UUID, forbids branch_id/occurred_at. event requires timeline_id and historical occurred_at; optional branch_id is a Branch UUID, forbids parent_id/status/start/end. Other domains retain ownership.",
        Effect.WRITE, _create, {"kind": Parameter("string", "Entity kind.", choices=v.KINDS),
                                     "timeline_id": ID, **FIELDS}, ("kind", "title"))
    add("get", "Read one Timeline entity including its description.", Effect.READ, service.get_entity,
        {"entity_id": ID, "include_deleted": Parameter("boolean", "Include Trash.")}, ("entity_id",))
    add("update", "Correct fields or move a Branch/Event inside its Timeline; identity is preserved.",
        Effect.WRITE, service.update, {"entity_id": ID, **FIELDS,
            "expected_updated_at": Parameter("string", "Current updated_at from get. Required for a change to "
                                             "parent_id or branch_id, including null. Optional for other edits.", max_length=40)},
        ("entity_id",), 2)
    add("lifecycle", "Soft delete or restore. Active children/events block deletion. Delete requires current updated_at; restore requires active ancestors.",
        Effect.WRITE, service.lifecycle, {"entity_id": ID,
            "action": Parameter("string", "Lifecycle action.", choices=("delete", "restore")),
            "expected_updated_at": Parameter("string", "Required current updated_at for deletion.", max_length=40)},
        ("entity_id", "action"))
    add("search", "Flat literal discovery with canonical references and full contextual paths. Defaults to listing Timelines.",
        Effect.READ, queries.list_entities, {**PAGING, "kind": Parameter("string", "Entity kind; default timeline.", choices=(*v.KINDS, "all")),
            "query": TEXT, "timeline_id": ID, "include_deleted": Parameter("boolean", "Include retained Trash.")})
    add("structure", "One flat hierarchy page. Optional branch_id restricts it to branches below that Branch. "
        "Follow continuations.branches.", Effect.READ, queries.structure,
        {"timeline_id": ID, "branch_id": ID, **PAGING}, ("timeline_id",))
    selection = {"entity_id": ID, "descendants": Parameter("boolean", "Include descendant branches and events, "
                 "default true. Use false for direct scope. An Event always selects itself."), **PAGING}
    add("events", "Retrieve historical events chronologically, retaining date-only precision.", Effect.READ,
        queries.events, {**selection, "occurred_from": BOUND, "occurred_to": BOUND,
                         "recent": Parameter("boolean", "Newest first; default false.")}, ("entity_id",))
    add("context", "Page explicit external Graph edges only with offset. The newest-first history preview repeats. "
        "Follow continuations.history through events and continuations.relationships through context. "
        "Maximum 100 sources and 100 edges per source.", Effect.READ, queries.context, selection, ("entity_id",))
    add("overview", "Structure, event counts, recent history and explicit connections. Check complete, "
        "incomplete_sections and continuations. Limited connections have unknown total.",
        Effect.READ, queries.overview, {key: value for key, value in selection.items() if key not in {"limit", "offset"}},
        ("entity_id",))
