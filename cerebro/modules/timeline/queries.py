"""Bounded flat discovery, hierarchy and chronological Timeline retrieval."""

import json

from cerebro.modules.text_search import bind_text_rank, register_text_rank
from cerebro.module_sdk import Graph, ModuleError
from cerebro.module_sdk.workspace import _inspect_workspace
from cerebro.modules.graph_adapters import entity_resolvers

from . import validation as v
from .service import current, record
from .storage import database


def budget(value):
    if type(value) is not int or not 2048 <= value <= 262144:
        v.invalid("Output budget must be 2048..262144 UTF-8 JSON bytes.")


def size(value):
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def bounded(items, *, limit, offset, total, output_budget, **metadata):
    budget(output_budget)
    result = {**metadata, "items": [], "total": total, "offset": offset, "next_offset": None,
              "truncated": False, "budget_bytes": output_budget}
    for item in items[:limit]:
        result["items"].append(item)
        # Reserve room for pagination metadata when enforcing the serialized budget.
        if size(result) + 64 > output_budget:
            result["items"].pop()
            break
    next_offset = offset + len(result["items"])
    result["truncated"] = next_offset < total
    result["next_offset"] = next_offset if result["truncated"] else None
    if result["truncated"] and not result["items"]:
        result["required_item_bytes"] = size(items[0]) if items else None
    if size(result) > output_budget:
        v.invalid("Metadata exceeds the requested budget. Increase output_budget.", "timeline_output_budget")
    return result


def shrink_page(page, target):
    """Retain accurate pagination when a composed response shares its budget."""
    while size(page) > target and page["items"]:
        page["items"].pop()
        if "entities" in page:
            keys = {item["entity_key"] for item in page["items"]}
            page["entities"] = {key: value for key, value in page["entities"].items() if key in keys}
        next_offset = page["offset"] + len(page["items"])
        page.update(truncated=next_offset < page["total"],
                    next_offset=next_offset if next_offset < page["total"] else None)
    return page


def hierarchy(db, timeline_id):
    rows = db.execute("SELECT id, title, parent_id FROM entities WHERE timeline_id=? AND kind='branch' "
                      "AND deleted_at IS NULL ORDER BY id LIMIT ?", (timeline_id, v.TRAVERSAL_LIMIT + 1)).fetchall()
    if len(rows) > v.TRAVERSAL_LIMIT:
        v.invalid("Hierarchy exceeds the safe traversal budget.", "timeline_traversal_limit")
    return {row["id"]: dict(row) for row in rows}


def ancestry(branches, branch_id):
    path, seen = [], set()
    while branch_id is not None:
        if branch_id in seen or branch_id not in branches:
            v.invalid("Hierarchy is inconsistent.", "invalid_timeline_hierarchy")
        seen.add(branch_id)
        path.append(branches[branch_id])
        branch_id = branches[branch_id]["parent_id"]
    return list(reversed(path))


def selected(db, entity_id, descendants):
    v.boolean(descendants)
    entity = current(db, entity_id)
    timeline_id = entity["id"] if entity["kind"] == "timeline" else entity["timeline_id"]
    branches = hierarchy(db, timeline_id)
    identifiers = {entity_id}
    if descendants and entity["kind"] != "event":
        if entity["kind"] == "timeline":
            identifiers.update(branches)
        else:
            children = {}
            for row in branches.values():
                children.setdefault(row["parent_id"], []).append(row["id"])
            pending = [entity_id]
            while pending:
                child = pending.pop()
                for identifier in children.get(child, ()):
                    if identifier in identifiers:
                        v.invalid("Hierarchy is inconsistent.", "invalid_timeline_hierarchy")
                    identifiers.add(identifier)
                    pending.append(identifier)
    return entity, timeline_id, identifiers


