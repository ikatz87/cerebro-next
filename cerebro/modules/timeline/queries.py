"""Bounded flat discovery, hierarchy and chronological Timeline retrieval."""

from dataclasses import dataclass
import json

from cerebro.modules.text_search import bind_text_rank, register_text_rank
from cerebro.module_sdk import Graph, ModuleError
from cerebro.module_sdk.workspace import _inspect_workspace
from cerebro.modules.graph_adapters import entity_resolvers

from . import validation as v
from .service import breadcrumb, current, record
from .storage import database

DEFAULT_BUDGET = 16384
MAX_BUDGET = 262144


def budget(value):
    if type(value) is not int or not 2048 <= value <= MAX_BUDGET:
        v.invalid("Output budget must be 2048..262144 UTF-8 JSON bytes.")


def size(value):
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def bounded(items, *, limit, offset, total, output_budget, **metadata):
    budget(output_budget)
    result = {**metadata, "items": [], "total": total, "offset": offset, "next_offset": None,
              "truncated": False, "budget_bytes": output_budget}
    used = size(result)
    for item in items[:limit]:
        used += size(item) + int(bool(result["items"]))
        # Reserve room for pagination metadata when enforcing the serialized budget.
        if used + 64 > output_budget:
            break
        result["items"].append(item)
    next_offset = offset + len(result["items"])
    result["truncated"] = next_offset < total
    result["next_offset"] = next_offset if result["truncated"] else None
    if result["truncated"] and not result["items"]:
        result["required_item_bytes"] = size(items[0]) if items else None
    if size(result) > output_budget:
        v.invalid("Metadata exceeds the requested budget. Increase output_budget.", "timeline_output_budget")
    return result


def _trim(page):
    item = page["items"].pop()
    if "entities" in page:
        key = item["entity_key"]
        if not any(row["entity_key"] == key for row in page["items"]):
            page["entities"].pop(key)
    page.update(truncated=True, next_offset=page["offset"] + len(page["items"]))
    if not page["items"]:
        page["required_item_bytes"] = size(item)


def _finish(result, sections):
    """Fit rows and their executable cursors together, preserving each section's own offset."""
    maximum = result["budget_bytes"]
    while True:
        incomplete, continuations = [], {}
        for name, (page, operation, arguments) in sections.items():
            limited = page.get("availability") == "limited"
            if limited or page["truncated"] or any(
                peer["availability"] != "active" for peer in page.get("entities", {}).values()
            ):
                incomplete.append(name)
            if limited:
                if page.get("source_ref") == result["scope"]["entity_ref"]:
                    # Even direct context exceeds the edge cap. Only Graph pagination applies.
                    continue
                arguments = {**arguments, "descendants": False}
                offset = 0
            elif page["truncated"]:
                offset = page["next_offset"]
            else:
                continue
            if offset > 1000000:
                v.invalid("Page offset exhausted. Narrow the selected scope or date range.", "invalid_pagination")
            # A preview may fit no row. Switch to the full read with room for a whole item.
            next_budget = max(maximum, DEFAULT_BUDGET) if page["items"] else MAX_BUDGET
            if page is result and not page["items"] and maximum == next_budget:
                v.invalid("One item exceeds the maximum budget. Narrow the scope or use get.", "timeline_output_budget")
            continuations[name] = {"operation": f"cerebro_timeline_{operation}",
                                   "arguments": {**arguments, "offset": offset, "output_budget": next_budget}}
        result.update(complete=not incomplete, incomplete_sections=incomplete, continuations=continuations)
        if "connections" in sections:
            result["truncated"] = any(page["truncated"] for page, _, _ in sections.values())
        if size(result) <= maximum:
            return result
        candidates = [page for page, _, _ in sections.values() if page["items"]]
        if not candidates:
            v.invalid("Metadata exceeds the requested budget. Increase output_budget.", "timeline_output_budget")
        # Prefer an edge to a repeated history preview when paging context.
        if "history" in result and result["history"]["items"] and len(result["items"]) <= 1:
            _trim(result["history"])
        else:
            _trim(max(candidates, key=lambda page: size(page["items"]) + size(page.get("entities", {}))))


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


