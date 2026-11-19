"""Measured full maintenance scans; observations are not service-level guarantees."""

import time
import tracemalloc

import pytest

from cerebro.core.graph.integrity import check_graph
from cerebro.core.graph.protocol import Entity
from cerebro.core.graph.storage import database
from test_graph_integrity import SnapshotAdapter
from test_graph_traversal import graph as graph


@pytest.mark.parametrize("size", [1000, 10000])
def test_full_maintenance_scan_counts_entities_and_relationships(graph, size):
    with database(graph, install=True) as (db, *_):
        with db:
            db.executemany(
                "INSERT INTO graph_nodes VALUES (?, 'fixture', 'item', ?, 'active', NULL, 't', 't', NULL)",
                ((str(i), f"entity-{i}") for i in range(8, size)),
            )
            db.executemany(
                "INSERT INTO graph_relationships VALUES (?, ?, ?, 'TEACHES', 'active', 't', 't', NULL)",
                ((f"edge-{i}-{j}", str(i), str((i + j + 1) % size)) for i in range(size) for j in range(10)),
            )
    class CountedAdapter(SnapshotAdapter):
        reads = 0
        def entities(self):
            self.reads += 1
            return super().entities()
    adapter = CountedAdapter([Entity("item", f"entity-{i}", "t", "t") for i in range(size)])
    before = (graph / ".cerebro/graph.sqlite3").read_bytes()
    tracemalloc.start()
    started = time.perf_counter()
    report = check_graph(graph, adapters={"fixture": adapter}, available_modules={"fixture"}, limit=10)
    elapsed = time.perf_counter() - started
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    print(f"\nIntegrity {size}/{size * 10}: {elapsed:.4f}s, Python peak {peak / 1048576:.3f} MiB")
    assert report["integrity"] == "ok" and not report["issues"]
    assert report["inspected"] == {"nodes": size, "relationships": size * 10,
                                    "module_entities": size, "pending_events": 0}
    assert adapter.reads == 1
    assert (graph / ".cerebro/graph.sqlite3").read_bytes() == before