def list_entities(root, *, kind="timeline", query=None, timeline_id=None, limit=50, offset=0,
                  output_budget=16384, include_deleted=False):
    v.page(limit, offset)
    v.boolean(include_deleted)
    budget(output_budget)
    if kind not in (*v.KINDS, "all"):
        v.invalid("Unsupported Timeline kind.")
    if query is not None:
        query = v.text(query, 256)
    clauses, params = [], []
    if kind != "all":
        clauses.append("kind=?")
        params.append(kind)
    if not include_deleted:
        clauses.append("deleted_at IS NULL")
    if timeline_id is not None:
        v.identifier(timeline_id)
        clauses.append("(timeline_id=? OR id=?)")
        params.extend((timeline_id, timeline_id))
    order = "title, id"
    if query is not None:
        rank = bind_text_rank(params, query, "title", "description")
        clauses.append(f"{rank} IS NOT NULL")
        order = f"{rank}, {order}"
    where = " AND ".join(f"({clause})" for clause in clauses) or "1"
    with database(root) as db:
        if query is not None:
            register_text_rank(db)
        total = db.execute(f"SELECT count(*) FROM entities WHERE {where}", params).fetchone()[0]
        order_parameters = () if query is None else (query,)
        rows = db.execute(f"SELECT * FROM entities WHERE {where} ORDER BY {order} LIMIT ? OFFSET ?",
                          (*params, *order_parameters, limit, offset)).fetchall()
        items, cache = [], {}
        for row in rows:
            item = record(row)
            owner = row["id"] if row["kind"] == "timeline" else row["timeline_id"]
            if owner not in cache:
                # Include tombstones when reconstructing paths for Trash discovery.
                nodes = db.execute("SELECT id, title, parent_id FROM entities WHERE timeline_id=? "
                                   "AND kind='branch' LIMIT ?", (owner, v.TRAVERSAL_LIMIT + 1)).fetchall()
                if len(nodes) > v.TRAVERSAL_LIMIT:
                    v.invalid("Hierarchy exceeds the safe traversal budget.", "timeline_traversal_limit")
                cache[owner] = (current(db, owner, "timeline", include_deleted=True)["title"],
                                {node["id"]: dict(node) for node in nodes})
            title, branches = cache[owner]
            branch = row["parent_id"] if row["kind"] == "branch" else row["branch_id"]
            parts = [title, *(node["title"] for node in ancestry(branches, branch))]
            if row["kind"] != "timeline":
                parts.append(row["title"])
            item["path"] = " / ".join(parts)
            if len(item["path"].encode("utf-8")) > 65536:
                v.invalid("Contextual path exceeds the safe 65536-byte assembly budget. Use structure or get.",
                          "timeline_traversal_limit")
            items.append(item)
    return bounded(items, limit=limit, offset=offset, total=total, output_budget=output_budget)


def structure(root, timeline_id, *, limit=500, offset=0, output_budget=16384):
    v.page(limit, offset)
    budget(output_budget)
    with database(root) as db:
        timeline = current(db, timeline_id, "timeline")
        branches = hierarchy(db, timeline_id)
        # Flat parent references avoid recursion and preserve arbitrary hierarchy depth.
        items = [{"entity_ref": f"timeline:branch:{row['id']}", "title": row["title"],
                  "parent_ref": f"timeline:branch:{row['parent_id']}" if row["parent_id"] else
                  f"timeline:timeline:{timeline_id}"} for row in branches.values()]
    return bounded(items[offset:offset + limit], limit=limit, offset=offset, total=len(items),
                   output_budget=output_budget, timeline=record(timeline))


def events(root, entity_id, *, descendants=False, limit=50, offset=0, output_budget=16384,
           occurred_from=None, occurred_to=None, recent=False):
    v.page(limit, offset)
    budget(output_budget)
    v.boolean(recent)
    lower, upper = v.historical(occurred_from), v.historical(occurred_to)
    with database(root) as db:
        entity, timeline_id, identifiers = selected(db, entity_id, descendants)
        # Use a connection-local table to avoid SQLite placeholder/depth limits.
        db.execute("CREATE TEMP TABLE selected_ids (id TEXT PRIMARY KEY)")
        db.executemany("INSERT INTO selected_ids VALUES (?)", ((identifier,) for identifier in identifiers))
        where, params = ["kind='event'", "deleted_at IS NULL", "timeline_id=?"], [timeline_id]
        if entity["kind"] == "event":
            where.append("id=?")
            params.append(entity_id)
        elif entity["kind"] == "branch":
            where.append("branch_id IN (SELECT id FROM selected_ids)")
        elif not descendants:
            where.append("branch_id IS NULL")
        if lower:
            where.append("occurred_at >= ?")
            params.append(lower)
        if upper:
            where.append("occurred_at <= ?" if len(upper) > 10 else "substr(occurred_at, 1, 10) <= ?")
            params.append(upper)
        predicate = " AND ".join(where)
        total = db.execute(f"SELECT count(*) FROM entities WHERE {predicate}", params).fetchone()[0]
        order = "DESC" if recent else "ASC"
        rows = db.execute(f"SELECT * FROM entities WHERE {predicate} ORDER BY occurred_at {order}, id {order} "
                          "LIMIT ? OFFSET ?", (*params, limit, offset)).fetchall()
    return bounded([record(row) for row in rows], limit=limit, offset=offset, total=total,
                   output_budget=output_budget)


