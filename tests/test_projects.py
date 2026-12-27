"""Projects P1 public CLI acceptance and private storage regression tests."""

from contextlib import closing
from datetime import datetime, timedelta
import json
from pathlib import Path
import shutil
import sqlite3
import stat
from uuid import UUID, uuid4

import pytest
from typer.testing import CliRunner

from cerebro.module_sdk import REQUIRED_CAPABILITIES

from cerebro.core.main_router import app


DATABASE = Path(".cerebro/projects/projects.sqlite3")


@pytest.fixture
def cli(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    runner = CliRunner()

    def run(*args, input="", error=None, status="success", graph=False):
        result = runner.invoke(app, [str(arg) for arg in args], input=input)
        assert result.exit_code == (1 if error else 0), (args, result.output, result.exception)
        if error:
            assert not result.stdout
            response = json.loads(result.stderr.splitlines()[-1])
            assert response["status"] == "error"
            if graph:
                assert response["error"]["code"] == error
                assert response["error"]["message"]
            else:
                assert response["code"] == error
                assert response["message"] == response["error"]
            return response
        response = json.loads(result.stdout)
        assert response["status"] == status
        return response

    return run


@pytest.fixture
def projects(cli):
    cli("modules", "install", "projects", "--yes")

    def invoke(*args, **kwargs):
        return cli("projects", *args, **kwargs)

    return invoke


def test_install_schema_discovery_and_instruction_preservation(cli, tmp_path):
    entry = next(row for row in cli("modules", "list", "--json")["modules"] if row["name"] == "projects")
    assert entry["status"] == "available"
    assert entry["integration"] == {
        "module_key": "projects", "module_version": "1.4.0", "graph_protocol": "1.0.0",
        "entity_types": ["project"], "capabilities": list(REQUIRED_CAPABILITIES), "compatibility": "supported",
    }
    cli("projects", "list", error="workspace_not_registered")
    cli("modules", "install", "projects", "-d", tmp_path, error="confirmation_required")
    assert list(tmp_path.iterdir()) == []

    installed = cli("modules", "install", "projects", input="Y\n")
    assert installed["schema_version"] == 4 and installed["installation"] == "installed"
    assert cli("modules", "projects", "list") == {"status": "success", "operation": "list", "data": {"items": []}}
    database = tmp_path / DATABASE
    assert stat.S_IMODE(database.stat().st_mode) == 0o600
    assert stat.S_IMODE(database.parent.stat().st_mode) == 0o700
    with closing(sqlite3.connect(database)) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (4,)
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        assert tables == {"projects", "projects_metadata", "project_records", "project_record_revisions", "graph_outbox"}
    assert (tmp_path / ".cerebro/graph.sqlite3").exists()
    assert [row["name"] for row in cli("modules", "list", "--json")["modules"]
            if row["status"] == "installed"] == ["projects"]

    assert "Cerebro Projects" in cli("projects", "skill")["data"]["markdown"]
    (database.parent / "skills/skill.md").write_text("# Customized instructions\n")
    assert cli("modules", "install", "projects")["installation"] == "already_installed"
    assert cli("projects", "skill")["data"]["markdown"] == "# Customized instructions\n"


def test_create_get_find_and_duplicate_names(projects, tmp_path):
    external = tmp_path / "separate" / "project"
    response = projects(
        "create", "--name", "Cerebro Čitač", "--description", "Local registry", "--type", "software",
        "--local-path", external, "--repository-url", "https://example.org/org/cerebro",
        "--documentation-path", "../docs/Guide.md", "--goal", "Store project context", "--notes", "P1",
    )
    assert set(response) == {"status", "operation", "data"}
    assert response["operation"] == "create"
    first = response["data"]
    assert UUID(first["id"]).version == 4
    assert first == {
        "id": first["id"], "name": "Cerebro Čitač", "description": "Local registry", "project_type": "software",
        "status": "planned", "local_path": str(external), "repository_url": "https://example.org/org/cerebro",
        "documentation_path": "../docs/Guide.md", "goal": "Store project context", "notes": "P1",
        "created_at": first["created_at"], "updated_at": first["created_at"], "deleted_at": None,
    }
    assert datetime.fromisoformat(first["created_at"]).utcoffset() == timedelta(0)
    assert not external.parent.exists()

    second = projects("create", "--name", first["name"], "--status", "archived")["data"]
    assert second["id"] != first["id"] and second["status"] == "archived"
    assert second["project_type"] is None and second["goal"] is None
    assert projects("get", first["id"].upper())["data"] == first
    assert projects("get", UUID(first["id"]).hex)["data"] == first
    projects("get", "--", "--" + UUID(first["id"]).hex, error="invalid_uuid")
    assert projects("list")["data"]["items"] == [second, first]
    assert projects("find", "--name", "c\u030citAČ")["data"]["items"] == [second, first]
    assert projects("find", "--name", "%")["data"]["items"] == []
    assert projects("find", "--name", "' OR 1=1 --")["data"]["items"] == []


def test_partial_update_clear_and_status(projects):
    record = projects("create", "--name", "Test", "--description", "Original", "--type", "research",
                      "--local-path", "local", "--repository-url", "https://example.org/r",
                      "--documentation-path", "guide", "--notes", "short context", "--goal", "goal")["data"]
    identifier = record["id"]
    updated = projects("update", identifier, "--description", "Updated", "--status", "active")["data"]
    assert updated == record | {"description": "Updated", "status": "active", "updated_at": updated["updated_at"]}
    assert updated["updated_at"] > record["updated_at"]
    assert projects("update", identifier, "--status", "active")["data"] == updated
    fields = ("description", "project_type", "local_path", "repository_url", "documentation_path", "goal", "notes")
    options = [argument for field in fields for argument in ("--clear", field)]
    cleared = projects("update", identifier, *options, "--status", "completed")["data"]
    assert cleared == updated | dict.fromkeys(fields) | {"status": "completed", "updated_at": cleared["updated_at"]}
    assert projects("list")["data"]["items"] == [cleared]


def test_soft_delete_trash_restore_and_reinstall(cli, projects, tmp_path):
    record = projects("create", "--name", "Hardware", "--type", "hardware", "--status", "paused")["data"]
    identifier = record["id"]
    projects("delete", identifier, input="yes\n", error="confirmation_required")
    assert projects("get", identifier)["data"] == record
    deleted = projects("delete", identifier, "--yes")["data"]
    assert deleted == record | {"updated_at": deleted["deleted_at"], "deleted_at": deleted["deleted_at"]}
    assert deleted["updated_at"] > record["updated_at"]
    assert projects("delete", identifier, "--yes")["data"] == deleted
    assert projects("list")["data"]["items"] == []
    assert projects("find", "--name", "hard")["data"]["items"] == []
    assert projects("trash", "list")["data"]["items"] == [deleted]
    assert projects("get", identifier, "--include-deleted")["data"] == deleted
    projects("get", identifier, error="project_deleted")
    projects("update", identifier, "--status", "active", error="project_deleted")

    database = tmp_path / DATABASE
    before = database.read_bytes()
    assert cli("modules", "uninstall", "projects", input="DELETE\n")["data_preserved"]
    projects("list", error="module_not_installed")
    assert database.read_bytes() == before
    cli("modules", "install", "projects")
    assert database.read_bytes() == before
    assert projects("trash", "list")["data"]["items"] == [deleted]
    restored = projects("restore", identifier)["data"]
    assert restored == record | {"updated_at": restored["updated_at"]}
    assert restored["updated_at"] > deleted["updated_at"]
    assert projects("restore", identifier)["data"] == restored
    assert projects("trash", "list")["data"]["items"] == []
    assert projects("list")["data"]["items"] == [restored]


def test_workspace_isolation_and_binding(cli, projects, tmp_path):
    first = projects("create", "--name", "Same")["data"]
    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    cli("projects", "-d", other, "list", error="workspace_not_registered")
    cli("modules", "install", "projects", "-d", other, "-y")
    assert cli("projects", "-d", other, "list")["data"]["items"] == []
    cli("projects", "-d", other, "update", first["id"], "--status", "active", error="project_not_found")
    second = cli("projects", "-d", other, "create", "--name", "Same")["data"]
    assert second["id"] != first["id"]
    assert projects("list")["data"]["items"] == [first]
    target = other / DATABASE
    shutil.copyfile(tmp_path / DATABASE, target)
    copied = target.read_bytes()
    cli("projects", "-d", other, "list", error="projects_profile_mismatch")
    cli("modules", "install", "projects", "-d", other, error="projects_profile_mismatch")
    assert target.read_bytes() == copied


@pytest.mark.parametrize(("arguments", "error"), [
    (("create",), "invalid_arguments"),
    (("create", "--name", " "), "invalid_arguments"),
    (("create", "--name", "x" * 201), "invalid_arguments"),
    (("create", "--name", "example", "--notes", "x" * 4097), "invalid_arguments"),
    (("create", "--name", "example", "--status", "deleted"), "invalid_arguments"),
    (("create", "--name", "example", "--type", "invalid"), "invalid_arguments"),
    (("create", "--name", "example", "--local-path", "bad\npath"), "invalid_path"),
    (("create", "--name", "example", "--documentation-path", "é" * 2048), "invalid_path"),
    (("create", "--name", "example", "--repository-url", "https://"), "invalid_url"),
    (("create", "--name", "example", "--repository-url", "file:///tmp/repo"), "invalid_url"),
    (("create", "--name", "example", "--repository-url", "https://user:example@example.org/repo"), "invalid_url"),
    (("find",), "invalid_arguments"),
    (("find", "--name", " "), "invalid_arguments"),
    (("get", "bad-id"), "invalid_uuid"),
    (("get", str(uuid4())), "project_not_found"),
    (("trash", "purge"), "invalid_arguments"),
])
def test_invalid_input_has_json_error_and_performs_no_writes(projects, tmp_path, arguments, error):
    before = (tmp_path / DATABASE).read_bytes()
    projects(*arguments, error=error)
    assert (tmp_path / DATABASE).read_bytes() == before


def test_invalid_update_is_atomic(projects):
    record = projects("create", "--name", "Example", "--goal", "Keep this")["data"]
    identifier = record["id"]
    projects("update", identifier, error="invalid_arguments")
    projects("update", identifier, "--goal", "New", "--clear", "goal", error="invalid_arguments")
    projects("update", identifier, "--clear", "name", error="invalid_arguments")
    projects("update", identifier, "--name", "New", "--repository-url", "invalid", error="invalid_url")
    assert projects("get", identifier)["data"] == record


@pytest.mark.parametrize(("damage", "error"), [
    ("symlink", "unsafe_database"),
    ("hardlink", "unsafe_database"),
    ("permissions", "unsafe_database"),
    ("wal_sidecar", "invalid_projects_schema"),
    ("journal_symlink", "unsafe_database"),
    ("newer_schema", "projects_schema_unsupported"),
    ("unexpected_schema", "invalid_projects_schema"),
])
def test_unsafe_or_incompatible_storage_is_preserved(cli, projects, tmp_path, damage, error):
    path = tmp_path / DATABASE
    external = tmp_path / "original.sqlite3"
    if damage in ("symlink", "hardlink"):
        path.rename(external)
        if damage == "symlink":
            path.symlink_to(external)
        else:
            path.hardlink_to(external)
    elif damage == "permissions":
        path.chmod(0o644)
    elif damage == "wal_sidecar":
        sidecar = path.with_suffix(".sqlite3-wal")
        sidecar.touch(mode=0o600)
    elif damage == "journal_symlink":
        path.with_suffix(".sqlite3-journal").symlink_to(path)
    else:
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("PRAGMA user_version=5" if damage == "newer_schema" else "CREATE TABLE unexpected (id INTEGER)")
    original = path.read_bytes()
    receipt = (tmp_path / ".cerebro/modules/projects/module.json").read_bytes()
    projects("list", error=error)
    cli("modules", "install", "projects", error=error)
    assert path.read_bytes() == original
    assert (tmp_path / ".cerebro/modules/projects/module.json").read_bytes() == receipt


def test_database_alone_does_not_activate_module(projects, tmp_path):
    receipt = tmp_path / ".cerebro/modules/projects/module.json"
    receipt.rename(receipt.with_suffix(".saved"))
    database = tmp_path / DATABASE
    before = database.read_bytes()
    projects("create", "--name", "Unavailable", error="module_not_installed")
    assert database.read_bytes() == before


def test_projects_coexists_with_contacts_and_graph(cli, projects, tmp_path):
    cli("modules", "install", "contacts")
    before = cli("graph", "status")["data"]
    record = projects("create", "--name", "Shared graph")["data"]
    ref = f"projects:project:{record['id']}"
    active = cli("graph", "nodes", "resolve", ref)["data"]
    projects("delete", record["id"], "--yes")
    assert cli("graph", "nodes", "resolve", ref)["data"]["status"] == "soft_deleted"
    projects("restore", record["id"])
    restored = cli("graph", "nodes", "resolve", ref)["data"]
    assert restored["node_uid"] == active["node_uid"] and restored["status"] == "active"
    assert before["schema_version"] == 4
    assert {row["module_name"] for row in before["modules"]} == {"contacts", "projects"}
    assert (tmp_path / ".cerebro/contacts/contacts.sqlite3").exists()


def test_context_two_decisions_rank_counts_and_budget(cli):
    # Use public initialization, independent of the legacy module-install fixture.
    cli("init", "--yes")
    pid = cli("projects", "create", "--name", "Workshop")["data"]["id"]

    def record(kind, title, content):
        return cli("projects", "records", "create", "--project-id", pid, "--type", kind,
                   "--title", title, "--content", content)["data"]

    def context(*options):
        return cli("projects", "context", pid, *options)["data"]

    first = record("decision", "Cvor", "Use the first design.")
    second = record("decision", "Čvor", "Keep the alternative.")
    result = context()
    expected = sorted((first, second), key=lambda row: row["id"])
    expected.sort(key=lambda row: row["updated_at"], reverse=True)
    assert [(r["id"], r["content_preview"]) for r in result["records"]] == [
        (r["id"], r["content"]) for r in expected
    ]
    assert result["project"]["id"] == pid
    assert result["memory"]["active_counts_by_type"]["decision"] == 2
    assert result["matching_count"] == result["returned_count"] == 2
    assert not any(result["truncation"].values())

    finding = record("finding", "Cvor", "Outside the selected type. " * 24 + "Tail")
    preview = context("--type", "finding", "--from", finding["created_at"], "--to", finding["created_at"])
    assert preview["matching_count"] == preview["returned_count"] == 1
    assert preview["records"][0]["id"] == finding["id"]
    assert preview["records"][0]["content_preview"] == finding["content"][:512]
    assert preview["records"][0]["content_truncated"] is True
    assert preview["truncation"]["previews_truncated"] == 1
    options = ("--query", "cvor", "--type", "decision", "--view", "full", "--sort", "created")
    ranked = context(*options)
    assert [(r["id"], r["content"]) for r in ranked["records"]] == [
        (first["id"], first["content"]), (second["id"], second["content"]),
    ]
    assert ranked["memory"]["active_records"] == 3
    size = len(first["title"] + first["content"])
    limited = context(*options, "--limit", 1, "--max-chars", size)
    assert limited["records"] == ranked["records"][:1]
    assert (limited["matching_count"], limited["returned_count"], limited["used_chars"]) == (2, 1, size)
    assert limited["truncation"] == {
        "omitted_count": 1, "omitted_by_limit": 1, "omitted_by_budget": 0, "previews_truncated": 0,
    }
    over = context(*options, "--limit", 1, "--max-chars", size - 1)
    assert over["records"] == [] and over["matching_count"] == 2
    assert over["returned_count"] == over["used_chars"] == 0
    assert over["truncation"] == {
        "omitted_count": 2, "omitted_by_limit": 1, "omitted_by_budget": 1, "previews_truncated": 0,
    }
    empty = context("--query", "absent")
    assert empty["records"] == []
    assert empty["matching_count"] == empty["returned_count"] == empty["used_chars"] == 0
    assert not any(empty["truncation"].values())


def test_retrieval_counts_and_empty_project(projects):
    from cerebro.modules.projects.fields import RecordType

    project = projects("create", "--name", "P3", "--description", "Structured memory", "--goal", "Keep history")["data"]
    pid = project["id"]
    empty = projects("summary", pid)["data"]
    zeroes = dict.fromkeys(RecordType, 0)
    assert empty == {"project": project, "memory": {
        "active_records": 0, "deleted_records": 0, "active_counts_by_type": zeroes,
        "latest_active_record_created_at": None, "latest_active_record_updated_at": None,
    }}
    stats = projects("stats", pid)["data"]
    assert stats["total_records"] == stats["active_records"] == stats["deleted_records"] == 0
    assert stats["active_type_distribution"] == zeroes
    assert stats["counts_by_type"] == {kind: {"total": 0, "active": 0, "deleted": 0} for kind in RecordType}
    assert all(value is None for key, value in stats.items() if key.endswith("_at"))
    context = projects("context", pid)["data"]
    assert context["records"] == []
    assert context["matching_count"] == context["returned_count"] == context["used_chars"] == 0
    assert all(value == 0 for value in context["truncation"].values())

    rows = [
        projects("records", "create", "--project-id", pid, "--type", kind,
                 "--title", kind, "--content", f"Data for {kind}")["data"]
        for kind in RecordType
    ]
    deleted = projects("records", "delete", rows[-1]["id"], "--yes")["data"]
    assert projects("stats", pid)["data"]["latest_record_updated_at"] == deleted["updated_at"]
    updated = projects("records", "update", rows[0]["id"], "--title", "New")["data"]
    for sort, expected in [("updated", updated), ("created", rows[-2])]:
        recent = projects("records", "recent", "--project-id", pid, "--sort", sort, "--limit", 1)["data"]["items"]
        assert [item["id"] for item in recent] == [expected["id"]]
    summary = projects("summary", pid)["data"]
    assert summary["project"] == project
    assert summary["memory"] == {
        "active_records": 8, "deleted_records": 1,
        "active_counts_by_type": {kind: int(kind != rows[-1]["record_type"]) for kind in RecordType},
        "latest_active_record_created_at": rows[-2]["created_at"],
        "latest_active_record_updated_at": updated["updated_at"],
    }
    assert not any(row["content"] in json.dumps(summary) for row in rows)
    stats = projects("stats", pid)["data"]
    assert (stats["total_records"], stats["active_records"], stats["deleted_records"]) == (9, 8, 1)
    assert stats["counts_by_type"] == {
        row["record_type"]: {"total": 1, "active": int(row != rows[-1]), "deleted": int(row == rows[-1])}
        for row in rows
    }
    assert stats["active_type_distribution"] == {
        row["record_type"]: 0.125 if row != rows[-1] else 0.0 for row in rows
    }
    assert stats["earliest_record_created_at"] == rows[0]["created_at"]
    assert stats["latest_record_created_at"] == rows[-1]["created_at"]
    assert stats["latest_record_updated_at"] == updated["updated_at"]
    deleted = projects("records", "get", deleted["id"], "--include-deleted", "--view", "short")["data"]
    assert deleted["deleted_at"] is not None


def _insert_retrieval_records(path, project_id, entries):
    with closing(sqlite3.connect(path)) as db, db:
        db.executemany(
            "INSERT INTO project_records VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ((rid, project_id, kind, title, content, source, author, created, updated, deleted)
             for rid, kind, title, content, source, author, created, updated, deleted in entries),
        )


