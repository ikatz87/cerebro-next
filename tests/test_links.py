"""Links L1 contract exercised through the public CLI and disposable databases."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import sqlite3
import stat
import subprocess
import sys
from uuid import UUID, uuid4

import pytest

from cerebro.modules.links import service, storage

PROJECT = Path(__file__).resolve().parents[1]
DATABASE = Path(".cerebro/links/links.sqlite3")
URL = "https://docs.espressif.com/?lang=en&target=esp32#start"


@pytest.fixture
def cli(tmp_path):
    environment = {**os.environ, "PYTHONPATH": str(PROJECT), "NO_COLOR": "1"}
    environment.pop("HERMES_SKILLS_DIR", None)

    def run(*args, cwd=tmp_path, input="", error=None, help_text=False, status="success"):
        result = subprocess.run(
            [sys.executable, "-m", "cerebro", *map(str, args)],
            cwd=cwd, env=environment, input=input, text=True, capture_output=True, timeout=20,
        )
        assert result.returncode == (1 if error else 0), result.stdout + result.stderr
        if help_text:
            assert not result.stderr
            return result.stdout
        if error:
            assert not result.stdout
            response = json.loads(result.stderr.splitlines()[-1])
            assert response["status"] == "error"
            assert response["code"] == error and response["error"] == response["message"]
        else:
            response = json.loads(result.stdout)
            assert response["status"] == status
        return response

    return run


@pytest.fixture
def links(cli):
    cli("modules", "install", "links", "--yes")

    def run(*args, **options):
        return cli("links", *args, **options)

    return run


def create(links, url=URL, title="ESP32 Documentation", *options):
    return links("create", "--url", url, "--title", title, *options)["data"]


def test_registration_install_schema_reinitialization_and_uninstall(cli, tmp_path):
    first, second = tmp_path / "first", tmp_path / "second"
    first.mkdir(mode=0o700)
    second.mkdir(mode=0o700)
    inventory = cli("modules", "list", "-d", first, "--json")["modules"]
    entry = next(row for row in inventory if row["name"] == "links")
    assert entry["status"] == "available"
    assert entry["integration"] == {
        "module_key": "links", "module_version": "1.0.0", "graph_protocol": None,
        "entity_types": [], "capabilities": [], "compatibility": "not_applicable",
    }
    cli("links", "-d", first, "list", error="workspace_not_registered")
    cli("modules", "install", "links", "-d", first, error="confirmation_required")
    cli("modules", "install", "links", "-d", first, input=f"D\n{second}\n", error="confirmation_required")
    cli("modules", "install", "links", "-d", first, input="N\n", status="cancelled")
    assert list(first.iterdir()) == list(second.iterdir()) == []

    result = cli("modules", "install", "links", "-d", first, input="Y\n")
    assert result["schema_version"] == 1 and result["installation"] == "installed"
    database = first / DATABASE
    assert stat.S_IMODE(database.stat().st_mode) == 0o600
    assert stat.S_IMODE(database.parent.stat().st_mode) == 0o700
    assert not (first / ".cerebro/graph.sqlite3").exists()
    with closing(sqlite3.connect(database)) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (1,)
        assert db.execute("SELECT name FROM sqlite_schema WHERE type = 'table' ORDER BY name").fetchall() == [
            ("link_tags",), ("links",), ("links_metadata",),
        ]

    def run(*args, **kwargs):
        return cli("links", "-d", first, *args, **kwargs)

    active = create(run, URL, "Active")
    trashed = create(run, "http://example.org/trash", "Trash", "--tag", "keep")
    trashed = run("delete", trashed["id"], "-y")["data"]
    skill = first / ".cerebro/links/skills/skill.md"
    skill.write_text("# Local instructions\n", encoding="utf-8")
    original = database.read_bytes()
    assert cli("modules", "install", "links", "-d", first)["installation"] == "already_installed"
    assert database.read_bytes() == original
    assert cli("modules", "uninstall", "links", "-d", first, input="DELETE\n")["data_preserved"]
    run("list", error="module_not_installed")
    assert database.read_bytes() == original
    cli("modules", "install", "links", "-d", first)
    assert run("get", active["id"])["data"] == active
    assert run("get", trashed["id"], "--include-deleted")["data"] == trashed
    assert run("skill")["data"]["markdown"] == "# Local instructions\n"


def test_crud_timestamps_and_trash(links):
    original = create(links, URL, "Title", "--description", "Initial", "--category", "Boards", "--tag", "esp32")
    assert UUID(original["id"]).version == 4
    assert original["url"] == URL
    assert original["created_at"] == original["updated_at"] and original["created_at"].endswith("Z")
    assert links("get", original["id"]) == {"status": "success", "operation": "get", "data": original}
    assert links("list") == {"status": "success", "operation": "list", "data": {"items": [original]}}

    updated = links("update", original["id"], "--title", "Changed", "--description", "Edited",
                    "--category", "Electronics", "--tag", "ref", "--url", "http://example.org/new#keep")["data"]
    assert updated == {**original, "url": "http://example.org/new#keep", "title": "Changed", "description": "Edited",
                       "category": "Electronics", "tags": ["ref"], "updated_at": updated["updated_at"]}
    assert updated["updated_at"] > original["updated_at"]
    assert links("update", original["id"])["data"] == updated
    assert links("delete", original["id"], input="N\n", status="cancelled") == {
        "status": "cancelled", "operation": "delete",
    }
    deleted = links("delete", original["id"], "--yes")["data"]
    assert deleted == {**updated, "updated_at": deleted["deleted_at"], "deleted_at": deleted["deleted_at"]}
    assert deleted["deleted_at"] > updated["updated_at"]
    assert links("delete", original["id"])["data"] == deleted
    links("get", original["id"], error="link_deleted")
    links("update", original["id"], "--title", "Hidden", error="link_deleted")
    assert links("get", original["id"], "--include-deleted")["data"] == deleted
    assert links("find", "--tag", "ref")["data"] == links("list")["data"] == {"items": []}
    assert links("list", "--status", "soft_deleted")["data"] == {"items": [deleted]}
    assert links("find", "--status", "all", "--tag", "ref")["data"] == {"items": [deleted]}

    restored = links("restore", original["id"])["data"]
    assert restored == {**updated, "updated_at": restored["updated_at"]}
    assert restored["updated_at"] > deleted["updated_at"]
    assert links("restore", original["id"])["data"] == restored


@pytest.mark.parametrize("url", [
    "", "example.org", "file:///tmp/bookmark", "ftp://example.org", "https://", "https:///path",
    "https://example.org:99999", "https://example.org:", "https://example.org/a b", "https://example.org/%q1",
    "https://example..org", "https://[::1].example.org", "https://example.org/a\nb", "https://exa|mple.org",
])
def test_invalid_urls(links, url):
    links("create", "--url", url, "--title", "Example", error="invalid_url")
    assert links("list")["data"] == {"items": []}


def test_basic_arguments_and_help(links):
    links("create", "--title", "Example", error="invalid_arguments")
    links("create", "--url", URL, error="invalid_arguments")
    links("create", "--url", URL, "--title", " ", error="invalid_arguments")
    links("get", "not-a-uuid", error="invalid_uuid")
    links("get", uuid4(), error="link_not_found")
    links("find", "--tag", " ", error="invalid_arguments")
    links("find", "--status", "deleted", error="invalid_arguments")
    links("unknown", error="invalid_arguments")
    commands = ("create", "get", "list", "find", "update", "delete", "restore", "skill")
    top = links("--help", help_text=True)
    assert all(command in top for command in commands)
    for command in commands:
        assert "Usage" in links(command, "--help", help_text=True)
    instructions = links("skill")["data"]["markdown"]
    assert all(f"cerebro links {command}" in instructions for command in commands if command != "skill")
    assert "duplicate_deleted_url" in instructions


def test_exact_duplicates_and_restore_collision(links, tmp_path):
    bookmark = create(links)
    duplicate = links("create", "--url", URL, "--title", "Overwrite", error="duplicate_url")
    assert duplicate["existing_link_id"] == bookmark["id"]
    assert links("get", bookmark["id"])["data"] == bookmark

    variant = create(links, URL.replace("lang=en", "lang=sr"))
    fragment = create(links, URL.replace("#start", "#end"))
    host_case = create(links, URL.replace("docs.", "DOCS."))
    assert [item["url"] for item in links("list")["data"]["items"]] == [
        host_case["url"], fragment["url"], variant["url"], bookmark["url"],
    ]
    conflict = links("update", variant["id"], "--url", URL, "--title", "Bad", error="duplicate_url")
    assert conflict["existing_link_id"] == bookmark["id"]
    assert links("get", variant["id"])["data"] == variant

    deleted = links("delete", bookmark["id"], "--yes")["data"]
    for arguments in (("create", "--url", URL, "--title", "Duplicate"),
                      ("update", variant["id"], "--url", URL)):
        conflict = links(*arguments, error="duplicate_deleted_url")
        assert conflict["existing_link_id"] == bookmark["id"]
    assert links("get", bookmark["id"], "--include-deleted")["data"] == deleted
    assert links("get", variant["id"])["data"] == variant

    # A retained tombstone may collide with an active record imported outside the CLI.
    with closing(sqlite3.connect(tmp_path / DATABASE)) as db, db:
        db.execute("UPDATE links SET url=? WHERE id=?", (URL, variant["id"]))
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE links SET url=? WHERE id=?", (URL, fragment["id"]))
    conflict = links("restore", bookmark["id"], error="duplicate_url")
    assert conflict["existing_link_id"] == variant["id"]
    assert links("get", bookmark["id"], "--include-deleted")["data"] == deleted


def test_unicode_search_tag_replacement_and_clearing(links):
    record = create(links, "http://127.0.0.1/a_%20b", "Straße", "--description", "Über Board",
                    "--category", " Électronique ", "--tag", " E\u0301SP ", "--tag", "ésp", "--tag", "Docs")
    assert record["category"] == "Électronique"
    assert record["tags"] == ["docs", "ésp"]
    other = create(links, "http://[::1]:8080/aXb", "Straße", "--category", "Électronique kits", "--tag", "docs")
    assert links("find", "--title", "STRASSE", "--description", "ÜBER", "--url", "_%20",
                 "--category", "e\u0301LECTRONIQUE", "--tag", "ÉSP", "--tag", "DOCS", "--tag", "ésp")["data"] == {
        "items": [record],
    }
    assert links("find", "--category", "Électron")["data"] == {"items": []}
    assert links("find", "--tag", "doc")["data"] == {"items": []}
    assert links("list", "--tag", "docs")["data"] == {"items": [other, record]}
    assert links("find", "--title", "' OR 1=1 --")["data"] == {"items": []}
    links("update", record["id"], "--tag", "new", "--clear", "tags", error="invalid_arguments")
    links("update", record["id"], "--description", "Partial", "--tag", " ", error="invalid_arguments")
    assert links("get", record["id"])["data"] == record

    updated = links("update", record["id"], "--tag", " Reference ", "--tag", "ESP")["data"]
    assert updated["tags"] == ["esp", "reference"] and updated["description"] == "Über Board"
    assert links("find", "--tag", "ésp")["data"] == {"items": []}
    cleared = links("update", record["id"], "--clear", "tags", "--clear", "category",
                    "--clear", "description")["data"]
    assert cleared["tags"] == [] and cleared["description"] is None and cleared["category"] is None
    assert cleared["title"] == record["title"] and cleared["created_at"] == record["created_at"]


def test_atomicity_if_tag_write_fails(links, tmp_path, monkeypatch):
    record = create(links, URL, "Original", "--tag", "original")
    save_tags = service._save_tags

    def fail(db, link_id, tags):
        save_tags(db, link_id, tags)
        raise sqlite3.OperationalError("simulated failure after writing tags")

    monkeypatch.setattr(service, "_save_tags", fail)
    with pytest.raises(storage.ModuleError, match="database is unavailable"):
        service.update_link(tmp_path, record["id"], title="Partial", tags=["partial"])
    assert links("get", record["id"])["data"] == record


def test_workspace_isolation_and_database_binding(cli, tmp_path):
    first, second = tmp_path / "first", tmp_path / "second"
    for root in (first, second):
        root.mkdir(mode=0o700)
        cli("modules", "install", "links", "-d", root, "--yes")
    first_link = cli("links", "create", "--url", URL, "--title", "First", cwd=first)["data"]
    assert cli("links", "-d", second, "list", cwd=first)["data"] == {"items": []}
    cli("links", "-d", second, "get", first_link["id"], cwd=first, error="link_not_found")
    other_link = cli("modules", "-d", second, "links", "create", "--url", URL, "--title", "Second")["data"]
    assert other_link["id"] != first_link["id"]
    nested = first / "nested"
    nested.mkdir(mode=0o700)
    cli("links", "list", cwd=nested, error="workspace_not_registered")

    shutil.copyfile(first / DATABASE, second / DATABASE)
    cli("links", "-d", second, "list", error="links_profile_mismatch")
    cli("modules", "install", "links", "-d", second, error="links_profile_mismatch")
    assert cli("links", "-d", first, "get", first_link["id"])["data"] == first_link


def test_private_database_and_unsupported_schema_fail_closed(links, tmp_path):
    database = tmp_path / DATABASE
    database.chmod(0o644)
    links("list", error="unsafe_database")
    database.chmod(0o600)
    with closing(sqlite3.connect(database)) as db, db:
        db.execute("PRAGMA user_version=2")
    links("list", error="links_schema_unsupported")


def test_concurrent_create_returns_one_bookmark(links, tmp_path):
    def attempt():
        try:
            return service.create_link(tmp_path, url=URL, title="Concurrent")["id"], True
        except storage.ModuleError as error:
            assert error.code == "duplicate_url"
            return error.details["existing_link_id"], False

    # Use independent SQLite connections and workspace locks in parallel.
    with ThreadPoolExecutor(max_workers=2) as workers:
        first, second = workers.map(lambda _: attempt(), range(2))
    assert first[0] == second[0]
    assert first[1] != second[1]
