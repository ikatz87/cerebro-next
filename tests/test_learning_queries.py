"""Search and Context acceptance against disposable schema-v8 workspaces."""

from contextlib import closing
import sqlite3
from uuid import uuid4

import pytest
from typer.testing import CliRunner

from cerebro.core.main_router import app
from cerebro.module_sdk import Graph
from cerebro.modules.learning import queries, storage
from test_learning_areas import error, install, snapshot, success
from test_learning_classification import command
from test_learning_sessions import AT, DATABASE, UTC_AT


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    workspace = tmp_path / "learning"
    workspace.mkdir(mode=0o700)
    install(workspace)
    return workspace


def invoke(root, *args):
    return CliRunner().invoke(app, ["learning", "-d", str(root), *args], input="")


def search(root, query, *options):
    return success(invoke(root, "search", query, *options), "search")


def context(root, concept, *options):
    return success(invoke(root, "context", concept, *options), "context")


def create(root, name, *options):
    return command(root, "concepts", "create", name, *options)["id"]


def ids(items):
    return [item["id"] for item in items]


def test_search_ranking_literal_matching_and_pagination(root):
    last = create(root, "Aardvark", "--description", "Uses MQTT")
    substring = create(root, "A MQTT client", "--description", "MQTT is in this description too")
    prefix = create(root, "MQTT broker")
    exact_z = create(root, "MQTT", "--namespace", "z")
    exact_a = create(root, "mQtT", "--namespace", "a")
    create(root, "Irrelevant")
    expected = [exact_a, exact_z, prefix, substring, last]
    assert ids(search(root, "mqtT")["items"]) == expected
    first = search(root, "mqtt", "--limit", "2")
    assert first["next_offset"] == 2 and ids(first["items"]) == expected[:2]
    second = search(root, "mqtt", "--limit", "3", "--offset", str(first["next_offset"]))
    assert second["next_offset"] is None and ids(second["items"]) == expected[2:]
    assert search(root, "mqtt", "--offset", "5")["items"] == []
    literal = create(root, "100%_measure")
    assert ids(search(root, "%_")["items"]) == [literal]


def test_unicode_whitespace_full_description_and_output_shape(root):
    name = create(root, "Straße  Ä")
    desc = create(root, "Other", "--description", "😀" * 170 + " STRASSE\n\tA\u0308")
    items = search(root, "  strasse  a\u0308 ")["items"]
    assert ids(items) == [name, desc]
    assert items[0]["description_preview"] == "" and items[0]["description_truncated"] is False
    assert items[1] == {
        "id": desc, "name": "Other", "namespace": "default", "description_preview": "😀" * 160,
        "description_truncated": True, "progress_status": "not_started",
    }
    assert search(root, "strasse a")["items"] == []
    assert search(root, "ｓｔｒａｓｓｅ")["items"] == []
    session = command(root, "sessions", "create", "Session", "--at", AT, "--notes", "unsearchable")
    command(root, "sessions", "add-concept", session["id"], name)
    evidence = command(root, "evidence", "create", "Note", "--type", "other", "--at", AT,
                       "--description", "unsearchable")
    command(root, "evidence", "add-concept", evidence["id"], name)
    assert search(root, "unsearchable")["items"] == []


def test_search_area_and_declared_status_filters(root):
    parent = command(root, "areas", "create", "Systems")["id"]
    child = command(root, "areas", "create", "Protocols", "--parent", parent)["id"]
    never = create(root, "MQTT Never started")
    reset = create(root, "MQTT Reset")
    learning = create(root, "MQTT Learning")
    child_only = create(root, "MQTT Child")
    for identifier in (never, reset, learning):
        command(root, "concepts", "add-area", identifier, parent)
    command(root, "concepts", "add-area", child_only, child)
    for identifier in (reset, learning, child_only):
        command(root, "progress", "set", identifier, "learning")
    command(root, "progress", "set", reset, "not_started")
    assert ids(search(root, "", "--area", parent)["items"]) == [learning, never, reset]
    assert ids(search(root, "", "--status", "learning")["items"]) == [child_only, learning]
    assert ids(search(root, "mqtt", "--area", parent, "--status", "learning")["items"]) == [learning]
    assert ids(search(root, "", "--status", "not_started", "--area", parent)["items"]) == [never, reset]
    command(root, "concepts", "remove-area", learning, parent)
    assert search(root, "", "--area", parent, "--status", "learning")["items"] == []


