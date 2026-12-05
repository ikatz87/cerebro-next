"""Store direct concept classifications in Learning without Graph delivery."""

from cerebro.mutation import protect
from cerebro.module_sdk import ModuleError

from .areas import read_area_record
from .concepts import CONCEPT_LIST_FIELDS, read_concept_record
from .migrations import utc_now
from .service import installed_workspace
from .storage import transaction
from .validation import page, validate_page


def _require_active(record, entity):
    if record["deleted_at"] is not None:
        raise ModuleError(f"The {entity} is in Trash.", f"{entity}_deleted")


@protect
def add_area(root, concept_id, area_id):
    with installed_workspace(root, write=True) as canonical, transaction(canonical, write=True) as (connection, _):
        _require_active(read_concept_record(connection, concept_id), "concept")
        _require_active(read_area_record(connection, area_id), "area")
        changed = connection.execute(
            "INSERT INTO concept_areas (concept_id, area_id, created_at) VALUES (?, ?, ?) "
            "ON CONFLICT(concept_id, area_id) DO UPDATE SET deleted_at=NULL "
            "WHERE concept_areas.deleted_at IS NOT NULL",
            (concept_id, area_id, utc_now()),
        ).rowcount
        return _membership_result(connection, concept_id, area_id, changed=bool(changed))


@protect
def remove_area(root, concept_id, area_id):
    with installed_workspace(root, write=True) as canonical, transaction(canonical, write=True) as (connection, _):
        # Retained endpoints can be explicitly unlinked before they are restored.
        read_concept_record(connection, concept_id)
        read_area_record(connection, area_id)
        changed = connection.execute(
            "UPDATE concept_areas SET deleted_at=? WHERE concept_id=? AND area_id=? AND deleted_at IS NULL",
            (utc_now(), concept_id, area_id),
        ).rowcount
        return _membership_result(connection, concept_id, area_id, changed=bool(changed))


def _membership_result(connection, concept_id, area_id, *, changed):
    row = connection.execute(
        "SELECT created_at, deleted_at FROM concept_areas WHERE concept_id=? AND area_id=?",
        (concept_id, area_id),
    ).fetchone()
    timestamps = dict(row) if row is not None else {"created_at": None, "deleted_at": None}
    return {"concept_id": concept_id, "area_id": area_id, "changed": changed, **timestamps}


def list_concept_areas(root, concept_id, *, limit=50, offset=0):
    validate_page(limit, offset)
    with installed_workspace(root) as canonical, transaction(canonical) as (connection, _):
        _require_active(read_concept_record(connection, concept_id), "concept")
        rows = connection.execute(
            "SELECT * FROM knowledge_areas WHERE deleted_at IS NULL AND id IN ("
            " SELECT area_id FROM concept_areas WHERE concept_id=? AND deleted_at IS NULL"
            ") ORDER BY name_key, id LIMIT ? OFFSET ?",
            (concept_id, limit + 1, offset),
        ).fetchall()
    return page([dict(row) for row in rows], limit, offset)


def list_area_concepts(root, area_id, *, limit=50, offset=0):
    validate_page(limit, offset)
    with installed_workspace(root) as canonical, transaction(canonical) as (connection, _):
        _require_active(read_area_record(connection, area_id), "area")
        rows = connection.execute(
            f"SELECT {CONCEPT_LIST_FIELDS} FROM concepts WHERE deleted_at IS NULL AND id IN ("
            " SELECT concept_id FROM concept_areas WHERE area_id=? AND deleted_at IS NULL"
            ") ORDER BY namespace, name_key, id LIMIT ? OFFSET ?",
            (area_id, limit + 1, offset),
        ).fetchall()
    return page([dict(row) for row in rows], limit, offset)
