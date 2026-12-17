"""Workspace-local company records and durable Graph delivery."""

from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
import json
import re
import unicodedata
from uuid import UUID, uuid4

from cerebro.modules.text_search import bind_text_rank, register_text_rank
from cerebro.mutation import protect
from cerebro.module_sdk import Graph, ModuleError, workspace

from ..web_url import validate_web_url
from .storage import transaction


_OPTIONAL_TEXT = ("organization_type", "website", "address", "working_hours", "description", "notes")
_COLLECTIONS = ("roles", "phones", "emails")
_FIELDS = ("name", *_OPTIONAL_TEXT, *_COLLECTIONS)
_SEARCH_TEXT = ("name", "organization_type", "website", "address")
_EMAIL_LOCAL = re.compile(r'[^\s@<>()\[\]\\",:;]+')
_EMAIL_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")

# Aggregate ordered child values in the same read snapshot as the record.
_RECORDS = "SELECT c.*" + "".join(
    f", (SELECT json_group_array(value) FROM ("
    f"SELECT value FROM company_values WHERE company_id=c.id AND kind='{kind}' ORDER BY value_key)) AS {kind}"
    for kind in _COLLECTIONS
) + " FROM companies AS c"


def _text(value, field):
    if (not isinstance(value, str) or not value.strip()
            or any(char == "\x00" or unicodedata.category(char) == "Cs" for char in value)):
        raise ModuleError(f"{field} must be nonempty valid text.", "invalid_arguments")
    return value.strip()


def _fold(value):
    return unicodedata.normalize("NFC", value.casefold())


def _email(value):
    local, _, domain = value.rpartition("@")
    try:
        labels = domain.encode("idna").decode("ascii").split(".")
    except UnicodeError:
        labels = []
    if (not _EMAIL_LOCAL.fullmatch(local) or local.startswith(".") or local.endswith(".") or ".." in local
            or any(unicodedata.category(char).startswith("C") for char in local)
            or len(labels) < 2 or any(not _EMAIL_LABEL.fullmatch(label) for label in labels)):
        raise ModuleError("Use a valid email address, such as orders@example.org.", "invalid_email")
    return value


def _collection_key(kind, value):
    return value if kind == "phones" else _fold(value)


def _collection(kind, values):
    if values is None:
        return []
    if isinstance(values, (str, bytes)):
        raise ModuleError(f"{kind} must be a collection of text values.", "invalid_arguments")
    unique = {}
    for value in values:
        value = _text(value, kind)
        if kind == "emails":
            _email(value)
        unique.setdefault(_collection_key(kind, value), value)
    return [unique[key] for key in sorted(unique)]


def _normalize(fields):
    for field in fields:
        if field not in _FIELDS:
            raise ModuleError(f"Unknown Company field: {field}.", "invalid_arguments")
    normalized = {}
    for field, value in fields.items():
        if field in _COLLECTIONS:
            normalized[field] = _collection(field, value)
        elif field == "website" and value is not None:
            normalized[field] = validate_web_url(_text(value, field))
        elif value is None and field in _OPTIONAL_TEXT:
            normalized[field] = None
        else:
            normalized[field] = _text(value, field)
    return normalized


def _timestamp(previous=None):
    now = datetime.now(UTC)
    if previous is not None:
        now = max(now, datetime.fromisoformat(previous) + timedelta(microseconds=1))
    return now.isoformat(timespec="microseconds").replace("+00:00", "Z")


def _identifier(value):
    try:
        return str(UUID(value))
    except (AttributeError, TypeError, ValueError) as exc:
        raise ModuleError("A valid Company UUID is required.", "invalid_uuid") from exc


def _record(row):
    record = dict(row)
    for kind in _COLLECTIONS:
        record[kind] = json.loads(record[kind])
    return record


def _get(db, identifier, *, include_deleted=False):
    row = db.execute(_RECORDS + " WHERE c.id=?", (identifier,)).fetchone()
    if row is None:
        raise ModuleError("Company was not found in this workspace.", "company_not_found")
    if row["deleted_at"] is not None and not include_deleted:
        raise ModuleError("Company is in Trash. Use --include-deleted or restore it.", "company_deleted")
    return _record(row)


def _replace_values(db, identifier, kind, values):
    db.execute("DELETE FROM company_values WHERE company_id=? AND kind=?", (identifier, kind))
    db.executemany(
        "INSERT INTO company_values (company_id, kind, value, value_key) VALUES (?, ?, ?, ?)",
        ((identifier, kind, value, _collection_key(kind, value)) for value in values),
    )


@contextmanager
def _write(root, identifier):
    with workspace(root) as canonical:
        with transaction(canonical, write=True) as db:
            yield db
            pending = db.execute("SELECT 1 FROM graph_outbox WHERE entity_uid=?", (identifier,)).fetchone()
        if pending:
            try:
                Graph(canonical).sync("companies")
            except Exception as exc:
                raise ModuleError(
                    "Company write committed; Graph synchronization is pending. Run cerebro graph sync.",
                    "graph_sync_pending", details={"id": identifier, "committed": True},
                ) from exc


