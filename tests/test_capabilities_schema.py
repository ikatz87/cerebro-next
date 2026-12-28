"""UX008 source CLI checks for disposable, normally initialized workspaces."""

import asyncio
from importlib.resources import files
import json
import sqlite3

import click
from cli_terminal import local_terminal
import pytest
from test_next_cli import invoke, success, workspace as workspace
from typer.main import get_command

from cerebro.application.definitions.record_host import RecordHost
from cerebro.core.access import invocation_scope
from cerebro.core.main_router import app
from cerebro.integrations import mcp_bindings, mcp_server
from cerebro.modules.names import public_name
from cerebro.modules.registration import get_module_registrations
from cerebro.mutation import _fingerprint


def result(root, *args):
    response = json.loads(success(root, *args, "--json"))
    assert response["status"] == "success"
    return response


def schema(root, name):
    response = result(root, "capabilities", "--module", name, "--schema")
    assert "permission" in response["verification"]
    entry, = response["modules"]
    return entry


def commands(entry):
    return {" ".join(item["command"][1:]): item for item in entry["commands"]}


def parameters(operation):
    return {item["name"]: item for item in operation["parameters"]}


def test_opt_in_and_compact_contract(workspace):
    assert "--schema" in success(workspace, "capabilities", "--help")
    compact = result(workspace, "capabilities", "--module", "notes")
    assert set(compact) == {"status", "workspace", "modules", "application_skill", "graph_skill"}
    entry, = compact["modules"]
    assert "commands" not in entry and entry["status"] == "available"
    create = entry["entities"]["note"]["operations"][0]
    assert create["parameters"] == [
        {"name": "--title", "required": True},
        {"name": "--content", "required": False},
        {"name": "--content-stdin", "required": False},
    ]
    assert result(workspace, "--details", "capabilities", "--module", "notes") == compact
    assert schema(workspace, "notes")["commands"] == []
    clock = schema(workspace, "calendar")
    assert not clock["available"] and set(commands(clock)) == {"now"}
    assert result(workspace, *commands(clock)["now"]["command"], "--timezone", "UTC")["data"]["timezone"] == "UTC"
    for args, expected in (
        (("--schema", "--json"), "invalid_arguments"),
        (("--module", "unknown", "--schema", "--json"), "unknown_module"),
    ):
        code, out, err = invoke(workspace, "capabilities", *args)
        assert code == 1 and not out and json.loads(err)["code"] == expected
    code, out, err = invoke(workspace, "capabilities", "--module", "notes", "--schema")
    assert code == 1 and not out and "--json" in err
    assert not list(workspace.iterdir())


def test_schema_tracks_public_parsers_without_opening_records(workspace, monkeypatch):
    result(workspace, "init", "--yes")
    result(workspace, "contacts", "create", "--name", "PrivateFixture")
    before = _fingerprint(workspace)

    def unexpected(*args, **kwargs):
        pytest.fail("Built-in discovery opened storage or ran an operation")

    monkeypatch.setattr(sqlite3, "connect", unexpected)
    monkeypatch.setattr(RecordHost, "discover_modules", unexpected)
    assert result(workspace, "capabilities", "--module", "contacts")["modules"][0]["status"] == "installed"
    root = get_command(app)

    def check_tree(command, path, published):
        if command.hidden:
            assert path not in published
            return
        if not isinstance(command, click.Group) or command.invoke_without_command:
            operation = published.pop(path)
            assert operation["usage"].startswith("cerebro " + " ".join(path))
            assert operation["json"] and "--json" in operation["output_options"]
            actual = parameters(operation)
            for param in command.params:
                if getattr(param, "hidden", False):
                    continue
                option = isinstance(param, click.Option)
                name = param.opts[0] if option else param.name
                if name in {"--json", "--details"}:
                    continue
                item = actual.pop(name)
                assert item["required"] == param.required and item["type"]
                assert item.get("positional", False) == (not option)
                if option:
                    assert item.get("aliases", []) == param.opts[1:]
                    assert item.get("secondary_options", []) == param.secondary_opts
                    assert item.get("flag", False) == param.is_flag
            assert not actual
        if isinstance(command, click.Group):
            for token, child in command.commands.items():
                check_tree(child, (*path, token), published)

    for owner in get_module_registrations():
        name = public_name(owner)
        entry = schema(workspace, name)
        assert entry["name"] == owner and entry["available"]
        assert "PrivateFixture" not in json.dumps(entry)
        published = {tuple(item["command"]): item for item in entry["commands"]}
        assert len(published) == len(entry["commands"])
        for reader in entry.get("retrieval", {}).values():
            operation = published[tuple(reader["command"])]
            if "request_option" in reader:
                assert reader["request_option"] in parameters(operation)
                assert reader["argument"] in operation["request_schema"]["required"]
            else:
                assert parameters(operation)[reader["argument"]]["positional"]
        check_tree(root.commands[name], (name,), published)
        assert not published
    assert _fingerprint(workspace) == before