def test_recent_temporal_types_and_stable_order(projects, tmp_path):
    pid = projects("create", "--name", "Dates")["data"]["id"]
    first, second, third, fourth = [f"00000000-0000-4000-8000-{number:012}" for number in range(4)]
    before, midnight = "2026-11-23T23:59:59.999999Z", "2026-11-24T00:00:00.000000Z"
    evening, after = "2026-11-24T23:59:59.999999Z", "2026-11-25T00:00:00.000000Z"
    _insert_retrieval_records(tmp_path / DATABASE, pid, [
        (second, "decision", "Matched", "SQLite", None, None, evening, after, None),
        (first, "constraint", "Found", "SQLite", None, None, evening, after, None),
        (third, "finding", "Other", "SQLite", None, None, before, evening, None),
        (fourth, "decision", "Deleted", "SQLite", None, None, midnight, after, after),
    ])

    def ids(name, *options):
        return [row["id"] for row in projects("records", name, "--project-id", pid, *options)["data"]["items"]]

    assert ids("recent") == [first, second, third]
    assert ids("recent", "--sort", "created", "--type", "decision", "--limit", 1) == [second]
    assert ids("recent", "--types", "finding,constraint", "--view", "short") == [first, third]
    assert ids("list", "--from", "2026-11-24", "--to", "2026-11-24") == [first, second]
    assert ids("list", "--to", "2026-11-24") == [first, second, third]
    assert ids("list", "--from", "2026-11-24T23:59:59.999999+00:00") == [first, second]
    assert ids("list", "--date-field", "updated", "--to", "2026-11-24") == [third]
    assert ids("list", "--from", "2026-11-24T00:00:00Z", "--to", "2026-11-24T00:00:00Z",
               "--include-deleted") == [fourth]
    assert ids("find", "--query", "sqlite", "--types", "decision, constraint,decision", "--from", "2026-11-24",
               "--limit", 1, "--offset", 1) == [second]
    filters = projects(
        "context", pid, "--types", "finding,decision,finding", "--query", "sqlite",
        "--from", "2026-11-24", "--to", "2026-11-24", "--date-field", "updated",
    )["data"]
    assert [row["id"] for row in filters["records"]] == [third]
    assert filters["filters"]["types"] == ["finding", "decision"]
    assert filters["filters"]["to"] == evening

    for opts in [
        ("--from", "2026-02-29"), ("--from", "2026-11-25", "--to", "2026-11-24"),
        ("--to", "2026-11-24T12:00:00+01:00"), ("--to", "2026-11-24T12:00:00"),
        ("--type", "decision", "--types", "finding"), ("--types", "decision,"),
        ("--types", "decision,' OR 1=1 --"), ("--from", "2026-11-24' OR 1=1 --"),
        ("--date-field", "created_at) OR 1=1"), ("--view", "bogus"),
    ]:
        projects("records", "list", "--project-id", pid, *opts, error="invalid_arguments")
    projects("records", "recent", "--project-id", pid, "--limit", 101, error="invalid_arguments")
    projects("records", "recent", "--project-id", pid, "--sort", "updated_at", error="invalid_arguments")
    assert ids("find", "--query", "' OR 1=1; DROP TABLE projects; --") == []
    assert ids("recent") == [first, second, third]


