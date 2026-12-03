"""Explicit Notes operations backed by the existing domain services."""

from cerebro.modules.notes import queries, service, validation

from .references import entity_references
from .operations import ArgumentError, Effect, Operation, OperationRegistry, Parameter


def _text(description, limit, *, nullable=False):
    return Parameter("string", description, nullable=nullable, min_length=1, max_length=limit)


_NOTE_ID = Parameter("string", "Note UUIDv4 returned by create or search.", min_length=1)
_NOTE_FIELDS = {
    "title": _text("Note title.", validation.TITLE_LIMIT),
    "content": _text("Full note text. Line breaks are preserved.", validation.CONTENT_LIMIT),
    "category": _text("Category, or null to clear it.", validation.CATEGORY_LIMIT, nullable=True),
    "tags": Parameter("array", "Replace tags with this list. Null or an empty list clears tags.", nullable=True,
                      items=_text("Tag without commas.", validation.TAG_LIMIT), max_items=validation.MAX_TAGS),
    "pinned": Parameter("boolean", "Whether the note is pinned."),
}


def _search(root, **arguments):
    return queries.list_notes(root, view="standard", require_filter=True, **arguments)


def _update_mcp(root, note_id, append=None, **fields):
    if append is not None:
        if fields:
            raise ArgumentError("append", "Use append alone; omit replacement fields.")
        return service.append_note(root, note_id, content=append)
    return service.update_note(root, note_id, **fields)


def _lifecycle(root, note_id, action, expected_updated_at=None):
    if action == "restore":
        if expected_updated_at is not None:
            raise ArgumentError("expected_updated_at", "Allowed only for delete; omit for restore.")
        return service.restore_note(root, note_id)
    return service.delete_note(root, note_id, expected_updated_at=expected_updated_at)



def register_notes(registry: OperationRegistry, *, mcp=False):
    registry.register(Operation(
        "cerebro_notes_create", "Create a note and return its ID and preview.", "notes", Effect.WRITE,
        entity_references(service.create_note, "notes", "note"), _NOTE_FIELDS, ("title", "content"),
    ))
    registry.register(Operation(
        "cerebro_notes_get", "Get the full text and metadata of a visible note by ID.", "notes", Effect.READ,
        entity_references(queries.get_note, "notes", "note"), {"note_id": _NOTE_ID}, ("note_id",),
    ))
    registry.register(Operation(
        "cerebro_notes_search", "Find visible notes by case-insensitive literal text. Returns ranked previews." if not mcp else "Search visible notes; omit query for an unfiltered bounded page with pagination metadata.",
        "notes", Effect.READ, entity_references((lambda root, **args: queries.list_notes(root, view="standard", **args)) if mcp else _search, "notes", "note"), {
            "query": _text("Literal text in title, content, category, or tags.", validation.QUERY_LIMIT),
            "limit": Parameter("integer", f"Page size. Defaults to {queries.DEFAULT_LIMIT}.",
                               minimum=1, maximum=queries.MAX_LIMIT),
            "offset": Parameter("integer", "Page offset. Defaults to 0.", minimum=0, maximum=queries.MAX_OFFSET),
        }, () if mcp else ("query",),
    ))
    registry.register(Operation(
        "cerebro_notes_update", "Update selected fields of a visible note. Omitted fields are preserved." if not mcp else "Update supplied note fields, or use append alone for atomic text append. Never emulate append by reading and replacing content.",
        "notes", Effect.WRITE, entity_references(_update_mcp if mcp else service.update_note, "notes", "note"), {"note_id": _NOTE_ID, **_NOTE_FIELDS, **({"append": _NOTE_FIELDS["content"]} if mcp else {})}, ("note_id",),
        min_properties=2,
    ))

    if mcp:
        registry.register(Operation("cerebro_notes_lifecycle", "Soft delete or restore a note; preserves identity and data. Use current updated_at to guard deletion.",
            "notes", Effect.WRITE, entity_references(_lifecycle, "notes", "note"), {
                "note_id": _NOTE_ID, "action": Parameter("string", "Lifecycle action.", choices=("delete", "restore")),
                "expected_updated_at": Parameter("string", "Optional current revision timestamp for deletion.", min_length=1)}, ("note_id", "action")))
