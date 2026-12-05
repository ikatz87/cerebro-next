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

from cerebro.module_sdk import GRAPH_PROTOCOL_VERSION, REQUIRED_CAPABILITIES, Graph
from cerebro.modules.links import observations, service, storage

PROJECT = Path(__file__).resolve().parents[1]
DATABASE = Path(".cerebro/links/links.sqlite3")
URL = "https://docs.espressif.com/?lang=en&target=esp32#start"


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
            if args[0] == "graph":
                _assert_error_code(response, error)
                assert response["error"]["message"]
            else:
                _assert_error_code(response, error)
                assert response["error"] == response["message"]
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
        "module_key": "links", "module_version": "1.2.0", "graph_protocol": GRAPH_PROTOCOL_VERSION,
        "entity_types": ["link"], "capabilities": list(REQUIRED_CAPABILITIES), "compatibility": "supported",
    }
    cli("links", "-d", first, "list", error="workspace_not_registered")
    cli("modules", "install", "links", "-d", first, error="confirmation_required")
    cli("modules", "install", "links", "-d", first, input=f"D\n{second}\n", error="confirmation_required")
    cli("modules", "install", "links", "-d", first, input="N\n", status="cancelled")
    assert list(first.iterdir()) == list(second.iterdir()) == []

    result = cli("modules", "install", "links", "-d", first, input="Y\n")
    assert result["schema_version"] == 3 and result["installation"] == "installed"
    database = first / DATABASE
    assert stat.S_IMODE(database.stat().st_mode) == 0o600
    assert stat.S_IMODE(database.parent.stat().st_mode) == 0o700
    assert cli("graph", "-d", first, "nodes", "list", "--module", "links")["data"] == []
    with closing(sqlite3.connect(database)) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (3,)
        assert db.execute("SELECT name FROM sqlite_schema WHERE type = 'table' ORDER BY name").fetchall() == [
            ("graph_outbox",), ("link_observations",), ("link_tags",), ("links",), ("links_metadata",),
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
    assert "Graph reference" in top
    for command in commands:
        assert "Usage" in links(command, "--help", help_text=True)
    instructions = links("skill")["data"]["markdown"]
    assert all(f"cerebro links {command}" in instructions for command in commands if command != "skill")
    assert "duplicate_deleted_url" in instructions
    assert "links:link:<LINK_UUID>" in instructions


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
        db.execute("PRAGMA user_version=4")
    links("list", error="links_schema_unsupported")


def test_concurrent_create_returns_one_bookmark(links, tmp_path):
    from cerebro.core.profiles import require_registration
    from cerebro.recovery_snapshots import generations

    identity = require_registration(tmp_path)["profile_id"]
    before = len(generations(identity)["valid"])

    def attempt():
        try:
            return "created", service.create_link(tmp_path, url=URL, title="Concurrent")["id"]
        except storage.ModuleError as error:
            assert error.code in {"duplicate_url", "recovery_busy"}
            return error.code, error.details["existing_link_id"] if error.code == "duplicate_url" else None

    with ThreadPoolExecutor(max_workers=2) as workers:
        outcomes = list(workers.map(lambda _: attempt(), range(2)))
    created = [identifier for status, identifier in outcomes if status == "created"]
    assert len(created) == 1
    assert all(identifier == created[0] for status, identifier in outcomes if status != "recovery_busy")
    assert [item["id"] for item in links("list")["data"]["items"]] == created
    assert len(generations(identity)["valid"]) == before + 1


@pytest.fixture(params=[1, 2], ids=["released-l1", "released-l2"])
def legacy_database(links, tmp_path, request):
    version = request.param
    database = tmp_path / DATABASE
    schema = PROJECT / f"tests/fixtures/links_l{version}_schema.sql"
    active, trash = str(uuid4()), str(uuid4())
    created = "2026-11-21T08:00:00.000000Z"
    updated = "2026-11-22T09:30:00.000000Z"
    with closing(sqlite3.connect(database)) as db:
        binding = db.execute("SELECT * FROM links_metadata").fetchall()
    rows = {
        "links_metadata": binding,
        "links": sorted([
            (active, URL, "Espressif", "Reference", "Boards", created, updated, None),
            (trash, "https://docs.docker.com/", "Trash", "Archived", "Containers", created, updated, updated),
        ]),
        "link_tags": sorted([(active, "esp32"), (trash, "docker"), (trash, "docs")]),
    }
    if version == 2:
        rows["link_observations"] = sorted([
            (str(uuid4()), active, "Reference\nČuvanje sadržaja.", created, updated, updated, None),
            (str(uuid4()), active, "Finding in Trash", created, created, updated, updated),
            (str(uuid4()), trash, "Finding with parent in Trash", created, created, created, None),
        ])
    legacy = database.with_name("legacy.sqlite3")
    legacy.touch(mode=0o600)
    with closing(sqlite3.connect(legacy)) as db, db:
        db.executescript(schema.read_text(encoding="utf-8"))
        for table, values in rows.items():
            placeholders = ", ".join("?" for _ in values[0])
            db.executemany(f"INSERT INTO {table} VALUES ({placeholders})", values)
    legacy.replace(database)
    return database, rows


def test_migrate_released_schema_preserves_bookmarks_and_binding(cli, links, legacy_database):
    database, rows = legacy_database
    before = database.read_bytes()
    links("list", error="links_schema_upgrade_required")
    assert database.read_bytes() == before
    result = cli("modules", "install", "links")
    assert result["schema_version"] == 3 and result["installation"] == "already_installed"
    with closing(sqlite3.connect(database)) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (3,)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert not db.execute("SELECT * FROM graph_outbox").fetchall()
        for table, expected in rows.items():
            assert db.execute(f"SELECT * FROM {table} ORDER BY 1, 2").fetchall() == expected
    assert links("find", "--tag", "esp32")["data"]["items"][0]["title"] == "Espressif"
    assert links("list", "--status", "soft_deleted")["data"]["items"][0]["tags"] == ["docker", "docs"]
    nodes_command = ("graph", "nodes", "list", "--module", "links", "--status", "all")
    nodes = cli(*nodes_command)["data"]
    assert {node["entity_uid"]: node["status"] for node in nodes} == {
        row[0]: "active" if row[-1] is None else "soft_deleted" for row in rows["links"]
    }
    after = database.read_bytes()
    assert cli("modules", "install", "links")["schema_version"] == 3
    assert database.read_bytes() == after
    assert cli(*nodes_command)["data"] == nodes


def test_migration_failure_rolls_back_ddl_and_keeps_installation(legacy_database, tmp_path, monkeypatch):
    from cerebro.core.modules import install_module

    database, _ = legacy_database
    receipt = tmp_path / ".cerebro/modules/links/module.json"
    before = database.read_bytes(), receipt.read_bytes()
    migrate = storage._migrate

    def fail(db, version):
        migrate(db, version)
        raise sqlite3.OperationalError("simulated failure after DDL and version update")

    with monkeypatch.context() as patches:
        patches.setattr(storage, "_migrate", fail)
        with pytest.raises(storage.ModuleError, match="database is unavailable"):
            install_module(tmp_path, "links")
    assert (database.read_bytes(), receipt.read_bytes()) == before
    assert install_module(tmp_path, "links")["schema_version"] == 3


def test_migration_rejects_foreign_workspace_before_writing(cli, legacy_database, tmp_path):
    database, _ = legacy_database
    second = tmp_path / "second"
    second.mkdir(mode=0o700)
    cli("modules", "install", "links", "-d", second, "--yes")
    copied = second / DATABASE
    shutil.copyfile(database, copied)
    before = copied.read_bytes()
    cli("modules", "install", "links", "-d", second, error="links_profile_mismatch")
    assert copied.read_bytes() == before


def test_observation_cli_crud_and_persistence(cli, links):
    bookmark = create(links)
    link_id = bookmark["id"]

    def run(*args, **kwargs):
        return links("observations", *args, **kwargs)

    content = "Čuvanje dokumentacije\nDrugi red."
    original = run("create", "--link", link_id, "--content", content)["data"]
    observation_id = original["id"]
    assert UUID(observation_id).version == 4
    assert original == {
        "id": observation_id, "link_id": link_id, "content": content,
        "observed_at": original["created_at"], "created_at": original["created_at"],
        "updated_at": original["created_at"], "deleted_at": None,
    }
    assert original["created_at"].endswith("Z")
    assert run("get", observation_id) == {"status": "success", "operation": "get", "data": original}
    assert run("list", "--link", link_id) == {
        "status": "success", "operation": "list", "data": {"items": [original]},
    }
    updated = run("update", observation_id, "--content", "Corrected", "--observed-at",
                  "2026-11-22T17:30:00.3+02:00")["data"]
    assert updated == {**original, "content": "Corrected", "observed_at": "2026-11-22T15:30:00.300000Z",
                       "updated_at": updated["updated_at"]}
    assert updated["updated_at"] > original["updated_at"]
    assert run("update", observation_id, "--observed-at", "2026-11-22T10:30:00.3-05:00")["data"] == updated
    run("update", observation_id, "--link", link_id, error="invalid_arguments")
    run("delete", observation_id, input="N\n", status="cancelled")
    deleted = run("delete", observation_id, input="Y\n")["data"]
    assert deleted == {**updated, "deleted_at": deleted["updated_at"], "updated_at": deleted["updated_at"]}
    assert deleted["updated_at"] > updated["updated_at"]
    assert run("delete", observation_id)["data"] == deleted
    run("get", observation_id, error="observation_deleted")
    run("update", observation_id, "--content", "Hidden", error="observation_deleted")
    assert run("get", observation_id, "--include-deleted")["data"] == deleted
    assert run("find", "--text", "Corrected")["data"] == {"items": []}
    assert links("get", link_id)["data"] == bookmark
    assert cli("modules", "uninstall", "links", input="DELETE\n")["data_preserved"]
    run("get", observation_id, error="module_not_installed")
    cli("modules", "install", "links")
    assert run("get", observation_id, "--include-deleted")["data"] == deleted
    restored = run("restore", observation_id)["data"]
    assert restored == {**updated, "updated_at": restored["updated_at"]}
    assert restored["updated_at"] > deleted["updated_at"]
    assert run("restore", observation_id)["data"] == restored


def test_observation_search_and_parent_lifecycle(links, tmp_path):
    first = create(links)
    second = create(links, "https://www.raspberrypi.com/documentation/", "Raspberry Pi")
    time = "2026-11-22T17:30:00Z"
    records = [observations.create_observation(tmp_path, link_id=first["id"], content="Straße NVMe_%", observed_at=time)
               for _ in range(2)]
    newer = observations.create_observation(tmp_path, link_id=first["id"], content="NVMe_% revision",
                                            observed_at="2026-11-23T00:00:00Z")
    other = observations.create_observation(tmp_path, link_id=second["id"], content="NVMe_% guide", observed_at=time)
    ordered = [newer, *sorted([*records, other], key=lambda record: record["id"])]
    def run(*args, **kwargs):
        return links("observations", *args, **kwargs)

    assert run("find", "--text", "nvme_%")["data"]["items"] == ordered
    assert run("find", "--text", "STRASSE", "--link", first["id"])["data"]["items"] == sorted(
        records, key=lambda record: record["id"],
    )
    assert run("find", "--text", "STRASSE", "--link", second["id"])["data"]["items"] == []
    assert run("find", "--text", "' OR 1=1 --")["data"]["items"] == []
    deleted = run("delete", records[0]["id"], "--yes")["data"]
    links("delete", first["id"], "--yes")
    assert run("list", "--link", first["id"])["data"]["items"] == []
    assert run("find", "--text", "NVMe")["data"]["items"] == [other]
    assert run("find", "--text", "NVMe", "--link", first["id"])["data"]["items"] == []
    run("create", "--link", first["id"], "--content", "Inactive", error="link_deleted")
    run("get", records[1]["id"], error="link_deleted")
    run("get", records[0]["id"], "--include-deleted", error="link_deleted")
    run("restore", records[0]["id"], error="link_deleted")
    run("delete", records[1]["id"], "--yes", error="link_deleted")
    run("update", records[1]["id"], "--content", "Inactive", error="link_deleted")
    links("restore", first["id"])
    assert run("list", "--link", first["id"])["data"]["items"] == [newer, records[1]]
    assert run("get", records[0]["id"], "--include-deleted")["data"] == deleted
    run("restore", records[0]["id"])
    assert [row["id"] for row in run("find", "--text", "nvme")["data"]["items"]] == [
        row["id"] for row in ordered
    ]


@pytest.mark.parametrize("timestamp", [
    "", "2026-11-22", "2026-02-30T15:30:00Z", "2026-11-22T15:30:00", "2026-11-22T15:30:00+01:60",
    "2026-11-22T15:30:60Z", "2026-11-22 15:30:00Z", "2026-11-22T15:30:00.1234567Z",
    "0001-01-01T00:00:00+01:00", "9999-12-31T23:59:59-01:00",
])
def test_invalid_observation_timestamp(timestamp):
    with pytest.raises(storage.ModuleError) as error:
        observations._observed_at(timestamp)
    assert error.value.code == "invalid_observed_at"


def test_observation_atomicity_and_foreign_key(links, tmp_path, monkeypatch):
    link_id = create(links)["id"]
    initial = observations.create_observation(tmp_path, link_id=link_id, content="Original")
    observation_id = initial["id"]
    links("observations", "update", observation_id, "--content", "Partial", "--observed-at", "bad",
          error="invalid_observed_at")
    links("observations", "create", "--link", link_id, "--content", "Rejected", "--observed-at", "bad",
          error="invalid_observed_at")
    get = observations._get

    def fail_after_update(db, record_id, **kwargs):
        record = get(db, record_id, **kwargs)
        if record["content"] == "Partial":
            raise sqlite3.OperationalError("simulated failure after update")
        return record

    with monkeypatch.context() as patches:
        patches.setattr(observations, "_get", fail_after_update)
        with pytest.raises(storage.ModuleError, match="database is unavailable"):
            observations.update_observation(tmp_path, observation_id, content="Partial")
    with storage.transaction(tmp_path, write=True) as db:
        with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
            db.execute("UPDATE link_observations SET link_id = ? WHERE id = ?", (str(uuid4()), observation_id))
        with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
            db.execute("DELETE FROM links WHERE id = ?", (link_id,))
    assert observations.list_observations(tmp_path, link_id=link_id) == [initial]


def test_observation_help_validation_and_workspace_isolation(cli, links, tmp_path):
    link_id = create(links)["id"]
    assert "observations" in links("--help", help_text=True)
    assert "Usage" in links("observations", "--help", help_text=True)
    for command in ("create", "list", "get", "update", "delete", "restore", "find"):
        assert "Usage" in links("observations", command, "--help", help_text=True)
    assert "cerebro links observations find" in links("skill")["data"]["markdown"]
    links("observations", "unknown", error="invalid_arguments")
    links("observations", "list", error="invalid_arguments")
    links("observations", "find", error="invalid_arguments")
    links("observations", "find", "--text", " ", error="invalid_arguments")
    links("observations", "create", "--link", link_id, error="invalid_arguments")
    links("observations", "create", "--link", link_id, "--content", " ", error="invalid_arguments")
    links("observations", "get", "invalid", error="invalid_uuid")
    links("observations", "list", "--link", "invalid", error="invalid_uuid")
    links("observations", "find", "--text", "match", "--link", uuid4(), error="link_not_found")
    links("observations", "create", "--link", uuid4(), "--content", "Missing parent", error="link_not_found")
    allowed = "é" * (observations.MAX_CONTENT_BYTES // 2)
    with pytest.raises(storage.ModuleError, match="16 KiB"):
        observations.create_observation(tmp_path, link_id=link_id, content=allowed + "a")
    for invalid in ("Embedded\x00NUL", "Invalid\ud800Unicode"):
        with pytest.raises(storage.ModuleError, match="valid text"):
            observations.create_observation(tmp_path, link_id=link_id, content=invalid)
    record = observations.create_observation(tmp_path, link_id=link_id, content=allowed)
    second = tmp_path / "second"
    second.mkdir(mode=0o700)
    cli("modules", "install", "links", "-d", second, "--yes")
    cli("links", "-d", second, "observations", "get", record["id"], error="observation_not_found")
    cli("links", "-d", second, "observations", "list", "--link", link_id, error="link_not_found")
    assert cli("links", "-d", second, "observations", "find", "--text", "é")["data"]["items"] == []


def _pending(root):
    with closing(sqlite3.connect(root / DATABASE)) as db:
        return dict(db.execute("SELECT entity_uid, revision FROM graph_outbox"))


def test_graph_identity_relationships_and_lifecycle(cli, links, tmp_path):
    cli("modules", "install", "assets")
    cli("modules", "install", "learning")
    asset_type = cli("assets", "types", "create", "Board")["data"]
    asset = cli("assets", "create", "Raspberry Pi", "--type", asset_type["id"])["data"]
    concept = cli("learning", "concepts", "create", "Containers")["data"]
    first = create(links)
    second = create(links, "https://docs.docker.com/", "Docker Documentation")
    link_id = first["id"]
    reference = f"links:link:{link_id}"
    resolver = ("graph", "nodes", "resolve")
    node = cli(*resolver, reference)["data"]
    assert node == {
        "node_uid": node["node_uid"], "module_key": "links", "entity_type": "link",
        "entity_uid": link_id, "local_id": link_id, "status": "active",
        "created_at": first["created_at"], "updated_at": first["updated_at"], "deleted_at": None,
        "reference": reference,
        "retrieval": {"command": ["links", "get"],
                      "arguments": [{"name": "link_id", "type": "uuid", "value": link_id}]},
    }
    cli(*resolver, "links:link:malformed", error="invalid_entity_reference")
    observation = observations.create_observation(tmp_path, link_id=link_id, content="Local finding")
    observations.update_observation(tmp_path, observation["id"], content="New local finding")
    observations.delete_observation(tmp_path, observation["id"])
    observations.restore_observation(tmp_path, observation["id"])
    assert cli(*resolver, reference)["data"] == node
    cli(*resolver, f"links:observation:{observation['id']}", error="graph_entity_type_unsupported")
    cli(*resolver, f"links:link:{observation['id']}", error="graph_entity_not_found")
    assert _pending(tmp_path) == {}

    relate = ("graph", "relate", "create", "--from", reference, "--to")
    targets = (f"assets:asset:{asset['id']}", f"learning:concept:{concept['id']}", f"links:link:{second['id']}")
    edges = [cli(*relate, target, "--type", "RELATED_TO")["data"] for target in targets]
    assert cli(*relate, targets[-1], "--type", "RELATED_TO")["data"] == edges[-1]
    edge_ids = {edge["relationship_uid"] for edge in edges}
    relation_list = ("graph", "relations", "list", "--node")
    assert {edge["relationship_uid"] for edge in cli(*relation_list, reference)["data"]} == edge_ids

    updated = links("update", link_id, "--title", "ESP32 technical documentation",
                    "--url", "https://docs.espressif.com/projects/esp-idf/")["data"]
    assert cli(*resolver, reference)["data"] == {**node, "updated_at": updated["updated_at"]}
    deleted = links("delete", link_id, "--yes")["data"]
    assert cli(*resolver, reference)["data"] == {
        **node, "updated_at": deleted["updated_at"], "deleted_at": deleted["deleted_at"], "status": "soft_deleted",
        "retrieval": {**node["retrieval"], "flags": ["--include-deleted"]},
    }
    assert [row["entity_uid"] for row in cli("graph", "nodes", "list", "--module", "links")["data"]] == [second["id"]]
    cli(*relate, targets[0], "--type", "RELATED_TO", error="graph_node_inactive")
    assert cli(*relation_list, node["node_uid"])["data"] == []
    hidden = cli(*relation_list, node["node_uid"], "--include-inactive")["data"]
    assert {edge["relationship_uid"] for edge in hidden} == edge_ids
    assert all(not edge["usable"] and edge["status"] == "active" for edge in hidden)
    assert observations.list_observations(tmp_path, link_id=link_id) == []
    restored = links("restore", link_id)["data"]
    assert cli(*resolver, reference)["data"] == {**node, "updated_at": restored["updated_at"]}
    assert len(observations.list_observations(tmp_path, link_id=link_id)) == 1

    cli("modules", "uninstall", "links", input="DELETE\n")
    cli(*resolver, reference, error="graph_module_unavailable")
    assert cli(*relation_list, node["node_uid"])["data"] == []
    cli("modules", "install", "links")
    assert cli(*resolver, reference)["data"]["node_uid"] == node["node_uid"]
    assert {edge["relationship_uid"] for edge in cli(*relation_list, reference)["data"]} == edge_ids
    assert len(cli("graph", "nodes", "list", "--module", "links", "--status", "all")["data"]) == 2
    second_workspace = tmp_path / "isolated"
    second_workspace.mkdir(mode=0o700)
    cli("modules", "install", "links", "--yes", cwd=second_workspace)
    cli(*resolver, reference, cwd=second_workspace, error="graph_entity_not_found")
    cli("graph", "nodes", "get", node["node_uid"], cwd=second_workspace, error="graph_node_not_found")


def test_graph_commit_failure_reports_durable_link_and_public_sync_recovers(cli, links, tmp_path, monkeypatch):
    from typer.testing import CliRunner

    from cerebro.core.graph import registry
    from cerebro.core.main_router import app

    apply_entities = registry.apply_entities

    def fail_graph_commit(db, adapter, entities):
        apply_entities(db, adapter, entities)
        raise storage.ModuleError("Injected failure before Graph commit.", "graph_error")

    command = ["links", "-d", str(tmp_path), "create", "--url", URL, "--title", "Pending", "--tag", "kept"]
    with monkeypatch.context() as patches:
        patches.setattr(registry, "apply_entities", fail_graph_commit)
        result = CliRunner().invoke(app, command)
    assert result.exit_code == 1 and not result.stdout
    error = json.loads(result.stderr)
    _assert_error_code(error, "graph_sync_pending")
    assert error["committed"] is True
    assert "cerebro graph sync" in error["message"]
    identifier = error["id"]
    reference = f"links:link:{identifier}"
    assert links("get", identifier)["data"]["tags"] == ["kept"]
    assert set(_pending(tmp_path)) == {identifier}
    nodes = ("graph", "nodes", "list", "--module", "links")
    assert cli(*nodes)["data"] == []
    cli("graph", "nodes", "resolve", reference, error="graph_sync_required")
    sync = cli("graph", "sync")["data"]["modules"]
    assert next(row for row in sync if row["module_key"] == "links")["acknowledged"] == 1
    original = cli(*nodes)["data"]
    assert len(original) == 1 and original[0]["entity_uid"] == identifier
    assert _pending(tmp_path) == {}
    sync = cli("graph", "sync")["data"]["modules"]
    assert next(row for row in sync if row["module_key"] == "links")["acknowledged"] == 0
    assert cli(*nodes)["data"] == original


def test_graph_delete_pending_cannot_make_inactive_relationship_usable(cli, links, tmp_path, monkeypatch):
    from typer.testing import CliRunner

    from cerebro.core.main_router import app

    first, second = create(links), create(links, "https://docs.docker.com/")
    identifier = first["id"]
    reference = f"links:link:{identifier}"
    resolver = ("graph", "nodes", "resolve", reference)
    node = cli(*resolver)["data"]
    edge = cli("graph", "relate", "create", "--from", reference, "--to", f"links:link:{second['id']}",
               "--type", "RELATED_TO")["data"]

    def unavailable(*args):
        raise storage.ModuleError("Injected failure.", "graph_error")

    delete = ["links", "-d", str(tmp_path), "delete", identifier]
    runner = CliRunner()
    with monkeypatch.context() as patches:
        patches.setattr(Graph, "sync", unavailable)
        first_attempt = runner.invoke(app, [*delete, "--yes"])
        retry = runner.invoke(app, delete)
    assert first_attempt.exit_code == retry.exit_code == 1
    assert json.loads(first_attempt.stderr) == json.loads(retry.stderr)
    _assert_error_code(json.loads(retry.stderr), "graph_sync_pending")
    deleted = links("get", identifier, "--include-deleted")["data"]
    assert deleted["deleted_at"] and set(_pending(tmp_path)) == {identifier}
    cli(*resolver, error="graph_sync_required")
    assert cli("graph", "relations", "list", "--node", node["node_uid"])["data"] == []
    history = cli("graph", "relations", "get", edge["relationship_uid"], "--include-inactive")["data"]
    assert history["usable"] is False
    assert links("delete", identifier)["data"] == deleted
    assert _pending(tmp_path) == {}
    assert cli(*resolver)["data"]["status"] == "soft_deleted"
    links("restore", identifier)
    assert cli(*resolver)["data"]["node_uid"] == node["node_uid"]
    assert cli("graph", "relations", "get", edge["relationship_uid"])["data"] == edge


def test_graph_ack_interruption_recovers_with_same_node(cli, links, tmp_path):
    script = """
import os
from cerebro.modules.links.graph_adapter import LinksSession
from cerebro.core.main_router import main

LinksSession.acknowledge = lambda *args: os._exit(42)
main()
"""
    result = subprocess.run(
        [sys.executable, "-c", script, "links", "create", "--url", URL, "--title", "Interrupted"],
        cwd=tmp_path, env={**os.environ, "PYTHONPATH": str(PROJECT)}, text=True, capture_output=True, timeout=30,
    )
    assert result.returncode == 42, result.stdout + result.stderr
    link, = links("list")["data"]["items"]
    assert set(_pending(tmp_path)) == {link["id"]}
    resolve = ("graph", "nodes", "resolve", f"links:link:{link['id']}")
    node = cli(*resolve)["data"]
    cli("graph", "sync", error="recovery_pending")
    from cerebro.mutation import reestablish_protection
    reestablish_protection(tmp_path)
    cli("graph", "sync")
    assert _pending(tmp_path) == {}
    assert cli(*resolve)["data"] == node


def test_interrupted_upgrade_keeps_rows_and_reuses_delivered_nodes(cli, links, legacy_database, tmp_path, monkeypatch):
    from cerebro.core.modules import install_module
    from cerebro.modules.links.graph_adapter import LinksSession

    database, rows = legacy_database

    def fail_acknowledgement(*args):
        raise storage.ModuleError("Injected installation acknowledgement failure.", "links_database_error")

    with monkeypatch.context() as patches:
        patches.setattr(LinksSession, "acknowledge", fail_acknowledgement)
        with pytest.raises(storage.ModuleError, match="Injected installation acknowledgement failure"):
            install_module(tmp_path, "links")
    assert set(_pending(tmp_path)) == {row[0] for row in rows["links"]}
    with closing(sqlite3.connect(database)) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (3,)
        for table, expected in rows.items():
            assert db.execute(f"SELECT * FROM {table} ORDER BY 1, 2").fetchall() == expected
    links("list", error="module_not_installed")
    nodes = ("graph", "nodes", "list", "--module", "links", "--status", "all")
    pending = cli(*nodes)["data"]
    assert len(pending) == 2 and {node["status"] for node in pending} == {"unavailable"}
    assert cli("modules", "install", "links")["schema_version"] == 3
    assert _pending(tmp_path) == {}
    registered = cli(*nodes)["data"]
    assert {node["node_uid"] for node in registered} == {node["node_uid"] for node in pending}
    assert {node["status"] for node in registered} == {"active", "soft_deleted"}
