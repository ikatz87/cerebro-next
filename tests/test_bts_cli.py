"""Exercise public routing and discovery without installing Cerebro."""

import asyncio
from contextlib import closing, contextmanager, nullcontext
import json
import sqlite3
import sys

from click.testing import CliRunner
from mcp.types import CallToolRequestParams
import pytest

from cerebro import mutation, next_cli
from cerebro.modules.calendar import service as calendar, storage as calendar_storage
from cerebro.modules.names import public_name
from cerebro.modules.notes import queries, service as notes, storage as notes_storage
from cerebro.modules.registration import get_module_registrations


@pytest.fixture(autouse=True)
def isolated_workspace(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)


@pytest.fixture
def domain_databases(tmp_path, monkeypatch):
    # Use real schema, validation, commands and transactions. Replace the
    # installed workspace, recovery and Graph boundaries in this fixture.
    monkeypatch.setattr(mutation, "mutation_scope", lambda root: nullcontext())
    for service, storage in ((calendar, calendar_storage), (notes, notes_storage)):
        path = tmp_path / storage.FILENAME
        with closing(sqlite3.connect(path)) as db, db:
            for statement in storage.SCHEMA.values():
                db.execute(statement)

        def database_for(path):
            @contextmanager
            def database(root, write=False):
                assert root == tmp_path
                db = sqlite3.connect(path)
                db.row_factory = sqlite3.Row
                try:
                    with db:
                        yield db
                finally:
                    db.close()
            return database

        database = database_for(path)
        monkeypatch.setattr(service, "database", database)
        monkeypatch.setattr(service, "workspace", nullcontext)
    monkeypatch.setattr(calendar, "graph_available", lambda root: False)
    monkeypatch.setattr(notes, "graph_available", lambda root: True)
    class Graph:
        def __init__(self, root):
            assert root == tmp_path

        def sync(self, name):
            assert name == "notes"

    monkeypatch.setattr(notes, "Graph", Graph)
    monkeypatch.setattr(queries, "database", notes.database)


def invoke(*args, stdin=""):
    with CliRunner().isolation(input=stdin) as (stdout, stderr, _):
        with pytest.raises(SystemExit) as result:
            next_cli.main(None, list(args))
        sys.stdout.flush()
        sys.stderr.flush()
        return result.value.code, stdout.getvalue().decode(), stderr.getvalue().decode()


def data(*args, stdin=""):
    code, output, errors = invoke(*args, "--json", stdin=stdin)
    assert code == 0, (args, output, errors)
    return json.loads(output)


def create_catalog(module, entity):
    operations = data("capabilities", "--module", module)["modules"][0]["entities"][entity]["operations"]
    return next(operation for operation in operations if operation["command"] == [module, "create"])


def test_calendar_instant_discovery(domain_databases):
    event = data("calendar", "create", "--title", "Instant", "--start-at", "2026-12-14T10:00:00Z")["data"]
    full = data("calendar", "get", event["id"], "--view", "full")["data"]
    assert full["id"] == event["id"]
    assert full["end_at"] is None
    assert "optional" in create_catalog("calendar", "event")["prerequisites"][0]


def test_notes_literal_content_discovery(domain_databases):
    for selectors in ((), ("--content", ""), ("--content", " \t"), ("--content-stdin",),
                      ("--content", "x", "--content-stdin")):
        code, stdout, stderr = invoke("notes", "create", "--title", "Example", *selectors, "--json")
        assert code == 1 and not stdout
        error = json.loads(stderr.splitlines()[-1])
        assert error["code"] == "invalid_arguments"
    assert data("notes", "list")["data"]["items"] == []
    literal = "  čuvaj $(literal)\r\n\t\n"
    for selectors in (("--content", literal), ("--content-stdin",)):
        note = data("notes", "create", "--title", "Example", *selectors, stdin=literal)["data"]
        assert data("notes", "get", note["id"], "--view", "full")["data"]["content"] == literal
    catalog = create_catalog("notes", "note")
    assert catalog["prerequisites"] == ["Supply exactly one of --content or --content-stdin with non-empty, non-whitespace-only content."]
    assert {p["name"]: p["required"] for p in catalog["parameters"]} == {
        "--title": True, "--content": False, "--content-stdin": False,
    }


