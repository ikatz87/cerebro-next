"""Explicit Notes operations backed by the existing domain services."""

from cerebro.modules.notes import queries, service, validation

from .references import entity_references
from .operations import Effect, Operation, OperationRegistry, Parameter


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


def register_notes(registry: OperationRegistry):
    registry.register(Operation(
        "cerebro_notes_create", "Create a note and return its ID and preview.", "notes", Effect.WRITE,
        entity_references(service.create_note, "notes", "note"), _NOTE_FIELDS, ("title", "content"),
    ))
    registry.register(Operation(
        "cerebro_notes_get", "Get the full text and metadata of a visible note by ID.", "notes", Effect.READ,
        entity_references(queries.get_note, "notes", "note"), {"note_id": _NOTE_ID}, ("note_id",),
    ))
    registry.register(Operation(
        "cerebro_notes_search", "Find visible notes by case-insensitive literal text. Returns ranked previews.",
        "notes", Effect.READ, entity_references(_search, "notes", "note"), {
            "query": _text("Literal text in title, content, category, or tags.", validation.QUERY_LIMIT),
            "limit": Parameter("integer", f"Page size. Defaults to {queries.DEFAULT_LIMIT}.",
                               minimum=1, maximum=queries.MAX_LIMIT),
            "offset": Parameter("integer", "Page offset. Defaults to 0.", minimum=0, maximum=queries.MAX_OFFSET),
        }, ("query",),
    ))
    registry.register(Operation(
        "cerebro_notes_update", "Update selected fields of a visible note. Omitted fields are preserved.",
        "notes", Effect.WRITE, entity_references(service.update_note, "notes", "note"), {"note_id": _NOTE_ID, **_NOTE_FIELDS}, ("note_id",),
        min_properties=2,
    ))
