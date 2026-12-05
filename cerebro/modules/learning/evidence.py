"""Learning-owned outcomes, artifact references and concept memberships."""

from uuid import UUID, uuid4

from cerebro.mutation import protect
from cerebro.module_sdk import ModuleError

from .concepts import read_concept_record
from .migrations import EVIDENCE_TYPES, PROGRESS_ACTORS, utc_now
from .service import installed_workspace
from .sessions import read_session_record, require_active_session
from .storage import transaction
from .validation import normalize_timestamp, page, validate_page, validate_text


SESSION_STATE = (
    "CASE WHEN e.session_id IS NULL THEN NULL WHEN s.deleted_at IS NULL THEN 'active' "
    "ELSE 'inactive' END AS session_state"
)
SESSION_JOIN = "LEFT JOIN learning_sessions s ON s.id=e.session_id"
LIST_FIELDS = "e.id, e.title, e.evidence_type, e.occurred_at, e.session_id, e.created_at, e.updated_at"


def _title(value):
    title = validate_text(value, "title", 200, entity="evidence_title")
    if not title:
        raise ModuleError("Evidence title cannot be empty.", "invalid_evidence_title")
    return title


def _type(value):
    if value not in EVIDENCE_TYPES:
        raise ModuleError(f"Expected an evidence type: {', '.join(EVIDENCE_TYPES)}.", "invalid_evidence_type")
    return value


def _occurred_at(value):
    try:
        return normalize_timestamp(value)
    except (ValueError, OverflowError) as exc:
        raise ModuleError("Expected an ISO occurrence timestamp with an explicit timezone.", "invalid_occurred_at") from exc


def _optional_fields(result, description, artifact_ref):
    return {
        field: validate_text(value, field, maximum, entity="evidence_field", multiline=multiline) or None
        for field, value, maximum, multiline in (
            ("result", result, 1000, True),
            ("description", description, 4000, True),
            ("artifact_ref", artifact_ref, 2048, False),
        )
        if value is not None
    }


def _read(connection, evidence_id):
    try:
        identifier = UUID(evidence_id)
        if identifier.version != 4 or str(identifier) != evidence_id:
            raise ValueError("Expected a canonical UUID4")
    except (ValueError, AttributeError, TypeError) as exc:
        raise ModuleError("Expected a canonical evidence UUID.", "invalid_evidence_id") from exc
    row = connection.execute(
        f"SELECT e.*, {SESSION_STATE} FROM learning_evidence e {SESSION_JOIN} WHERE e.id=?", (evidence_id,),
    ).fetchone()
    if row is None:
        raise ModuleError("Learning evidence was not found.", "evidence_not_found")
    return dict(row)


def _require_active(record):
    if record["deleted_at"] is not None:
        raise ModuleError("The Learning evidence is in Trash.", "evidence_deleted")


@protect
def create_evidence(root, title, evidence_type, occurred_at, *, result=None, description=None,
                    artifact_ref=None, session_id=None, actor_kind=None, actor_ref=None):
    title, evidence_type, occurred_at = _title(title), _type(evidence_type), _occurred_at(occurred_at)
    fields = _optional_fields(result, description, artifact_ref)
    if actor_kind is not None and actor_kind not in PROGRESS_ACTORS:
        raise ModuleError("Expected actor kind user, ai or imported.", "invalid_actor_kind")
    if actor_ref is not None:
        actor_ref = validate_text(actor_ref, "actor reference", 1024, entity="actor_ref") or None
    with installed_workspace(root, write=True) as canonical, transaction(canonical, write=True) as (connection, _):
        if session_id is not None:
            require_active_session(read_session_record(connection, session_id))
        evidence_id, now = str(uuid4()), utc_now()
        connection.execute(
            "INSERT INTO learning_evidence (id, title, evidence_type, occurred_at, result, description, artifact_ref, "
            "session_id, actor_kind, actor_ref, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (evidence_id, title, evidence_type, occurred_at, fields.get("result"), fields.get("description"),
             fields.get("artifact_ref"), session_id, actor_kind, actor_ref, now, now),
        )
        return _read(connection, evidence_id)


