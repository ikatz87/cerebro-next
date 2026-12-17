"""Bounded, read-only projections over authoritative Learning records."""

from cerebro.modules.text_search import register_text_rank
from cerebro.module_sdk import ModuleError

from .areas import read_area_record
from .classification import _require_active
from .concepts import read_concept_record
from .evidence import SESSION_JOIN, SESSION_STATE
from .migrations import PROGRESS_STATUSES
from .progress import _current
from .service import installed_workspace
from .storage import transaction
from .validation import normalized_text_key, page, validate_page, validate_text


PREVIEW_LIMIT = 160
DESCRIPTION_LIMIT = 512
SOURCE_REF_LIMIT = 256
RESULT_LIMIT = 160
CONTEXT_MAX_LIMIT = 50
AREAS_DEFAULT_LIMIT = 20
ACTIVITY_DEFAULT_LIMIT = 10

DECLARED_STATUS = "coalesce(p.status, 'not_started')"
MATCH_RANK = """
CASE WHEN c.name_key = :query THEN 0 ELSE
    CASE instr(c.name_key, :query)
        WHEN 0 THEN CASE
            WHEN instr(learning_text_key(c.description), :query) > 0 THEN 3
            WHEN human_text_rank(:query, c.name_key, learning_text_key(c.description)) IS NOT NULL THEN 4
        END
        WHEN 1 THEN 1
        ELSE 2
    END
END
"""


def _search_statement(*, has_query, has_area, has_status):
    filters = ["c.deleted_at IS NULL"]
    if has_area:
        filters.append("c.id IN (SELECT concept_id FROM concept_areas "
                       "WHERE area_id=:area AND deleted_at IS NULL)")
    if has_status:
        filters.append(f"{DECLARED_STATUS} = :status")
    rank = MATCH_RANK if has_query else "0"
    return f"""
        WITH matches AS (
            SELECT c.id, c.name, c.name_key, c.namespace, c.description,
                   {DECLARED_STATUS} AS progress_status, {rank} AS match_rank
            FROM concepts c LEFT JOIN concept_progress p ON p.concept_id=c.id
            WHERE {" AND ".join(filters)}
        )
        SELECT id, name, namespace, substr(description, 1, {PREVIEW_LIMIT}) AS description_preview,
               length(description) > {PREVIEW_LIMIT} AS description_truncated, progress_status
        FROM matches WHERE match_rank IS NOT NULL
        ORDER BY match_rank, name_key, namespace, id LIMIT :fetch OFFSET :offset
    """


def search_concepts(root, query, *, area=None, status=None, limit=50, offset=0):
    validate_page(limit, offset)
    key = normalized_text_key(validate_text(query, "search query", 4000, entity="search_query", multiline=True))
    if status is not None and status not in PROGRESS_STATUSES:
        raise ModuleError(f"Expected progress status: {', '.join(PROGRESS_STATUSES)}.", "invalid_progress_status")
    if not key and area is None and status is None:
        raise ModuleError("Supply a search query or at least one filter.", "empty_search")
    statement = _search_statement(has_query=bool(key), has_area=area is not None, has_status=status is not None)
    with installed_workspace(root) as canonical, transaction(canonical) as (connection, _):
        if area is not None:
            _require_active(read_area_record(connection, area), "area")
        if key:
            register_text_rank(connection)
            connection.create_function("learning_text_key", 1, normalized_text_key, deterministic=True)
        rows = connection.execute(statement, {
            "query": key, "area": area, "status": status, "fetch": limit + 1, "offset": offset,
        }).fetchall()
    return page([_text_flags(row, "description_truncated") for row in rows], limit, offset)


AREAS_QUERY = """
    SELECT a.id, a.name, a.parent_id
    FROM concept_areas m JOIN knowledge_areas a ON a.id=m.area_id
    WHERE m.concept_id=? AND m.deleted_at IS NULL AND a.deleted_at IS NULL
    ORDER BY a.name_key, a.id LIMIT ? OFFSET ?
"""
SESSIONS_QUERY = """
    SELECT s.id, s.title, s.activity_at, s.duration_minutes
    FROM session_concepts m JOIN learning_sessions s ON s.id=m.session_id
    WHERE m.concept_id=? AND m.deleted_at IS NULL AND s.deleted_at IS NULL
    ORDER BY s.activity_at DESC, s.id LIMIT ? OFFSET ?
"""
EVIDENCE_QUERY = f"""
    SELECT e.id, e.title, e.evidence_type, substr(e.result, 1, {RESULT_LIMIT}) AS result,
           coalesce(length(e.result) > {RESULT_LIMIT}, 0) AS result_truncated,
           e.occurred_at, e.session_id, {SESSION_STATE}
    FROM evidence_concepts m JOIN learning_evidence e ON e.id=m.evidence_id
    {SESSION_JOIN}
    WHERE m.concept_id=? AND m.deleted_at IS NULL AND e.deleted_at IS NULL
    ORDER BY e.occurred_at DESC, e.id LIMIT ? OFFSET ?
"""


def _text_flags(row, *fields):
    result = dict(row)
    for field in fields:
        result[field] = bool(result[field])
    return result


def _context_page(connection, statement, concept_id, limit, offset, *flags):
    rows = connection.execute(statement, (concept_id, limit + 1, offset)).fetchall()
    result = page([_text_flags(row, *flags) for row in rows], limit, offset)
    return {**result, "returned_count": len(result["items"]), "has_more": result["next_offset"] is not None}


def _concept_summary(record):
    result = {field: record[field] for field in ("id", "name", "namespace", "content_revision", "source_kind")}
    for field, limit in (("description", DESCRIPTION_LIMIT), ("source_ref", SOURCE_REF_LIMIT)):
        text = record[field]
        result[field] = None if text is None else text[:limit]
        result[f"{field}_truncated"] = text is not None and len(text) > limit
    return result


def concept_context(root, concept_id, *, areas_limit=AREAS_DEFAULT_LIMIT, areas_offset=0,
                    sessions_limit=ACTIVITY_DEFAULT_LIMIT, sessions_offset=0,
                    evidence_limit=ACTIVITY_DEFAULT_LIMIT, evidence_offset=0):
    for limit, offset in ((areas_limit, areas_offset), (sessions_limit, sessions_offset),
                          (evidence_limit, evidence_offset)):
        validate_page(limit, offset)
        if limit > CONTEXT_MAX_LIMIT:
            raise ModuleError(f"Context collection limits must be from 1 to {CONTEXT_MAX_LIMIT}.",
                              "invalid_pagination")
    with installed_workspace(root) as canonical, transaction(canonical) as (connection, _):
        concept = read_concept_record(connection, concept_id)
        _require_active(concept, "concept")
        progress, _ = _current(connection, concept_id)
        return {
            "concept": _concept_summary(concept),
            "progress": {field: progress[field] for field in ("status", "updated_at")},
            "areas": _context_page(connection, AREAS_QUERY, concept_id, areas_limit, areas_offset),
            "sessions": _context_page(connection, SESSIONS_QUERY, concept_id, sessions_limit, sessions_offset),
            "evidence": _context_page(connection, EVIDENCE_QUERY, concept_id, evidence_limit, evidence_offset,
                                      "result_truncated"),
        }
