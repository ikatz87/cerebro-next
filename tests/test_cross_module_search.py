"""AI-H and AI-D CLI regression and lifecycle coverage."""

import pytest

from test_project_records import create
from test_projects import cli as cli


@pytest.fixture
def searchable_workspace(cli):
    for module in ("assets", "bills", "calendar", "companies", "contacts", "learning",
                   "links", "notes", "projects", "shopping", "tasks", "timeline"):
        cli("modules", "install", module, "-y")

    cli("assets", "types", "create", "Equipment")
    cli("assets", "create", "--name", "Router", "--type", "Equipment")
    cli("bills", "create", "--name", "Router")
    cli("calendar", "create", "--title", "Router", "--all-day", "--start-date", "2026-11-25", "--end-date", "2026-11-26")
    cli("companies", "create", "--name", "Router")
    cli("contacts", "create", "--name", "Router", "--city", "Belgrade")
    cli("learning", "concepts", "create", "--name", "Router")
    cli("links", "create", "--title", "Router", "--url", "https://example.org")
    cli("notes", "create", "--title", "Router", "--content", "Long " * 80)
    project = cli("projects", "create", "--name", "Router")["data"]
    record = create(lambda *args: cli("projects", "records", *args), project["id"],
                    title="Migration decision", content="Use a Router.")
    cli("shopping", "create", "--name", "Router order")
    cli("shopping", "add", "--list", "Router order", "--name", "Router")
    cli("tasks", "create", "--title", "Router", "--status", "finished")
    cli("timeline", "create", "Router")
    return project, record


def test_search_round_trip_and_legacy_syntax(cli, searchable_workspace):
    project, record = searchable_workspace
    expected = {
        "assets": "--name", "bills": "--name", "calendar": "--query", "companies": "--name", "contacts": None,
        "learning": None, "links": "--title", "notes": "--query", "projects": "--name",
        "shopping": "--query", "tasks": "--query",
    }
    legacy_options = {"contacts": ("--city", "Belgrade"), "tasks": ("--status", "finished"),
                      "calendar": ("--all-day",)}
    for module, legacy in expected.items():
        flags = legacy_options.get(module, ())
        old = (legacy, "Router") if legacy else ("Router",)
        assert cli(module, "search", "--query", "Router", *flags) == cli(module, "search", *old, *flags)
        detail, = cli("capabilities", "--module", module)["modules"]
        assert detail["searchable_entity_types"]
        search = next(op for entity in detail["entities"].values() for op in entity["operations"]
                      if op["command"] == [module, "search"])
        assert "--query" in {parameter["name"] for parameter in search["parameters"]}
    assert cli("projects", "records", "search", "--project-id", project["id"], "--query", "router") == cli(
        "projects", "records", "find", "--project-id", project["id"], "--query", "router",
    )

    result = cli("search", "--query", "ROUTER", "--limit", 50)["data"]
    assert result == cli("search", "--query", "ROUTER", "--limit", 50)["data"]
    assert len(result["items"]) == 14
    assert result["truncation"] == {"has_more": False, "omitted_at_least": 0}
    assert {item["module"] for item in result["items"]} == set(expected) | {"timeline"}
    assert set(outcome["status"] for outcome in result["modules"]) == {"searched"}
    for hit in result["items"]:
        item = cli("entity", "get", hit["reference"])["data"]
        assert (item["module"], item["entity_type"]) == (hit["module"], hit["entity_type"])
        assert len(hit["preview"]) <= 160
    selected = cli("search", "--query", "router", "--module", "projects",
                   "--entity-type", "project_record")["data"]
    hit, = selected["items"]
    assert hit == {"module": "projects", "entity_type": "project_record", "title": "Migration decision",
                   "preview": "Use a Router.", "reference": f"projects:project_record:{record['id']}"}