@dataclass
class _Selection:
    entity: dict
    owner: dict
    branches: dict
    identifiers: set
    descendants: bool

    @property
    def scope(self):
        return {"entity_ref": record(self.entity)["entity_ref"], "descendants": self.descendants}

    @property
    def label(self):
        item = self.describe(self.entity)
        return " / ".join(value for value in (item.get("parent_path"), item["title"]) if value)

    @property
    def arguments(self):
        return {"entity_id": self.entity["id"], "descendants": self.descendants}

    def describe(self, row):
        item = record(row)
        if item["kind"] != "timeline":
            parent = item.get("parent_id") or item.get("branch_id")
            item["parent_path"] = breadcrumb(self.owner["title"], ancestry(self.branches, parent))
        return item


def selected(db, entity_id, descendants, *, kind=None):
    v.boolean(descendants)
    entity = current(db, entity_id, kind)
    timeline_id = entity["id"] if entity["kind"] == "timeline" else entity["timeline_id"]
    owner = entity if entity["kind"] == "timeline" else current(db, timeline_id, "timeline")
    branches = hierarchy(db, timeline_id)
    descendants = descendants and entity["kind"] != "event"
    identifiers = {entity_id}
    if descendants:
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
    return _Selection(entity, owner, branches, identifiers, descendants)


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


def _branches(selection, limit, offset, output_budget):
    visible = [row for key, row in selection.branches.items()
               if key in selection.identifiers and key != selection.entity["id"]]
    items = []
    for row in visible[offset:offset + limit]:
        parent = row["parent_id"]
        items.append({
            "entity_ref": f"timeline:branch:{row['id']}", "title": row["title"],
            "parent_ref": f"timeline:branch:{parent}" if parent else f"timeline:timeline:{selection.owner['id']}",
            "parent_path": breadcrumb(selection.owner["title"], ancestry(selection.branches, parent)),
        })
    return bounded(items, limit=limit, offset=offset, total=len(visible), output_budget=output_budget)


def _structure_arguments(selection, limit):
    arguments = {"timeline_id": selection.owner["id"], "limit": limit}
    if selection.entity["kind"] == "branch":
        arguments["branch_id"] = selection.entity["id"]
    return arguments


def structure(root, timeline_id, *, limit=500, offset=0, output_budget=DEFAULT_BUDGET, branch_id=None):
    v.page(limit, offset)
    budget(output_budget)
    with database(root) as db:
        if branch_id is None:
            selection = selected(db, timeline_id, True, kind="timeline")
        else:
            current(db, timeline_id, "timeline")
            selection = selected(db, branch_id, True, kind="branch")
            if selection.owner["id"] != timeline_id:
                v.invalid("Branch must belong to the same Timeline.", "timeline_ownership_mismatch")
        page = _branches(selection, limit, offset, output_budget)
        page.update(timeline=record(selection.owner), scope=selection.scope)
        if branch_id is not None:
            page["scope_title"] = selection.label
    return _finish(page, {"branches": (page, "structure", _structure_arguments(selection, limit))})


def _events(db, selection, limit, offset, output_budget, *, recent, lower=None, upper=None):
    where, params = ["kind='event'", "deleted_at IS NULL", "timeline_id=?"], [selection.owner["id"]]
    if selection.entity["kind"] == "event":
        where.append("id=?")
        params.append(selection.entity["id"])
    elif selection.entity["kind"] == "branch":
        # Connection-local selection avoids SQLite placeholder and expression depth limits.
        db.execute("CREATE TEMP TABLE selected_ids (id TEXT PRIMARY KEY)")
        db.executemany("INSERT INTO selected_ids VALUES (?)", ((key,) for key in selection.identifiers))
        where.append("branch_id IN (SELECT id FROM selected_ids)")
    elif not selection.descendants:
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
    filters = {"occurred_from": lower, "occurred_to": upper, "recent": recent}
    return bounded([selection.describe(row) for row in rows], limit=limit, offset=offset, total=total,
                   output_budget=output_budget, scope=selection.scope, filters=filters)