@pytest.mark.parametrize(("args", "code"), [
    (("search", ""), "empty_search"),
    (("search", " \t "), "empty_search"),
    (("search", "x", "--area", "bad"), "invalid_area_id"),
    (("search", "", "--status", "Learning"), "invalid_progress_status"),
    (("search", "x" * 4001), "invalid_search_query"),
    (("search", "x", "--limit", "201"), "invalid_pagination"),
    (("search", "x", "--limit", "0"), "invalid_pagination"),
    (("search", "x", "--offset", "-1"), "invalid_pagination"),
    (("search", "x", "--offset", str(2**63)), "invalid_pagination"),
    (("search", "x", "--limit", "bad"), "invalid_arguments"),
    (("search",), "invalid_arguments"),
    (("context",), "invalid_arguments"),
    (("context", "bad"), "invalid_concept_id"),
    (("context", "bad", "--sessions-limit", "51"), "invalid_pagination"),
    (("context", "bad", "--evidence-offset", "-1"), "invalid_pagination"),
])
def test_argument_errors_are_json(root, args, code):
    error(invoke(root, *args), code)


def test_missing_deleted_and_isolated_records(root, tmp_path):
    mqtt = create(root, "MQTT")
    area = command(root, "areas", "create", "Other area")["id"]
    command(root, "areas", "delete", area, "--yes")
    error(invoke(root, "search", "", "--area", area), "area_deleted")
    error(invoke(root, "search", "", "--area", str(uuid4())), "area_not_found")
    error(invoke(root, "context", str(uuid4())), "concept_not_found")
    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    install(other)
    assert search(other, "MQTT")["items"] == []
    error(invoke(other, "context", mqtt), "concept_not_found")
    error(invoke(other, "search", "", "--area", area), "area_not_found")
    command(root, "concepts", "delete", mqtt, "--yes")
    assert search(root, "MQTT")["items"] == []
    error(invoke(root, "context", mqtt), "concept_deleted")
    command(root, "concepts", "restore", mqtt)
    assert ids(search(root, "MQTT")["items"]) == [mqtt]
    assert context(root, mqtt)["concept"]["id"] == mqtt


def test_reads_never_initialize_a_workspace(tmp_path):
    error(invoke(tmp_path, "search", "MQTT"), "workspace_not_registered")
    error(invoke(tmp_path, "context", str(uuid4())), "workspace_not_registered")
    assert list(tmp_path.iterdir()) == []


def test_context_empty_and_undeclared_progress(root):
    mqtt = create(root, "MQTT")
    data = context(root, mqtt)
    assert data["concept"] == {
        "id": mqtt, "name": "MQTT", "namespace": "default", "description": "",
        "description_truncated": False, "content_revision": 1, "source_kind": None, "source_ref": None,
        "source_ref_truncated": False,
    }
    assert data["progress"] == {"status": "not_started", "updated_at": None}
    for name, limit in (("areas", 20), ("sessions", 10), ("evidence", 10)):
        assert data[name] == {"items": [], "returned_count": 0, "limit": limit, "offset": 0,
                              "has_more": False, "next_offset": None}


