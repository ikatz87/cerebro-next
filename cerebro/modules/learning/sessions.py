"""Completed learning activities and their local concept memberships."""

from datetime import datetime, timezone
import re
from uuid import UUID, uuid4

from cerebro.module_sdk import ModuleError

from .concepts import read_concept_record
from .migrations import PROGRESS_ACTORS, utc_now
from .service import installed_workspace
from .storage import transaction
from .validation import SQLITE_MAX_INTEGER, page, validate_page, validate_text


KEEP_DURATION = object()
ACTIVITY_TIMESTAMP = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]{1,6})?)?"
    r"(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)
SESSION_LIST_FIELDS = "s.id, s.title, s.activity_at, s.duration_minutes, s.created_at, s.updated_at"


def _title(value):
    value = validate_text(value, "title", 200, entity="session")
    if not value:
        raise ModuleError("Session title cannot be empty.", "invalid_session")
    return value


def _activity_at(value):
    try:
        if not isinstance(value, str) or not ACTIVITY_TIMESTAMP.fullmatch(value):
            raise ValueError("Expected an ISO timestamp with an explicit offset")
        return datetime.fromisoformat(value).astimezone(timezone.utc).isoformat(timespec="microseconds")
    except (ValueError, OverflowError) as exc:
        raise ModuleError("Expected an ISO activity timestamp with an explicit timezone.", "invalid_activity_at") from exc


def _duration(value):
    if value is not None and (type(value) is not int or not 1 <= value <= SQLITE_MAX_INTEGER):
        raise ModuleError("Duration must be a positive integer in minutes.", "invalid_duration_minutes")
    return value


def _optional_text(value, field):
    if value is None:
        return None
    return validate_text(value, field, 4000, entity="session", multiline=True) or None


def _read(connection, session_id):
    try:
        identifier = UUID(session_id)
        if identifier.version != 4 or str(identifier) != session_id:
            raise ValueError("Expected a canonical UUID4")
    except (ValueError, AttributeError, TypeError) as exc:
        raise ModuleError("Expected a canonical session UUID.", "invalid_session_id") from exc
    row = connection.execute("SELECT * FROM learning_sessions WHERE id=?", (session_id,)).fetchone()
    if row is None:
        raise ModuleError("Learning session was not found.", "session_not_found")
    return dict(row)


def _require_active(session):
    if session["deleted_at"] is not None:
        raise ModuleError("The Learning session is in Trash.", "session_deleted")


def create_session(root, title, activity_at, *, duration_minutes=None, description=None, notes=None,
                   actor_kind=None, actor_ref=None):
    title, activity_at, duration_minutes = _title(title), _activity_at(activity_at), _duration(duration_minutes)
    description, notes = _optional_text(description, "description"), _optional_text(notes, "notes")
    if actor_kind is not None and actor_kind not in PROGRESS_ACTORS:
        raise ModuleError("Expected actor kind user, ai or imported.", "invalid_actor_kind")
    if actor_ref is not None:
        actor_ref = validate_text(actor_ref, "actor reference", 1024, entity="actor_ref") or None
    with installed_workspace(root) as canonical, transaction(canonical, write=True) as (connection, _):
        session_id, now = str(uuid4()), utc_now()
        connection.execute(
            "INSERT INTO learning_sessions (id, title, activity_at, duration_minutes, description, notes, "
            "actor_kind, actor_ref, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (session_id, title, activity_at, duration_minutes, description, notes, actor_kind, actor_ref, now, now),
        )
        return _read(connection, session_id)


def update_session(root, session_id, *, title=None, activity_at=None, duration_minutes=KEEP_DURATION,
                   description=None, notes=None):
    changes = {}
    if title is not None:
        changes["title"] = _title(title)
    if activity_at is not None:
        changes["activity_at"] = _activity_at(activity_at)
    if duration_minutes is not KEEP_DURATION:
        changes["duration_minutes"] = _duration(duration_minutes)
    if description is not None:
        changes["description"] = _optional_text(description, "description")
    if notes is not None:
        changes["notes"] = _optional_text(notes, "notes")
    with installed_workspace(root) as canonical, transaction(canonical, write=True) as (connection, _):
        session = _read(connection, session_id)
        _require_active(session)
        if any(session[field] != value for field, value in changes.items()):
            assignments = ", ".join(f"{field}=?" for field in changes)
            connection.execute(f"UPDATE learning_sessions SET {assignments}, updated_at=? WHERE id=?",
                               (*changes.values(), utc_now(), session_id))
            session = _read(connection, session_id)
        return session