def test_nested_commands_choices_and_requests(workspace):
    result(workspace, "init", "--yes")
    companies = schema(workspace, "companies")
    assert companies == schema(workspace, "organizations")
    assert commands(companies)["branch-get"]["command"] == ["organizations", "branch-get"]
    assert "records revisions get" in commands(schema(workspace, "projects"))
    assert {"statistics", "statistics compare"} <= commands(schema(workspace, "bills")).keys()
    tasks = commands(schema(workspace, "tasks"))
    assert parameters(tasks["create"])["--priority"]["choices"] == ["low", "normal", "high"]
    assert parameters(tasks["search"])["--query"]["required"]
    assert parameters(tasks["list"])["--status"]["choices"] == ["active", "finished", "all"]
    workflow = commands(schema(workspace, "workflows"))["plan-show"]
    assert set(workflow["request_schema"]["required"]) == {"representation_version", "id", "revision"}
    assert parameters(workflow)["--request"]["required_for_request"]
    assert "--request JSON" in workflow["usage"]
    with local_terminal("yes"):
        result(workspace, "modules", "disable", "forge")
    disabled = schema(workspace, "forge")
    assert not disabled["available"] and not disabled["commands"] and "retrieval" not in disabled
    remaining = commands(schema(workspace, "workflows"))
    assert "save" not in remaining and "plan-show" in remaining


def test_schema_uses_selected_workspace_and_does_not_offer_a_missing_guide(workspace, tmp_path, monkeypatch):
    result(workspace, "init", "--yes")
    empty = tmp_path / "empty"
    empty.mkdir(mode=0o700)
    other = result(workspace, "-d", str(empty), "capabilities", "--module", "notes", "--schema")
    assert other["workspace"] == {"registered": False, "directory": str(empty)}
    assert not other["modules"][0]["commands"] and not list(empty.iterdir())
    assert "skill" in commands(schema(workspace, "notes"))
    monkeypatch.setattr("cerebro.core.discovery.module_skill_present", lambda root, name: False)
    entry = schema(workspace, "notes")
    assert not entry["skill"]["available"] and "command" not in entry["skill"]
    assert "skill" not in commands(entry) and "get" in commands(entry)


def test_scoped_invocations_cannot_discover_owner_commands(workspace):
    result(workspace, "init", "--yes")
    before = _fingerprint(workspace)
    for modules in ({"notes"}, set(), None):
        with invocation_scope(modules, {"read"}):
            code, out, err = invoke(workspace, "capabilities", "--module", "contacts", "--schema", "--json")
        assert code == 1 and not out and json.loads(err)["code"] == "not_authorized"
        assert "--business-email" not in err and str(workspace) not in err
    assert _fingerprint(workspace) == before


def test_cli_schema_does_not_expand_mcp_discovery(workspace, tmp_path):
    from test_mcp_bindings import call, discover

    result(workspace, "init", "--yes")
    prefix = tmp_path / "synthetic-prefix"
    prefix.mkdir(mode=0o700)
    receipt = prefix / "next-installation.json"
    receipt.write_text(json.dumps({"prefix": str(prefix)}))
    receipt.chmod(0o600)
    binding = mcp_bindings.authorize(prefix, workspace, "fixture", ["notes"])
    reader = mcp_server.create_server(workspace, binding=binding, install_prefix=prefix)

    async def check():
        tools = await discover(reader)
        assert all(tool.annotations.read_only_hint for tool in tools)
        names = {tool.name for tool in tools}
        assert "cerebro_notes_get" in names
        assert names.isdisjoint({"cerebro_notes_create", "cerebro_contacts_get"})
        capabilities = (await call(reader, "cerebro_capabilities"))["data"]
        assert capabilities["available_authorized_modules"] == ["notes"]
        assert "commands" not in capabilities and capabilities["access_mode"] == "read_only"
        return {tool.name: tool.input_schema for tool in tools}, capabilities

    before = asyncio.run(check())
    grants = mcp_bindings.config_path().read_bytes()
    assert "update" in commands(schema(workspace, "contacts"))
    assert asyncio.run(check()) == before
    assert mcp_bindings.config_path().read_bytes() == grants


