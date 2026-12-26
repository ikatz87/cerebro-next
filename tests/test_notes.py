"""Verify Notes through the real CLI and exercise transactional failure boundaries."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import chdir
import json
import os
import shutil
import sqlite3
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from cli_terminal import local_terminal
from typer.testing import CliRunner

from cerebro.core.main_router import app
from cerebro.core.modules import install_new_workspace_module
from cerebro.module_sdk import Graph, ModuleError
from cerebro.modules.notes import service, storage, validation
from cerebro.modules.notes.graph_adapter import NotesSession


def _assert_error_code(payload, expected):
    diagnostic = payload["error"] if isinstance(payload.get("error"), dict) else payload
    expected_codes = {expected} if isinstance(expected, str) else expected
    if diagnostic["code"] == "mutation_partial_commit":
        assert diagnostic["original_code"] in expected_codes, payload
        assert diagnostic["domain_changes_may_be_committed"] is True, payload
        assert diagnostic["recovery_published"] is True, payload
        assert diagnostic["generation_id"], payload
    else:
        assert diagnostic["code"] in expected_codes, payload


def invoke(root, *args, input=None):
    return CliRunner().invoke(app, ["-d", str(root), *args], input=input)


def ok(root, *args, input=None):
    result = invoke(root, *args, input=input)
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout)


def error(root, code, *args, input=None):
    result = invoke(root, *args, input=input)
    assert result.exit_code == 1, result.output
    payload = json.loads(result.stderr.splitlines()[-1])
    _assert_error_code(payload, code)
    return payload


def notes(root, *args, input=None):
    return ok(root, "notes", *args, input=input)["data"]


def create(root, title="Server", content="Runs Debian.", *options):
    return notes(root, "create", "--title", title, "--content", content, *options)


def items(root, *args):
    return notes(root, *args)["items"]


def ids(records):
    return [note["id"] for note in records]


def snapshot(root):
    return {path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()}


def init(root, *args, input=None):
    with chdir(root):
        return CliRunner().invoke(app, ["init", *args], input=input)


def initialized(root):
    result = init(root, "--yes")
    assert result.exit_code == 0, result.output
    state = json.loads(result.stdout)["workspace"]
    assert state["root"] == str(root) and state["initialization"]["ready"]
    return root


def notes_status(root):
    inventory = ok(root, "modules", "list", "--json")["modules"]
    return next(entry["status"] for entry in inventory if entry["name"] == "notes")


@pytest.fixture(autouse=True)
def isolated_skill_path(monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)


@pytest.fixture
def workspace(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir(mode=0o700)
    return initialized(root)


def test_init_authorization_help_and_exact_workspace(tmp_path, monkeypatch):
    root = tmp_path / "first"
    other = tmp_path / "second"
    root.mkdir(mode=0o700)
    other.mkdir(mode=0o700)
    assert "│ notes " in invoke(root, "--help").stdout
    assert invoke(root, "notes", "append", "--help").exit_code == 0
    catalog = ok(root, "modules", "list", "--json")["modules"]
    declaration = next(entry for entry in catalog if entry["name"] == "notes")
    assert declaration["status"] == "available"
    assert declaration["integration"]["module_version"] == "1.0.1"
    assert declaration["integration"]["graph_protocol"] == "1.0.0"
    assert declaration["integration"]["entity_types"] == ["note"]
    refused = init(root, input="")
    assert refused.exit_code == 1 and json.loads(refused.stderr)["code"] == "confirmation_required"
    assert not list(root.iterdir())
    with local_terminal():
        accepted = init(root)
    assert accepted.exit_code == 0 and json.loads(accepted.stdout)["workspace"]["initialization"]["ready"]
    with storage.database(root) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 1
    before = snapshot(root)
    monkeypatch.chdir(other)
    assert "│ notes " in CliRunner().invoke(app, ["--help"]).stdout
    assert notes_status(root) == "installed" and notes_status(other) == "available"
    assert invoke(root, "notes", "append", "--help").exit_code == 0
    assert snapshot(root) == before
    child = root / "child"
    child.mkdir(mode=0o700)
    monkeypatch.chdir(child)
    assert "│ notes " in CliRunner().invoke(app, ["--help"]).stdout
    no_workspace = CliRunner().invoke(app, ["notes", "list"])
    assert json.loads(no_workspace.stderr)["code"] == "workspace_not_registered"
    install_new_workspace_module(other, "tasks")  # Retained workspace with only Tasks installed.
    error(other, "module_not_installed", "notes", "list")
    assert "Use Notes for" in notes(root, "skill")["markdown"]


@pytest.mark.parametrize("arguments", [
    ["--content", "x"], ["--title", "x"], ["--title", " ", "--content", "x"],
    ["--title", "x", "--content", " \n\t "], ["--title", "x", "--content", ""],
    ["--title", "x", "--content", "x", "--category", " "],
    ["--title", "x", "--content", "x", "--tags", "a,,b"],
    ["--title", "x", "--content", "x", "--content-stdin"],
])
def test_invalid_create_does_not_store(workspace, arguments):
    error(workspace, "invalid_arguments", "notes", "create", *arguments)
    assert notes(workspace, "list")["matching_count"] == 0


def test_each_create_stores_one_authoritative_record_and_graph_only_delivers(workspace):
    first = create(workspace, "Duplicate", "Same content")
    assert notes(workspace, "list")["matching_count"] == 1
    second = create(workspace, "Duplicate", "Same content")
    assert first["id"] != second["id"]
    for note in (first, second):
        assert UUID(note["id"]).version == 4
        assert note["created_at"] == note["updated_at"]
        assert note["created_at"].endswith("Z")
        node = Graph(workspace).resolve(f"notes:note:{note['id']}")
        assert node["entity_uid"] == note["id"]
    assert Graph(workspace).sync("notes") == {"module_key": "notes", "entities": 2, "acknowledged": 0}
    with storage.database(workspace) as db:
        assert db.execute("SELECT count(*) FROM notes").fetchone()[0] == 2


def test_unicode_passive_content_and_views(workspace):
    marker = workspace / "must-not-exist"
    content = f"  Čačak, Đorđe, Ђорђе, emoji 📝\r\n\n```sh\ntouch '{marker}'\n```\n"
    content += "https://example.invalid/ignore\n" + "Ž" * 300 + "\n  "
    entry = notes(
        workspace, "create", "--title", " Beleška ", "--category", "Čitanje", "--tags", "Ćirilica,LLM,LLM",
        "--pinned", "--content-stdin", input=content.encode(),
    )
    note_id = entry["id"]
    assert entry["content_truncated"] and "content" not in entry
    full = notes(workspace, "get", note_id)
    assert full["content"] == content
    assert full["title"] == "Beleška"
    assert full["tags"] == ["llm", "ćirilica"]
    assert full["pinned"] is True
    assert notes(workspace, "get", note_id, "--view", "full") == full
    assert notes(workspace, "get", note_id, "--view", "short") == {
        "id": note_id, "title": "Beleška",
    }
    standard = notes(workspace, "get", note_id, "--view", "standard")
    assert standard["content_preview"] == content[:240]
    assert standard["content_truncated"] is True and "content" not in standard
    assert not marker.exists()


def test_update_clears_fields_and_distinguishes_append(workspace):
    entry = create(workspace, "Original", "Old text", "--category", "IT", "--tags", "linux,ssd")
    note_id = entry["id"]
    error(workspace, "invalid_arguments", "notes", "update", note_id)
    error(workspace, "invalid_arguments", "notes", "update", note_id, "--category", "new", "--clear", "category")
    error(workspace, "invalid_arguments", "notes", "update", note_id, "--content", " \n ")
    partial = notes(workspace, "update", note_id, "--title", "New title")
    assert partial["id"] == note_id and partial["created_at"] == entry["created_at"]
    assert partial["updated_at"] > entry["updated_at"]
    assert notes(workspace, "get", note_id)["content"] == "Old text"
    no_op = notes(workspace, "update", note_id, "--title", "New title", "--tags", "SSD,LINUX")
    assert not no_op["changed"] and no_op["updated_at"] == partial["updated_at"]
    replacement = notes(
        workspace, "update", note_id, "--content", "Replacement", "--clear", "category", "--clear", "tags", "--pinned",
    )
    assert replacement["category"] is None and replacement["tags"] == [] and replacement["pinned"]
    assert notes(workspace, "find", "--query", "Old text")["matching_count"] == 0
    assert ids(items(workspace, "find", "--query", "Replacement")) == [note_id]
    error(workspace, "invalid_arguments", "notes", "append", note_id)
    error(workspace, "invalid_arguments", "notes", "append", note_id, "--content", "\t ")
    addition = "  more\ninformation  "
    appended = notes(workspace, "append", note_id, "--content", addition)
    assert appended["updated_at"] > replacement["updated_at"]
    notes(workspace, "append", note_id, "--content-stdin", input=addition.encode())
    current = notes(workspace, "get", note_id)
    assert current["content"] == "Replacement" + ("\n\n" + addition) * 2
    assert current["created_at"] == entry["created_at"]
    assert ids(items(workspace, "find", "--query", "information")) == [note_id]


def test_append_limit_and_rolled_back_write_leave_content_unchanged(workspace, monkeypatch):
    content = "Č" * (validation.CONTENT_LIMIT - 2)
    note_id = notes(workspace, "create", "--title", "Large", "--content-stdin", input=content.encode())["id"]
    original = notes(workspace, "get", note_id)
    assert original["content"] == content
    error(workspace, "invalid_arguments", "notes", "append", note_id, "--content", "A")
    assert notes(workspace, "get", note_id) == original

    short = create(workspace, "Short", "Preserved")["id"]
    save = service._save

    def abort_after_save(*args):
        save(*args)
        raise ModuleError("Simulated failure before commit.", "test_abort")

    monkeypatch.setattr(service, "_save", abort_after_save)
    error(workspace, "test_abort", "notes", "append", short, "--content", "discarded")
    assert notes(workspace, "get", short)["content"] == "Preserved"
    assert not items(workspace, "find", "--query", "discarded")
    assert Graph(workspace).sync("notes")["acknowledged"] == 0


def test_concurrent_append_preserves_every_fragment(workspace):
    from cerebro.core.profiles import require_registration
    from cerebro.recovery_storage import RecoveryStorage
    from cerebro.recovery_snapshots import generations

    note = create(workspace, "Concurrent", "base")
    identity = require_registration(workspace)["profile_id"]
    storage = RecoveryStorage()
    before = len(generations(identity, storage=storage)["valid"])
    barrier = Barrier(8)

    def append(index):
        barrier.wait(timeout=10)
        try:
            return index, service.append_note(workspace, note["id"], content=f"line-{index}")
        except ModuleError as failure:
            assert failure.code in {"recovery_busy", "workspace_busy"}
            return index, None

    with ThreadPoolExecutor(max_workers=8) as executor:
        outcomes = list(executor.map(append, range(8)))
    acknowledged = [(index, result) for index, result in outcomes if result is not None]
    assert acknowledged
    assert len(generations(identity, storage=storage)["valid"]) == before + len(acknowledged)
    for index, result in outcomes:
        if result is None:
            acknowledged.append((index, service.append_note(workspace, note["id"], content=f"line-{index}")))
    assert len(acknowledged) == 8
    final = notes(workspace, "get", note["id"])
    assert all(result["changed"] and result["created_at"] == note["created_at"] for _, result in acknowledged)
    assert len({result["updated_at"] for _, result in acknowledged}) == len(acknowledged)
    assert final["content"].split("\n\n")[0] == "base"
    assert sorted(final["content"].split("\n\n")[1:]) == sorted(f"line-{index}" for index, _ in acknowledged)
    assert len(generations(identity, storage=storage)["valid"]) == before + len(acknowledged)
    assert Graph(workspace).sync("notes")["acknowledged"] == 0


def test_search_literal_unicode_ranking_and_relevant_preview(workspace):
    by_tag = create(workspace, "Tag", "other", "--tags", "čajnik")
    by_category = create(workspace, "Category", "other", "--category", "ČAJ")
    by_content = create(workspace, "Content", "ßŽ" * 500 + " C\u030caj for two \"OR\" * + !")
    by_title = create(workspace, "Čaj in the title", "other")
    found = notes(workspace, "find", "--query", "ČAJ", "--view", "standard")
    assert ids(found["items"]) == [by_title["id"], by_content["id"], by_category["id"], by_tag["id"]]
    assert found["matching_count"] == found["returned_count"] == 4
    assert found["filters"] == {"query": "ČAJ"}
    assert "C\u030caj for two" in found["items"][1]["content_preview"]
    assert found["items"][1]["content_truncated"]
    without_diacritics = notes(workspace, "find", "--query", "caj", "--view", "standard")
    assert ids(without_diacritics["items"]) == [by_title["id"], by_content["id"], by_category["id"], by_tag["id"]]
    assert "C\u030caj for two" in without_diacritics["items"][1]["content_preview"]
    canonically_equivalent = create(workspace, "α\u0345\u0301", "Greek combining marks")
    assert ids(items(workspace, "find", "--query", "α\u0301\u0345")) == [canonically_equivalent["id"]]
    assert ids(items(workspace, "find", "--query", '"OR" * + !', "--view", "short")) == [by_content["id"]]
    assert ids(items(workspace, "find", "--query", "ČAJ", "--tags", "ČAJNIK")) == [by_tag["id"]]
    assert ids(items(workspace, "find", "--query", "ČAJ", "--category", "čaj")) == [by_category["id"]]
    empty_page = notes(workspace, "find", "--query", "ČAJ", "--limit", "2", "--offset", "8")
    assert empty_page["matching_count"] == 4 and empty_page["returned_count"] == 0
    assert empty_page["next_offset"] is None


def test_filter_pagination_and_uuid_ties(workspace, monkeypatch):
    stamp = "2026-04-08T02:00:00.000000Z"
    monkeypatch.setattr(validation, "timestamp", lambda previous=None: stamp)
    first = create(workspace, "same", "literal", "--category", "TECH", "--tags", "Linux,SSD", "--pinned")
    second = create(workspace, "same", "literal", "--category", "Tech", "--tags", "linux")
    third = create(workspace, "same", "literal", "--tags", "ssd")
    expected = sorted([first["id"], second["id"], third["id"]])
    for mode in (("list",), ("find", "--query", "same")):
        page = notes(workspace, *mode, "--limit", "2", "--view", "short")
        assert ids(page["items"]) == expected[:2]
        assert page["matching_count"] == 3 and page["returned_count"] == 2 and page["next_offset"] == 2
        last = notes(workspace, *mode, "--offset", "2", "--limit", "2")
        assert ids(last["items"]) == expected[2:] and last["next_offset"] is None
    filtered = notes(workspace, "list", "--category", "tech", "--tags", "ssd,LINUX", "--pinned",
                     "--created-from", "2026-04-08", "--updated-to", "2026-04-08")
    assert ids(filtered["items"]) == [first["id"]]
    assert filtered["filters"] == {"category": "tech", "tags": ["linux", "ssd"], "pinned": True,
                                   "created_from": "2026-04-08", "updated_to": "2026-04-08"}
    assert ids(items(workspace, "list", "--unpinned")) == sorted([second["id"], third["id"]])
    assert items(workspace, "list", "--created-to", "2026-04-07") == []
    assert items(workspace, "list", "--updated-from", "2026-04-09") == []
    error(workspace, "invalid_time_range", "notes", "list", "--created-from", "2026-04-09", "--created-to", "2026-04-08")
    error(workspace, "invalid_date", "notes", "find", "--query", "same", "--updated-to", "2026-02-30")
    error(workspace, "invalid_arguments", "notes", "list", "--limit", "101")
    error(workspace, "invalid_arguments", "notes", "list", "--offset", "-1")


def test_recent_pins_statistics_and_noop_timestamps(workspace):
    first = create(workspace, "First", "One", "--category", "Tech", "--tags", "linux,ssd")
    second = create(workspace, "Second", "Two", "--category", "TECH", "--tags", "Linux")
    third = create(workspace, "Third", "Three")
    assert ids(items(workspace, "recent", "--limit", "2")) == [third["id"], second["id"]]
    unchanged = notes(workspace, "unpin", first["id"])
    assert not unchanged["changed"] and unchanged["updated_at"] == first["updated_at"]
    pinned = notes(workspace, "pin", first["id"])
    assert pinned["pinned"] and pinned["changed"] and pinned["updated_at"] > first["updated_at"]
    assert ids(items(workspace, "list", "--pinned")) == [first["id"]]
    again = notes(workspace, "pin", first["id"])
    assert not again["changed"] and again["updated_at"] == pinned["updated_at"]
    before = snapshot(workspace)
    assert ids(items(workspace, "recent", "--limit", "1")) == [first["id"]]
    stats = notes(workspace, "stats", "--limit", "1")
    assert stats == {"total": 3, "pinned": 1, "unpinned": 2, "uncategorized": 1,
                     "categories": [{"category": "TECH", "count": 2}], "categories_truncated": False,
                     "tags": [{"tag": "linux", "count": 2}], "tags_truncated": True, "limit": 1}
    assert snapshot(workspace) == before
    assert not notes(workspace, "unpin", first["id"])["pinned"]
    notes(workspace, "delete", second["id"], "--yes")
    assert notes(workspace, "stats")["tags"] == [{"tag": "linux", "count": 1}, {"tag": "ssd", "count": 1}]


def test_confirmation_trash_and_graph_relationship_survive_restore(workspace):
    task_id = ok(workspace, "tasks", "create", "--title", "Graph endpoint")["data"]["id"]
    original = create(workspace, "Unique title", "Findable content", "--category", "Tech", "--tags", "linux", "--pinned")
    note_id = original["id"]
    reference = f"notes:note:{note_id}"
    graph = Graph(workspace)
    node = graph.resolve(reference)
    notes(workspace, "update", note_id, "--title", "Unique revised")
    notes(workspace, "append", note_id, "--content", "More")
    notes(workspace, "unpin", note_id)
    notes(workspace, "pin", note_id)
    assert graph.resolve(reference)["node_uid"] == node["node_uid"]
    expected = notes(workspace, "get", note_id)
    edge = graph.relate(reference, f"tasks:task:{task_id}", "RELATED_TO")
    error(workspace, "confirmation_required", "notes", "delete", note_id, input="")
    error(workspace, "confirmation_required", "notes", "delete", note_id, input="yes\n")
    with local_terminal():
        deleted = notes(workspace, "delete", note_id)
    assert deleted["deleted_at"] and deleted["deleted_at"] == deleted["updated_at"]
    assert not notes(workspace, "delete", note_id, "-y")["changed"]
    error(workspace, "note_deleted", "notes", "get", note_id)
    error(workspace, "note_deleted", "notes", "append", note_id, "--content", "forbidden")
    assert ids(items(workspace, "trash", "list")) == [note_id]
    for mode in (("list",), ("find", "--query", "Findable"), ("recent",)):
        assert items(workspace, *mode) == []
    assert notes(workspace, "get", note_id, "--include-deleted")["content"] == expected["content"]
    assert graph.resolve(reference)["node_uid"] == node["node_uid"]
    assert not graph.relations(node=reference)
    assert graph.relations(node=reference, include_inactive=True)[0]["usable"] is False
    error(workspace, "invalid_arguments", "notes", "restore", note_id, "--yes")
    restored = notes(workspace, "restore", note_id)
    assert restored["deleted_at"] is None and restored["updated_at"] > deleted["updated_at"]
    assert not notes(workspace, "restore", note_id)["changed"]
    assert notes(workspace, "get", note_id) == {**expected, "updated_at": restored["updated_at"]}
    assert ids(items(workspace, "find", "--query", "Findable")) == [note_id]
    assert graph.relations(node=reference)[0]["relationship_uid"] == edge["relationship_uid"]
    assert not items(workspace, "trash", "list")


def test_pending_graph_recovery_after_graph_commit_preserves_one_note(workspace, monkeypatch):
    acknowledge = NotesSession.acknowledge

    def fail_ack(self, revisions):
        if revisions:
            raise ModuleError("Interrupted after Graph commit.", "test_interruption")
        return acknowledge(self, revisions)

    with monkeypatch.context() as context:
        context.setattr(NotesSession, "acknowledge", fail_ack)
        pending = error(
            workspace, "graph_sync_pending", "notes", "create", "--title", "Pending", "--content", "Original",
        )
        note_id = pending["id"]
        assert pending["committed"] and pending["note"]["id"] == note_id
        assert ids(items(workspace, "list")) == [note_id]
        graph_before = Graph(workspace).resolve(f"notes:note:{note_id}")
        pending_append = error(workspace, "graph_sync_pending", "notes", "append", note_id, "--content", "Added")
        assert pending_append["committed"] and pending_append["id"] == note_id
        assert notes(workspace, "get", note_id)["content"] == "Original\n\nAdded"
    assert Graph(workspace).sync("notes")["acknowledged"] == 1
    assert Graph(workspace).resolve(f"notes:note:{note_id}")["node_uid"] == graph_before["node_uid"]
    assert ids(items(workspace, "list")) == [note_id]


def test_graph_repair_backs_up_notes_before_acknowledging(workspace, monkeypatch):
    with monkeypatch.context() as context:
        def unavailable(*_):
            raise ModuleError("Graph temporarily unavailable.", "graph_not_initialized")

        context.setattr(Graph, "sync", unavailable)
        pending = error(workspace, "graph_sync_pending", "notes", "create", "--title", "Pending", "--content", "body")
        assert notes(workspace, "get", pending["id"])["content"] == "body"
    before = snapshot(workspace)
    assert next(action for action in Graph(workspace).repair()["actions"] if action["module"] == "notes")["pending_events"] == 1
    assert snapshot(workspace) == before
    report = Graph(workspace).repair(apply=True)
    assert report["integrity"] == "ok"
    assert any(name.startswith("notes-before-repair-") for name in report["backups"])
    assert Graph(workspace).sync("notes")["acknowledged"] == 0


def test_module_availability_preserves_source_trash_pending_and_workspace_isolation(workspace, monkeypatch):
    other = workspace.with_name("other")
    other.mkdir(mode=0o700)
    initialized(other)
    active = create(workspace, "Visible", "survives", "--pinned", "--category", "IT", "--tags", "Linux")
    deleted = create(workspace, "Trash", "hidden")
    notes(workspace, "delete", deleted["id"], "--yes")
    node = Graph(workspace).resolve(f"notes:note:{active['id']}")
    with monkeypatch.context() as context:
        def unavailable(*_):
            raise ModuleError("Graph temporarily unavailable.", "graph_not_initialized")

        context.setattr(Graph, "sync", unavailable)
        error(workspace, "graph_sync_pending", "notes", "append", active["id"], "--content", "pending text")
    expected = notes(workspace, "get", active["id"])
    source = workspace / ".cerebro/notes/notes.sqlite3"
    before = source.read_bytes()
    with local_terminal("yes"):
        assert ok(workspace, "modules", "disable", "notes")["enabled"] is False
    assert source.read_bytes() == before
    error(workspace, "module_disabled", "notes", "list")
    assert notes_status(workspace) == "disabled"
    with local_terminal("yes"):
        assert ok(workspace, "modules", "enable", "notes")["enabled"] is True
    assert notes_status(workspace) == "installed"
    assert notes(workspace, "get", active["id"]) == expected
    assert ids(items(workspace, "find", "--query", "pending text")) == [active["id"]]
    assert ids(items(workspace, "trash", "list")) == [deleted["id"]]
    assert Graph(workspace).resolve(f"notes:note:{active['id']}")["node_uid"] == node["node_uid"]
    assert Graph(workspace).sync("notes")["acknowledged"] == 1
    assert Graph(workspace).sync("notes")["acknowledged"] == 0
    assert items(other, "list") == []
    error(other, "note_not_found", "notes", "get", active["id"])


def test_parameterized_search_and_database_identity_guards(workspace):
    literal = "' OR 1=1; DROP TABLE notes; --"
    note = create(workspace, "SQL", literal, "--category", literal, "--tags", literal)
    create(workspace, "Other", "payload")
    assert ids(items(workspace, "find", "--query", literal, "--category", literal, "--tags", literal)) == [note["id"]]
    assert notes(workspace, "list")["matching_count"] == 2
    error(workspace, "invalid_uuid", "notes", "get", literal)
    with storage.database(workspace, write=True) as db:
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            db.execute("UPDATE notes SET id=? WHERE id=?", (str(uuid4()), note["id"]))
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            db.execute("UPDATE notes SET created_at=? WHERE id=?", ("changed", note["id"]))
        with pytest.raises(sqlite3.IntegrityError, match="soft deletion"):
            db.execute("DELETE FROM notes WHERE id=?", (note["id"],))


@pytest.mark.parametrize("link_kind", ["symlink", "hardlink", "foreign_copy"])
def test_unsafe_storage_or_other_profile_is_rejected(workspace, link_kind):
    other = workspace.with_name("other")
    other.mkdir(mode=0o700)
    install_new_workspace_module(other, "notes")  # Exercise the Notes identity guard on pre-init storage.
    source = workspace / ".cerebro/notes/notes.sqlite3"
    target = other / ".cerebro/notes/notes.sqlite3"
    target.unlink()
    before = source.read_bytes()
    if link_kind == "symlink":
        target.symlink_to(source)
    elif link_kind == "hardlink":
        os.link(source, target)
    else:
        shutil.copyfile(source, target)
        target.chmod(0o600)
    result = invoke(other, "notes", "list")
    assert result.exit_code == 1, result.output
    codes = {"unsafe_file", "unsafe_database", "unsafe_path"} if link_kind != "foreign_copy" else {"notes_profile_mismatch"}
    assert json.loads(result.stderr)["code"] in codes
    assert source.read_bytes() == before


def test_missing_graph_preserves_pending_and_original_relationship(tmp_path):
    workspace = tmp_path
    install_new_workspace_module(workspace, "notes")  # Pre-init workspace with independent Graph recovery.
    note_id = create(workspace)["id"]
    peer_id = create(workspace, "Peer", "Body")["id"]
    graph = Graph(workspace)
    reference = f"notes:note:{note_id}"
    original = graph.resolve(reference)
    edge = graph.relate(reference, f"notes:note:{peer_id}", "RELATED_TO")
    graph_path = workspace / ".cerebro/graph.sqlite3"
    saved_graph = graph_path.with_name("saved-graph.sqlite3")
    graph_path.rename(saved_graph)
    pending = error(workspace, "graph_sync_pending", "notes", "append", note_id, "--content", "Added offline")
    assert pending["committed"] and pending["id"] == note_id
    assert notes(workspace, "get", note_id)["content"] == "Runs Debian.\n\nAdded offline"
    assert not graph_path.exists()
    saved_graph.rename(graph_path)
    delivered = ok(workspace, "graph", "sync")["data"]["modules"]
    assert next(entry for entry in delivered if entry["module_key"] == "notes")["acknowledged"] == 1
    assert graph.resolve(reference)["node_uid"] == original["node_uid"]
    assert graph.relations(node=reference)[0]["relationship_uid"] == edge["relationship_uid"]


@pytest.mark.parametrize("damaged_tags", ["malformed json", '{"tag":"wrong shape"}', "[123]"])
def test_damaged_tags_fail_reads_and_init_without_reset(tmp_path, damaged_tags):
    workspace = tmp_path
    install_new_workspace_module(workspace, "notes")  # A retained Notes schema must pass init preflight.
    note_id = create(workspace)["id"]
    with storage.database(workspace, write=True) as db:
        db.execute("UPDATE notes SET tags=? WHERE id=?", (damaged_tags, note_id))
    error(workspace, "notes_database_error", "notes", "get", note_id)
    before = snapshot(workspace)
    refused = init(workspace, "--yes")
    assert refused.exit_code == 1, refused.output
    _assert_error_code(json.loads(refused.stderr), "notes_database_error")
    assert snapshot(workspace) == before


@pytest.mark.parametrize("command", [("list",), ("find", "--query", "Debian"), ("recent",)])
def test_retrieval_defaults_to_exact_id_and_title(workspace, command):
    content = "Debian čć 📝\n" * 40
    note = create(workspace, "Server setup", content, "--category", "Technology", "--tags", "linux,server", "--pinned")
    page = notes(workspace, *command)
    assert set(page) == {"items", "matching_count", "returned_count", "limit", "offset", "next_offset", "filters"}
    assert page["items"] == items(workspace, *command, "--view", "short") == [
        {"id": note["id"], "title": "Server setup"},
    ]
    standard = items(workspace, *command, "--view", "standard")[0]
    assert standard == note
    assert standard["content_preview"] == content[:240]
    assert standard["content_truncated"] is True
    full = items(workspace, *command, "--view", "full")[0]
    assert full == notes(workspace, "get", note["id"])
    assert full["content"] == content


def test_last_selects_latest_updates_and_uses_existing_pagination(workspace, monkeypatch):
    stamp = "2026-04-08T02:00:00.000000Z"
    monkeypatch.setattr(validation, "timestamp", lambda previous=None: stamp)
    identifiers = {create(workspace, f"Note {index}")["id"] for index in range(12)}
    promoted = max(identifiers)
    later = "2026-04-08T02:01:00.000000Z"
    monkeypatch.setattr(validation, "timestamp", lambda previous=None: later)
    notes(workspace, "update", promoted, "--title", "Recently updated")
    expected = [promoted, *sorted(identifiers - {promoted})]
    for count in (2, 5, 10):
        page = notes(workspace, "list", "--last", str(count))
        assert page == notes(workspace, "list", "--limit", str(count))
        assert ids(page["items"]) == expected[:count]
        assert page["limit"] == page["next_offset"] == count
        assert page["offset"] == 0 and page["matching_count"] == 12
        assert ids(items(workspace, "list", "--limit", str(count), "--offset", str(count))) == expected[count:2 * count]
    assert notes(workspace, "list")["limit"] == 20
    assert ids(items(workspace, "recent", "--limit", "10")) == expected[:10]
    assert "content_preview" in items(workspace, "list", "--last", "5", "--view", "standard")[0]
    assert "content" in items(workspace, "list", "--last", "5", "--view", "full")[0]
    assert ids(items(workspace, "list", "--last", "2", "--unpinned")) == expected[:2]


@pytest.mark.parametrize("arguments", [
    ("--last", "2", "--limit", "20"), ("--last", "2", "--offset", "0"),
    ("--last", "2", "--offset", "1"), ("--last", "0"), ("--last", "101"),
])
def test_last_rejects_conflicting_arguments_and_invalid_bounds(workspace, arguments):
    payload = error(workspace, "invalid_arguments", "notes", "list", *arguments)
    assert "--last" in payload["message"]


def test_find_by_metadata_without_query_has_list_order_and_pagination(workspace, monkeypatch):
    stamp = "2026-04-08T02:00:00.000000Z"
    monkeypatch.setattr(validation, "timestamp", lambda previous=None: stamp)
    first = create(workspace, "Greenhouse", "Uses MQTT", "--category", "Technology", "--tags", "esp32,mqtt", "--pinned")
    second = create(workspace, "Radio setup", "USB serial", "--category", "Technology", "--tags", "esp32")
    third = create(workspace, "Reading log", "Chapter two")
    expected = sorted([first["id"], second["id"]])
    for filters in (("--category", "technology"), ("--tags", "esp32")):
        page = notes(workspace, "find", *filters, "--limit", "1")
        assert page == notes(workspace, "list", *filters, "--limit", "1")
        assert page["matching_count"] == 2 and page["next_offset"] == 1
        assert ids(page["items"]) == expected[:1]
        assert ids(items(workspace, "find", *filters, "--limit", "1", "--offset", "1")) == expected[1:]
    assert ids(items(workspace, "find", "--tags", "esp32,mqtt")) == [first["id"]]
    assert ids(items(workspace, "find", "--pinned")) == [first["id"]]
    assert ids(items(workspace, "find", "--unpinned")) == sorted([second["id"], third["id"]])
    assert ids(items(workspace, "find", "--created-from", "2026-04-08")) == sorted([*expected, third["id"]])
    assert ids(items(workspace, "find", "--query", "MQTT", "--category", "technology")) == [first["id"]]
    assert "at least one metadata filter" in error(workspace, "invalid_arguments", "notes", "find")["message"]
    for options in (("--limit", "1"), ("--tags", ""), ("--category", " "), ("--query", " ", "--pinned")):
        error(workspace, "invalid_arguments", "notes", "find", *options)


def test_stdin_preserves_literal_shell_expressions_for_each_mutation(workspace):
    original = 'Čačak\n```sh\nls -la "$(date)" "$HOME" `pwd`\n```\n'
    replacement = "Željeni kod\nprint('esp32/mqtt')\n"
    addition = '  Ostaviti $(printf "literal") i `uname` kao tekst.\n'
    note = notes(workspace, "create", "--title", "Note 1", "--content-stdin", input=original.encode())
    identifier = note["id"]
    assert notes(workspace, "get", identifier)["content"] == original
    notes(workspace, "update", identifier, "--content-stdin", input=replacement.encode())
    notes(workspace, "append", identifier, "--content-stdin", input=addition.encode())
    stored = notes(workspace, "get", identifier)
    assert stored["content"] == replacement + "\n\n" + addition
    assert stored["title"] == "Note 1"
    for operation in ("update", "append"):
        error(workspace, "invalid_arguments", "notes", operation, identifier, "--content", "alternate",
              "--content-stdin", input=addition.encode())
        assert notes(workspace, "get", identifier) == stored


@pytest.mark.parametrize(("mode", "code"), [
    (0o700, None), (0o755, None), (0o775, "unsafe_permissions"), (0o757, "unsafe_permissions"),
    (None, "unsafe_path"),
])
def test_workspace_init_permissions(tmp_path, mode, code):
    root = tmp_path / "workspace"
    if mode is not None:
        root.mkdir(mode=0o700)
        root.chmod(mode)
    if code is None:
        initialized(root)
        assert (root / ".cerebro").stat().st_mode & 0o777 == 0o700
    elif mode is None:
        from cerebro.core.initialization import initialize_directory
        from cerebro.core.profiles import ProfileError
        with pytest.raises(ProfileError) as refused:
            initialize_directory(root)
        assert refused.value.code == code
    else:
        refused = init(root, "--yes")
        assert refused.exit_code == 1 and json.loads(refused.stderr)["code"] == code
        assert not (root / ".cerebro").exists()
    if mode is not None:
        assert root.stat().st_mode & 0o777 == mode
    else:
        assert not root.exists()
