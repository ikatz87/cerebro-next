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
        "module_key": "projects", "module_version": "1.1.0", "graph_protocol": None,
        "entity_types": [], "capabilities": [], "compatibility": "not_applicable",
    }
    cli("projects", "list", error="workspace_not_registered")
    cli("modules", "install", "projects", "-d", tmp_path, error="confirmation_required")
    assert list(tmp_path.iterdir()) == []

    installed = cli("modules", "install", "projects", input="Y\n")
    assert installed["schema_version"] == 2 and installed["installation"] == "installed"
    assert cli("modules", "projects", "list") == {"status": "success", "operation": "list", "data": {"items": []}}
    database = tmp_path / DATABASE
    assert stat.S_IMODE(database.stat().st_mode) == 0o600
    assert stat.S_IMODE(database.parent.stat().st_mode) == 0o700
    with closing(sqlite3.connect(database)) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (2,)
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        assert tables == {"projects", "projects_metadata", "project_records"}
    assert not (tmp_path / ".cerebro/graph.sqlite3").exists()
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
    assert projects("delete", identifier, input="n\n", status="cancelled") == {
        "status": "cancelled", "operation": "delete",
    }
    assert projects("get", identifier)["data"] == record
    deleted = projects("delete", identifier, input="yes\n")["data"]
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
            db.execute("PRAGMA user_version=3" if damage == "newer_schema" else "CREATE TABLE unexpected (id INTEGER)")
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
    cli("graph", "status", error="graph_not_initialized", graph=True)
    cli("modules", "install", "contacts")
    before = cli("graph", "status")["data"]
    record = projects("create", "--name", "Local only")["data"]
    projects("delete", record["id"], "--yes")
    projects("restore", record["id"])
    assert cli("graph", "status")["data"] == before
    assert before["schema_version"] == 4
    assert {row["module_name"] for row in before["modules"]} == {"contacts"}
    assert (tmp_path / ".cerebro/contacts/contacts.sqlite3").exists()