def test_views_and_context_content_budget(projects):
    pid = projects("create", "--name", "Context")["data"]["id"]
    small = projects("records", "create", "--project-id", pid, "--type", "finding",
                     "--title", "Small", "--content", "Tiny")["data"]
    preview = "🧪" * 511 + "Č"
    large = projects("records", "create", "--project-id", pid, "--type", "decision",
                     "--title", "Large", "--content", preview + " Hidden SQLite word",
                     "--source", "Izvor", "--created-by", "Ž")["data"]
    assert projects("records", "get", large["id"], "--view", "full")["data"] == large
    matches = projects("records", "find", "--project-id", pid, "--query", "sqlite", "--view", "short")["data"]
    assert matches["items"] == [{key: large[key] for key in ("id", "project_id", "record_type", "title", "deleted_at")}]
    standard = projects("records", "get", large["id"], "--view", "standard")["data"]
    assert standard == {key: value for key, value in large.items() if key not in {"content", "current_revision_id", "current_revision_number"}} | {
        "content_preview": preview, "content_truncated": True,
    }
    assert not projects("records", "get", small["id"], "--view", "standard")["data"]["content_truncated"]
    size = len(preview) + len("LargeIzvorŽ")
    package = projects("context", pid, "--max-chars", size)["data"]
    assert package == projects("context", pid, "--max-chars", size)["data"]
    assert package["records"] == [standard]
    assert (package["matching_count"], package["returned_count"], package["used_chars"]) == (2, 1, size)
    assert package["truncation"] == {
        "omitted_count": 1, "omitted_by_limit": 0, "omitted_by_budget": 1, "previews_truncated": 1,
    }
    package = projects("context", pid, "--query", "hidden sqlite", "--view", "full", "--max-chars", size)["data"]
    assert package["matching_count"] == 1 and package["records"] == []
    assert package["truncation"]["omitted_by_budget"] == 1
    package = projects("context", pid, "--view", "short", "--max-chars", 4, "--limit", 1)["data"]
    assert package["truncation"] == {
        "omitted_count": 2, "omitted_by_limit": 1, "omitted_by_budget": 1, "previews_truncated": 0,
    }
    package = projects("context", pid, "--view", "short", "--max-chars", 5, "--limit", 1)["data"]
    assert package["records"][0]["id"] == large["id"]
    assert package["used_chars"] == 5 and package["truncation"]["omitted_by_limit"] == 1
    for option, value in [("--limit", 0), ("--limit", 101), ("--max-chars", 0), ("--max-chars", 1_000_001)]:
        projects("context", pid, option, value, error="invalid_arguments")


