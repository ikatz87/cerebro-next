"""Public discovery and navigation from an ordinary unregistered directory."""

from contextlib import closing
from importlib.resources import files
import json
import sqlite3

from typer.testing import CliRunner

from cerebro.core.main_router import app
from cerebro.module_sdk import Graph, ModuleError
from cerebro.modules.registration import get_module_registrations
from test_projects import DATABASE, cli as cli
from test_project_records import create


def test_public_discovery_and_primary_operations(cli, tmp_path):
    runner = CliRunner()
    help_result = runner.invoke(app, ["--help"])
    assert help_result.exit_code == 0
    assert "skill" in help_result.stdout and "capabilities" in help_result.stdout
    for args, skill in ((["skill"], "application"), (["graph", "skill"], "graph")):
        result = runner.invoke(app, args)
        assert result.exit_code == 0
        assert result.stdout == files("cerebro").joinpath("skills", f"{skill}.md").read_text()
    catalog = cli("capabilities")
    assert catalog["workspace"] == {"directory": str(tmp_path), "registered": False}
    assert {item["name"] for item in catalog["modules"]} == set(get_module_registrations())
    for module in catalog["modules"]:
        assert module["status"] == "available" and not module["skill"]["available"]
        details, = cli(*module["details_command"])["modules"]
        assert set(module["entity_types"]) == set(details["entities"])
        for kind, metadata in details["entities"].items():
            if kind not in module["graph_entity_types"]:
                continue
            spec = metadata["retrieval"]
            operation = next(item for item in metadata["operations"] if item["command"] == spec["command"])
            assert operation["parameters"] == [{"name": spec["argument"], "required": True, "positional": True}]
    assert not list(tmp_path.iterdir())


def test_installed_project_discovery(cli, tmp_path):
    cli("init", "--yes")
    projects, = cli("capabilities", "--module", "projects")["modules"]
    assert projects["status"] == "installed" and projects["skill"]["available"]
    skill = tmp_path / ".cerebro/projects/skills/skill.md"
    skill.chmod(0o200)
    assert not cli("capabilities", "--module", "projects")["modules"][0]["skill"]["available"]
    skill.unlink()
    assert not cli("capabilities", "--module", "projects")["modules"][0]["skill"]["available"]


def follow_hint(cli, node, key="data"):
    hint = node["retrieval"]
    values = [str(argument["value"]) for argument in hint["arguments"]]
    return cli(*hint["command"], *values, *hint.get("flags", []))[key]