def test_alias_recovery_uses_canonical_path(domain_databases, tmp_path):
    event = data("calendar", "create", "--title", "Instant", "--start-at", "2026-12-14T10:00:00Z")["data"]
    args = ("calendar", "get", event["id"])
    assert data("modules", "-d", str(tmp_path), *args) == data("-d", str(tmp_path), *args)
    missing = ("calendar", "get", "41cdf3ae-48e9-44ae-96b4-e9d5c6b1de57", "--json")
    assert invoke("modules", *missing) == invoke(*missing)
    invalid = ("calendar", "create", "--unknown", "--json")
    assert invoke("modules", *invalid) == invoke(*invalid)
    assert json.loads(invoke(*invalid)[2])["recovery"]["command"] == ["calendar", "create", "--help"]


def test_public_help():
    root = invoke("--help")[1]
    modules = invoke("modules", "--help")[1]
    for owner in get_module_registrations():
        module = public_name(owner)
        assert f"│ {module} " in root
        assert f"│ {module} " not in modules
    assert "│ organizations " in root
    assert "│ companies " not in root
    assert "│ companies " not in modules
    public = invoke("organizations", "search", "--help")
    alias = invoke("companies", "search", "--help")
    assert public[0] == alias[0] == 0
    assert "--name" in public[1] and "--name" in alias[1]
    assert "│ tools " not in root
    assert invoke("modules", "calendar", "get", "--help")[0] == 0


@pytest.mark.parametrize("selector", ["-d", "--directory"])
def test_alias_preserves_selectors_and_literal_values(domain_databases, tmp_path, selector):
    note = data("modules", selector, str(tmp_path), "notes", "create",
                "--title", "--workspace", "--content", "--directory")["data"]
    args = ("notes", "get", note["id"])
    expected = data(selector, str(tmp_path), *args)
    assert data("modules", selector, str(tmp_path), *args) == expected
    assert data("modules", "notes", selector, str(tmp_path), "get", note["id"]) == expected
    assert expected["data"]["content"] == "--directory"
    assert expected["data"]["title"] == "--workspace"
    for prefix in (("--workspace", "unknown"), ("-d", str(tmp_path.parent))):
        alias = invoke(*prefix, "modules", selector, str(tmp_path), *args, "--json")
        canonical = invoke(*prefix, "notes", selector, str(tmp_path), "get", note["id"], "--json")
        assert alias == canonical
        assert alias[0] == 1
        assert json.loads(alias[2])["code"] == "workspace_selector_conflict"


def test_alias_preserves_module_gate(tmp_path):
    from cerebro.core import modules, profiles

    registration = profiles.register_profile(tmp_path)
    with modules._storage(tmp_path, create=True) as (root, profile, directory):
        assert profile["profile_id"] == registration["profile_id"]
        modules._marker(directory, "notes", root, profile, create=True, suffix="inactive")
    assert not (tmp_path / ".cerebro/notes").exists()
    args = ("notes", "list", "--json")
    canonical = invoke(*args)
    assert canonical[0] == 1 and json.loads(canonical[2])["code"] == "module_disabled"
    assert invoke("modules", *args) == canonical
    assert not (tmp_path / ".cerebro/notes").exists()


@pytest.mark.parametrize(
    ("action", "options"),
    [
        ("doctor", ("--directory", ".", "--trust-project")),
        ("install", ("hermes", "--profile", "default", "--groups", "all", "--allow-write", "-y")),
        ("list", ()),
        ("status", ("--profile", "default")),
        ("uninstall", ("--directory", ".")),
        ("update", ("--directory", ".", "--read-only", "--yes")),
    ],
)
def test_retired_tools_cannot_change_state(tmp_path, monkeypatch, action, options):
    from cerebro import tool_manager
    from cerebro.integrations import mcp_server

    def unexpected(*args, **kwargs):
        pytest.fail("Retired command touched the integration")

    for name in ("destination", "inspect", "install", "uninstall", "catalog", "hermes"):
        monkeypatch.setattr(tool_manager, name, unexpected)
    monkeypatch.setattr(mcp_server, "serve", unexpected)
    old = tmp_path / ".hermes" / "plugins"
    old.mkdir(parents=True)
    for name in ("binding.json", "plugin.yaml", "receipt.json"):
        (old / name).write_text(f"Preserve {name}", encoding="utf-8")
    before = {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}
    for json_flag in ((), ("--json",)):
        code, output, errors = invoke("tools", action, *options, *json_flag)
        assert code == 1 and output == ""
        payload = json.loads(errors)
        assert payload["code"] == "native_tools_retired"
        assert payload["recovery"]["command"] == ["mcp", "--help"]
    after = {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}
    assert before == after


