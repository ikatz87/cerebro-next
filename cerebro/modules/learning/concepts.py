"""Validate and persist workspace-local Learning concepts."""

from contextlib import contextmanager
import hashlib
import json
import re
import unicodedata
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from cerebro.module_sdk import Graph, ModuleError, workspace

from .migrations import utc_now
from .service import require_learning
from .storage import transaction


DEFAULT_NAMESPACE = "default"
SQLITE_MAX_INTEGER = 2**63 - 1
VERIFICATION_FIELDS = "concept_id, content_revision, confirmed_at, declared_verifier, note"


class NameConflict(ModuleError):
    def __init__(self, concept_id):
        super().__init__("An active concept already uses this name in the selected namespace.", "name_conflict")
        self.concept_id = concept_id


class GraphSyncPending(ModuleError):
    def __init__(self, concept_id):
        super().__init__("Learning write committed; Graph synchronization is pending. Run cerebro graph sync.",
                         "graph_sync_pending")
        self.concept_id = concept_id


class ContentRevisionConflict(ModuleError):
    def __init__(self, concept_id, expected, current):
        super().__init__("Content changed; inspect the current revision before verifying.", "content_revision_conflict")
        self.details = {"id": concept_id, "expected_revision": expected, "current_revision": current}


def _id(value):
    try:
        identifier = UUID(value)
    except (ValueError, AttributeError, TypeError) as exc:
        raise ModuleError("Expected a canonical concept UUID.", "invalid_concept_id") from exc
    if identifier.version != 4 or str(identifier) != value:
        raise ModuleError("Expected a canonical concept UUID.", "invalid_concept_id")
    return value


def _text(value, field, maximum, *, multiline=False):
    if (not isinstance(value, str) or len(value) > maximum
            or any(unicodedata.category(char) in {"Cc", "Cs"} and (not multiline or char not in "\n\t")
                   for char in value)):
        raise ModuleError(f"Invalid {field}; expected at most {maximum} characters.", "invalid_concept")
    return value.strip()


def _name(value):
    name = _text(value, "name", 200)
    if not name:
        raise ModuleError("Concept name cannot be empty.", "invalid_concept")
    normalized = unicodedata.normalize("NFC", " ".join(name.split()))
    key = unicodedata.normalize("NFC", normalized.casefold())
    return name, key


