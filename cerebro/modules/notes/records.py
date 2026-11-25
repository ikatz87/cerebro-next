"""Decode authoritative note rows and build explicit retrieval views."""

from bisect import bisect_left
import json

from cerebro.module_sdk import ModuleError

from . import validation

PREVIEW_LENGTH = 240

SHORT_FIELDS = ("id", "title", "category", "pinned")
STANDARD_FIELDS = (*SHORT_FIELDS, "tags", "created_at", "updated_at", "deleted_at")


def record(row):
    result = dict(row)
    try:
        tags = json.loads(result["tags"])
        if not isinstance(tags, list) or any(not isinstance(tag, str) for tag in tags):
            raise ValueError("Expected a list of strings.")
    except (TypeError, ValueError, RecursionError) as exc:
        raise ModuleError("Stored Note tags are invalid.", "notes_database_error") from exc
    result["tags"] = tags
    result["pinned"] = bool(result["pinned"])
    return result


def get_record(db, identifier, *, include_deleted=False):
    row = db.execute("SELECT * FROM notes WHERE id=?", (identifier,)).fetchone()
    if row is None:
        raise ModuleError("Note was not found in this workspace.", "note_not_found")
    if row["deleted_at"] is not None and not include_deleted:
        raise ModuleError("Note is in Trash. Use --include-deleted or restore it.", "note_deleted")
    return record(row)


def validate_view(view):
    if view not in ("short", "standard", "full"):
        raise ModuleError("View must be short, standard, or full.", "invalid_arguments")


def _preview(content, term):
    start = 0
    if term is not None and len(content) > PREVIEW_LENGTH:
        position = validation.fold(content).find(term)
        if position >= PREVIEW_LENGTH // 2:
            # Locate the corresponding original text even when Unicode folding
            # expands characters or composes combining marks.
            original = position if content.isascii() else bisect_left(
                range(len(content) + 1), position, key=lambda end: len(validation.fold(content[:end])),
            )
            start = min(max(0, original - PREVIEW_LENGTH // 4), len(content) - PREVIEW_LENGTH)
    return content[start:start + PREVIEW_LENGTH], len(content) > PREVIEW_LENGTH


def view_record(note, view, term=None):
    if view == "short":
        return {field: note[field] for field in SHORT_FIELDS}
    if view == "standard":
        preview, truncated = _preview(note["content"], term)
        return {**{field: note[field] for field in STANDARD_FIELDS},
                "content_preview": preview, "content_truncated": truncated}
    return note