def _event_arguments(selection, page, limit):
    return {**selection.arguments, "limit": limit,
            **{key: value for key, value in page["filters"].items() if value is not None}}


def events(root, entity_id, *, descendants=True, limit=50, offset=0, output_budget=DEFAULT_BUDGET,
           occurred_from=None, occurred_to=None, recent=False):
    v.page(limit, offset)
    budget(output_budget)
    v.boolean(recent)
    lower, upper = v.event_bounds(occurred_from, occurred_to)
    with database(root) as db:
        selection = selected(db, entity_id, descendants)
        page = _events(db, selection, limit, offset, output_budget, recent=recent, lower=lower, upper=upper)
        page["scope_title"] = selection.label
    return _finish(page, {"events": (page, "events", _event_arguments(selection, page, limit))})


class ConnectionLimit(ModuleError):
    """Only explicit connection enumeration caps can degrade an overview."""

    def __init__(self, reason, message, source_ref=None):
        super().__init__(message, "timeline_traversal_limit")
        self.reason = reason
        self.source_ref = source_ref


def _sources(db, selection):
    identifiers = selection.identifiers.copy()
    if selection.descendants:
        rows = db.execute("SELECT id, branch_id FROM entities WHERE kind='event' AND timeline_id=? "
                          "AND deleted_at IS NULL ORDER BY id LIMIT ?",
                          (selection.owner["id"], v.TRAVERSAL_LIMIT + 1)).fetchall()
        if len(rows) > v.TRAVERSAL_LIMIT:
            raise ConnectionLimit("event_scan_limit", "Context event scan limit reached. Exclude descendants.")
        identifiers.update(row["id"] for row in rows if selection.entity["kind"] == "timeline"
                           or row["branch_id"] in selection.identifiers)
    if len(identifiers) > 100:
        raise ConnectionLimit("source_limit", "Context has over 100 sources. Select a Branch or exclude descendants.")
    first = selection.entity["id"]
    return [selection.describe(current(db, key)) for key in [first, *sorted(identifiers - {first})]]


def _summary(root, adapters, peer):
    from cerebro.core.entity import entity_reference, get_entity

    summary = {"node_uid": peer["node_uid"], "availability": peer["status"]}
    if peer["status"] != "active":
        return summary
    adapter = adapters.get(peer["module_key"])
    if adapter is None:
        return {**summary, "availability": "unresolved", "code": "reader_unavailable"}
    try:
        resolved = adapter.resolve_uid(root, peer["entity_type"], peer["entity_uid"])
        if resolved is None:
            return {**summary, "availability": "unresolved", "code": "graph_entity_not_found"}
        reference = entity_reference(peer["module_key"], peer["entity_type"], resolved.local_id)
        full = get_entity(root, reference)["record"]
    except ModuleError as exc:
        if exc.code not in {"graph_entity_not_found", "entity_type_unsupported", "entity_deleted", "module_not_installed"}:
            raise
        return {**summary, "availability": "unresolved", "code": exc.code}
    fields = ("title", "name", "surname", "status", "due_at", "completed_at", "start_at", "end_at",
              "all_day", "start_date", "end_date", "timezone")
    if peer["module_key"] == "tasks" and peer["entity_type"] == "task":
        fields += ("due_date",)
    return {**summary, "entity_ref": reference, **{key: full[key] for key in fields if key in full}}


