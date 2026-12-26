"""Projects P2 public CLI behavior, migration atomicity, and storage invariants."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier, Event
import sqlite3
from uuid import UUID, uuid4

import pytest

from cerebro.module_sdk import ModuleError
from cerebro.modules.projects import records, service, storage
from test_projects import DATABASE, cli as cli, projects as projects


TYPES = ("decision", "rationale", "command", "problem", "solution", "reference", "milestone", "constraint", "finding")


@pytest.fixture
def memory(projects):
    project_id = projects("create", "--name", "Project memory")["data"]["id"]

    def run(*args, **kwargs):
        return projects("records", *args, **kwargs)

    return run, project_id


def create(run, project_id, *, record_type="decision", title="Title", content="Content", extra=()):
    return run("create", "--project-id", project_id, "--type", record_type,
               "--title", title, "--content", content, *extra)["data"]


def items(run, *args):
    return run(*args)["data"]["items"]


def record_fields(record):
    return {key: value for key, value in record.items() if key not in {"current_revision_number", "current_revision_id"}}


@pytest.fixture
def p1_database(projects, tmp_path):
    active = projects("create", "--name", "Čitač", "--type", "software", "--status", "paused",
                      "--description", "Release notes", "--local-path", "./app", "--documentation-path", "./docs",
                      "--repository-url", "https://example.org", "--goal", "Release", "--notes", "First\nline")["data"]
    deleted = projects("create", "--name", "Archived in Trash", "--status", "archived")["data"]
    deleted = projects("delete", deleted["id"], "--yes")["data"]
    path = tmp_path / DATABASE
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("DROP TRIGGER projects_graph_insert")
        db.execute("DROP TRIGGER projects_graph_update")
        db.execute("DROP TABLE graph_outbox")
        db.execute("DROP TABLE project_record_revisions")
        db.execute("DROP TABLE project_records")
        db.execute("PRAGMA user_version=1")
    return path, active, deleted


def test_installed_p1_schema_migrates_without_rewriting_project_rows(cli, projects, p1_database):
    path, active, deleted = p1_database
    original = path.read_bytes()
    projects("list", error="projects_schema_upgrade_required")
    projects("records", "list", "--project-id", active["id"], error="projects_schema_upgrade_required")
    assert path.read_bytes() == original
    assert cli("modules", "install", "projects")["schema_version"] == 4
    assert items(projects, "list") == [active]
    assert items(projects, "trash", "list") == [record_fields(deleted)]
    assert items(projects, "records", "list", "--project-id", active["id"]) == []
    created = create(lambda *args: projects("records", *args), active["id"])
    migrated = path.read_bytes()
    assert cli("modules", "install", "projects")["installation"] == "already_installed"
    assert path.read_bytes() == migrated
    assert projects("records", "get", created["id"])["data"] == created


def test_migration_rolls_back_ddl_and_version_on_failure(cli, p1_database, monkeypatch, tmp_path):
    path, active, _ = p1_database
    original = path.read_bytes()
    receipt = tmp_path / ".cerebro/modules/projects/module.json"
    original_receipt = receipt.read_bytes()
    migrate = storage._migrate_v1

    def fail_after_ddl(db):
        migrate(db)
        db.execute("CREATE TABLE project_records (unexpected TEXT)")

    with monkeypatch.context() as patch:
        patch.setattr(storage, "_migrate_v1", fail_after_ddl)
        cli("modules", "install", "projects", error="projects_database_error")
    assert path.read_bytes() == original
    assert receipt.read_bytes() == original_receipt
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (1,)
        assert db.execute("SELECT name FROM sqlite_schema WHERE name LIKE 'project_records%'").fetchall() == []
    assert cli("modules", "install", "projects")["schema_version"] == 4
    assert cli("projects", "get", active["id"])["data"] == active


def test_types_duplicates_passive_text_and_unique_ids(memory, tmp_path, monkeypatch):
    run, project_id = memory
    marker = tmp_path / "never-created"

    def unexpected(*args, **kwargs):
        pytest.fail("Project record content must not trigger external side effects")

    monkeypatch.setattr("subprocess.Popen", unexpected)
    monkeypatch.setattr("socket.create_connection", unexpected)
    monkeypatch.setattr("urllib.request.urlopen", unexpected)
    content = f"  # Čitač 🧪\r\n\tprintf '%s' 'x; y' > {marker}\n"
    source = "https://example.invalid/x\n/etc/never-read"
    created = [
        create(run, project_id, record_type=kind, title="Same", content=content,
               extra=("--source", source, "--created-by", "Živa"))
        for kind in (*TYPES, "decision")
    ]
    assert len({record["id"] for record in created}) == len(created)
    for record, kind in zip(created, (*TYPES, "decision"), strict=True):
        assert UUID(record["id"]).version == 4
        assert record_fields(record) == {
            "id": record["id"], "project_id": project_id, "record_type": kind, "title": "Same",
            "content": content, "source": source, "created_by": "Živa",
            "created_at": record["updated_at"], "updated_at": record["updated_at"], "deleted_at": None,
        }
        assert record["created_at"].endswith("Z")
        assert run("get", record["id"])["data"] == record
    assert not marker.exists()


def test_partial_updates_noop_and_immutable_columns(memory, tmp_path):
    run, project_id = memory
    first = create(run, project_id, extra=("--source", "Memo", "--created-by", "Author"))
    key = first["id"]
    updated = run("update", key, "--title", "Renamed", "--content", "New\ntext", "--type", "solution")["data"]
    assert record_fields(updated) == record_fields(first) | {"title": "Renamed", "content": "New\ntext", "record_type": "solution",
                               "updated_at": updated["updated_at"]}
    assert updated["updated_at"] > first["updated_at"]
    assert run("update", key, "--title", "Renamed")["data"] == updated
    path = tmp_path / DATABASE
    before = path.read_bytes()
    run("update", key, error="invalid_arguments")
    run("update", key, "--source", "new", "--clear", "source", error="invalid_arguments")
    for field in ("id", "project-id", "created-at", "created-by", "deleted-at"):
        run("update", key, "--" + field, "invalid", error="invalid_arguments")
    run("update", key, "--clear", "created_by", error="invalid_arguments")
    with pytest.raises(ModuleError, match="Only record_type"):
        records.update_record(tmp_path, key, created_by="invalid")
    assert path.read_bytes() == before
    cleared = run("update", key, "--clear", "source")["data"]
    assert record_fields(cleared) == record_fields(updated) | {"source": None, "updated_at": cleared["updated_at"]}
    assert cleared["updated_at"] > updated["updated_at"]
    assert run("update", key, "--clear", "source")["data"] == cleared
    with storage.transaction(tmp_path, write=True) as db:
        for field in ("id", "project_id", "created_at", "created_by"):
            with pytest.raises(sqlite3.IntegrityError, match="immutable"):
                db.execute(f"UPDATE project_records SET {field}=? WHERE id=?", ("different", key))
        with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
            db.execute("INSERT INTO project_records (id, project_id, record_type, title, content, created_at, updated_at) "
                       "VALUES (?, ?, 'finding', 'title', 'data', 'now', 'now')", (str(uuid4()), str(uuid4())))
        with pytest.raises(sqlite3.IntegrityError, match="recoverable"):
            db.execute("DELETE FROM project_records WHERE id=?", (key,))


@pytest.mark.parametrize(("command", "args"), [
    ("create", ("--type", "custom")),
    ("create", ("--title", "  ")),
    ("create", ("--content", "\t\n")),
    ("create", ("--title", "A" * 201)),
    ("create", ("--content", "A" * 65537)),
    ("create", ("--source", "A" * 4097)),
    ("create", ("--created-by", "A" * 201)),
    ("create", ("--title", "control\x01")),
    ("list", ("--type", "custom")),
    ("list", ("--limit", "0")),
    ("list", ("--limit", "101")),
    ("list", ("--offset", "-1")),
    ("list", ("--offset", "1000001")),
    ("find", ("--query", " ")),
    ("find", ("--query", "A" * 4097)),
    ("find", ()),
])
def test_invalid_arguments_are_structured_and_do_not_write(memory, tmp_path, command, args):
    run, project_id = memory
    base = ("--type", "decision", "--title", "Title", "--content", "Content") if command == "create" else ()
    path = tmp_path / DATABASE
    original = path.read_bytes()
    run(command, "--project-id", project_id, *base, *args, error="invalid_arguments")
    assert path.read_bytes() == original


@pytest.mark.parametrize("flag", ["--project-id", "--type", "--title", "--content"])
def test_create_requires_each_argument(memory, flag):
    run, project_id = memory
    args = {"--project-id": project_id, "--type": "decision", "--title": "Title", "--content": "Content"}
    del args[flag]
    run("create", *(item for pair in args.items() for item in pair), error="invalid_arguments")


def test_search_listing_order_and_pagination(memory, projects, tmp_path, monkeypatch):
    run, project_id = memory
    parent = ("--project-id", project_id)
    primary = create(run, project_id, title="Straße Čitač")
    monkeypatch.setattr(records, "_timestamp", lambda: primary["created_at"])
    same_stamp = create(run, project_id, record_type="finding", content="STRASSE Čitač")
    via_source = create(run, project_id, title="Other", extra=("--source", "Straße ČITAČ"))
    literal = create(run, project_id, content="literal 100%_ ' OR 1=1 --")
    other_project = projects("create", "--name", "Sibling")["data"]["id"]
    create(run, other_project, title="Straße Čitač")
    ordered = sorted([primary, same_stamp, via_source, literal], key=lambda record: record["id"])
    assert items(run, "list", *parent) == [record_fields(row) for row in ordered]
    assert items(run, "list", *parent, "--limit", "2", "--offset", "1") == [record_fields(row) for row in ordered[1:3]]
    assert items(run, "list", *parent, "--offset", "1000000") == []
    assert items(run, "list", *parent, "--type", "finding") == [record_fields(same_stamp)]
    search = ("find", *parent, "--query", "STRASSE čitač")
    expected = [record for record in ordered if record != literal]
    path = tmp_path / DATABASE
    before = path.read_bytes()
    assert items(run, *search) == [record_fields(row) for row in expected]
    assert items(run, *search, "--limit", "1", "--offset", "1") == [record_fields(row) for row in expected[1:2]]
    assert items(run, *search, "--type", "finding") == [record_fields(same_stamp)]
    assert items(run, "find", *parent, "--query", "%_ ' OR 1=1 --") == [record_fields(literal)]
    assert items(run, "find", *parent, "--query", "OR 1=1; DROP TABLE project_records; --") == []
    assert run("get", primary["id"])["data"] == primary
    assert items(run, "trash", "list", *parent) == []
    assert path.read_bytes() == before


def test_record_and_parent_lifecycles_are_independent(memory, projects, cli, tmp_path):
    run, project_id = memory
    parent = ("--project-id", project_id)
    first = create(run, project_id, extra=("--created-by", "Author"))
    second = create(run, project_id)
    third = create(run, project_id)
    key = first["id"]
    run("restore", key, error="record_not_deleted")
    run("delete", key, input="yes\n", error="confirmation_required")
    run("delete", key, error="confirmation_required")
    assert run("get", key)["data"] == first
    deleted = run("delete", key, "--yes")["data"]
    assert record_fields(deleted) == record_fields(first) | {"updated_at": deleted["deleted_at"], "deleted_at": deleted["deleted_at"]}
    run("delete", key, "--yes", error="record_deleted")
    run("get", key, error="record_deleted")
    run("update", key, "--title", "Changed", error="record_deleted")
    assert run("get", key, "--include-deleted")["data"] == deleted
    assert items(run, "list", *parent) == [record_fields(third), record_fields(second)]
    assert items(run, "list", *parent, "--include-deleted") == [record_fields(third), record_fields(second), record_fields(deleted)]
    deleted_third = run("delete", third["id"], "-y")["data"]
    assert items(run, "find", *parent, "--query", "content") == [record_fields(second)]
    assert items(run, "find", *parent, "--query", "content", "--include-deleted") == [record_fields(deleted_third), record_fields(second), record_fields(deleted)]
    assert items(run, "trash", "list", *parent, "--limit", 1, "--offset", 1) == [record_fields(deleted)]
    projects("delete", project_id, "--yes")
    for args in (
        ("get", second["id"]), ("get", key, "--include-deleted"), ("list", *parent, "--include-deleted"),
        ("find", *parent, "--query", "Title", "--include-deleted"), ("trash", "list", *parent),
        ("update", second["id"], "--title", "New"), ("delete", second["id"], "--yes"), ("restore", key),
        ("create", *parent, "--type", "decision", "--title", "Title", "--content", "Test"),
    ):
        run(*args, error="project_deleted")
    path = tmp_path / DATABASE
    before = path.read_bytes()
    cli("modules", "uninstall", "projects", input="DELETE\n")
    run("get", key, error="module_not_installed")
    assert path.read_bytes() == before
    assert cli("modules", "install", "projects")["schema_version"] == 4
    assert path.read_bytes() == before
    assert items(projects, "trash", "list")[0]["id"] == project_id
    projects("restore", project_id)
    assert run("get", second["id"])["data"] == second
    assert items(run, "trash", "list", *parent) == [record_fields(deleted_third), record_fields(deleted)]
    restored = run("restore", key)["data"]
    assert record_fields(restored) == record_fields(first) | {"updated_at": restored["updated_at"]}
    assert restored["updated_at"] > deleted["updated_at"]


def test_workspace_isolation_and_id_validation(memory, cli, tmp_path):
    run, project_id = memory
    record = create(run, project_id)
    key = record["id"]
    run("get", "not-a-uuid", error="invalid_uuid")
    run("list", "--project-id", "not-a-uuid", error="invalid_uuid")
    run("list", error="invalid_arguments")
    run("get", uuid4(), error="record_not_found")
    run("list", "--project-id", uuid4(), error="project_not_found")
    run("create", "--project-id", uuid4(), "--type", "decision",
        "--title", "New", "--content", "Content", error="project_not_found")
    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    cli("modules", "install", "projects", "-d", other, "--yes")
    cli("projects", "-d", other, "records", "get", key, "--include-deleted", error="record_not_found")
    cli("projects", "-d", other, "records", "list", "--project-id", project_id, error="project_not_found")
    cli("projects", "-d", other, "records", "update", key, "--title", "Other", error="record_not_found")
    cli("projects", "-d", other, "records", "restore", key, error="record_not_found")
    cli("projects", "-d", other, "records", "delete", key, "-y", error="record_not_found")
    assert run("get", key.upper())["data"] == record


def test_concurrent_delete_and_stale_confirmation(memory, tmp_path):
    run, project_id = memory
    first = create(run, project_id)
    updated = records.update_record(tmp_path, first["id"], title="Concurrent edit")
    with pytest.raises(ModuleError) as stale:
        records.delete_record(tmp_path, first["id"], expected_updated_at=first["updated_at"])
    assert stale.value.code == "record_changed"
    barrier = Barrier(2, timeout=5)

    def delete():
        barrier.wait()
        try:
            return records.delete_record(tmp_path, first["id"])
        except ModuleError as exc:
            return exc.code

    with ThreadPoolExecutor(max_workers=2) as workers:
        futures = [workers.submit(delete) for _ in range(2)]
        results = [future.result(timeout=10) for future in futures]
    assert results.count("record_deleted") == 1
    deleted = next(result for result in results if isinstance(result, dict))
    assert deleted["updated_at"] > updated["updated_at"]
    assert deleted["title"] == updated["title"]
    assert records.get_record(tmp_path, first["id"], include_deleted=True) == deleted


def test_concurrent_parent_deletion_serializes_with_record_creation(memory, tmp_path, monkeypatch):
    run, project_id = memory
    reached_validation = Event()
    may_finish = Event()
    delete_started = Event()
    active_project = records._active_project

    def pause_after_validation(db, identifier):
        active_project(db, identifier)
        reached_validation.set()
        assert may_finish.wait(5)

    def delete_parent():
        delete_started.set()
        return service.delete_project(tmp_path, project_id)

    with monkeypatch.context() as patch, ThreadPoolExecutor(max_workers=2) as workers:
        patch.setattr(records, "_active_project", pause_after_validation)
        created = workers.submit(records.create_record, tmp_path, project_id=project_id,
                                 record_type="finding", title="Race", content="Complete record")
        try:
            assert reached_validation.wait(5)
            deleted = workers.submit(delete_parent)
            assert delete_started.wait(5)
            assert not deleted.done()
        finally:
            may_finish.set()
        saved = created.result(timeout=10)
        assert deleted.result(timeout=10)["deleted_at"]
    run("get", saved["id"], "--include-deleted", error="project_deleted")
    service.restore_project(tmp_path, project_id)
    assert run("get", saved["id"])["data"] == saved
