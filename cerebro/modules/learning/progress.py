"""Declared progress and its append-only history in the Learning database."""

from uuid import uuid4

from cerebro.mutation import protect
from cerebro.module_sdk import ModuleError

from .concepts import read_concept_record
from .migrations import PROGRESS_ACTORS, PROGRESS_STATUSES, utc_now
from .service import installed_workspace
from .storage import transaction
from .validation import SQLITE_MAX_INTEGER, validate_page, validate_text


def _current(connection, concept_id):
    projection = connection.execute(
        "SELECT status, last_event_id, updated_at FROM concept_progress WHERE concept_id=?", (concept_id,),
    ).fetchone()
    latest = connection.execute(
        "SELECT to_status AS status, id AS last_event_id, recorded_at AS updated_at, sequence FROM progress_events "
        "WHERE concept_id=? ORDER BY sequence DESC LIMIT 1", (concept_id,),
    ).fetchone()
    if latest is None and projection is None:
        return {"concept_id": concept_id, "status": "not_started", "last_event_id": None, "updated_at": None}, 0
    if latest is None or projection is None or any(projection[key] != latest[key] for key in projection.keys()):
        raise ModuleError("Current progress does not match the latest event.", "inconsistent_progress")
    return {"concept_id": concept_id, **dict(projection)}, latest["sequence"]


@protect
def show_progress(root, concept_id):
    with installed_workspace(root) as canonical, transaction(canonical) as (connection, _):
        read_concept_record(connection, concept_id)
        current, _ = _current(connection, concept_id)
        return current


@protect
def set_progress(root, concept_id, status, *, actor_kind=None, actor_ref=None, reason=None):
    with installed_workspace(root) as canonical, transaction(canonical, write=True) as (connection, _):
        concept = read_concept_record(connection, concept_id)
        if concept["deleted_at"] is not None:
            raise ModuleError("Restore this concept before changing its progress.", "concept_deleted")
        current, sequence = _current(connection, concept_id)
        if status not in PROGRESS_STATUSES:
            raise ModuleError(f"Expected progress status: {', '.join(PROGRESS_STATUSES)}.", "invalid_progress_status")
        if actor_kind is not None and actor_kind not in PROGRESS_ACTORS:
            raise ModuleError("Expected actor kind user, ai or imported.", "invalid_actor_kind")
        if actor_ref is not None:
            actor_ref = validate_text(actor_ref, "actor reference", 1024, entity="actor_ref") or None
        if reason is not None:
            reason = validate_text(reason, "reason", 4000, entity="progress_reason", multiline=True) or None
        previous = current["status"]
        if previous == status:
            return {**current, "changed": False, "previous_status": previous}
        event_id, recorded_at = str(uuid4()), utc_now()
        connection.execute(
            "INSERT INTO progress_events "
            "(id, concept_id, sequence, from_status, to_status, recorded_at, actor_kind, actor_ref, reason) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (event_id, concept_id, sequence + 1, previous, status, recorded_at, actor_kind, actor_ref, reason),
        )
        connection.execute(
            "INSERT INTO concept_progress (concept_id, status, last_event_id, updated_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(concept_id) DO UPDATE SET status=excluded.status, "
            "last_event_id=excluded.last_event_id, updated_at=excluded.updated_at",
            (concept_id, status, event_id, recorded_at),
        )
        return {"concept_id": concept_id, "status": status, "last_event_id": event_id, "updated_at": recorded_at,
                "changed": True, "previous_status": previous}


@protect
def progress_history(root, concept_id, *, limit=50, before_sequence=None):
    validate_page(limit, 0)
    if before_sequence is not None and (type(before_sequence) is not int
                                        or not 1 <= before_sequence <= SQLITE_MAX_INTEGER):
        raise ModuleError("Expected a positive SQLite integer sequence.", "invalid_pagination")
    with installed_workspace(root) as canonical, transaction(canonical) as (connection, _):
        read_concept_record(connection, concept_id)
        _, latest_sequence = _current(connection, concept_id)
        upper_bound = latest_sequence if before_sequence is None else min(latest_sequence, before_sequence - 1)
        rows = connection.execute(
            "SELECT * FROM progress_events WHERE concept_id=? AND sequence<=? ORDER BY sequence DESC LIMIT ?",
            (concept_id, upper_bound, limit + 1),
        ).fetchall()
    return {"concept_id": concept_id, "items": [{**dict(row), "authenticated": False} for row in rows[:limit]],
            "limit": limit, "next_before_sequence": rows[limit - 1]["sequence"] if len(rows) > limit else None}