def _connections(root, selection, sources, limit, offset, output_budget):
    graph, items = Graph(root), []
    peers = {}
    for source in sources:
        edges = graph.relations(node=source["entity_ref"], include_inactive=True, limit=101)
        if len(edges) > 100:
            raise ConnectionLimit("edge_limit", "Source has over 100 relationships. Use Graph pagination.",
                                  source["entity_ref"])
        if not edges:
            continue
        node_uid = graph.resolve(source["entity_ref"])["node_uid"]
        for edge in edges:
            if edge["status"] != "active":
                continue
            outgoing = edge["source_node_uid"] == node_uid
            peer = edge["target"] if outgoing else edge["source"]
            if peer["module_key"] == "timeline":
                continue
            peers[peer["node_uid"]] = peer
            item = {"relationship_uid": edge["relationship_uid"], "relation_type": edge["relation_type"],
                    "source_ref": source["entity_ref"], "entity_key": peer["node_uid"],
                    "provenance": "direct" if source["id"] == selection.entity["id"] else "descendant",
                    "direction": "symmetric" if edge["symmetric"] else "outgoing" if outgoing else "incoming"}
            if item["provenance"] == "descendant":
                item["source_path"] = f"{source['parent_path']} / {source['title']}"
            items.append(item)
    items.sort(key=lambda item: (item["source_ref"], item["relationship_uid"]))
    page = bounded(items[offset:offset + limit], limit=limit, offset=offset, total=len(items),
                   output_budget=output_budget, descendants=selection.descendants)
    adapters = entity_resolvers()
    page["entities"] = {key: _summary(root, adapters, peers[key])
                        for key in dict.fromkeys(item["entity_key"] for item in page["items"])}
    return page


def _limited_connections(root, selection, exc, output_budget):
    page = {"availability": "limited", "reason": exc.reason, "guidance": str(exc),
            "items": [], "entities": {}, "total": None, "offset": 0, "truncated": False,
            "next_offset": None, "descendants": selection.descendants, "budget_bytes": output_budget}
    source = exc.source_ref
    if source is None:
        # A source cap was reached before reading any edges. Check just the proposed direct fallback.
        direct = selection.scope["entity_ref"]
        if len(Graph(root).relations(node=direct, include_inactive=True, limit=101)) > 100:
            source = direct
            page["direct_reason"] = "edge_limit"
    if source:
        page["source_ref"] = source
        page["guidance"] = f"cerebro graph relations list --node {source} --limit 50 --offset 0"
    return page


def _summary_view(root, entity_id, descendants, limit, offset, output_budget, *, overview):
    v.page(limit, offset)
    budget(output_budget)
    with _inspect_workspace(root) as canonical:
        with database(canonical) as db:
            selection = selected(db, entity_id, descendants)
            entity = selection.describe(selection.entity)
            history = _events(db, selection, 5, 0, output_budget, recent=True)
        try:
            with database(canonical) as db:
                sources = _sources(db, selection)
            connected = _connections(canonical, selection, sources, limit, offset, output_budget)
        except ConnectionLimit as exc:
            if not overview:
                raise
            connected = _limited_connections(canonical, selection, exc, output_budget)

    edges = (connected, "context", {**selection.arguments, "limit": limit})
    preview = (history, "events", _event_arguments(selection, history, 5))
    if not overview:
        connected.update(entity=entity, scope=selection.scope, history=history)
        return _finish(connected, {"relationships": edges, "history": preview})

    branches = _branches(selection, 50, 0, output_budget)
    result = {"entity": entity, "timeline_status": selection.owner["status"], "scope": selection.scope,
              "descendants": selection.descendants, "branches": branches, "event_count": history["total"],
              "recent_events": history, "connections": connected, "budget_bytes": output_budget}
    return _finish(result, {"branches": (branches, "structure", _structure_arguments(selection, 50)),
                            "recent_events": preview, "connections": edges})


def context(root, entity_id, *, descendants=True, limit=50, offset=0, output_budget=DEFAULT_BUDGET):
    """Page explicit external relationships. The newest-first preview always starts at zero."""
    return _summary_view(root, entity_id, descendants, limit, offset, output_budget, overview=False)


def overview(root, entity_id, *, descendants=True, output_budget=DEFAULT_BUDGET):
    """Keep authorized hierarchy and history even when connection enumeration reaches its cap."""
    return _summary_view(root, entity_id, descendants, 20, 0, output_budget, overview=True)