def test_isolation_coverage_truncation_and_visibility(cli, tmp_path):
    cli("search", "--query", "router", error="workspace_not_registered")
    cli("search", "--query", " ", error="invalid_arguments")
    cli("search", "--query", "router", "--module", "unknown", error="unknown_module")
    cli("search", "--query", "router", "--entity-type", "unknown", error="entity_type_unsupported")
    assert not list(tmp_path.iterdir())
    for module in ("notes", "projects", "tasks"):
        cli("modules", "install", module, "-y")
    note = cli("notes", "create", "--title", "Router", "--content", "notes")["data"]
    project = cli("projects", "create", "--name", "Router")["data"]
    def run_records(*args):
        return cli("projects", "records", *args)

    deleted = create(run_records, project["id"], title="Router")
    run_records("delete", deleted["id"], "-y")
    create(run_records, project["id"], title="Router active")

    bounded = cli("search", "--query", "router", "--limit", 1)["data"]
    assert bounded["returned_count"] == 1
    assert bounded["truncation"] == {"has_more": True, "omitted_at_least": 2}
    assert cli("search", "--query", "router", "--entity-type", "project_record")["data"]["returned_count"] == 1
    cli("projects", "delete", project["id"], "-y")
    assert cli("search", "--query", "router", "--module", "projects")["data"]["items"] == []

    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    cli("-d", other, "modules", "install", "notes", "-y")
    assert cli("-d", other, "search", "--query", "router")["data"]["items"] == []

    receipt = tmp_path / ".cerebro/modules/tasks/module.json"
    receipt_content = receipt.read_bytes()
    receipt.write_text("{}")
    def search():
        return cli("search", "--query", "router")["data"]

    data = search()
    assert [hit["reference"] for hit in data["items"]] == [f"notes:note:{note['id']}"]
    outcomes = {item["module"]: item for item in data["modules"]}
    assert outcomes["tasks"] == {"module": "tasks", "status": "failed", "code": "invalid_module"}
    assert outcomes["notes"]["status"] == "searched"
    assert outcomes["bills"] == {"module": "bills", "status": "skipped", "reason": "module_not_installed"}

    receipt.write_bytes(receipt_content)
    task_db = tmp_path / ".cerebro/tasks/tasks.sqlite3"
    original_db = task_db.read_bytes()
    task_db.write_bytes(b"corrupt")
    failed = next(item for item in search()["modules"] if item["module"] == "tasks")
    assert failed["status"] == "failed"
    assert failed["code"] != "invalid_module"
    assert search()["items"] == data["items"]
    cli("notes", "delete", note["id"], "-y", error="recovery_initialization_failed")
    assert task_db.read_bytes() == b"corrupt"
    task_db.write_bytes(original_db)

    cli("notes", "delete", note["id"], "-y")
    assert cli("search", "--query", "router")["data"]["items"] == []


def test_grouped_assets_across_owner_search_and_graph(cli):
    cli("modules", "install", "assets", "-y")
    cli("assets", "types", "create", "Equipment")
    group = cli("assets", "groups", "create", "-n", "Living room")["data"]
    asset = cli("assets", "create", "--name", "Router", "--type", "Equipment",
                "--group", "Living", "--description", "Internet gateway")["data"]
    reference = f"assets:asset:{asset['id']}"
    owner_results = cli("assets", "search", "--query", "Router", "--group", "Living")["data"]
    assert owner_results["items"] == [{"id": asset["id"], "name": "Router"}]
    hits = cli("search", "--query", "Router", "--module", "assets")["data"]["items"]
    assert [(hit["reference"], hit["preview"]) for hit in hits] == [(reference, "Internet gateway")]
    assert cli("entity", "get", reference)["data"]["record"] == asset
    node = cli("graph", "nodes", "resolve", reference)["data"]
    assert node["reference"] == reference
    assert node["retrieval"]["arguments"]
    group_node = cli("graph", "nodes", "resolve", f"assets:group:{group['id']}")["data"]
    assert group_node["entity_type"] == "group"
    assert group_node["retrieval"]["command"] == ["assets", "groups", "get"]
    group_record = cli("entity", "get", group_node["reference"])["data"]["record"]
    assert group_record["id"] == group["id"] and group_record["active_asset_count"] == 1