def test_retrieval_lifecycle_workspace_isolation_and_read_only(projects, cli, tmp_path):
    pid = projects("create", "--name", "Passive")["data"]["id"]
    passive = projects("records", "create", "--project-id", pid, "--type", "command",
                       "--title", "Untrusted", "--content", "touch external-marker; exit 81",
                       "--source", "https://example.invalid/never-fetch /not-a-real-path")["data"]
    deleted = projects("records", "create", "--project-id", pid, "--type", "reference",
                       "--title", "Old", "--content", "Old data")["data"]
    projects("records", "delete", deleted["id"], "--yes")
    database = tmp_path / DATABASE
    marker = tmp_path / "external-marker"
    cases = [("summary", pid), ("stats", pid), ("context", pid), ("records", "recent", "--project-id", pid)]
    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    before = database.read_bytes(), database.stat().st_mtime_ns
    for args in cases:
        cli("projects", "-d", other, *args, error="workspace_not_registered")
        projects(*args)
    assert list(other.iterdir()) == []
    cli("modules", "install", "projects", "-d", other, "--yes")
    for args in cases:
        cli("projects", "-d", other, *args, error="project_not_found")
    assert projects("context", pid, "--view", "full")["data"]["records"] == [
        {key: value for key, value in passive.items() if key not in {"current_revision_id", "current_revision_number"}}
    ]
    assert (database.read_bytes(), database.stat().st_mtime_ns) == before
    assert not marker.exists()
    assert (tmp_path / ".cerebro/graph.sqlite3").exists()
    projects("delete", pid, "--yes")
    for args in cases:
        projects(*args, error="project_deleted")
    projects("restore", pid)
    assert projects("context", pid, "--view", "full")["data"]["records"] == [
        {key: value for key, value in passive.items() if key not in {"current_revision_id", "current_revision_number"}}
    ]
    assert projects("summary", pid)["data"]["memory"]["deleted_records"] == 1
    projects("records", "get", deleted["id"], error="record_deleted")