@protect
def create_company(root, *, name, **fields):
    data = _normalize({field: fields.get(field) for field in (*_OPTIONAL_TEXT, *_COLLECTIONS)} | fields | {"name": name})
    identifier = str(uuid4())
    stamp = _timestamp()
    with _write(root, identifier) as db:
        db.execute(
            "INSERT INTO companies (id, name, organization_type, website, address, working_hours, description, notes, "
            "created_at, updated_at) VALUES (:id, :name, :organization_type, :website, :address, :working_hours, "
            ":description, :notes, :created_at, :created_at)",
            data | {"id": identifier, "created_at": stamp},
        )
        for kind in _COLLECTIONS:
            _replace_values(db, identifier, kind, data[kind])
        return _get(db, identifier)


def get_company(root, identifier, *, include_deleted=False):
    with transaction(root) as db:
        return _get(db, _identifier(identifier), include_deleted=include_deleted)


def list_companies(root, *, status="active", name=None, organization_type=None, roles=None,
                   phone=None, email=None, website=None, address=None, limit=-1):
    conditions = []
    parameters = []
    if status == "active":
        conditions.append("c.deleted_at IS NULL")
    elif status == "soft_deleted":
        conditions.append("c.deleted_at IS NOT NULL")
    elif status != "all":
        raise ModuleError("Status must be active, soft_deleted, or all.", "invalid_arguments")
    filters = dict(name=name, organization_type=organization_type, website=website, address=address)
    order = "c.created_at DESC, c.id"
    for field in _SEARCH_TEXT:
        if filters[field] is None:
            continue
        term = _text(filters[field], field)
        if field == "name":
            rank = bind_text_rank(parameters, term, "c.name")
            conditions.append(f"{rank} IS NOT NULL")
            order = f"{rank}, {order}"
        else:
            conditions.append(f"instr(fold(c.{field}), ?) > 0")
            parameters.append(_fold(term))
    role_keys = [_fold(role) for role in _collection("roles", roles)]
    if role_keys:
        conditions.append(
            "(SELECT count(*) FROM company_values WHERE company_id=c.id AND kind='roles' "
            "AND value_key IN (SELECT value FROM json_each(?)))=?"
        )
        parameters.extend((json.dumps(role_keys), len(role_keys)))
    for kind, value in (("phones", phone), ("emails", email)):
        if value is not None:
            conditions.append(
                "EXISTS (SELECT 1 FROM company_values WHERE company_id=c.id AND kind=? AND instr(fold(value), ?) > 0)"
            )
            parameters.extend((kind, _fold(_text(value, kind))))
    query = _RECORDS
    if conditions:
        query += " WHERE " + " AND ".join(conditions)
    with transaction(root) as db:
        db.create_function("fold", 1, lambda value: None if value is None else _fold(value), deterministic=True)
        if name is not None:
            register_text_rank(db)
            parameters.append(_text(name, "name"))
        return [_record(row) for row in db.execute(query + f" ORDER BY {order} LIMIT ?", (*parameters, limit))]


@protect
def update_company(root, identifier, **changes):
    identifier = _identifier(identifier)
    changes = _normalize(changes)
    with _write(root, identifier) as db:
        current = _get(db, identifier)
        if all(current[field] == value for field, value in changes.items()):
            return current
        updated = current | changes | {"updated_at": _timestamp(current["updated_at"])}
        db.execute(
            "UPDATE companies SET name=:name, organization_type=:organization_type, website=:website, address=:address, "
            "working_hours=:working_hours, description=:description, notes=:notes, updated_at=:updated_at WHERE id=:id",
            updated,
        )
        for kind in _COLLECTIONS:
            if current[kind] != updated[kind]:
                _replace_values(db, identifier, kind, updated[kind])
        return _get(db, identifier)


@protect
def delete_company(root, identifier, *, expected_updated_at=None):
    return _set_deleted(root, identifier, deleted=True, expected_updated_at=expected_updated_at)


@protect
def restore_company(root, identifier):
    return _set_deleted(root, identifier, deleted=False)


def _set_deleted(root, identifier, *, deleted, expected_updated_at=None):
    identifier = _identifier(identifier)
    with _write(root, identifier) as db:
        current = _get(db, identifier, include_deleted=True)
        if (current["deleted_at"] is not None) == deleted:
            return current
        if expected_updated_at is not None and current["updated_at"] != expected_updated_at:
            raise ModuleError("Company changed during confirmation. Review it and retry.", "company_changed")
        stamp = _timestamp(current["updated_at"])
        db.execute("UPDATE companies SET deleted_at=?, updated_at=? WHERE id=?",
                   (stamp if deleted else None, stamp, identifier))
        return _get(db, identifier, include_deleted=True)