def test_context_projections_order_limits_and_text(root):
    mqtt = create(root, "MQTT", "--description", "é" * 900,
                  "--source-kind", "imported", "--source-ref", "ref:" + "x" * 300)
    command(root, "concepts", "update", mqtt, "--description", "á" * 900)
    progress = command(root, "progress", "set", mqtt, "practicing", "--reason", "Not in Context")
    root_area = command(root, "areas", "create", "Zulu")["id"]
    alpha = command(root, "areas", "create", "Alpha", "--parent", root_area)["id"]
    unlinked_area = command(root, "areas", "create", "Zero", "--parent", root_area)["id"]
    for area in (root_area, alpha, unlinked_area):
        command(root, "concepts", "add-area", mqtt, area)
    command(root, "concepts", "remove-area", mqtt, unlinked_area)
    session_ids = []
    evidence_ids = []
    recent = "2027-01-01T00:00:00Z"
    for at in (AT, AT, recent, recent, recent):
        session = command(root, "sessions", "create", "Lab", "--at", at, "--duration-minutes", "15",
                          "--description", "Omitted", "--notes", "Omitted")
        record = command(root, "evidence", "create", "Trial", "--type", "test_result", "--at", at,
                         "--result", "✓" * 300, "--session", session["id"], "--description", "Omitted",
                         "--artifact-ref", "/does/not/exist")
        command(root, "sessions", "add-concept", session["id"], mqtt)
        command(root, "evidence", "add-concept", record["id"], mqtt)
        session_ids.append(session["id"])
        evidence_ids.append(record["id"])
    for group, identifiers in (("sessions", session_ids), ("evidence", evidence_ids)):
        command(root, group, "remove-concept", identifiers[3], mqtt)
        command(root, group, "delete", identifiers[4], "--yes")
    opts = ("--areas-limit", "1", "--sessions-limit", "1", "--evidence-limit", "1")
    before = snapshot(root)
    data = context(root, mqtt, *opts)
    assert data["concept"]["content_revision"] == 2
    assert data["concept"]["description"] == "á" * 512 and data["concept"]["description_truncated"] is True
    assert data["concept"]["source_kind"] == "imported"
    assert data["concept"]["source_ref"] == "ref:" + "x" * 252 and data["concept"]["source_ref_truncated"] is True
    assert data["progress"] == {"status": "practicing", "updated_at": progress["updated_at"]}
    assert data["areas"]["items"] == [{"id": alpha, "parent_id": root_area, "name": "Alpha"}]
    assert data["sessions"]["items"] == [{"id": session_ids[2], "title": "Lab",
                                         "activity_at": "2027-01-01T00:00:00.000000+00:00", "duration_minutes": 15}]
    assert data["evidence"]["items"] == [{
        "id": evidence_ids[2], "title": "Trial", "evidence_type": "test_result", "result": "✓" * 160,
        "result_truncated": True, "occurred_at": "2027-01-01T00:00:00.000000+00:00",
        "session_id": session_ids[2], "session_state": "active",
    }]
    for collection in ("areas", "sessions", "evidence"):
        assert (data[collection]["has_more"], data[collection]["next_offset"],
                data[collection]["returned_count"]) == (True, 1, 1)
    second = context(root, mqtt, "--areas-offset", "1", "--sessions-offset", "1", "--evidence-offset", "1")
    assert ids(second["areas"]["items"]) == [root_area]
    assert ids(second["sessions"]["items"]) == sorted(session_ids[:2])
    assert ids(second["evidence"]["items"]) == sorted(evidence_ids[:2])
    assert all(row["activity_at"] == UTC_AT for row in second["sessions"]["items"])
    for collection in ("areas", "sessions", "evidence"):
        assert (second[collection]["has_more"], second[collection]["next_offset"]) == (False, None)
    assert snapshot(root) == before

    # Restoring endpoints restores only the effective active memberships.
    command(root, "sessions", "restore", session_ids[4])
    command(root, "evidence", "restore", evidence_ids[4])
    command(root, "sessions", "delete", session_ids[2], "--yes")
    restored = context(root, mqtt)
    assert ids(restored["sessions"]["items"]) == [session_ids[4], *sorted(session_ids[:2])]
    assert ids(restored["evidence"]["items"]) == [*sorted((evidence_ids[2], evidence_ids[4])),
                                                 *sorted(evidence_ids[:2])]
    assert next(item for item in restored["evidence"]["items"]
                if item["id"] == evidence_ids[2])["session_state"] == "inactive"


