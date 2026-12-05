"""Workspace-local provider identities and lifecycle."""

from unicodedata import normalize
from uuid import uuid4

from cerebro.mutation import protect
from cerebro.module_sdk import ModuleError

from . import service, validation as validate


_FIELDS = ("name", "description", "notes")


def _provider(row):
    del row["name_key"]
    return row


def _name_key(name):
    return normalize("NFC", normalize("NFC", name).casefold())


def _values(db, provider_id, name, description, notes):
    name = validate.text_value(name, "name", 200)
    name_key = _name_key(name)
    if db.execute("SELECT 1 FROM providers WHERE name_key=? AND id<>?", (name_key, provider_id)).fetchone():
        raise ModuleError("This name is reserved by an existing or deleted provider.", "provider_name_conflict")
    if description is not None:
        description = validate.text_value(description, "description", 10000, allow_empty=True)
    if notes is not None:
        notes = validate.text_value(notes, "notes", 10000, allow_empty=True)
    return name, name_key, description, notes


@protect
def create_provider(root, name, *, description=None, notes=None):
    with service._records(root, write=True) as db:
        provider_id, now = str(uuid4()), validate.utc_now()
        values = _values(db, provider_id, name, description, notes)
        db.execute(
            "INSERT INTO providers (id, name, name_key, description, notes, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)", (provider_id, *values, now, now),
        )
        return _provider(service._row(db, "providers", provider_id))


@protect
def get_provider(root, provider_id):
    with service._records(root) as db:
        return _provider(service._row(db, "providers", validate.identifier(provider_id)))


def resolve_provider_id(db, reference):
    """Resolve a full UUID or a unique normalized name, including Trash."""
    reference = validate.text_value(reference, "provider", 200)
    try:
        provider_id = validate.identifier(reference)
    except ModuleError:
        row = db.execute("SELECT id FROM providers WHERE name_key=?", (_name_key(reference),)).fetchone()
        if row is None:
            raise ModuleError("Provider does not exist in this workspace.", "provider_not_found") from None
        return row["id"]
    return service._row(db, "providers", provider_id)["id"]


@protect
def list_providers(root, *, status="active"):
    filters = service._lifecycle_filter(status)
    where = " WHERE " + filters[0] if filters else ""
    with service._records(root) as db:
        rows = db.execute("SELECT * FROM providers" + where + " ORDER BY name_key, id")
        return {"items": [_provider(dict(row)) for row in rows]}


@protect
def update_provider(root, provider_id, **changes):
    if not changes or changes.keys() - set(_FIELDS):
        raise ModuleError("Provide at least one supported field to update.", "invalid_arguments")
    provider_id = validate.identifier(provider_id)
    with service._records(root, write=True) as db:
        previous = service._row(db, "providers", provider_id)
        service._require_active(previous, "provider")
        fields = {field: previous[field] for field in _FIELDS} | changes
        values = _values(db, provider_id, **fields)
        if values != tuple(previous[field] for field in ("name", "name_key", "description", "notes")):
            db.execute("UPDATE providers SET name=?, name_key=?, description=?, notes=?, updated_at=? WHERE id=?",
                       (*values, validate.utc_now(), provider_id))
        return _provider(service._row(db, "providers", provider_id))


@protect
def change_provider_lifecycle(root, provider_id, *, deleted, expected_updated_at=None):
    return _provider(service._change_lifecycle(root, "providers", provider_id, deleted=deleted,
                                               expected_updated_at=expected_updated_at))
