"""Bounded breadth-first traversal over a read-only workspace Graph snapshot."""

from collections import deque

from cerebro.core.profiles import ProfileError
from .registry import COLUMNS
from .relationship_queries import _SELECT, _connection, _serialize, _type


MAX_DEPTH = 5
MAX_NODES = 500
MAX_RELATIONSHIPS = 5000
MAX_CANDIDATES = 20000


def _validate_options(depth, direction, limit, max_depth, relationship_limit, candidate_limit, include_inactive):
    if type(max_depth) is not int or not 0 <= max_depth <= 10:
        raise ProfileError("Traversal safety depth must be 0..10.", "invalid_graph_depth")
    if type(depth) is not int or not 0 <= depth <= max_depth:
        raise ProfileError(f"Traversal depth must be 0..{max_depth}.", "invalid_graph_depth")
    if direction not in ("out", "in", "both"):
        raise ProfileError("Traversal direction must be out, in, or both.", "invalid_graph_direction")
    for value, maximum in ((limit, MAX_NODES), (relationship_limit, MAX_RELATIONSHIPS),
                           (candidate_limit, MAX_CANDIDATES)):
        if type(value) is not int or not 1 <= value <= maximum:
            raise ProfileError(f"Traversal limit must be 1..{maximum}.", "invalid_graph_limit")
    if type(include_inactive) is not bool:
        raise ProfileError("History selection must be boolean.", "invalid_graph_filter")


def _node(db, uid, available, node_status):
    row = db.execute(f"SELECT {COLUMNS} FROM graph_nodes WHERE node_id=? AND visible_declarative_module(owner_module)",
                     (uid,)).fetchone()
    if row is None:
        from cerebro.core.access import require_module
        require_module(None)
        raise ProfileError("Graph node was not found in this workspace.", "graph_node_not_found")
    from cerebro.core.access import require_module
    require_module(row["module_key"])
    node = dict(row)
    node["stored_status"] = node["status"]
    module = db.execute("SELECT status FROM graph_modules WHERE module_name=?", (node["module_key"],)).fetchone()
    if node["module_key"] not in available or module["status"] != "installed":
        node["status"] = "unavailable"
    elif node_status is not None:
        effective = node_status(node)
        if effective not in ("active", "soft_deleted", "unavailable"):
            raise ProfileError("Invalid lifecycle returned by module verifier.", "invalid_graph_entity")
        if effective != "active":
            node["status"] = effective
    return node


def _adjacency(db, uid, direction, relation_type, include_inactive, remaining):
    # Separate indexed scans avoid an OR/full-table scan and a global sort.
    # Each endpoint index has (node_uid, relation_type, status, implicit rowid).
    for endpoint, normal in (("source", direction != "in"), ("target", direction != "out")):
        conditions = [f"r.{endpoint}_node_uid=?"]
        parameters = [uid]
        if normal and relation_type is None:
            # Explicit type seeks also let SQLite skip tombstones without
            # sorting a high-degree endpoint before applying LIMIT.
            conditions.append("r.relation_type IN (SELECT name FROM graph_relationship_types)")
        if not normal:
            conditions.append("r.relation_type IN (SELECT name FROM graph_relationship_types WHERE symmetric=1)")
        if relation_type is not None:
            conditions.append("r.relation_type=?")
            parameters.append(relation_type)
        if not include_inactive:
            conditions.append("r.status='active'")
        ordering = "r.relation_type, r.status, r.rowid"
        query = _SELECT + " WHERE " + " AND ".join(conditions) + f" ORDER BY {ordering} LIMIT ?"
        # One lookahead detects an incomplete scan without resolving its endpoints.
        yield from db.execute(query, (*parameters, remaining + 1))


def traverse(root, node_uid, *, depth=1, direction="both", relation_type=None, limit=50,
             include_inactive=False, available_modules=None, node_status=None, max_depth=MAX_DEPTH,
             relationship_limit=MAX_RELATIONSHIPS, candidate_limit=MAX_CANDIDATES):
    """Return unique BFS nodes and explored edges, bounded during execution.

    `limit` includes the root. `node_status` is the optional module-neutral current
    source verifier; CLI composition supplies it. No synchronization or writes.
    Internal callers may configure depth safety up to 10; CLI stays at 5.
    """
    _validate_options(depth, direction, limit, max_depth, relationship_limit, candidate_limit, include_inactive)
    with _connection(root, available_modules=available_modules) as (db, available):
        if relation_type is not None:
            _type(db, relation_type)
        first = _node(db, node_uid, available, node_status)
        if first["status"] != "active" and not include_inactive:
            raise ProfileError("Root is inactive; use --include-inactive to inspect history.", "inactive_graph_node")
        first["distance"] = 0
        nodes, edges, queue = {node_uid: first}, {}, deque([node_uid])
        reasons, scanned = set(), 0
        while queue:
            uid = queue.popleft()
            distance = nodes[uid]["distance"]
            if distance >= depth:
                continue
            for row in _adjacency(db, uid, direction, relation_type, include_inactive, candidate_limit - scanned):
                if scanned >= candidate_limit:
                    reasons.add("candidate_limit")
                    break
                scanned += 1
                edge_uid = row["relationship_uid"]
                if edge_uid in edges:
                    continue
                edge = _serialize(row, available, node_status, root=root)
                if not include_inactive and not edge["usable"]:
                    continue
                other = row["target_node_uid"] if uid == row["source_node_uid"] else row["source_node_uid"]
                if other not in nodes and len(nodes) >= limit:
                    reasons.add("node_limit")
                    continue
                if len(edges) >= relationship_limit:
                    reasons.add("relationship_limit")
                    break
                if other not in nodes:
                    node = _node(db, other, available, node_status)
                    node["distance"] = distance + 1
                    nodes[other] = node
                    queue.append(other)
                edge["directed"] = not edge["symmetric"]
                edges[edge_uid] = edge
            if reasons & {"candidate_limit", "relationship_limit"}:
                break
        return {
            "root": first, "depth_requested": depth, "direction": direction,
            "relation_type": relation_type, "include_inactive": include_inactive,
            "nodes": sorted(nodes.values(), key=lambda node: (node["distance"], node["node_uid"])),
            "relationships": sorted(edges.values(), key=lambda edge: edge["relationship_uid"]),
            "limits": {"nodes": limit, "relationships": relationship_limit, "candidates": candidate_limit,
                       "max_depth": max_depth},
            "candidates_examined": scanned, "truncated": bool(reasons), "truncation_reasons": sorted(reasons),
        }
