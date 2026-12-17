"""Return bounded note views, literal text matches, and on-demand statistics."""

import json

from cerebro.module_sdk import ModuleError
from cerebro.modules.text_search import tolerant_text

from . import validation
from .records import PREVIEW_LENGTH, SHORT_FIELDS, STANDARD_FIELDS, get_record, record, validate_view, view_record
from .storage import database

DEFAULT_LIMIT = 20
MAX_LIMIT = 100
MAX_OFFSET = 1_000_000

_VISIBLE = "deleted_at IS NULL"
_MATCH_RANK = """CASE
    WHEN instr({fold}(title), :{term}) > 0 THEN 1
    WHEN instr({fold}(content), :{term}) > 0 THEN 2
    WHEN instr({fold}(category), :{term}) > 0 THEN 3
    WHEN EXISTS (SELECT 1 FROM json_each(notes.tags) WHERE instr({fold}(value), :{term}) > 0) THEN 4
END"""
_SEARCH_RANK = "coalesce({}, 4 + {})".format(
    _MATCH_RANK.format(fold="notes_fold", term="term"),
    _MATCH_RANK.format(fold="notes_tolerant", term="tolerant_term"),
)


def get_note(root, note_id, *, include_deleted=False, view="full"):
    identifier = validation.note_id(note_id)
    validate_view(view)
    with database(root) as db:
        return view_record(get_record(db, identifier, include_deleted=include_deleted), view)


def _filter_conditions(trash, category, tags, pinned, dates):
    conditions = ["deleted_at IS NOT NULL" if trash else _VISIBLE]
    filters = {}
    parameters = {}
    if category is not None:
        filters["category"] = validation.category(category)
        parameters["category"] = validation.fold(filters["category"])
        conditions.append("notes_fold(category) = :category")
    requested_tags = validation.tags(tags)
    if requested_tags:
        filters["tags"] = requested_tags
        parameters["tags"] = json.dumps(requested_tags, ensure_ascii=False)
        conditions.append(
            "NOT EXISTS (SELECT 1 FROM json_each(:tags) AS wanted "
            "WHERE wanted.value NOT IN (SELECT value FROM json_each(notes.tags)))"
        )
    if pinned is not None:
        filters["pinned"] = parameters["pinned"] = validation.pinned(pinned)
        conditions.append("pinned = :pinned")
    for field in ("created", "updated"):
        first, last = (f"{field}_{bound}" for bound in ("from", "to"))
        for name, comparison, suffix in ((first, ">=", ""), (last, "<=", "T23:59:59.999999Z")):
            if dates[name] is not None:
                filters[name] = validation.utc_day(dates[name], name.replace("_", " ").capitalize())
                parameters[name] = filters[name] + suffix
                conditions.append(f"{field}_at {comparison} :{name}")
        if first in filters and last in filters and filters[first] > filters[last]:
            raise ModuleError("The end date must be at or after the start date.", "invalid_time_range")
    return " AND ".join(conditions), filters, parameters


def _columns(view):
    if view == "short":
        return ", ".join(SHORT_FIELDS)
    if view == "full":
        return "notes.*"
    return ", ".join(STANDARD_FIELDS) + (
        ", substr(content, 1, :preview_length) AS content_preview, "
        "length(content) > :preview_length AS content_truncated"
    )


def _page_item(row, view, term, preview_length):
    if view == "short":
        return row
    if view == "standard" and term is None:
        return {**record(row), "content_truncated": bool(row["content_truncated"])}
    return view_record(record(row), view, term, preview_length=preview_length)