def context(root, entity_id, *, descendants=False, limit=50, offset=0, output_budget=16384):
    """Page explicit edges with source provenance; resolve only compact authorized summaries.

    Edge enumeration is capped separately from output to prevent unbounded Graph work.
    This first boundary inspects at most 100 sources and 100 edges per source.
    """
    v.page(limit, offset)
    budget(output_budget)
    with _inspect_workspace(root) as canonical:
        with database(canonical) as db:
            entity, timeline_id, identifiers = selected(db, entity_id, descendants)
            if descendants and entity["kind"] != "event":
                rows = db.execute("SELECT id, branch_id FROM entities WHERE kind='event' AND timeline_id=? "
                                  "AND deleted_at IS NULL ORDER BY id LIMIT ?",
                                  (timeline_id, v.TRAVERSAL_LIMIT + 1)).fetchall()
                if len(rows) > v.TRAVERSAL_LIMIT:
                    v.invalid("Context exceeds the safe traversal budget.", "timeline_traversal_limit")
                identifiers.update(row["id"] for row in rows if entity["kind"] == "timeline"
                                   or row["branch_id"] in identifiers)
            source_ids = [entity_id, *sorted(identifiers - {entity_id})]
            if len(source_ids) > 100:
                v.invalid("Context has over 100 sources. Select a Branch or exclude descendants.",
                          "timeline_traversal_limit")
            sources = [record(current(db, identifier)) for identifier in source_ids]
        graph, items = Graph(canonical), []
        adapters = entity_resolvers()
        summaries = {}
        for source in sources:
            edges = graph.relations(node=source["entity_ref"], include_inactive=True, limit=101)
            if len(edges) > 100:
                v.invalid("Source has over 100 relationships. Use Graph pagination.", "timeline_traversal_limit")
            node_uid = graph.resolve(source["entity_ref"])["node_uid"]
            for edge in edges:
                if edge["status"] != "active":
                    continue
                peer = edge["target"] if edge["source_node_uid"] == node_uid else edge["source"]
                # Internal ownership is never inferred from Graph; include only explicit external edges.
                if peer["module_key"] == "timeline":
                    continue
                key = peer["node_uid"]
                if key not in summaries:
                    summary = {"node_uid": key, "availability": peer["status"]}
                    if peer["status"] == "active":
                        try:
                            adapter = adapters[peer["module_key"]]
                            resolved = adapter.resolve_uid(canonical, peer["entity_type"], peer["entity_uid"])
                            if resolved is None:
                                raise ModuleError("Entity unresolved.", "graph_entity_not_found")
                            from cerebro.core.entity import entity_reference, get_entity
                            reference = entity_reference(peer["module_key"], peer["entity_type"], resolved.local_id)
                            full = get_entity(canonical, reference)["record"]
                            summary.update(entity_ref=reference, **{field: full[field] for field in
                                           ("title", "name", "surname", "status", "due_at", "completed_at",
                                            "start_at", "end_at", "all_day", "start_date", "end_date", "timezone") if field in full})
                        except (ModuleError, KeyError) as exc:
                            summary.update(availability="unresolved", code=getattr(exc, "code", "reader_unavailable"))
                    summaries[key] = summary
                items.append({"relationship_uid": edge["relationship_uid"], "relation_type": edge["relation_type"],
                              "source_ref": source["entity_ref"], "provenance": "direct" if source["id"] == entity_id else
                              "descendant", "direction": "symmetric" if edge["symmetric"] else
                              "outgoing" if edge["source_node_uid"] == node_uid else "incoming", "entity": summaries[key]})
        items.sort(key=lambda item: (item["source_ref"], item["relationship_uid"]))
        history = shrink_page(events(canonical, entity_id, descendants=descendants, recent=True, limit=5,
                                     output_budget=max(2048, output_budget // 3)), output_budget // 3)
        result = bounded(items[offset:offset + limit], limit=limit, offset=offset, total=len(items),
                         output_budget=output_budget, entity=record(entity), descendants=descendants, history=history)
        # Each summary occurs once even when several descendants explicitly link the same entity.
        result["entities"] = {}
        for item in result["items"]:
            summary = item.pop("entity")
            item["entity_key"] = summary["node_uid"]
            result["entities"][summary["node_uid"]] = summary
        return shrink_page(result, output_budget)


def overview(root, entity_id, *, descendants=True, output_budget=16384):
    """Assemble structure, historical counts and connected summaries in one call."""
    budget(output_budget)
    with _inspect_workspace(root) as canonical:
        with database(canonical) as db:
            entity, timeline_id, identifiers = selected(db, entity_id, descendants)
            owner = current(db, timeline_id, "timeline")
            branches = hierarchy(db, timeline_id)
            visible = [row for key, row in branches.items() if key in identifiers and key != entity_id]
        branch_page = bounded([
            {"entity_ref": f"timeline:branch:{row['id']}", "title": row["title"],
             "parent_ref": f"timeline:branch:{row['parent_id']}" if row["parent_id"] else
             f"timeline:timeline:{timeline_id}"} for row in visible[:50]
        ], limit=50, offset=0, total=len(visible), output_budget=max(2048, output_budget // 3))
        connected = context(canonical, entity_id, descendants=descendants, limit=20,
                            output_budget=max(2048, output_budget // 2))
        history = connected.pop("history")
        connected.pop("entity")
        result = {"entity": record(entity), "timeline_status": owner["status"], "descendants": descendants,
                  "branches": branch_page, "event_count": history["total"], "recent_events": history,
                  "connections": connected, "budget_bytes": output_budget, "truncated": False}
        # Trim complete items only, and retain each section's independent continuation metadata.
        pages = (branch_page, history, connected)
        while size(result) > output_budget and any(page["items"] for page in pages):
            page = max((page for page in pages if page["items"]), key=size)
            shrink_page(page, size(page) - 1)
        result["truncated"] = any(page["truncated"] for page in pages)
        if size(result) > output_budget:
            v.invalid("Overview metadata exceeds output budget. Increase output_budget.", "timeline_output_budget")
        return result
