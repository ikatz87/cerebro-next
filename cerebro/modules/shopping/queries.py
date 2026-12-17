"""Read bounded, deterministic Shopping projections."""

from cerebro.modules.text_search import register_text_rank
from cerebro.module_sdk import ModuleError
from cerebro.modules.notes.queries import DEFAULT_LIMIT, MAX_LIMIT, MAX_OFFSET
from cerebro.modules.notes.validation import text, utc_day

from . import validation as valid
from .records import ITEM_FIELDS, LIST_FIELDS, by_id, item_fields, item_record, list_identity, list_record, resolve_list
from .storage import database

_SHORT_ITEM = ("id", "name", "quantity", "unit")
_STANDARD_ITEM = (*_SHORT_ITEM, "category", "note", "brand", "target_price", "currency", "url")
_HISTORY_ITEM = (*_SHORT_ITEM, "purchased_at", "purchase_price", "currency")


def _page(limit, offset, last, view):
    if last is not None and (limit is not None or offset is not None):
        raise ModuleError("--last cannot be combined with --limit or --offset.", "invalid_arguments")
    size = last if last is not None else DEFAULT_LIMIT if limit is None else limit
    skip = 0 if offset is None else offset
    if type(size) is not int or not 1 <= size <= MAX_LIMIT or type(skip) is not int or not 0 <= skip <= MAX_OFFSET:
        raise ModuleError(f"Limit must be 1–{MAX_LIMIT} and offset 0–{MAX_OFFSET}.", "invalid_pagination")
    if view not in ("short", "standard", "full"):
        raise ModuleError("Use a short, standard or full view.", "invalid_arguments")
    return size, skip


def _summary(items, count, limit, offset, filters):
    following = offset + len(items)
    return {"items": items, "matching_count": count, "returned_count": len(items), "limit": limit,
            "offset": offset, "next_offset": following if items and following < count and following <= MAX_OFFSET
            else None, "filters": filters}


def _fetch_page(db, columns, source, conditions, parameters, order, limit, offset):
    where = " AND ".join(conditions)
    total = db.execute(f"SELECT count(*) FROM {source} WHERE {where}", parameters).fetchone()[0]
    rows = db.execute(
        f"SELECT {columns} FROM {source} WHERE {where} ORDER BY {order} LIMIT :limit OFFSET :offset",
        {**parameters, "limit": limit, "offset": offset},
    ).fetchall()
    return rows, total


def _metadata_filters(db, conditions, filters, parameters, *, category, category_column, list_type):
    if category is not None:
        db.create_function("shopping_fold", 1, valid.fold, deterministic=True)
        filters["category"] = valid.category(category)
        parameters["category"] = valid.fold(filters["category"])
        conditions.append(f"shopping_fold({category_column})=:category")
    if list_type is not None:
        filters["type"] = parameters["type"] = valid.list_type(list_type)
        conditions.append("l.type=:type")


def lists(root, *, query=None, category=None, list_type=None, limit=None, offset=None, last=None, view="short", trash=False):
    limit, offset = _page(limit, offset, last, view)
    conditions = ["l.deleted_at IS NOT NULL" if trash else "l.deleted_at IS NULL"]
    filters, parameters = {}, {}
    columns = {
        "short": "l.id, l.name",
        "standard": """l.id, l.name, l.type, l.category, l.updated_at,
            (SELECT count(*) FROM items i WHERE i.list_id=l.id AND i.deleted_at IS NULL
             AND i.purchased_at IS NULL) AS pending_count,
            (SELECT count(*) FROM items i WHERE i.list_id=l.id AND i.deleted_at IS NULL
             AND i.purchased_at IS NOT NULL) AS purchased_count""",
        "full": ", ".join(f"l.{key}" for key in LIST_FIELDS),
    }[view]
    if trash and view == "standard":
        columns += ", l.deleted_at"
    order = "l.updated_at DESC, l.id"
    with database(root) as db:
        _metadata_filters(db, conditions, filters, parameters, category=category, category_column="l.category",
                          list_type=list_type)
        if query is not None:
            filters["query"] = text(query, "Query", 256, multiline=True).strip()
            parameters["term"] = valid.fold(filters["query"])
            register_text_rank(db)
            rank = "human_text_rank(:term, l.name_key)"
            conditions.append(f"{rank} IS NOT NULL")
            order = f"{rank}, {order}"
        rows, count = _fetch_page(db, columns, "lists l", conditions, parameters, order, limit, offset)
    return _summary([dict(row) for row in rows], count, limit, offset, filters)