def test_retired_tools_help_explains_mcp():
    code, output, errors = invoke("tools", "--help")
    assert code == 0 and not errors
    assert "retired" in output and "cerebro mcp --help" in output
    assert all(word not in output for word in ("uninstall", "doctor", "--allow-write"))


def test_production_mcp_preserves_read_only_binding(domain_databases, tmp_path, monkeypatch):
    from cerebro.core.profiles import register_profile
    from cerebro.integrations import mcp_bindings, mcp_server
    from cerebro.native_tools import NativeToolEngine

    assert all("inbox" not in tool.name for tool in NativeToolEngine(tmp_path).list_tools())

    # The modeled installation receipt supplies an identity only. No program or
    # modules are installed. The actual grant store and MCP registry remain active.
    with mutation.recovery_internal():
        register_profile(tmp_path)
    prefix = tmp_path / "prefix"
    prefix.mkdir(mode=0o700)
    receipt = prefix / "next-installation.json"
    receipt.write_text(json.dumps({"prefix": str(prefix)}), encoding="utf-8")
    receipt.chmod(0o600)
    monkeypatch.setattr(mcp_bindings, "available_modules", lambda root: {"notes", "calendar"})
    note = data("notes", "create", "--title", "Example", "--content", "Shared text")["data"]
    binding = mcp_bindings.authorize(prefix, tmp_path, "fixture", ["notes"])
    snapshot = mcp_bindings.config_path().read_bytes()

    instance = mcp_server.create_server(tmp_path, binding=binding, install_prefix=prefix)
    with pytest.raises(ValueError, match="write access exceeds"):
        mcp_server.create_server(tmp_path, binding=binding, install_prefix=prefix, allow_write=True)
    with pytest.raises(ValueError, match="modules exceed"):
        mcp_server.create_server(tmp_path, binding=binding, install_prefix=prefix, modules=["calendar"])

    async def inline(callback, *args, **kwargs):
        return callback(*args)

    # Exercise the SDK handlers and actual grants independently of the worker
    # scheduler. Existing adapter tests separately cover protocol behavior.
    monkeypatch.setattr("anyio.to_thread.run_sync", inline)

    async def check():
        listing = await instance.get_request_handler("tools/list").handler(None, None)
        tool_names = {tool.name for tool in listing.tools}
        assert "cerebro_notes_get" in tool_names
        assert {"cerebro_calendar_now", "cerebro_notes_create"}.isdisjoint(tool_names)
        call = instance.get_request_handler("tools/call").handler
        for name, arguments, expected in (
            ("cerebro_notes_get", {"note_id": note["id"]}, "ok"),
            ("cerebro_calendar_now", {}, "module_not_authorized"),
            ("cerebro_notes_create", {"title": "Denied", "content": "Denied"}, "not_authorized"),
        ):
            result = await call(None, CallToolRequestParams(name=name, arguments=arguments))
            payload = result.structured_content
            if expected == "ok":
                assert payload["status"] == "ok"
                assert payload["data"]["content"] == "Shared text"
                assert payload["data"]["entity_ref"] == f"notes:note:{note['id']}"
            else:
                assert payload["error"]["code"] == expected

    assert invoke("tools", "update", "--allow-write", "--yes")[0] == 1
    asyncio.run(check())
    assert mcp_bindings.config_path().read_bytes() == snapshot
    assert [item["id"] for item in data("notes", "list")["data"]["items"]] == [note["id"]]
