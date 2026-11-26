"""Bounded, deterministic Assets discovery queries."""

from cerebro.module_sdk import ModuleError
from cerebro.modules.notes.queries import DEFAULT_LIMIT, MAX_LIMIT, MAX_OFFSET


def checked_page(limit, offset, last, view="short"):
    if last is not None and (limit is not None or offset is not None):
        raise ModuleError("--last cannot be combined with --limit or --offset.", "invalid_arguments")
    size = last if last is not None else DEFAULT_LIMIT if limit is None else limit
    skip = 0 if offset is None else offset
    if type(size) is not int or not 1 <= size <= MAX_LIMIT or type(skip) is not int or not 0 <= skip <= MAX_OFFSET:
        raise ModuleError(f"Limit must be 1–{MAX_LIMIT} and offset 0–{MAX_OFFSET}.", "invalid_pagination")
    if view not in ("short", "standard", "full"):
        raise ModuleError("Use a short, standard or full view.", "invalid_arguments")
    return size, skip


def fetch_page(db, columns, source, conditions, parameters, order, limit, offset):
    where = " WHERE " + " AND ".join(conditions) if conditions else ""
    total = db.execute(f"SELECT count(*) FROM {source}{where}", parameters).fetchone()[0]
    rows = db.execute(
        f"SELECT {columns} FROM {source}{where} ORDER BY {order} LIMIT ? OFFSET ?",
        (*parameters, limit, offset),
    ).fetchall()
    return rows, total


def page_result(items, count, limit, offset, filters):
    following = offset + len(items)
    return {
        "items": items, "matching_count": count, "returned_count": len(items), "limit": limit,
        "offset": offset,
        "next_offset": following if items and following < count and following <= MAX_OFFSET else None,
        "filters": filters,
    }
