"""Traversal policy with deterministic synthetic identities and real Graph storage."""

import pytest

from cerebro.core.graph.relationships import create_relationship, delete_relationship, restore_relationship
from cerebro.core.graph.storage import database, ensure_graph, read_status
from cerebro.core.graph.traversal import traverse
from cerebro.core.profiles import ProfileError, register_profile


@pytest.fixture
def graph(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir(mode=0o700)
    register_profile(root)
    ensure_graph(root, "fixture", 1)
    with database(root, install=True) as (db, *_):
        with db:
            db.executemany(
                "INSERT INTO graph_nodes VALUES (?, 'fixture', 'item', ?, 'active', NULL, 't', 't', NULL)",
                [(str(i), f'entity-{i}') for i in range(8)],
            )
    return root


def query(root, uid="0", **kwargs):
    return traverse(root, uid, available_modules={"fixture"}, **kwargs)


def link(root, left, right, kind="TEACHES"):
    return create_relationship(root, str(left), str(right), kind, available_modules={"fixture"})


def states(root, uid, status):
    with database(root, install=True) as (db, *_):
        with db:
            db.execute("UPDATE graph_nodes SET status=?, deleted_at=? WHERE node_id=?",
                       (status, "deleted" if status == "soft_deleted" else None, uid))


def test_depth_cycle_shortest_paths_distinct_edges_and_determinism(graph):
    edges = [link(graph, 0, 1), link(graph, 1, 2), link(graph, 2, 0),
             link(graph, 0, 2, "MENTORS"), link(graph, 0, 1, "KNOWS")]
    before = (graph / ".cerebro/graph.sqlite3").read_bytes()
    zero = query(graph, depth=0)
    assert [(n["node_uid"], n["distance"]) for n in zero["nodes"]] == [("0", 0)]
    assert zero["relationships"] == [] and not zero["truncated"]
    one = query(graph, depth=1)
    assert [(n["node_uid"], n["distance"]) for n in one["nodes"]] == [("0", 0), ("1", 1), ("2", 1)]
    assert len(one["relationships"]) == 4
    two = query(graph, depth=2)
    assert len(two["nodes"]) == 3
    assert {e["relationship_uid"] for e in two["relationships"]} == {e["relationship_uid"] for e in edges}
    assert two == query(graph, depth=2)
    assert not two["truncated"]
    assert (graph / ".cerebro/graph.sqlite3").read_bytes() == before
    assert read_status(graph)["integrity"] == "ok"


def test_chain_maximum_depth_and_configurable_internal_safety(graph):
    for i in range(7):
        link(graph, i, i + 1)
    assert [n["distance"] for n in query(graph, depth=2)["nodes"]] == [0, 1, 2]
    assert len(query(graph, depth=5)["nodes"]) == 6
    assert len(query(graph, depth=7, max_depth=7)["nodes"]) == 8
    with pytest.raises(ProfileError, match="0..5"):
        query(graph, depth=6)


@pytest.mark.parametrize("direction,expected", [("out", {"0", "1", "3"}),
                                               ("in", {"0", "2", "3"}),
                                               ("both", {"0", "1", "2", "3"})])
def test_direction_preserves_directed_endpoints_and_symmetric_semantics(graph, direction, expected):
    outgoing = link(graph, 0, 1)
    incoming = link(graph, 2, 0)
    symmetric = link(graph, 3, 0, "KNOWS")
    link(graph, 0, 0, "OWNS")
    result = query(graph, direction=direction)
    assert {n["node_uid"] for n in result["nodes"]} == expected
    for edge in result["relationships"]:
        if edge["relationship_uid"] == outgoing["relationship_uid"]:
            assert edge["source_node_uid"] == "0" and edge["target_node_uid"] == "1" and edge["directed"]
        if edge["relationship_uid"] == incoming["relationship_uid"]:
            assert edge["source_node_uid"] == "2" and edge["target_node_uid"] == "0"
        if edge["relationship_uid"] == symmetric["relationship_uid"]:
            assert edge["symmetric"] and not edge["directed"]
    # Starting at the canonical target also crosses symmetric edges in either direction.
    assert {n["node_uid"] for n in query(graph, "3", direction=direction)["nodes"]} == {"0", "3"}


def test_type_filter_at_every_hop(graph):
    link(graph, 0, 1, "KNOWS")
    link(graph, 1, 2, "MENTORS")
    link(graph, 1, 3, "KNOWS")
    result = query(graph, relation_type="KNOWS", depth=2)
    assert {n["node_uid"] for n in result["nodes"]} == {"0", "1", "3"}
    assert all(e["relation_type"] == "KNOWS" for e in result["relationships"])
    assert len(query(graph, relation_type="OWNS")["nodes"]) == 1


def test_node_limit_keeps_distinct_edges_and_explains_partial_result(graph):
    link(graph, 0, 1, "KNOWS")
    link(graph, 0, 1, "MENTORS")
    link(graph, 0, 2, "OWNS")
    result = query(graph, limit=2)
    assert len(result["nodes"]) == 2 and len(result["relationships"]) == 2
    assert result["truncated"] and result["truncation_reasons"] == ["node_limit"]
    uids = {n["node_uid"] for n in result["nodes"]}
    assert all({e["source_node_uid"], e["target_node_uid"]} <= uids for e in result["relationships"])
    assert not query(graph, limit=3)["truncated"]  # Exact node capacity isn't truncation.
    assert query(graph, limit=1)["truncated"]


def test_independent_edge_and_scan_caps(graph):
    link(graph, 0, 1, "KNOWS")
    link(graph, 0, 1, "MENTORS")
    edge_limited = query(graph, relationship_limit=1)
    assert edge_limited["truncation_reasons"] == ["relationship_limit"]
    assert len(edge_limited["relationships"]) == 1
    scan_limited = query(graph, candidate_limit=1)
    assert scan_limited["truncation_reasons"] == ["candidate_limit"]
    assert scan_limited["candidates_examined"] == 1
    assert not query(graph, relationship_limit=2)["truncated"]
    # A graph with no outgoing adjacency is complete even with a small scan budget.
    assert not query(graph, "7", candidate_limit=1)["truncated"]


def test_lifecycle_history_and_restoration(graph):
    edge = link(graph, 0, 1)
    states(graph, "1", "soft_deleted")
    assert len(query(graph)["nodes"]) == 1
    history = query(graph, include_inactive=True)
    assert history["nodes"][1]["status"] == history["nodes"][1]["stored_status"] == "soft_deleted"
    assert not history["relationships"][0]["usable"]
    assert history["relationships"][0]["status"] == "active"
    states(graph, "1", "active")
    assert query(graph)["relationships"][0]["usable"]
    delete_relationship(graph, edge["relationship_uid"], available_modules={"fixture"})
    assert query(graph)["relationships"] == []
    assert query(graph, include_inactive=True)["relationships"][0]["status"] == "soft_deleted"
    restore_relationship(graph, edge["relationship_uid"], available_modules={"fixture"})
    assert query(graph)["relationships"][0]["relationship_uid"] == edge["relationship_uid"]


def test_inactive_root_unavailable_module_and_authoritative_status(graph):
    link(graph, 0, 1)
    for status in ("soft_deleted", "unavailable"):
        states(graph, "0", status)
        with pytest.raises(ProfileError) as error:
            query(graph)
        assert error.value.code == "inactive_graph_node"
        assert query(graph, include_inactive=True)["root"]["status"] == status
    states(graph, "0", "active")
    assert len(query(graph, node_status=lambda node: "soft_deleted" if node["node_uid"] == "1" else "active")["nodes"]) == 1
    with pytest.raises(ProfileError):
        traverse(graph, "0", available_modules=set())
    historical = traverse(graph, "0", available_modules=set(), include_inactive=True)
    assert all(n["status"] == "unavailable" for n in historical["nodes"])
    assert all(not e["usable"] for e in historical["relationships"])
    with database(graph, install=True) as (db, *_):
        with db:
            db.execute("UPDATE graph_modules SET status='unavailable'")
    assert query(graph, include_inactive=True)["root"]["status"] == "unavailable"


@pytest.mark.parametrize("options,code", [({"depth": -1}, "invalid_graph_depth"),
    ({"depth": True}, "invalid_graph_depth"), ({"max_depth": 11}, "invalid_graph_depth"),
    ({"direction": "sideways"}, "invalid_graph_direction"), ({"limit": 501}, "invalid_graph_limit"),
    ({"limit": 0}, "invalid_graph_limit"), ({"candidate_limit": 20001}, "invalid_graph_limit"),
    ({"relationship_limit": 5001}, "invalid_graph_limit"), ({"include_inactive": 1}, "invalid_graph_filter"),
    ({"relation_type": "bad"}, "invalid_relationship_type"),
    ({"relation_type": "UNKNOWN"}, "relationship_type_not_found")])
def test_validation(graph, options, code):
    with pytest.raises(ProfileError) as error:
        query(graph, **options)
    assert error.value.code == code


def test_missing_node_and_workspace_isolation(graph, tmp_path):
    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    register_profile(other)
    ensure_graph(other, "fixture", 1)
    for root, uid in ((graph, "missing"), (other, "0")):
        with pytest.raises(ProfileError) as error:
            query(root, uid)
        assert error.value.code == "graph_node_not_found"


def test_source_failure_invalid_status_and_stale_restore_do_not_reactivate(graph):
    link(graph, 0, 1)
    before = (graph / ".cerebro/graph.sqlite3").read_bytes()

    def unreadable(node):
        if node["node_uid"] == "1":
            raise ProfileError("Unreadable source", "fixture_source_invalid")
        return "active"

    with pytest.raises(ProfileError) as error:
        query(graph, node_status=unreadable)
    assert error.value.code == "fixture_source_invalid"
    with pytest.raises(ProfileError) as error:
        query(graph, node_status=lambda node: "invalid")
    assert error.value.code == "invalid_graph_entity"
    assert (graph / ".cerebro/graph.sqlite3").read_bytes() == before
    states(graph, "1", "soft_deleted")
    assert len(query(graph, node_status=lambda node: "active")["nodes"]) == 1
    historical = query(graph, include_inactive=True, node_status=lambda node: "active")
    assert historical["nodes"][1]["status"] == "soft_deleted"
    assert not historical["relationships"][0]["usable"]