def _item_projection(view, mode, status):
    include_list = mode != "get"
    include_status = mode == "trash" or (mode in ("find", "get") and status != "pending")
    if view == "full":
        fields = ITEM_FIELDS
    elif view == "standard":
        fields = _STANDARD_ITEM + ("purchased_at", "purchase_price") if status != "pending" else _STANDARD_ITEM
    elif mode == "history":
        fields = _HISTORY_ITEM
    else:
        fields = _SHORT_ITEM
    if mode == "trash" and view != "full":
        fields = (*fields, "deleted_at")
    columns = [f"i.{field}" for field in fields]
    if include_status and "purchased_at" not in fields:
        columns.append("i.purchased_at")
    if include_list:
        columns.extend(("l.id AS owning_id", "l.name AS owning_name"))
    return fields, ", ".join(columns), include_list, include_status


def _item_output(row, fields, view, include_list, include_status, mode):
    result = item_record(row) if view == "full" else item_fields(row, fields, omit_null=True)
    if mode == "history" and view != "full" and row["purchase_price"] is None:
        result.pop("currency", None)
        if view == "standard" and row["target_price"] is not None:
            result["currency"] = row["currency"]
    if include_list:
        result["list"] = {"id": row["owning_id"], "name": row["owning_name"]}
    if include_status:
        result["status"] = "purchased" if row["purchased_at"] else "pending"
    return result


def _history_dates(conditions, filters, parameters, first, last):
    for key, value, comparison, suffix in (("from", first, ">=", ""), ("to", last, "<=", "T23:59:59.999999Z")):
        if value is not None:
            filters[key] = utc_day(value, f"--{key}")
            parameters[key] = filters[key] + suffix
            conditions.append(f"i.purchased_at {comparison} :{key}")
    if "from" in filters and "to" in filters and filters["from"] > filters["to"]:
        raise ModuleError("The end date must be at or after the start date.", "invalid_time_range")


def items(root, *, mode, selector=None, query=None, category=None, list_type=None, status=None, first=None,
          last_date=None, limit=None, offset=None, last=None, view="short"):
    limit, offset = _page(limit, offset, last, view)
    if mode == "find" and all(value is None for value in (query, category, selector, list_type, status)):
        raise ModuleError("Provide --query or at least one filter.", "invalid_arguments")
    if status is None:
        status = "purchased" if mode == "history" else "pending"
    if status not in ("pending", "purchased", "all"):
        raise ModuleError("Use pending, purchased or all for status.", "invalid_arguments")
    filters = {"status": status}
    parameters = {}
    deletion = "IS NOT NULL" if mode == "trash" else "IS NULL"
    conditions = [f"i.deleted_at {deletion}"]
    if mode != "trash":
        conditions.append("l.deleted_at IS NULL")
    if status != "all":
        conditions.append("i.purchased_at IS NULL" if status == "pending" else "i.purchased_at IS NOT NULL")
    fields, columns, include_list, include_status = _item_projection(view, mode, status)
    order = "i.purchased_at DESC, i.id" if mode == "history" else "i.updated_at DESC, i.id"
    with database(root) as db:
        _metadata_filters(db, conditions, filters, parameters, category=category, category_column="i.category",
                          list_type=list_type)
        if query is not None:
            filters["query"] = text(query, "Query", 256, multiline=True).strip()
            parameters["term"] = valid.fold(filters["query"])
            register_text_rank(db)
            rank = "human_text_rank(:term, i.name_key, i.brand_key, i.note)"
            conditions.append(f"{rank} IS NOT NULL")
            order = f"{rank}, {order}"
        if selector is not None:
            shopping_list = resolve_list(db, selector)
            if mode != "get":
                filters["list"] = list_identity(shopping_list)
            parameters["list_id"] = shopping_list["id"]
            conditions.append("i.list_id=:list_id")
        if mode == "history":
            _history_dates(conditions, filters, parameters, first, last_date)
        rows, count = _fetch_page(db, columns, "items i JOIN lists l ON l.id=i.list_id",
                                  conditions, parameters, order, limit, offset)
    results = [_item_output(row, fields, view, include_list, include_status, mode) for row in rows]
    page = _summary(results, count, limit, offset, filters)
    if mode == "get":
        page["list"] = list_record(shopping_list) if view == "full" else list_identity(shopping_list)
    return page


def get_list(root, list_id, *, include_deleted=False):
    with database(root) as db:
        return list_record(by_id(db, "list", valid.identifier(list_id), include_deleted=include_deleted))


def get_item(root, item_id, *, include_deleted=False):
    with database(root) as db:
        item = by_id(db, "item", valid.identifier(item_id), include_deleted=include_deleted)
        owning_list = by_id(db, "list", item["list_id"], include_deleted=include_deleted)
        return {**item_record(item), "list_deleted_at": owning_list["deleted_at"]}