def test_search_and_context_do_not_sync_or_change_graph_identity(root, monkeypatch):
    mqtt = create(root, "MQTT")
    reference = f"learning:concept:{mqtt}"
    identity = Graph(root).resolve(reference)["node_uid"]
    # Leave legitimate pending work for the reads to encounter.
    with storage.transaction(root, write=True) as (connection, _):
        connection.execute("UPDATE concepts SET name='MQTT pending' WHERE id=?", (mqtt,))
        assert connection.execute("SELECT count(*) FROM graph_outbox").fetchone()[0] == 1

    def unexpected_sync(*args, **kwargs):
        pytest.fail("A read triggered Graph synchronization")

    baseline = snapshot(root)
    with monkeypatch.context() as patch:
        patch.setattr(Graph, "sync", unexpected_sync)
        assert ids(search(root, "MQTT")["items"]) == [mqtt]
        assert context(root, mqtt)["concept"]["name"] == "MQTT pending"
    assert snapshot(root) == baseline
    Graph(root).sync("learning")
    assert Graph(root).resolve(reference)["node_uid"] == identity


def test_context_keeps_one_snapshot_during_a_concurrent_sqlite_write(root, monkeypatch):
    mqtt = create(root, "MQTT")
    area = command(root, "areas", "create", "Area")["id"]
    command(root, "concepts", "add-area", mqtt, area)
    original = queries._context_page
    assert context(root, mqtt)["areas"]["returned_count"] == 1
    with closing(sqlite3.connect(root / DATABASE, timeout=0)) as writer:
        def update_between_sections(connection, statement, *args):
            if statement == queries.AREAS_QUERY:
                writer.execute("UPDATE concept_areas SET deleted_at=? WHERE concept_id=?", (UTC_AT, mqtt))
                with pytest.raises(sqlite3.OperationalError) as exc:
                    writer.commit()
                assert exc.value.sqlite_errorcode == sqlite3.SQLITE_BUSY
            return original(connection, statement, *args)

        with monkeypatch.context() as patch:
            patch.setattr(queries, "_context_page", update_between_sections)
            assert ids(context(root, mqtt)["areas"]["items"]) == [area]
        writer.commit()
    assert context(root, mqtt)["areas"]["items"] == []


def test_search_uses_bounded_default_and_maximum_pages(root):
    with storage.transaction(root, write=True) as (connection, _):
        connection.executemany(
            "INSERT INTO concepts (id, entity_uid, name, name_key, namespace, description, created_at, "
            "updated_at, version) VALUES (?, ?, ?, ?, 'default', '', ?, ?, 1)",
            ((str(uuid4()), uuid4().hex, f"Concept {index:03}", f"concept {index:03}", UTC_AT, UTC_AT)
             for index in range(201)),
        )
    default = search(root, "concept")
    assert len(default["items"]) == default["next_offset"] == 50
    maximum = search(root, "concept", "--limit", "200")
    assert len(maximum["items"]) == maximum["next_offset"] == 200
    tail = search(root, "concept", "--limit", "200", "--offset", "200")
    assert tail["next_offset"] is None and [row["name"] for row in tail["items"]] == ["Concept 200"]


def test_context_bounds_high_fanout_without_a_total_count(root):
    mqtt = create(root, "MQTT")
    sessions = sorted(str(uuid4()) for _ in range(53))
    with storage.transaction(root, write=True) as (connection, _):
        connection.executemany(
            "INSERT INTO learning_sessions (id, title, activity_at, created_at, updated_at) VALUES (?, 'Lab', ?, ?, ?)",
            ((session, UTC_AT, UTC_AT, UTC_AT) for session in sessions),
        )
        connection.executemany(
            "INSERT INTO session_concepts (session_id, concept_id, created_at) VALUES (?, ?, ?)",
            ((session, mqtt, UTC_AT) for session in sessions),
        )
    collection = context(root, mqtt)["sessions"]
    assert collection["returned_count"] == collection["next_offset"] == 10
    collection = context(root, mqtt, "--sessions-limit", "50")["sessions"]
    assert collection["returned_count"] == collection["next_offset"] == 50
    assert collection["has_more"] and ids(collection["items"]) == sessions[:50]
    tail = context(root, mqtt, "--sessions-offset", "50")["sessions"]
    assert tail["returned_count"] == 3 and ids(tail["items"]) == sessions[50:]
    assert not tail["has_more"] and tail["next_offset"] is None
