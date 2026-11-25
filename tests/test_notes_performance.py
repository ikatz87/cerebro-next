"""Representative Notes scale observations. Run with pytest -s to show timings."""

import json
from statistics import median, quantiles
from time import perf_counter
from unittest.mock import patch
from uuid import uuid4

import pytest

from cerebro.core.modules import install_module
from cerebro.core.profiles import register_profile
from cerebro.module_sdk import Graph
from cerebro.modules.notes import queries, service, storage, validation

SAMPLES = 30
CATEGORIES = ("Technology", "Household", "Reading", "Ideas", None)
TAGS = ("server", "books", "garden", "hardware", "travel")
PARAGRAPHS = (
    "The temperature settled after the restart. Keep the previous configuration "
    "until a longer test confirms this observation.",
    "Čitaonica is quieter in the afternoon. I left a short reference to the "
    "previous edition and wrote down the differences in chapter three.",
    "The cable label reads `uplink-23/A`. Confirmed routing after the switch reboot.\n"
    "The server log showed stable connectivity during the final check.",
    "A few ideas for next spring. The plants near the balcony fared better in the "
    "week of strong wind. The lower shelf still needs a wider tray.",
    "Notes from the trip: the old station has a small book exchange, and several "
    "routes are accessible on foot. Keep these directions with the city map.",
)


def sample_note(index):
    subject = ("Server configuration", "Home observation", "Reading journal", "Idea", "Travel reference")[index % 5]
    paragraphs = [PARAGRAPHS[(index + block) % len(PARAGRAPHS)] for block in range(2 + index % 24)]
    if index % 997 == 0:
        paragraphs[-1] += " Quiescent-Osprey-77 observed."
    return {
        "title": f"{subject} {index}", "content": "\n\n".join(paragraphs),
        "category": CATEGORIES[index % len(CATEGORIES)],
        "tags": sorted({TAGS[index % len(TAGS)], TAGS[(index // 13) % len(TAGS)]}),
        "pinned": index % 11 == 0,
    }


def timed(action, *args, **kwargs):
    start = perf_counter()
    result = action(*args, **kwargs)
    return (perf_counter() - start) * 1000, result


def summary(samples):
    return f"{median(samples):.2f}/{quantiles(samples, n=20)[18]:.2f}"


@pytest.mark.parametrize("size", [1000, 10000])
def test_notes_scale(tmp_path, monkeypatch, size):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    register_profile(tmp_path)
    install_module(tmp_path, "notes")
    stamp = validation.timestamp()

    def rows():
        for index in range(size - SAMPLES):
            note = sample_note(index)
            yield (str(uuid4()), note["title"], note["content"], note["category"], json.dumps(note["tags"]),
                   note["pinned"], stamp, stamp)

    with storage.database(tmp_path, write=True) as db:
        db.executemany(
            "INSERT INTO notes (id,title,content,category,tags,pinned,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?)",
            rows(),
        )
    samples = {name: [] for name in ("create", "update", "append", "get")}
    identifiers = []
    # Authoritative writes and durable outbox enqueues are measured together;
    # the existing full-snapshot Graph delivery is measured separately below.
    with patch.object(Graph, "sync", return_value=None):
        for index in range(size - SAMPLES, size):
            elapsed, note = timed(service.create_note, tmp_path, **sample_note(index))
            identifiers.append(note["id"])
            samples["create"].append(elapsed)
        for identifier in identifiers:
            elapsed, updated = timed(service.update_note, tmp_path, identifier, pinned=True, category="Measured")
            assert updated["changed"]
            samples["update"].append(elapsed)
            elapsed, appended = timed(service.append_note, tmp_path, identifier, content="A measured append.")
            assert appended["changed"]
            samples["append"].append(elapsed)
            elapsed, full = timed(queries.get_note, tmp_path, identifier)
            assert full["content"].endswith("\n\nA measured append.")
            samples["get"].append(elapsed)
    cases = {
        "list": (queries.list_notes, {}),
        "find ordinary": (queries.list_notes, {"query": "server"}),
        "find uncommon": (queries.list_notes, {"query": "Quiescent-Osprey-77"}),
        "filter": (queries.list_notes, {"category": "Technology", "tags": ["server"], "pinned": True}),
        "recent": (queries.list_notes, {"limit": 10}),
        "stats": (queries.statistics, {}),
    }
    page_bytes = {}
    for name, (action, kwargs) in cases.items():
        samples[name] = []
        for _ in range(SAMPLES):
            elapsed, page = timed(action, tmp_path, **kwargs)
            samples[name].append(elapsed)
            if name == "stats":
                assert page["total"] == size
                continue
            assert page["matching_count"] > 0
            assert page["returned_count"] == min(page["limit"], page["matching_count"])
            assert all("content" not in item and len(item["content_preview"]) <= 240 for item in page["items"])
        page_bytes[name] = len(json.dumps(page, ensure_ascii=False).encode())
    full = queries.list_notes(tmp_path, view="full")
    full_bytes = len(json.dumps(full, ensure_ascii=False).encode())
    assert page_bytes["list"] < full_bytes
    graph = Graph(tmp_path)
    initial, delivered = timed(graph.sync, "notes")
    assert delivered["entities"] == delivered["acknowledged"] == size
    deliveries = []
    for index, identifier in enumerate(identifiers[:10]):
        with patch.object(Graph, "sync", return_value=None):
            service.update_note(tmp_path, identifier, title=f"Graph timing {index}")
        elapsed, delivered = timed(graph.sync, "notes")
        assert delivered["entities"] == size and delivered["acknowledged"] == 1
        deliveries.append(elapsed)
    print(f"Notes {size}: median/p95 ms (30 samples): "
          + ", ".join(f"{key} {summary(values)}" for key, values in samples.items())
          + f"; Graph initial {initial:.2f} ms, single revision (10 samples) {summary(deliveries)} ms"
          + f"; UTF-8 JSON bytes {page_bytes}; full list page {full_bytes}")
