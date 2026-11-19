"""Validate and persist workspace-local Learning concepts."""

from contextlib import contextmanager
import re
import unicodedata
from uuid import UUID, uuid4

from cerebro.module_sdk import Graph, ModuleError, workspace

from .migrations import utc_now
from .service import require_learning
from .storage import transaction


DEFAULT_NAMESPACE = "default"


class NameConflict(ModuleError):
    def __init__(self, concept_id):
        super().__init__("An active concept already uses this name in the selected namespace.", "name_conflict")
        self.concept_id = concept_id


class GraphSyncPending(ModuleError):
    def __init__(self, concept_id):
        super().__init__("Learning write committed; Graph synchronization is pending. Run cerebro graph sync.",
                         "graph_sync_pending")
        self.concept_id = concept_id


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


def _read(connection, concept_id):
    row = connection.execute("SELECT * FROM concepts WHERE id=?", (_id(concept_id),)).fetchone()
    if row is None:
        raise ModuleError("Concept was not found.", "concept_not_found")
    return dict(row)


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
            concept = change(connection)
            changed = bool(connection.total_changes)
        if changed:
            try:
                Graph(canonical).sync("learning")
            except Exception as exc:
                # The source commit already succeeded, including on an unexpected delivery error.
                raise GraphSyncPending(concept["id"]) from exc
        return concept


def create_concept(root, name, *, namespace=DEFAULT_NAMESPACE, description=""):
    name, key = _name(name)
    namespace = _namespace(namespace)
    description = _text(description, "description", 4000, multiline=True)
    concept_id, entity_uid = str(uuid4()), uuid4().hex

    def insert(connection):
        _check_name(connection, namespace, key, concept_id)
        now = utc_now()
        connection.execute(
            "INSERT INTO concepts (id, entity_uid, name, name_key, namespace, description, created_at, updated_at, version) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)",
            (concept_id, entity_uid, name, key, namespace, description, now, now),
        )
        return _read(connection, concept_id)

    return _write(root, insert)


def list_concepts(root, *, namespace=None, include_deleted=False, limit=50, offset=0):
    if type(limit) is not int or not 1 <= limit <= 200 or type(offset) is not int or not 0 <= offset <= 2**63 - 1:
        raise ModuleError("Expected a limit from 1 to 200 and a nonnegative SQLite integer offset.", "invalid_pagination")
    filters, parameters = [], []
    if namespace is not None:
        filters.append("namespace=?")
        parameters.append(_namespace(namespace))
    if not include_deleted:
        filters.append("deleted_at IS NULL")
    where = " WHERE " + " AND ".join(filters) if filters else ""
    with _installed_workspace(root) as canonical, transaction(canonical) as (connection, _):
        rows = connection.execute(
            "SELECT id, entity_uid, name, namespace, created_at, updated_at, deleted_at, version FROM concepts"
            f"{where} ORDER BY namespace, name_key, id LIMIT ? OFFSET ?", (*parameters, limit + 1, offset),
        ).fetchall()
    return {"items": [dict(row) for row in rows[:limit]], "limit": limit, "offset": offset,
            "next_offset": offset + limit if len(rows) > limit else None}


def show_concept(root, concept_id):
    with _installed_workspace(root) as canonical, transaction(canonical) as (connection, _):
        return _read(connection, concept_id)


def change_concept(root, concept_id, *, operation, name=None, namespace=None, description=None, expected_version=None):
    replacement_name = _name(name) if name is not None else None
    if namespace is not None:
        namespace = _namespace(namespace)
    if description is not None:
        description = _text(description, "description", 4000, multiline=True)

    def change(connection):
        current = _read(connection, concept_id)
        if expected_version is not None and current["version"] != expected_version:
            raise ModuleError("Concept changed; inspect the current version and retry.", "concept_changed")
        deleted_at = current["deleted_at"]
        now = utc_now()
        if operation == "delete":
            if deleted_at is not None:
                return current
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
        fields = (final_name, key, final_namespace, final_description, deleted_at)
        if fields == tuple(current[field] for field in ("name", "name_key", "namespace", "description", "deleted_at")):
            return current
        connection.execute(
            "UPDATE concepts SET name=?, name_key=?, namespace=?, description=?, deleted_at=?, updated_at=?, "
            "version=version+1 WHERE id=?", (*fields, now, concept_id),
        )
        return _read(connection, concept_id)

    return _write(root, change)