def test_entity_first_navigation_and_lifecycle(cli):
    for module in ("projects", "tasks", "contacts", "learning", "assets", "links", "bills", "shopping"):
        cli("modules", "install", module, "--yes")
    project = cli("projects", "create", "--name", "Router upgrade")["data"]
    task = cli("tasks", "create", "--title", "Router check", "--status", "finished")["data"]
    contact = cli("contacts", "create", "--name", "Example")["contact"]
    concept = cli("learning", "concepts", "create", "--name", "Network routing")["data"]
    cli("assets", "types", "create", "Router")
    asset = cli("assets", "create", "--name", "Test router", "--type", "Router")["data"]
    link = cli("links", "create", "--title", "Reference", "--url", "https://example.org")["data"]
    bill = cli("bills", "create", "--name", "Čitač")["data"]
    assert cli("bills", "search", "--name", "ČITA")["data"]["items"][0]["id"] == bill["id"]
    assert cli("tasks", "search", "--query", "router")["data"]["items"] == []
    assert cli("tasks", "find", "--query", "router", "--status", "finished")["data"]["items"][0]["id"] == task["id"]
    project_ref = f"projects:project:{project['id']}"
    for kind, record, relation in (
        ("tasks:task", task, "PART_OF"), ("contacts:contact", contact, "RELATED_TO"),
        ("learning:concept", concept, "RELATED_TO"), ("assets:asset", asset, "USES"), ("links:link", link, "RELATED_TO"),
    ):
        ref = f"{kind}:{record['id']}"
        source, target = (project_ref, ref) if relation == "USES" else (ref, project_ref)
        cli("graph", "relate", "create", "--from", source, "--to", target, "--type", relation)

    unsupported = cli("graph", "nodes", "resolve", f"bills:bill:{bill['id']}",
                      error="graph_module_unavailable", graph=True)
    assert "No Graph entity resolver" in unsupported["error"]["message"]
    task_context = cli("graph", "context", "--node", f"tasks:task:{task['id']}")["data"]
    assert task_context["root"]["status"] == "active"
    assert task_context["root"]["retrieval"]["arguments"][0]["value"] == task["id"]
    assert {node["module_key"] for node in task_context["nodes"]} == {"projects", "tasks"}

    ctx = cli("graph", "context", "--node", project_ref)["data"]
    assert ctx["root"]["reference"] == project_ref and len(ctx["relationships"]) == 5
    by_module = {node["module_key"]: node for node in ctx["nodes"]}
    for module, record in (("projects", project), ("contacts", contact), ("learning", concept),
                           ("tasks", task), ("assets", asset), ("links", link)):
        node = by_module[module]
        lookup = cli("graph", "nodes", "get", node["node_uid"])["data"]
        assert lookup["retrieval"] == node["retrieval"]
        assert node["local_id"] == record["id"]
        assert node["node_uid"] != node["local_id"]
        found = follow_hint(cli, node, "contact" if module == "contacts" else "data")
        assert found["id"] == record["id"]
    assert by_module["learning"]["entity_uid"] != concept["id"]
    assert by_module["learning"]["retrieval"]["command"] == ["learning", "concepts", "show"]
    assert by_module["contacts"]["entity_uid"] != contact["id"]
    assert cli("learning", "concepts", "get", concept["id"])["data"] == concept
    wrong = cli("contacts", "get", by_module["contacts"]["node_uid"], error="invalid_arguments")
    assert wrong["expected"]["type"] == "positive_integer"
    wrong = cli("learning", "concepts", "show", by_module["learning"]["node_uid"], error="invalid_concept_id")
    assert wrong["recovery"]["command"] == ["learning", "concepts", "show", "--help"]

    cli("projects", "delete", project["id"], "--yes")
    cli("graph", "context", "--node", project_ref, error="inactive_graph_node", graph=True)
    history = cli("graph", "context", "--node", project_ref, "--include-inactive")["data"]
    assert history["root"]["retrieval"]["flags"] == ["--include-deleted"]
    assert follow_hint(cli, history["root"])["deleted_at"]
    assert all(not edge["usable"] for edge in history["relationships"])
    cli("projects", "restore", project["id"])
    restored = cli("graph", "context", "--node", project_ref)["data"]
    assert restored["root"]["node_uid"] == ctx["root"]["node_uid"]
    assert restored["relationships"] == ctx["relationships"]

    shopping_list = cli("shopping", "create", "--name", "Parts")["data"]
    item = cli("shopping", "add", "--list", shopping_list["id"], "--name", "Cable")["data"]
    item_node = cli("graph", "nodes", "resolve", f"shopping:item:{item['id']}")["data"]
    assert follow_hint(cli, item_node)["id"] == item["id"]
    list_node = cli("graph", "nodes", "resolve", f"shopping:list:{shopping_list['id']}")["data"]
    assert follow_hint(cli, list_node)["id"] == shopping_list["id"]
    cli("shopping", "delete", shopping_list["id"], "--yes")
    retained = cli("graph", "nodes", "get", item_node["node_uid"])["data"]
    assert follow_hint(cli, retained)["list_deleted_at"]