def test_contacts_and_notes_using_projected_calls(workspace):
    """Demonstrate CLI evidence. Deciding whether to write or resume belongs to the agent."""
    result(workspace, "init", "--yes")
    contacts = schema(workspace, "contacts")
    people = commands(contacts)
    create = parameters(people["create"])
    assert create["--name"]["required"] and not create["--business-email"]["required"]
    assert "--email" in create["--personal-email"]["aliases"]
    assert parameters(people["get"])["contact_id"]["min"] == 1
    assert parameters(people["search"])["--favorite"]["secondary_options"] == ["--no-favorite"]
    assert parameters(people["list"])["detail"]["choices"] == ["short", "standard", "full"]
    assert parameters(people["update"])["--clear-field"]["multiple"]

    def read(identifier):
        return result(workspace, *contacts["retrieval"]["contact"]["command"], str(identifier))["contact"]

    personal = "person@example.invalid"
    first, second = [
        result(workspace, *people["create"]["command"], "--name", "Ari", "--surname", surname,
               "--personal-email", email)["contact"]["id"]
        for surname, email in (("Example", personal), ("Sample", "second@example.invalid"))
    ]
    assert read(first)["personal_email"] == personal and read(second)["surname"] == "Sample"
    assert {row["id"] for row in result(workspace, *people["search"]["command"], "--first-name", "Ari")["contacts"]} == {
        first, second,
    }
    relation = [{"type": "colleague", "target_id": second}]
    result(workspace, *people["update"]["command"], str(first), "--relations", json.dumps(relation))
    assert read(first)["relations"] == relation
    assert read(second)["relations"] == [{"type": "colleague", "target_id": first}]
    assert not read(first).get("business_email")

    notes = schema(workspace, "notes")
    note_commands = commands(notes)
    assert "exactly one" in note_commands["create"]["prerequisites"][0]
    assert parameters(note_commands["create"])["--content-stdin"]["flag"]
    assert parameters(note_commands["get"])["--view"]["choices"] == ["short", "standard", "full"]
    literal = "  `sample`\n$(date) — Čć\n"
    note = result(workspace, *note_commands["create"]["command"], "--title", "Fixture", "--content", literal)["data"]
    saved = result(workspace, *notes["retrieval"]["note"]["command"], note["id"], "--view", "full")["data"]
    assert saved["content"] == literal and saved["title"] == "Fixture"

    business = "work@example.invalid"
    result(workspace, *people["update"]["command"], str(first), "--business-email", business)
    changed = read(first)
    assert changed["business_email"] == business and changed["personal_email"] == personal
    assert changed["relations"] == relation and not read(second).get("business_email")
    assert len(result(workspace, "contacts", "list")["contacts"]) == 2
    assert [row["id"] for row in result(workspace, "notes", "list")["data"]["items"]] == [note["id"]]


def test_delivered_guidance_and_editable_seeds(workspace):
    guide = success(workspace, "skill")
    assert guide == files("cerebro").joinpath("skills", "application.md").read_text(encoding="utf-8")
    assert result(workspace, "skill")["data"]["text"] == guide
    for phrase in ("Request Completion Protocol", "numbered plan", "final-only", "already satisfied",
                   "waiting", "blocked", "cancelled", "context-only", "Read back every write",
                   "only outstanding items", "case records", "cerebro user setup", "Learning drafts",
                   "cerebro capabilities --module MODULE --schema --json"):
        assert phrase in guide
    assert "Run `cerebro skill`" not in guide
    graph = success(workspace, "graph", "skill")
    assert "relations get RELATIONSHIP_UID" in graph and "both" in graph and "direction" in graph
    result(workspace, "init", "--yes")
    catalog = files("cerebro.modules").joinpath("catalog")
    for owner in get_module_registrations():
        source = "skillInit.md" if owner == "contacts" else "SKILL.md"
        expected = catalog.joinpath(owner, source).read_text(encoding="utf-8")
        actual = success(workspace, public_name(owner), "skill")
        assert actual.strip() == expected.strip(), owner
    contacts = success(workspace, "contacts", "skill")
    assert "--business-email" in contacts and "--personal-email" in contacts
    assert "birthplace" in contacts and "colleague" in contacts and "contacts:person:" not in contacts
    notes = success(workspace, "notes", "skill")
    assert "literal" in notes and "--view full" in notes
