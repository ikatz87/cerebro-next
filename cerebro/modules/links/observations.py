"""Timestamped findings stored with their parent Links."""

from datetime import datetime
import re
from uuid import uuid4

from cerebro.modules.text_search import bind_text_rank, register_text_rank
from cerebro.mutation import protect
from cerebro.module_sdk import ModuleError

from .service import _format_timestamp, _get as _get_link, _text, _timestamp, _uuid
from .storage import transaction

MAX_CONTENT_BYTES = 16 * 1024
_OBSERVED_AT = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T(?:[01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]"
    r"(?:\.[0-9]{1,6})?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)
_SELECT = "SELECT o.* FROM link_observations AS o JOIN links AS l ON l.id = o.link_id"


def _content(value):
    value = _text(value, "Observation content")
    if len(value.encode("utf-8")) > MAX_CONTENT_BYTES:
        raise ModuleError("Observation content must be at most 16 KiB of UTF-8 text.", "invalid_arguments")
    return value


def _observed_at(value):
    try:
        if not isinstance(value, str) or not _OBSERVED_AT.fullmatch(value):
            raise ValueError
        return _format_timestamp(datetime.fromisoformat(value))
    except (ValueError, OverflowError) as exc:
        raise ModuleError(
            "Use a valid ISO 8601 timestamp with Z or a UTC offset, e.g. 2026-11-22T15:30:00Z.",
            "invalid_observed_at",
        ) from exc


def _get(db, observation_id, *, include_deleted=False):
    observation_id = _uuid(observation_id, "observation")
    row = db.execute(
        "SELECT o.*, l.deleted_at AS parent_deleted_at FROM link_observations AS o "
        "JOIN links AS l ON l.id = o.link_id WHERE o.id = ?",
        (observation_id,),
    ).fetchone()
    if row is None:
        raise ModuleError("Observation was not found in this workspace.", "observation_not_found")
    record = dict(row)
    if record.pop("parent_deleted_at") is not None:
        raise ModuleError("Restore the parent Link before accessing this observation.", "link_deleted")
    if record["deleted_at"] is not None and not include_deleted:
        raise ModuleError("Observation is in Trash. Use --include-deleted or restore it.", "observation_deleted")
    return record


@protect
def create_observation(root, *, link_id, content, observed_at=None):
    content = _content(content)
    observed_at = _observed_at(observed_at) if observed_at is not None else None
    observation_id = str(uuid4())
    with transaction(root, write=True) as db:
        link = _get_link(db, link_id)
        stamp = _timestamp()
        db.execute(
            "INSERT INTO link_observations (id, link_id, content, observed_at, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (observation_id, link["id"], content, observed_at or stamp, stamp, stamp),
        )
        return _get(db, observation_id)


def get_observation(root, observation_id, *, include_deleted=False):
    with transaction(root) as db:
        return _get(db, observation_id, include_deleted=include_deleted)


def list_observations(root, *, link_id=None, text=None):
    query = _SELECT + " WHERE o.deleted_at IS NULL AND l.deleted_at IS NULL"
    parameters = []
    with transaction(root) as db:
        if link_id is not None:
            link = _get_link(db, link_id, include_deleted=True)
            query += " AND o.link_id = ?"
            parameters.append(link["id"])
        order = "o.observed_at DESC, o.id ASC"
        if text is not None:
            register_text_rank(db)
            term = _text(text, "Search text")
            rank = bind_text_rank(parameters, term, "o.content")
            parameters.append(term)
            query += f" AND {rank} IS NOT NULL"
            order = f"{rank}, {order}"
        query += f" ORDER BY {order}"
        return [dict(row) for row in db.execute(query, parameters)]


@protect
def update_observation(root, observation_id, *, content=None, observed_at=None):
    content = _content(content) if content is not None else None
    observed_at = _observed_at(observed_at) if observed_at is not None else None
    with transaction(root, write=True) as db:
        current = _get(db, observation_id)
        content = current["content"] if content is None else content
        observed_at = current["observed_at"] if observed_at is None else observed_at
        if (content, observed_at) == (current["content"], current["observed_at"]):
            return current
        db.execute(
            "UPDATE link_observations SET content = ?, observed_at = ?, updated_at = ? WHERE id = ?",
            (content, observed_at, _timestamp(current["updated_at"]), current["id"]),
        )
        return _get(db, current["id"])


def _set_deleted(root, observation_id, *, deleted, expected_updated_at=None):
    with transaction(root, write=True) as db:
        current = _get(db, observation_id, include_deleted=True)
        if (current["deleted_at"] is not None) == deleted:
            return current
        if expected_updated_at is not None and current["updated_at"] != expected_updated_at:
            raise ModuleError("Observation changed during confirmation. Review it and retry.", "observation_changed")
        stamp = _timestamp(current["updated_at"])
        db.execute(
            "UPDATE link_observations SET deleted_at = ?, updated_at = ? WHERE id = ?",
            (stamp if deleted else None, stamp, current["id"]),
        )
        return _get(db, current["id"], include_deleted=True)


@protect
def delete_observation(root, observation_id, *, expected_updated_at=None):
    return _set_deleted(root, observation_id, deleted=True, expected_updated_at=expected_updated_at)


@protect
def restore_observation(root, observation_id):
    return _set_deleted(root, observation_id, deleted=False)
