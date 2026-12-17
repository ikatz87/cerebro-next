"""Project registry operations with stable IDs and recoverable deletion."""

from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
import unicodedata
from uuid import UUID, uuid4

from cerebro.modules.text_search import bind_text_rank, register_text_rank
from cerebro.mutation import protect
from cerebro.module_sdk import Graph, ModuleError, workspace

from .fields import ProjectStatus, normalize, text
from .storage import transaction


def _timestamp(previous=None):
    now = datetime.now(UTC)
    if previous is not None:
        now = max(now, datetime.fromisoformat(previous) + timedelta(microseconds=1))
    return now.isoformat(timespec="microseconds").replace("+00:00", "Z")


def _identifier(value, label="Project"):
    try:
        identifier = UUID(value)
        canonical = str(identifier)
        if value.lower() in (canonical, identifier.hex):
            return canonical
    except (AttributeError, TypeError, ValueError) as exc:
        raise ModuleError(f"A valid {label} UUID is required.", "invalid_uuid") from exc
    raise ModuleError(f"A valid {label} UUID is required.", "invalid_uuid")


def _get(db, identifier, *, include_deleted=False):
    row = db.execute("SELECT * FROM projects WHERE id=?", (identifier,)).fetchone()
    if row is None:
        raise ModuleError("Project was not found in this workspace.", "project_not_found")
    if row["deleted_at"] is not None and not include_deleted:
        raise ModuleError("Project is in Trash. Use --include-deleted or restore it.", "project_deleted")
    return dict(row)



@contextmanager
def _write_project(root, identifier):
    with workspace(root) as canonical:
        with transaction(canonical, write=True, graph_write=True) as db:
            yield db
            pending = db.execute("SELECT 1 FROM graph_outbox WHERE entity_uid=?", (identifier,)).fetchone()
        if pending:
            try:
                Graph(canonical).sync("projects")
            except Exception as exc:
                raise ModuleError(
                    "The project write committed. Run cerebro graph sync before retrying Graph operations.",
                    "graph_sync_pending", details={"id": identifier, "committed": True},
                ) from exc


@protect
def create_project(root, *, name, status=ProjectStatus.PLANNED, **fields):
    data = normalize(fields | {"name": name, "status": status})
    identifier = str(uuid4())
    stamp = _timestamp()
    record = data | {"id": identifier, "created_at": stamp, "updated_at": stamp}
    columns = ", ".join(record)
    values = ", ".join(f":{field}" for field in record)
    with _write_project(root, identifier) as db:
        db.execute(f"INSERT INTO projects ({columns}) VALUES ({values})", record)
        return _get(db, identifier)


def get_project(root, identifier, *, include_deleted=False):
    identifier = _identifier(identifier)
    with transaction(root) as db:
        return _get(db, identifier, include_deleted=include_deleted)


def _fold(value):
    return unicodedata.normalize("NFC", value.casefold())


def list_projects(root, *, name=None, trash=False, limit=-1):
    condition = "deleted_at IS NOT NULL" if trash else "deleted_at IS NULL"
    parameters = []
    order = "deleted_at DESC, id" if trash else "created_at DESC, id"
    if name is not None:
        term = text(name, "name")
        rank = bind_text_rank(parameters, term, "name")
        parameters.append(term)
        condition += f" AND {rank} IS NOT NULL"
        order = f"{rank}, {order}"
    with transaction(root) as db:
        if name is not None:
            register_text_rank(db)
        return [dict(row) for row in db.execute(f"SELECT * FROM projects WHERE {condition} ORDER BY {order} LIMIT ?", (*parameters, limit))]


@protect
def update_project(root, identifier, **fields):
    identifier = _identifier(identifier)
    if not fields:
        raise ModuleError("Supply at least one field to set or clear.", "invalid_arguments")
    changes = normalize(fields)
    with _write_project(root, identifier) as db:
        current = _get(db, identifier)
        if all(current[field] == value for field, value in changes.items()):
            return current
        assignments = ", ".join(f"{field}=:{field}" for field in changes)
        db.execute(
            f"UPDATE projects SET {assignments}, updated_at=:updated_at WHERE id=:id",
            changes | {"id": identifier, "updated_at": _timestamp(current["updated_at"])},
        )
        return _get(db, identifier)


@protect
def delete_project(root, identifier, *, expected_updated_at=None):
    return _set_deleted(root, identifier, deleted=True, expected_updated_at=expected_updated_at)


@protect
def restore_project(root, identifier):
    return _set_deleted(root, identifier, deleted=False)


def _set_deleted(root, identifier, *, deleted, expected_updated_at=None):
    identifier = _identifier(identifier)
    with _write_project(root, identifier) as db:
        current = _get(db, identifier, include_deleted=True)
        if (current["deleted_at"] is not None) == deleted:
            return current
        if expected_updated_at is not None and current["updated_at"] != expected_updated_at:
            raise ModuleError("Project changed during confirmation. Review it and retry.", "project_changed")
        stamp = _timestamp(current["updated_at"])
        db.execute("UPDATE projects SET deleted_at=?, updated_at=? WHERE id=?",
                   (stamp if deleted else None, stamp, identifier))
        return _get(db, identifier, include_deleted=True)
