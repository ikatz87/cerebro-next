"""Synthetic scale checks; timings cover Graph snapshot verification and BFS only."""

import time
import tracemalloc

import pytest

from cerebro.core.graph.traversal import _adjacency
from cerebro.core.graph.storage import database
from test_graph_traversal import query
from test_graph_traversal import graph as graph


@pytest.mark.parametrize("size", [1000, 10000])
def test_large_graph_bounds_integrity_and_indexed_adjacency(graph, size):
    with database(graph, install=True) as (db, *_):
        with db:
            db.executemany(
                "INSERT INTO graph_nodes VALUES (?, 'fixture', 'item', ?, 'active', NULL, 't', 't', NULL)",
                ((str(i), f"entity-{i}") for i in range(8, size)),
            )
            db.executemany(
                "INSERT INTO graph_relationships VALUES (?, ?, ?, 'TEACHES', 'active', 't', 't', NULL)",
                ((f"edge-{i}-{j}", str(i), str((i * 17 + j * 997 + 1) % size))
                 for i in range(size) for j in range(10)),
            )
        # Inspect the exact production queries, including active and symmetric
        # predicates; simplified SQL can hide an unbounded temporary sort.
        for history in (False, True):
            for direction in ("out", "in", "both"):
                for kind in (None, "TEACHES", "KNOWS"):
                    statements = []
                    db.set_trace_callback(statements.append)
                    list(_adjacency(db, "0", direction, kind, history, 1))
                    db.set_trace_callback(None)
                    for statement in statements:
                        plan = [r[3] for r in db.execute("EXPLAIN QUERY PLAN " + statement)]
                        assert any("graph_relationships_" in line for line in plan), (statement, plan)
                        assert not any("SCAN r" in line or "TEMP B-TREE" in line for line in plan), (statement, plan)
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    tracemalloc.start()
    started = time.perf_counter()
    result = query(graph, depth=5, limit=500)
    elapsed = time.perf_counter() - started
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    print(f"\nGraph {size}/{size * 10}: {elapsed:.4f}s, Python peak {peak / 1048576:.3f} MiB, "
          f"{len(result['nodes'])} nodes, {len(result['relationships'])} edges, "
          f"{result['candidates_examined']} candidates; {result['truncation_reasons']}")
    assert len(result["nodes"]) <= 500 and len(result["relationships"]) <= 5000
    assert result["candidates_examined"] <= 20000
    uids = {node["node_uid"] for node in result["nodes"]}
    assert all({edge["source_node_uid"], edge["target_node_uid"]} <= uids for edge in result["relationships"])


def test_opposite_direction_does_not_scan_directed_high_degree_endpoint(graph):
    with database(graph, install=True) as (db, *_):
        with db:
            db.executemany(
                "INSERT INTO graph_nodes VALUES (?, 'fixture', 'item', ?, 'active', NULL, 't', 't', NULL)",
                ((str(i), f"entity-{i}") for i in range(8, 10001)),
            )
            db.executemany(
                "INSERT INTO graph_relationships VALUES (?, ?, '0', 'TEACHES', 'active', 't', 't', NULL)",
                ((f"incoming-{i}", str(i)) for i in range(1, 10001)),
            )
        steps = 0

        def progress():
            nonlocal steps
            steps += 1
            return 0

        db.set_progress_handler(progress, 100)
        try:
            assert list(_adjacency(db, "0", "out", None, False, 1)) == []
        finally:
            db.set_progress_handler(None, 0)
        # Type-index seeks stay small even with 10,000 irrelevant incoming rows.
        # A post-scan symmetry filter previously required >230,000 VM steps.
        assert steps < 10