def set_session_deleted(root, session_id, *, deleted):
    with installed_workspace(root) as canonical, transaction(canonical, write=True) as (connection, _):
        session = _read(connection, session_id)
        changed = deleted != (session["deleted_at"] is not None)
        if changed:
            now = utc_now()
            connection.execute("UPDATE learning_sessions SET deleted_at=?, updated_at=? WHERE id=?",
                               (now if deleted else None, now, session_id))
            session = _read(connection, session_id)
        return {**session, "changed": changed}


def list_sessions(root, *, concept_id=None, limit=50, offset=0):
    validate_page(limit, offset)
    with installed_workspace(root) as canonical, transaction(canonical) as (connection, _):
        source, membership_filter, parameters = "learning_sessions s", "", ()
        if concept_id is not None:
            if read_concept_record(connection, concept_id)["deleted_at"] is not None:
                return page([], limit, offset)
            source = "session_concepts m JOIN learning_sessions s ON s.id=m.session_id"
            membership_filter = "AND m.concept_id=? AND m.deleted_at IS NULL"
            parameters = (concept_id,)
        rows = connection.execute(
            f"SELECT {SESSION_LIST_FIELDS} FROM {source} WHERE s.deleted_at IS NULL {membership_filter} "
            "ORDER BY s.activity_at DESC, s.id LIMIT ? OFFSET ?",
            (*parameters, limit + 1, offset),
        ).fetchall()
        return page([dict(row) for row in rows], limit, offset)


def _concept_rows(connection, session_id, fields, limit, offset):
    return connection.execute(
        f"SELECT {fields} FROM session_concepts m JOIN concepts c ON c.id=m.concept_id "
        "WHERE m.session_id=? AND m.deleted_at IS NULL AND c.deleted_at IS NULL "
        "ORDER BY m.concept_id LIMIT ? OFFSET ?",
        (session_id, limit + 1, offset),
    ).fetchall()


def show_session(root, session_id):
    with installed_workspace(root) as canonical, transaction(canonical) as (connection, _):
        session = _read(connection, session_id)
        links = page([row[0] for row in _concept_rows(connection, session_id, "c.id", 50, 0)], 50, 0)
        return {**session, "concept_ids": links["items"], "next_concept_offset": links["next_offset"]}


def list_session_concepts(root, session_id, *, limit=50, offset=0):
    validate_page(limit, offset)
    with installed_workspace(root) as canonical, transaction(canonical) as (connection, _):
        _read(connection, session_id)
        rows = _concept_rows(connection, session_id, "c.id, c.name, c.namespace", limit, offset)
        return page([dict(row) for row in rows], limit, offset)


def change_membership(root, session_id, concept_id, *, add):
    with installed_workspace(root) as canonical, transaction(canonical, write=True) as (connection, _):
        session = _read(connection, session_id)
        if add:
            _require_active(session)
        concept = read_concept_record(connection, concept_id)
        if add:
            if concept["deleted_at"] is not None:
                raise ModuleError("The concept is in Trash.", "concept_deleted")
            changed = connection.execute(
                "INSERT INTO session_concepts (session_id, concept_id, created_at) VALUES (?, ?, ?) "
                "ON CONFLICT(session_id, concept_id) DO UPDATE SET deleted_at=NULL "
                "WHERE session_concepts.deleted_at IS NOT NULL",
                (session_id, concept_id, utc_now()),
            ).rowcount
        else:
            changed = connection.execute(
                "UPDATE session_concepts SET deleted_at=? WHERE session_id=? AND concept_id=? AND deleted_at IS NULL",
                (utc_now(), session_id, concept_id),
            ).rowcount
        record = connection.execute(
            "SELECT created_at, deleted_at FROM session_concepts WHERE session_id=? AND concept_id=?",
            (session_id, concept_id),
        ).fetchone()
        timestamps = dict(record) if record is not None else {"created_at": None, "deleted_at": None}
        return {"session_id": session_id, "concept_id": concept_id, "changed": bool(changed), **timestamps}
