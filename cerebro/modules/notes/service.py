"""Apply authoritative note changes and deliver committed Graph revisions."""

from contextlib import contextmanager
import json
from uuid import uuid4

from cerebro.mutation import protect
from cerebro.module_sdk import Graph, ModuleError, workspace

from . import validation
from .records import get_record, view_record
from .storage import database, graph_available


EDITABLE_FIELDS = {
    "title": validation.title,
    "content": validation.content,
    "category": validation.category,
    "tags": validation.tags,
    "pinned": validation.pinned,
}


def _encode_tags(fields):
    if "tags" in fields:
        fields["tags"] = json.dumps(fields["tags"], ensure_ascii=False, separators=(",", ":"))
    return fields


@contextmanager
def _write(root, identifier):
    with workspace(root) as canonical:
        result = {}
        with database(canonical, write=True) as db:
            yield db, result
            pending = db.execute("SELECT 1 FROM graph_outbox WHERE entity_uid=?", (identifier,)).fetchone()
        if pending:
            try:
                if not graph_available(canonical):
                    raise ModuleError("Graph storage is absent.", "graph_not_initialized")
                Graph(canonical).sync("notes")
            except Exception as exc:
                raise ModuleError(
                    "The note record committed. Graph synchronization is pending. Run cerebro graph sync. "
                    "If Graph storage is missing, recover the existing Graph before syncing. "
                    "Verify the note before retrying any write.",
                    "graph_sync_pending", details={"id": identifier, "committed": True, "note": result},
                ) from exc


@protect
def create_note(root, *, title, content, category=None, tags=None, pinned=False):
    identifier = str(uuid4())
    fields = _encode_tags({
        "id": identifier, "title": validation.title(title), "content": validation.content(content),
        "category": validation.category(category), "tags": validation.tags(tags), "pinned": validation.pinned(pinned),
    })
    with _write(root, identifier) as (db, result):
        db.execute(
            "INSERT INTO notes (id, title, content, category, tags, pinned, created_at, updated_at) "
            "VALUES (:id, :title, :content, :category, :tags, :pinned, :stamp, :stamp)",
            {**fields, "stamp": validation.timestamp()},
        )
        result.update(view_record(get_record(db, identifier), "standard"))
    return result


def _save(db, result, current, changes):
    effective = {field: value for field, value in changes.items() if current[field] != value}
    if not effective:
        result.update(view_record(current, "standard"), changed=False)
        return
    effective.setdefault("updated_at", validation.timestamp(current["updated_at"]))
    assignments = ", ".join(f"{field}=:{field}" for field in effective)
    db.execute(f"UPDATE notes SET {assignments} WHERE id=:id", {**_encode_tags(effective.copy()), "id": current["id"]})
    result.update(view_record({**current, **effective}, "standard"), changed=True)


@protect
def update_note(root, note_id, **changes):
    if not changes or not changes.keys() <= EDITABLE_FIELDS.keys():
        raise ModuleError("Provide one or more supported note fields to update.", "invalid_arguments")
    validated = {field: EDITABLE_FIELDS[field](value) for field, value in changes.items()}
    identifier = validation.note_id(note_id)
    with _write(root, identifier) as (db, result):
        _save(db, result, get_record(db, identifier), validated)
    return result


@protect
def append_note(root, note_id, *, content):
    addition = validation.content(content)
    identifier = validation.note_id(note_id)
    with _write(root, identifier) as (db, result):
        current = get_record(db, identifier)
        combined = validation.content(current["content"] + "\n\n" + addition)
        _save(db, result, current, {"content": combined})
    return result


@protect
def delete_note(root, note_id, *, expected_updated_at=None):
    identifier = validation.note_id(note_id)
    with _write(root, identifier) as (db, result):
        current = get_record(db, identifier, include_deleted=True)
        changes = {}
        if current["deleted_at"] is None:
            if expected_updated_at is not None and current["updated_at"] != expected_updated_at:
                raise ModuleError("Note changed during confirmation. Review it and retry.", "note_changed")
            stamp = validation.timestamp(current["updated_at"])
            changes = {"deleted_at": stamp, "updated_at": stamp}
        _save(db, result, current, changes)
    return result


@protect
def restore_note(root, note_id):
    identifier = validation.note_id(note_id)
    with _write(root, identifier) as (db, result):
        _save(db, result, get_record(db, identifier, include_deleted=True), {"deleted_at": None})
    return result
