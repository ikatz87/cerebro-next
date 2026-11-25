"""Measure Shopping operations and Graph delivery separately on disposable data."""

import json
from unittest.mock import patch
from uuid import uuid4

import pytest

from cerebro.core.modules import install_module
from cerebro.core.profiles import register_profile
from cerebro.module_sdk import Graph
from cerebro.modules.shopping import queries, service, storage, validation
from tests.test_notes_performance import summary, timed

SAMPLES = 20
PRODUCTS = ("Whole milk", "Greek yogurt", "Flour", "Raspberry Pi power supply", "Cordless drill")
REQUIREMENTS = "Čuvaj originalno pakovanje. Proveri dimenzije i uputstvo proizvođača.\n" * 5


@pytest.mark.parametrize("size", [1_000, 10_000])
def test_shopping_scale(tmp_path, monkeypatch, size):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    register_profile(tmp_path)
    install_module(tmp_path, "shopping")
    listings = [service.create_list(tmp_path, name=f"Store {index}") for index in range(10)]
    stamp = validation.timestamp()

    def rows():
        for index in range(size - SAMPLES):
            name = f"{PRODUCTS[index % len(PRODUCTS)]} {index}"
            purchased = stamp if index % 4 == 0 else None
            yield (str(uuid4()), listings[index % len(listings)]["id"], name, validation.fold(name),
                   2 * validation.QUANTITY_SCALE, "pack", "pack", "Groceries", "Brand", "brand",
                   REQUIREMENTS, 17_500, 15_000 if purchased else None, "EUR", purchased, stamp, stamp)

    with storage.database(tmp_path, write=True) as db:
        db.executemany(
            """INSERT INTO items (id, list_id, name, name_key, quantity, unit, unit_key, category, brand,
                                  brand_key, note, target_price, purchase_price, currency,
                                  purchased_at, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            rows(),
        )

    samples = {operation: [] for operation in ("add", "edit", "buy", "list", "get short", "find", "history")}
    # Domain writes include the durable outbox. Deliver the seeded snapshot separately.
    with patch.object(Graph, "sync", return_value=None):
        for index in range(SAMPLES):
            elapsed, item = timed(service.add_item, tmp_path, "Store 1", name=f"Greek yogurt measured {index}",
                                  note=REQUIREMENTS, category="Groceries", unit="pack")
            samples["add"].append(elapsed)
            elapsed, updated = timed(service.edit_item, tmp_path, item["id"], quantity="3")
            assert updated["quantity"] == 3
            samples["edit"].append(elapsed)
            elapsed, purchased = timed(service.buy_item, tmp_path, "Store 1", item["id"], price="1.50", currency="EUR")
            assert purchased["purchase_price"] == "1.50"
            samples["buy"].append(elapsed)

    cases = {
        "list": (queries.lists, {}),
        "get short": (queries.items, {"mode": "get", "selector": "Store 1"}),
        "find": (queries.items, {"mode": "find", "query": "Greek yogurt", "category": "Groceries"}),
        "history": (queries.items, {"mode": "history", "query": "yogurt"}),
    }
    page_sizes = {}
    for name, (action, options) in cases.items():
        for _ in range(SAMPLES):
            elapsed, page = timed(action, tmp_path, **options)
            samples[name].append(elapsed)
            assert page["matching_count"] > 0
            assert page["returned_count"] == min(page["limit"], page["matching_count"])
        full = action(tmp_path, **options, view="full")
        assert [row["id"] for row in full["items"]] == [row["id"] for row in page["items"]]
        page_sizes[name] = tuple(len(json.dumps(value, ensure_ascii=False).encode()) for value in (page, full))
        assert page_sizes[name][0] < page_sizes[name][1]

    graph = Graph(tmp_path)
    initial, delivered = timed(graph.sync, "shopping")
    assert delivered["entities"] == size + len(listings)
    assert delivered["acknowledged"] == size
    deliveries = []
    for index in range(10):
        with patch.object(Graph, "sync", return_value=None):
            service.update_list(tmp_path, "Store 1", description=f"Graph timing {index}")
        elapsed, delivered = timed(graph.sync, "shopping")
        assert delivered["entities"] == size + len(listings)
        assert delivered["acknowledged"] == 1
        deliveries.append(elapsed)

    print(f"Shopping {size}: median/p95 ms ({SAMPLES} samples): "
          + ", ".join(f"{key} {summary(values)}" for key, values in samples.items())
          + f"; Graph initial {initial:.2f} ms, single revision (10 samples) {summary(deliveries)} ms"
          + f"; UTF-8 JSON page bytes (short/full) {page_sizes}")