def _namespace(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", value):
        raise ModuleError("Namespace must start with a lowercase letter and contain up to 64 lowercase letters, "
                          "digits, hyphens or underscores.", "invalid_concept")
    return value


def _source_kind(value):
    if value not in ("user", "ai", "imported"):
        raise ModuleError("Expected source kind user, ai or imported.", "invalid_source_kind")
    return value


def _source_ref(value):
    value = _text(value, "source reference", 1024)
    if "://" in value or value.startswith("//") or value.lower().startswith(("http:", "https:")):
        try:
            url = urlsplit(value)
            if not url.scheme or not url.hostname or url.username is not None or "?" in value or "#" in value:
                raise ValueError("Unsafe reference")
        except ValueError as exc:
            raise ModuleError("Use a source URL without user info, query or fragment.", "invalid_source_ref") from exc
    return value or None


def _request_id(value):
    try:
        if str(UUID(value)) == value:
            return value
    except (AttributeError, TypeError, ValueError):
        pass
    raise ModuleError("Expected a canonical request UUID.", "invalid_request_id")


def _verification(row):
    return {**dict(row), "authenticated": False}


def _read(connection, concept_id):
    row = connection.execute("SELECT * FROM concepts WHERE id=?", (_id(concept_id),)).fetchone()
    if row is None:
        raise ModuleError("Concept was not found.", "concept_not_found")
    event = connection.execute(
        f"SELECT {VERIFICATION_FIELDS} FROM concept_verifications "
        "WHERE concept_id=? AND content_revision=? ORDER BY event_id DESC LIMIT 1",
        (concept_id, row["content_revision"]),
    ).fetchone()
    return {**dict(row), "current_verification": _verification(event) if event is not None else None}


def _check_name(connection, namespace, key, concept_id):
    row = connection.execute("SELECT id FROM concepts WHERE namespace=? AND name_key=? AND deleted_at IS NULL",
                             (namespace, key)).fetchone()
    if row is not None and row["id"] != concept_id:
        raise NameConflict(row["id"])


@contextmanager
def _installed_workspace(root):
    with workspace(root) as canonical:
        require_learning(canonical)
        yield canonical


def _write(root, change):
    with _installed_workspace(root) as canonical:
        with transaction(canonical, write=True) as (connection, _):
            concept, deliver = change(connection)
        if deliver:
            try:
                Graph(canonical).sync("learning")
            except Exception as exc:
                # The source commit already succeeded, including on an unexpected delivery error.
                raise GraphSyncPending(concept["id"]) from exc
        return concept


def create_concept(root, name, *, namespace=DEFAULT_NAMESPACE, description="", source_kind=None,
                   source_ref=None, request_id=None):
    name, key = _name(name)
    namespace = _namespace(namespace)
    description = _text(description, "description", 4000, multiline=True)
    source_kind = _source_kind(source_kind) if source_kind is not None else None
    source_ref = _source_ref(source_ref) if source_ref is not None else None
    fingerprint = None
    if request_id is not None:
        request_id = _request_id(request_id)
        payload = json.dumps([name, namespace, description, source_kind, source_ref], ensure_ascii=False,
                             separators=(",", ":"))
        fingerprint = hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def insert(connection):
        if request_id is not None:
            prior = connection.execute(
                "SELECT concept_id, fingerprint FROM concept_create_requests WHERE request_id=?", (request_id,),
            ).fetchone()
            if prior is not None:
                if prior["fingerprint"] != fingerprint:
                    raise ModuleError("Request ID was already used with a different create payload.",
                                      "idempotency_conflict")
                concept = _read(connection, prior["concept_id"])
                pending = connection.execute(
                    "SELECT 1 FROM graph_outbox WHERE entity_uid=?", (concept["entity_uid"],),
                ).fetchone()
                return concept, pending is not None
        concept_id, entity_uid = str(uuid4()), uuid4().hex
        _check_name(connection, namespace, key, concept_id)
        now = utc_now()
        connection.execute(
            "INSERT INTO concepts (id, entity_uid, name, name_key, namespace, description, created_at, updated_at, "
            "version, source_kind, source_ref) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)",
            (concept_id, entity_uid, name, key, namespace, description, now, now, source_kind, source_ref),
        )
        if request_id is not None:
            connection.execute(
                "INSERT INTO concept_create_requests (request_id, fingerprint, concept_id) VALUES (?, ?, ?)",
                (request_id, fingerprint, concept_id),
            )
        return _read(connection, concept_id), True

    return _write(root, insert)


def _validate_page(limit, offset):
    if (type(limit) is not int or not 1 <= limit <= 200
            or type(offset) is not int or not 0 <= offset <= SQLITE_MAX_INTEGER):
        raise ModuleError("Expected a limit from 1 to 200 and a nonnegative SQLite integer offset.", "invalid_pagination")


def _page(rows, limit, offset):
    return {"items": rows[:limit], "limit": limit, "offset": offset,
            "next_offset": offset + limit if len(rows) > limit else None}


def list_concepts(root, *, namespace=None, include_deleted=False, limit=50, offset=0):
    _validate_page(limit, offset)
    filters, parameters = [], []
    if namespace is not None:
        filters.append("namespace=?")
        parameters.append(_namespace(namespace))
    if not include_deleted:
        filters.append("deleted_at IS NULL")
    where = " WHERE " + " AND ".join(filters) if filters else ""
    with _installed_workspace(root) as canonical, transaction(canonical) as (connection, _):
        rows = connection.execute(
            "SELECT id, entity_uid, name, namespace, created_at, updated_at, deleted_at, version, "
            "source_kind, source_ref, content_revision FROM concepts"
            f"{where} ORDER BY namespace, name_key, id LIMIT ? OFFSET ?", (*parameters, limit + 1, offset),
        ).fetchall()
    return _page([dict(row) for row in rows], limit, offset)


def show_concept(root, concept_id):
    with _installed_workspace(root) as canonical, transaction(canonical) as (connection, _):
        return _read(connection, concept_id)


def change_concept(root, concept_id, *, operation, name=None, namespace=None, description=None, expected_version=None,
                   source_kind=None, source_ref=None):
    replacement_name = _name(name) if name is not None else None
    if namespace is not None:
        namespace = _namespace(namespace)
    if description is not None:
        description = _text(description, "description", 4000, multiline=True)
    if source_kind is not None:
        source_kind = _source_kind(source_kind)
    replacement_ref = _source_ref(source_ref) if source_ref is not None else None

    def change(connection):
        current = _read(connection, concept_id)
        if expected_version is not None and current["version"] != expected_version:
            raise ModuleError("Concept changed; inspect the current version and retry.", "concept_changed")
        deleted_at = current["deleted_at"]
        now = utc_now()
        if operation == "delete":
            if deleted_at is not None:
                return current, False
            deleted_at = now
        elif operation == "restore":
            if deleted_at is None:
                raise ModuleError("Concept is already active.", "already_active")
            deleted_at = None
        elif operation == "update":
            if deleted_at is not None:
                raise ModuleError("Restore this concept before updating it.", "concept_deleted")
        else:
            raise ValueError("Unknown concept operation.")
        final_name, key = replacement_name or (current["name"], current["name_key"])
        final_namespace = current["namespace"] if namespace is None else namespace
        final_description = current["description"] if description is None else description
        if deleted_at is None:
            _check_name(connection, final_namespace, key, concept_id)
        content_changed = (final_name, final_namespace, final_description) != (
            current["name"], current["namespace"], current["description"],
        )
        deliver = content_changed or deleted_at != current["deleted_at"]
        final_kind = current["source_kind"] if source_kind is None else source_kind
        final_ref = current["source_ref"] if source_ref is None else replacement_ref
        if not deliver and (final_kind, final_ref) == (current["source_kind"], current["source_ref"]):
            return current, False
        connection.execute(
            "UPDATE concepts SET name=?, name_key=?, namespace=?, description=?, deleted_at=?, updated_at=?, "
            "version=version+1, content_revision=content_revision+?, source_kind=?, source_ref=? WHERE id=?",
            (final_name, key, final_namespace, final_description, deleted_at,
             now if deliver else current["updated_at"], int(content_changed), final_kind, final_ref, concept_id),
        )
        return _read(connection, concept_id), deliver

    return _write(root, change)


def verify_concept(root, concept_id, *, expected_revision, verifier, note=None):
    if type(expected_revision) is not int or not 1 <= expected_revision <= SQLITE_MAX_INTEGER:
        raise ModuleError("Expected a positive SQLite integer content revision.", "invalid_content_revision")
    verifier = _text(verifier, "verifier", 200)
    if not verifier:
        raise ModuleError("A declared verifier is required.", "invalid_verifier")
    note = (_text(note, "verification note", 4000, multiline=True) or None) if note is not None else None
    with _installed_workspace(root) as canonical, transaction(canonical, write=True) as (connection, _):
        current = _read(connection, concept_id)
        if current["deleted_at"] is not None:
            raise ModuleError("Restore this concept before verifying it.", "concept_deleted")
        if expected_revision != current["content_revision"]:
            raise ContentRevisionConflict(concept_id, expected_revision, current["content_revision"])
        connection.execute(
            f"INSERT INTO concept_verifications ({VERIFICATION_FIELDS}) VALUES (?, ?, ?, ?, ?)",
            (concept_id, expected_revision, utc_now(), verifier, note),
        )
        return _read(connection, concept_id)


def verification_history(root, concept_id, *, limit=50, offset=0):
    _validate_page(limit, offset)
    with _installed_workspace(root) as canonical, transaction(canonical) as (connection, _):
        _read(connection, concept_id)
        rows = connection.execute(
            f"SELECT {VERIFICATION_FIELDS} FROM concept_verifications "
            "WHERE concept_id=? ORDER BY event_id DESC LIMIT ? OFFSET ?", (concept_id, limit + 1, offset),
        ).fetchall()
    return _page([_verification(row) for row in rows], limit, offset)