@protect
def update_evidence(root, evidence_id, *, title=None, evidence_type=None, occurred_at=None, result=None,
                    description=None, artifact_ref=None, session_id=None):
    changes = _optional_fields(result, description, artifact_ref)
    if title is not None:
        changes["title"] = _title(title)
    if evidence_type is not None:
        changes["evidence_type"] = _type(evidence_type)
    if occurred_at is not None:
        changes["occurred_at"] = _occurred_at(occurred_at)
    if session_id is not None:
        changes["session_id"] = None if session_id == "" else session_id
    with installed_workspace(root, write=True) as canonical, transaction(canonical, write=True) as (connection, _):
        record = _read(connection, evidence_id)
        _require_active(record)
        if session_id not in (None, "", record["session_id"]):
            require_active_session(read_session_record(connection, session_id))
        if any(record[field] != value for field, value in changes.items()):
            assignments = ", ".join(f"{field}=?" for field in changes)
            connection.execute(
                f"UPDATE learning_evidence SET {assignments}, updated_at=? WHERE id=?",
                (*changes.values(), utc_now(), evidence_id),
            )
            record = _read(connection, evidence_id)
        return record


@protect
def set_deleted(root, evidence_id, *, deleted):
    with installed_workspace(root, write=True) as canonical, transaction(canonical, write=True) as (connection, _):
        record = _read(connection, evidence_id)
        changed = deleted != (record["deleted_at"] is not None)
        if changed:
            now = utc_now()
            connection.execute("UPDATE learning_evidence SET deleted_at=?, updated_at=? WHERE id=?",
                               (now if deleted else None, now, evidence_id))
            record = _read(connection, evidence_id)
        return {**record, "changed": changed}


def list_evidence(root, *, concept_id=None, session_id=None, limit=50, offset=0):
    validate_page(limit, offset)
    with installed_workspace(root) as canonical, transaction(canonical) as (connection, _):
        source = "learning_evidence e"
        filters, parameters = ["e.deleted_at IS NULL"], []
        if session_id is not None:
            read_session_record(connection, session_id)
            filters.append("e.session_id=?")
            parameters.append(session_id)
        if concept_id is not None:
            if read_concept_record(connection, concept_id)["deleted_at"] is not None:
                return page([], limit, offset)
            source = "evidence_concepts m JOIN learning_evidence e ON e.id=m.evidence_id"
            filters.extend(("m.concept_id=?", "m.deleted_at IS NULL"))
            parameters.append(concept_id)
        rows = connection.execute(
            f"SELECT {LIST_FIELDS}, {SESSION_STATE} FROM {source} {SESSION_JOIN} "
            f"WHERE {' AND '.join(filters)} ORDER BY e.occurred_at DESC, e.id LIMIT ? OFFSET ?",
            (*parameters, limit + 1, offset),
        )
        return page([dict(row) for row in rows], limit, offset)


def show_evidence(root, evidence_id):
    with installed_workspace(root) as canonical, transaction(canonical) as (connection, _):
        return _read(connection, evidence_id)


def list_concepts(root, evidence_id, *, limit=50, offset=0):
    validate_page(limit, offset)
    with installed_workspace(root) as canonical, transaction(canonical) as (connection, _):
        _read(connection, evidence_id)
        rows = connection.execute(
            "SELECT c.id, c.name, c.namespace, m.created_at FROM evidence_concepts m JOIN concepts c ON c.id=m.concept_id "
            "WHERE m.evidence_id=? AND m.deleted_at IS NULL AND c.deleted_at IS NULL "
            "ORDER BY m.concept_id LIMIT ? OFFSET ?",
            (evidence_id, limit + 1, offset),
        )
        return page([dict(row) for row in rows], limit, offset)


@protect
def change_membership(root, evidence_id, concept_id, *, add):
    with installed_workspace(root, write=True) as canonical, transaction(canonical, write=True) as (connection, _):
        record = _read(connection, evidence_id)
        if add:
            _require_active(record)
        concept = read_concept_record(connection, concept_id)
        if add:
            if concept["deleted_at"] is not None:
                raise ModuleError("The concept is in Trash.", "concept_deleted")
            changed = connection.execute(
                "INSERT INTO evidence_concepts (evidence_id, concept_id, created_at) VALUES (?, ?, ?) "
                "ON CONFLICT(evidence_id, concept_id) DO UPDATE SET deleted_at=NULL "
                "WHERE evidence_concepts.deleted_at IS NOT NULL",
                (evidence_id, concept_id, utc_now()),
            ).rowcount
        else:
            changed = connection.execute(
                "UPDATE evidence_concepts SET deleted_at=? WHERE evidence_id=? AND concept_id=? AND deleted_at IS NULL",
                (utc_now(), evidence_id, concept_id),
            ).rowcount
        membership = connection.execute(
            "SELECT created_at, deleted_at FROM evidence_concepts WHERE evidence_id=? AND concept_id=?",
            (evidence_id, concept_id),
        ).fetchone()
        timestamps = dict(membership) if membership is not None else {"created_at": None, "deleted_at": None}
        return {"evidence_id": evidence_id, "concept_id": concept_id, "changed": bool(changed), **timestamps}