def test_project_upgrade_and_pending_recovery(cli, tmp_path, monkeypatch):
    cli("modules", "install", "projects", "--yes")
    project = cli("projects", "create", "--name", "Preserved")["data"]
    identifier = project["id"]
    record = create(lambda *args: cli("projects", "records", *args), identifier)
    history = cli("projects", "records", "history", record["id"])["data"]
    graph_path = tmp_path / ".cerebro/graph.sqlite3"
    graph_path.rename(graph_path.with_suffix(".saved"))
    database = tmp_path / DATABASE
    with closing(sqlite3.connect(database)) as db, db:
        db.execute("DROP TRIGGER projects_graph_insert")
        db.execute("DROP TRIGGER projects_graph_update")
        db.execute("DROP TABLE graph_outbox")
        db.execute("PRAGMA user_version=3")

    snapshot = database.read_bytes()
    ref = f"projects:project:{identifier}"
    assert cli("projects", "get", identifier)["data"] == project
    assert cli("projects", "records", "history", record["id"])["data"] == history
    assert database.read_bytes() == snapshot
    error = cli("graph", "nodes", "resolve", ref, error="graph_sync_required", graph=True)["error"]
    assert error["recovery"]["command"] == ["modules", "install", "projects"]
    cli(*error["recovery"]["command"])
    original = cli("graph", "nodes", "resolve", ref)["data"]
    assert follow_hint(cli, original) == project

    with monkeypatch.context() as patch:
        def fail_sync(*_):
            raise ModuleError("Simulated interruption.", "graph_error")

        patch.setattr(Graph, "sync", fail_sync)
        error = cli("projects", "delete", identifier, "--yes", error="graph_sync_pending")
        assert error["committed"] and error["id"] == identifier
    retained = cli("graph", "context", "--node", original["node_uid"], "--include-inactive")["data"]["root"]
    assert retained["status"] == "soft_deleted" and follow_hint(cli, retained)["deleted_at"]
    cli("graph", "sync")
    cli("projects", "restore", identifier)
    assert cli("graph", "nodes", "resolve", ref)["data"]["node_uid"] == original["node_uid"]
    assert cli("projects", "records", "history", record["id"])["data"] == history


def test_argument_and_initialization_recovery(cli, tmp_path, monkeypatch):
    error = cli("tasks", "search", "router", error="invalid_arguments")
    assert error["expected"]["name"] == "query"
    assert error["recovery"]["command"] == ["tasks", "search", "--help"]
    error = cli("tasks", "list", "--json", error="invalid_arguments")
    assert error["recovery"]["command"] == ["tasks", "list", "--help"]
    error = cli("tasks", "list", error="workspace_not_registered")
    assert error["recovery"]["command"] == ["capabilities"]
    child = tmp_path / "foreign-skills"
    child.mkdir()
    legacy = tmp_path / "skills"
    legacy.symlink_to(child, target_is_directory=True)
    cli("modules", "install", "assets", error="confirmation_required")
    assert not (tmp_path / ".cerebro").exists()
    with monkeypatch.context() as patch:
        patch.setenv("HERMES_SKILLS_DIR", str(legacy))
        error = cli("modules", "install", "assets", "--yes", error="invalid_skills_path")
        assert "HERMES_SKILLS_DIR" in error["recovery"]["hint"]
        assert not (tmp_path / ".cerebro").exists()
    cli("modules", "install", "assets", "--yes", error="recovery_initialization_failed")
    assert legacy.is_symlink() and not list(child.iterdir())
    assert not (tmp_path / ".cerebro").exists()
    # The capture boundary also rejects unselected symlinks in the workspace.
    legacy.unlink()
    cli("modules", "install", "assets", "--yes")
    error = cli("assets", "create", "--name", "Toy", "--type", "Missing", error="asset_type_not_found")
    assert error["recovery"]["command"] == ["assets", "types", "list"]
    error = CliRunner().invoke(app, ["--bogus"])
    assert error.exit_code == 2 and json.loads(error.stderr)["code"] == "invalid_arguments"