def list_notes(root, *, query=None, category=None, tags=None, pinned=None, trash=False,
               created_from=None, created_to=None, updated_from=None, updated_to=None,
               limit=DEFAULT_LIMIT, offset=0, view="short", require_filter=False, preview_length=PREVIEW_LENGTH):
    if type(limit) is not int or not 1 <= limit <= MAX_LIMIT or type(offset) is not int or not 0 <= offset <= MAX_OFFSET:
        raise ModuleError(f"Limit must be 1–{MAX_LIMIT} and offset 0–{MAX_OFFSET}.", "invalid_pagination")
    validate_view(view)
    dates = {"created_from": created_from, "created_to": created_to, "updated_from": updated_from,
             "updated_to": updated_to}
    where, filters, parameters = _filter_conditions(trash, category, tags, pinned, dates)
    term = None
    parameters.update(limit=limit, offset=offset, preview_length=preview_length)
    if query is not None:
        filters["query"] = validation.text(query, "Query", validation.QUERY_LIMIT, multiline=True).strip()
        parameters["term"] = term = validation.fold(filters["query"])
        parameters["tolerant_term"] = tolerant_text(term)
    if require_filter and not filters:
        raise ModuleError("Provide --query or at least one metadata filter.", "invalid_arguments")

    with database(root) as db:
        db.create_function("notes_fold", 1, validation.fold, deterministic=True)
        if term is None:
            columns = _columns(view)
            count = db.execute(f"SELECT count(*) FROM notes WHERE {where}", parameters).fetchone()[0]
            rows = db.execute(
                f"SELECT {columns} FROM notes WHERE {where} ORDER BY updated_at DESC, id LIMIT :limit OFFSET :offset",
                parameters,
            ).fetchall()
        else:
            db.create_function("notes_tolerant", 1, tolerant_text, deterministic=True)
            # Keep the ranked snapshot narrow, then read only the requested page's records.
            rows = db.execute(
                f"""WITH ranked AS MATERIALIZED (
                        SELECT id, updated_at, {_SEARCH_RANK} AS relevance FROM notes WHERE {where}
                    ), matches AS (SELECT * FROM ranked WHERE relevance IS NOT NULL),
                    page AS (
                        SELECT * FROM matches ORDER BY relevance, updated_at DESC, id LIMIT :limit OFFSET :offset
                    ), totals AS (SELECT count(*) AS matching_count FROM matches)
                    SELECT {_search_columns(view)}, totals.matching_count FROM totals
                    LEFT JOIN page ON 1 LEFT JOIN notes ON notes.id = page.id
                    ORDER BY page.relevance, page.updated_at DESC, page.id""",
                parameters,
            ).fetchall()
            count = rows[0]["matching_count"]
    items = []
    for row in rows:
        fields = dict(row)
        fields.pop("matching_count", None)
        if fields["id"] is not None:
            items.append(_page_item(fields, view, term, preview_length))
    following = offset + len(items)
    return {"items": items, "matching_count": count, "returned_count": len(items), "limit": limit,
            "offset": offset, "next_offset": following if items and following < count and following <= MAX_OFFSET
            else None, "filters": filters}


def _search_columns(view):
    if view == "short":
        return ", ".join(f"notes.{field}" for field in SHORT_FIELDS)
    return "notes.*"


def statistics(root, *, limit=MAX_LIMIT):
    if type(limit) is not int or not 1 <= limit <= MAX_LIMIT:
        raise ModuleError(f"Limit must be 1–{MAX_LIMIT}.", "invalid_pagination")
    with database(root) as db:
        db.create_function("notes_fold", 1, validation.fold, deterministic=True)
        total, pinned, uncategorized = db.execute(
            f"SELECT count(*), count(*) FILTER (WHERE pinned), count(*) FILTER (WHERE category IS NULL) "
            f"FROM notes WHERE {_VISIBLE}"
        ).fetchone()
        categories = db.execute(
            f"SELECT min(category) AS category, count(*) AS count FROM notes WHERE {_VISIBLE} AND category IS NOT NULL "
            "GROUP BY notes_fold(category) ORDER BY count DESC, notes_fold(category) LIMIT ?", (limit + 1,),
        ).fetchall()
        tags = db.execute(
            f"SELECT value AS tag, count(*) AS count FROM notes, json_each(notes.tags) WHERE {_VISIBLE} "
            "GROUP BY value ORDER BY count DESC, value LIMIT ?", (limit + 1,),
        ).fetchall()
    return {"total": total, "pinned": pinned, "unpinned": total - pinned, "uncategorized": uncategorized,
            "categories": [dict(row) for row in categories[:limit]], "categories_truncated": len(categories) > limit,
            "tags": [dict(row) for row in tags[:limit]], "tags_truncated": len(tags) > limit, "limit": limit}