@pytest.mark.parametrize("size", [1000, 10000])
def test_large_project_retrieval(projects, tmp_path, size):
    from statistics import median
    from time import perf_counter

    from cerebro.modules.projects import records, retrieval
    from cerebro.modules.projects.fields import RecordType

    pid = projects("create", "--name", "Retrieval benchmark")["data"]["id"]
    kinds = list(RecordType)
    created = datetime.fromisoformat("2026-11-01T00:00:00Z")
    _insert_retrieval_records(tmp_path / DATABASE, pid, (
        (f"00000000-0000-4000-8000-{index:012}", kinds[index % len(kinds)], f"Project record {index}",
         "SQLite migration and workspace isolation. 🧪 " * (16 + index % 75),
         "Design memo", "Declared author",
         (created + timedelta(seconds=index)).isoformat(timespec="microseconds").replace("+00:00", "Z"),
         (created + timedelta(seconds=2 * index)).isoformat(timespec="microseconds").replace("+00:00", "Z"),
         "2026-11-23T00:00:00.000000Z" if index % 10 == 0 else None)
        for index in range(size)
    ))
    filters = dict(types="decision,problem,solution", query="migration", from_date="2026-11-01", limit=20)

    def measure(call, *args, **kwargs):
        call(tmp_path, *args, **kwargs)
        elapsed = []
        for _ in range(7):
            start = perf_counter()
            data = call(tmp_path, *args, **kwargs)
            elapsed.append(1000 * (perf_counter() - start))
        return data, round(median(elapsed), 3)

    summary, summary_ms = measure(retrieval.summary, pid)
    stats, stats_ms = measure(retrieval.stats, pid)
    assert summary["memory"]["active_records"] == size * 9 // 10
    assert stats["total_records"] == size
    output_sizes, view_times = {}, {}
    for view in records.View:
        items, view_times[view.value] = measure(records.list_records, project_id=pid, view=view, **filters)
        output_sizes[view.value] = len(json.dumps({"items": items}, ensure_ascii=False).encode("utf-8"))
        assert len(items) == 20 and all(item["deleted_at"] is None for item in items)
    context, context_ms = measure(retrieval.context, pid, **filters)
    assert context["matching_count"] > 20
    assert context["used_chars"] <= retrieval.DEFAULT_MAX_CHARS
    assert context["returned_count"] + context["truncation"]["omitted_count"] == context["matching_count"]
    print(f"{size=} {summary_ms=} {stats_ms=} filtered_ms={dict(view_times)} {context_ms=} "
          f"view_json_bytes={dict(output_sizes)}")
