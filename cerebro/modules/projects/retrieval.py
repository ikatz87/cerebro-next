"""Read-only project memory aggregates and bounded context packages."""

from cerebro.module_sdk import ModuleError

from .fields import RecordType
from .records import DateField, View, _filters, _select_records, _selection, _validate_page
from .service import _get, _identifier
from .storage import transaction


RECENT_LIMIT = 10
CONTEXT_LIMIT = 20
DEFAULT_MAX_CHARS = 12000
MAX_CHARS = 1_000_000
_BUDGET_FIELDS = ("title", "content", "content_preview", "source", "created_by")


def _statistics(db, project_id):
    groups = db.execute(
        "SELECT record_type, deleted_at IS NOT NULL AS deleted, COUNT(*) AS count, "
        "MIN(created_at) AS earliest_created, MAX(created_at) AS latest_created, "
        "MAX(updated_at) AS latest_updated FROM project_records WHERE project_id = ? "
        "GROUP BY record_type, deleted",
        (project_id,),
    ).fetchall()
    by_type = {kind.value: {"total": 0, "active": 0, "deleted": 0} for kind in RecordType}
    for group in groups:
        counts = by_type[group["record_type"]]
        counts["total"] += group["count"]
        counts["deleted" if group["deleted"] else "active"] = group["count"]
    active = sum(counts["active"] for counts in by_type.values())
    deleted = sum(counts["deleted"] for counts in by_type.values())
    return {
        "total_records": active + deleted,
        "active_records": active,
        "deleted_records": deleted,
        "counts_by_type": by_type,
        "earliest_record_created_at": min((group["earliest_created"] for group in groups), default=None),
        "latest_record_created_at": max((group["latest_created"] for group in groups), default=None),
        "latest_record_updated_at": max((group["latest_updated"] for group in groups), default=None),
        "latest_active_record_created_at": max(
            (group["latest_created"] for group in groups if not group["deleted"]), default=None,
        ),
        "latest_active_record_updated_at": max(
            (group["latest_updated"] for group in groups if not group["deleted"]), default=None,
        ),
        "active_type_distribution": {
            kind: counts["active"] / active if active else 0.0 for kind, counts in by_type.items()
        },
    }


def _summary(stats):
    return {
        "active_records": stats["active_records"],
        "deleted_records": stats["deleted_records"],
        "active_counts_by_type": {kind: counts["active"] for kind, counts in stats["counts_by_type"].items()},
        "latest_active_record_created_at": stats["latest_active_record_created_at"],
        "latest_active_record_updated_at": stats["latest_active_record_updated_at"],
    }


def summary(root, project_id):
    project_id = _identifier(project_id)
    with transaction(root) as db:
        project = _get(db, project_id)
        return {"project": project, "memory": _summary(_statistics(db, project_id))}


def stats(root, project_id):
    project_id = _identifier(project_id)
    with transaction(root) as db:
        _get(db, project_id)
        return {"project_id": project_id, **_statistics(db, project_id)}


def context(root, project_id, *, record_type=None, types=None, query=None, from_date=None, to_date=None,
            date_field=DateField.CREATED, sort=DateField.UPDATED, limit=CONTEXT_LIMIT,
            view=View.STANDARD, max_chars=DEFAULT_MAX_CHARS):
    project_id = _identifier(project_id)
    _validate_page(limit)
    if type(max_chars) is not int or not 1 <= max_chars <= MAX_CHARS:
        raise ModuleError(f"Max characters must be 1–{MAX_CHARS}.", "invalid_arguments")
    filters = _filters(record_type=record_type, types=types, query=query, from_date=from_date,
                       to_date=to_date, date_field=date_field)
    with transaction(root) as db:
        project = _get(db, project_id)
        memory = _summary(_statistics(db, project_id))
        selection = _selection(db, project_id, filters)
        where, parameters, _, _ = selection
        matching = db.execute(f"SELECT COUNT(*) FROM project_records WHERE {where}", parameters).fetchone()[0]
        items = []
        used = 0
        for record in _select_records(db, selection, limit=limit, sort=sort, view=view):
            size = sum(len(record.get(field) or "") for field in _BUDGET_FIELDS)
            if used + size > max_chars:
                break
            items.append(record)
            used += size
    omitted_by_limit = max(0, matching - limit)
    omitted_by_budget = min(matching, limit) - len(items)
    previews_truncated = sum(item.get("content_truncated", False) for item in items)
    return {
        "project": project, "memory": memory, "records": items,
        "filters": filters | {"sort": DateField(sort).value, "view": View(view).value,
                              "limit": limit, "max_chars": max_chars, "include_deleted": False},
        "matching_count": matching, "returned_count": len(items), "used_chars": used,
        "truncation": {
            "omitted_count": omitted_by_limit + omitted_by_budget,
            "omitted_by_limit": omitted_by_limit,
            "omitted_by_budget": omitted_by_budget,
            "previews_truncated": previews_truncated,
        },
    }
