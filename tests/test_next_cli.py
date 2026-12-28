"""Exercise Next routing against the real catalog, domain services and native bridge."""

import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

from click.testing import CliRunner
import pytest
from cli_terminal import local_terminal
from rich.cells import cell_len
from typer.main import get_command

from cerebro import next_cli
from cerebro.core.main_router import app
from cerebro.core.modules import install_new_workspace_module
from cerebro.native_tools import NativeToolEngine
from scripts import next_install


MODULES = {
    "contacts", "companies", "bills", "calendar", "tasks", "shopping",
    "assets", "projects", "learning", "notes", "links", "timeline", "places", "forge", "workflows",
}


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    root = tmp_path / "managed"
    root.mkdir(mode=0o700)
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    monkeypatch.chdir(root)
    return root


def invoke(workspace, *arguments, stdin=""):
    return run_command(lambda: next_cli.main(workspace, list(arguments)), stdin)


def run_command(command, stdin=""):
    runner = CliRunner()
    with runner.isolation(input=stdin) as (stdout, stderr, _):
        with pytest.raises(SystemExit) as exit_info:
            command()
        sys.stdout.flush()
        sys.stderr.flush()
        return exit_info.value.code, stdout.getvalue().decode(), stderr.getvalue().decode()


def success(workspace, *arguments, stdin=""):
    code, stdout, stderr = invoke(workspace, *arguments, stdin=stdin)
    assert code == 0, (arguments, stdout, stderr)
    return stdout


def test_public_mcp_help_lists_administration(workspace):
    code, stdout, stderr = invoke(workspace, "mcp", "--help")
    assert code == 0 and stdout == ""
    assert "usage: cerebro mcp" in stderr
    assert all(command in stderr for command in ("binding", "config", "install", "update", "status", "uninstall"))


def test_next_dispatches_frozen_application_commands(workspace, monkeypatch):
    baseline = get_command(app)
    assert MODULES <= baseline.commands.keys()
    original = next_cli.get_command

    def capture(app):
        group = original(app)
        captured.append(group)
        return group

    captured = []
    monkeypatch.setattr(next_cli, "get_command", capture)
    assert "manage bindings" in success(workspace, "--help")
    assert captured[0].commands.keys() == (
        baseline.commands.keys() - {"service", "ps", "uninstall"} | {"workspace", "tools", "mcp"}
    )
    for name in MODULES | {"graph", "modules", "entity", "search"}:
        assert "Usage: cerebro " + name in success(workspace, name, "--help")

    unregistered = json.loads(success(workspace, "modules", "list", "--json"))
    assert {entry["name"] for entry in unregistered["modules"]} == MODULES
    assert not list(workspace.iterdir())
    code, _, stderr = invoke(workspace, "modules", "install", "contacts")
    assert code != 0 and "builtin_module" in stderr
    assert not list(workspace.iterdir())
    success(workspace, "init", "-y")
    installed = json.loads(success(workspace, "modules", "list", "--json"))
    assert {entry["name"] for entry in installed["modules"] if entry["status"] == "installed"} == MODULES
    capabilities = json.loads(success(workspace, "capabilities", "--json"))
    assert capabilities["workspace"]["directory"] == str(workspace)
    assert json.loads(success(workspace, "graph", "check", "--json"))["status"] == "success"


def test_managed_workspace_selection_and_legacy_destination(workspace, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    legacy = tmp_path / "legacy"
    legacy.mkdir(mode=0o700)
    install_new_workspace_module(legacy, "notes")
    before = {path: path.read_bytes() for path in legacy.rglob("*") if path.is_file()}
    monkeypatch.chdir(legacy)

    assert success(workspace, "workspace").strip() == str(legacy)
    assert "backup" in success(workspace, "workspace", "--help")
    for args in (
        ("modules", "-d", str(legacy), "list"),
        ("notes", "--directory", str(legacy), "list"),
        ("graph", "-d", str(legacy), "status"),
    ):
        success(workspace, *args)
    assert success(workspace, "-d", str(legacy), "workspace").strip() == str(legacy)
    assert not list(workspace.iterdir())
    assert {path: path.read_bytes() for path in legacy.rglob("*") if path.is_file()} == before

    monkeypatch.chdir(workspace)
    with local_terminal():
        success(workspace, "init")
    monkeypatch.chdir(tmp_path)
    assert success(workspace, "workspace").strip() == str(tmp_path)
    assert invoke(workspace, "notes", "list")[0] != 0
    selected = ("-d", str(workspace))
    assert json.loads(success(workspace, *selected, "notes", "list", "--json"))["data"]["items"] == []
    output = tmp_path / "workspace-backup"
    assert json.loads(success(workspace, *selected, "workspace", "backup", "--output", str(output), "--offline", "--json"))[
        "workspace"
    ] == str(workspace)
    restored = success(workspace, *selected, "workspace", "restore", "--backup", str(output), "--replace", "--offline", "--json")
    assert json.loads(restored)["workspace"] == str(workspace)
    assert {path: path.read_bytes() for path in legacy.rglob("*") if path.is_file()} == before


def test_native_bridge_and_cli_share_notes_and_graph(workspace, monkeypatch, capsys):
    success(workspace, "init", "--yes")
    prefix = workspace.parent / "prefix"
    monkeypatch.setattr(next_install, "_validate_prefix", lambda _, **kwargs: workspace)
    native = NativeToolEngine(workspace)
    names = [tool.name for tool in native.list_tools(group="notes")]

    def bridge(request):
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(request)))
        next_install._launch(prefix, ["hermes-notes"])
        return json.loads(capsys.readouterr().out)

    schemas = bridge({"action": "describe", "names": names})

    def execute(operation, **arguments):
        name = "cerebro_notes_" + operation
        return bridge({
            "action": "execute", "name": name, "revision": schemas[name]["revision"],
            "effects": ["read", "write"], "arguments": arguments,
        })["data"]

    created = execute("create", title="Native note", content="native-to-CLI")
    note_id = created["id"]
    listing = json.loads(success(workspace, "notes", "list", "--json"))["data"]["items"]
    assert [item["id"] for item in listing] == [note_id]
    reference = f"notes:note:{note_id}"
    entity = json.loads(success(workspace, "entity", "get", reference, "--json"))
    assert entity["data"]["reference"] == reference
    hits = json.loads(success(workspace, "search", "--query", "native-to-CLI", "--json"))
    assert hits["data"]["items"][0]["reference"] == reference
    node = json.loads(success(workspace, "graph", "nodes", "resolve", reference, "--json"))["data"]["node_uid"]
    success(workspace, "notes", "update", note_id, "--content", "CLI-to-native")
    assert execute("get", note_id=note_id)["content"] == "CLI-to-native"
    second = json.loads(success(workspace, "notes", "create", "--title", "CLI note", "--content", "Second", "--json"))
    assert execute("get", note_id=second["data"]["id"])["content"] == "Second"
    success(workspace, "graph", "sync")
    assert json.loads(success(workspace, "graph", "nodes", "resolve", reference, "--json"))["data"]["node_uid"] == node
    assert json.loads(success(workspace, "graph", "check", "--json"))["status"] == "success"


def test_launcher_restores_missing_managed_workspace(tmp_path, monkeypatch):
    prefix = tmp_path / "prefix"
    workspace = prefix / "workspace"
    monkeypatch.setattr(next_install, "_validate_ancestors", lambda path, *, create_missing=False: None)
    next_install._init(prefix, workspace)
    monkeypatch.chdir(workspace)
    install_new_workspace_module(workspace, "notes")
    output = tmp_path / "backup"
    human = success(workspace, "workspace", "backup", "--output", str(output), "--offline")
    assert "Backup:" in human and not human.lstrip().startswith("{")
    monkeypatch.chdir(tmp_path)
    workspace.rename(tmp_path / "original")
    args = ["--json", "-d", str(workspace), "workspace", "restore", "--backup", str(output), "--offline"]
    code, stdout, stderr = run_command(lambda: next_install._launch(prefix, args))
    assert code == 0, stderr
    assert json.loads(stdout)["workspace"] == str(workspace)
    monkeypatch.chdir(workspace)
    assert json.loads(success(workspace, "notes", "list", "--json"))["data"]["items"] == []


def legacy(workspace, monkeypatch, *arguments):
    monkeypatch.chdir(workspace)
    return CliRunner().invoke(get_command(app), list(arguments), prog_name="cerebro")


def assert_json_parity(workspace, monkeypatch, *arguments, legacy_options=()):
    expected = legacy(workspace, monkeypatch, *arguments, *legacy_options)
    code, stdout, stderr = invoke(workspace, *arguments, "--json")
    assert code == expected.exit_code, (arguments, stdout, stderr)
    for actual, original in ((stdout, expected.stdout), (stderr, expected.stderr)):
        assert "\x1b" not in actual
        if original:
            assert json.loads(actual) == json.loads(original)
        else:
            assert actual == ""
    return code, stdout, stderr


@pytest.mark.parametrize(("module", "subgroup", "create_options"), [
    ("contacts", (), ("--name", "Žar")),
    ("companies", (), ("--name", "Žar")),
    ("bills", (), ("--name", "Žar")),
    ("calendar", (), ("--title", "Žar", "--all-day", "--start-date", "2026-12-01",
                      "--end-date", "2026-12-02")),
    ("tasks", (), ("--title", "Žar")),
    ("shopping", (), ("--name", "Žar")),
    ("assets", (), ("--name", "Žar", "--type", "Device")),
    ("projects", (), ("--name", "Žar")),
    ("places", (), ("--name", "Žar")),
    ("timeline", (), ("Žar",)),
    ("learning", ("concepts",), ("--name", "Žar")),
    ("notes", (), ("--title", "Žar", "--content", "First line\nSecond line")),
    ("links", (), ("--title", "Žar", "--url", "https://example.org")),
])
def test_module_lists_have_human_output_and_frozen_json(workspace, monkeypatch, module, subgroup, create_options):
    monkeypatch.setenv("COLUMNS", "120")
    success(workspace, "init", "-y")
    listing = (module, *subgroup, "list")
    empty = success(workspace, *listing)
    assert "No results." in empty
    if module == "assets":
        success(workspace, "assets", "types", "create", "Device")
    created = json.loads(success(workspace, module, *subgroup, "create", *create_options, "--json"))
    entity_id = str((created.get("contact") or created["data"])["id"])

    frozen = assert_json_parity(workspace, monkeypatch, *listing)
    assert invoke(workspace, "--details", *listing, "--json") == frozen
    payload = json.loads(frozen[1])
    rows = payload["contacts"] if module == "contacts" else payload["data"]["items"]
    assert [str(row["id"]) for row in rows] == [entity_id]
    human = success(workspace, *listing)
    detailed = success(workspace, *listing, "--details")
    assert not human.lstrip().startswith("{")
    assert "\x1b" not in human + detailed
    assert "Žar" in human and "Žar" in detailed and entity_id in detailed
    if module == "contacts":
        assert [line.split() for line in human.splitlines()[-2:]] == [
            ["ID", "Name", "Surname"], [entity_id, "Žar", "—"],
        ]
        assert f"ID: {entity_id}" in detailed
    else:
        assert entity_id not in human
        assert len("".join(human.split())) < len("".join(detailed.split()))


def test_contacts_list_short_table_and_explicit_levels(workspace, monkeypatch):
    from cerebro.core import main_router

    monkeypatch.setenv("COLUMNS", "80")
    success(workspace, "init", "--yes")
    reads = []
    original = main_router.list_contacts

    def counted(root):
        reads.append(root)
        return original(root)

    monkeypatch.setattr(main_router, "list_contacts", counted)

    def listing(*flags):
        reads.clear()
        result = success(None, "contacts", "-d", str(workspace), "list", *flags)
        assert reads == [workspace]
        return result

    assert "Contacts: No results." in listing()
    expected = []
    for name, surname in (("Marija", "Pavlovic"), ("Vanja", "Pavlovic"), ("Ilija", "Pavlović")):
        extra = () if expected else ("--phone", "12345", "--email", "m@example.test", "--notes", "Private note")
        created = json.loads(success(workspace, "contacts", "create", "--name", name, "--surname", surname,
                                     *extra, "--json"))["contact"]
        expected.append({"id": created["id"], "name": name, "surname": surname})
        human = listing()
        assert human.count(f"Workspace: {workspace.name} [EXPLICIT]") == 1
        assert human.count("Contacts list") == 1 and "\x1b" not in human
        table = human.split("Contacts list\n", 1)[1]
        assert [line.split() for line in table.splitlines()] == [
            ["ID", "Name", "Surname"], *[[str(row["id"]), row["name"], row["surname"]] for row in expected],
        ]

    monkeypatch.chdir(workspace.parent)
    reads.clear()
    code, stdout, stderr = invoke(None, "contacts", "list")
    assert code == 1 and not stdout and "workspace_not_registered" in stderr and not reads
    assert listing("short") == human
    short = listing("--json")
    assert json.loads(short) == {"status": "success", "contacts": expected}
    assert listing("--details", "--json") == short
    details = listing("--details")
    for row in expected:
        assert f"ID: {row['id']}" in details and f"Name: {row['name']}" in details
        assert f"Surname: {row['surname']}" in details
    assert "12345" not in details and "Private note" not in details
    assert "12345" in listing("standard") and "Private note" in listing("full")
    full = listing("full", "--json")
    assert listing("full", "--details", "--json") == full
    rows = json.loads(full)["contacts"]
    assert [{key: row[key] for key in ("id", "name", "surname")} for row in rows] == expected
    assert rows[0]["phone"] == rows[0]["mobile_phone"] == "12345"
    assert rows[0]["email"] == rows[0]["personal_email"] == "m@example.test"
    assert rows[0]["notes"] == "Private note"
    detailed = listing("full", "--details")
    assert all(value in detailed for value in ("12345", "m@example.test", "Private note", rows[0]["created_at"]))


def test_search_retrieval_and_inventory_output(workspace, monkeypatch):
    success(workspace, "init", "-y")
    created = json.loads(success(workspace, "--json", "notes", "create", "--title", "Svetlo", "--content", "Žar"))
    note_id = created["data"]["id"]
    reference = f"notes:note:{note_id}"
    for args in (
        ("search", "--query", "Svetlo"),
        ("entity", "get", reference),
    ):
        assert_json_parity(workspace, monkeypatch, *args)
        output = success(workspace, *args)
        assert "Svetlo" in output and reference in output
        assert not output.lstrip().startswith("{")

    assert_json_parity(workspace, monkeypatch, "modules", "list", legacy_options=("--json",))
    modules = success(workspace, "modules", "list")
    human_modules = frozenset((MODULES - {"companies"}) | {"organizations"})
    assert "installed" in modules and all(name in modules for name in human_modules)
    assert not modules.lstrip().startswith("{")
    assert success(workspace, "workspace").strip() == str(workspace)
    workspace_json = json.loads(success(workspace, "workspace", "--json"))
    assert workspace_json["status"] == "success"
    assert str(workspace) in workspace_json.values()


def test_graph_integrity_report_in_both_modes(workspace, monkeypatch):
    success(workspace, "init", "-y")
    assert "Integrity: ok" in success(workspace, "graph", "check")
    with sqlite3.connect(workspace / ".cerebro" / "graph.sqlite3") as db:
        db.execute("DROP TABLE graph_relationships")
    code, report, stderr = invoke(workspace, "graph", "check")
    assert code == 1 and not stderr
    assert "Integrity: error" in report and "MISSING_GRAPH_TABLE" in report
    assert not report.lstrip().startswith("{")
    code, stdout, stderr = assert_json_parity(workspace, monkeypatch, "graph", "check")
    assert code == 1 and not stderr and json.loads(stdout)["data"]["integrity"] == "error"


def test_redirected_unicode_and_pagination(workspace, monkeypatch):
    success(workspace, "init", "-y")
    title = "Čvor [red]日本語[/red]"
    content = "Žuta mreža.\n" + ("long-text-" * 10) + "\nTail sentence."
    created = json.loads(success(workspace, "--json", "notes", "create", "--title", title, "--content", content))
    note_id = created["data"]["id"]
    success(workspace, "notes", "create", "--title", "Another", "--content", "Another note")
    monkeypatch.setenv("COLUMNS", "36")
    detail = success(workspace, "notes", "get", note_id)
    assert not detail.lstrip().startswith("{")
    assert "\x1b" not in detail
    assert "日本語" in detail and "[red]" in detail and "Tail sentence." in detail
    assert note_id in "".join(detail.split())
    assert "long-text-" * 10 in "".join(detail.split())
    assert json.loads(success(workspace, "notes", "get", note_id, "--json"))["data"]["content"] == content

    listing = success(workspace, "notes", "list", "--limit", "1", "--offset", "1")
    assert "offset" in listing.lower() and not listing.lstrip().startswith("{")
    assert all(cell_len(line) <= 36 for line in listing.splitlines())
    payload = json.loads(success(workspace, "notes", "list", "--limit", "1", "--offset", "1", "--json"))["data"]
    assert payload["offset"] == 1 and payload["limit"] == 1 and payload["matching_count"] == 2
    stats = success(workspace, "notes", "stats")
    assert "2" in stats and not stats.lstrip().startswith("{")
    assert_json_parity(workspace, monkeypatch, "notes", "stats")


def test_human_errors_and_json_exit_codes(workspace, monkeypatch):
    success(workspace, "init", "-y")
    for args, expected_code in (
        (("notes", "get", "bad-id"), "invalid_uuid"),
        (("notes", "list", "--limit", "0"), "invalid_arguments"),
        (("notes", "list", "--invalid-option"), "invalid_arguments"),
    ):
        code, stdout, stderr = invoke(workspace, *args)
        assert code == 1 and stdout == ""
        assert expected_code in stderr and not stderr.lstrip().startswith("{")
        expected = legacy(workspace, monkeypatch, *args)
        for json_args in (("--json", *args), (*args, "--json")):
            json_code, json_stdout, json_stderr = invoke(workspace, *json_args)
            assert json_code == expected.exit_code and json_stdout == expected.stdout == ""
            assert "\x1b" not in json_stderr
            assert json.loads(json_stderr) == json.loads(expected.stderr)
    code, stdout, stderr = invoke(workspace, "--json", "-d", "/", "links", "list")
    assert code == 1 and not stdout and json.loads(stderr)["code"] == "unsafe_permissions"


def test_json_token_can_be_a_literal_argument(workspace):
    success(workspace, "init", "-y")
    output = success(workspace, "bills", "create", "--", "--json")
    assert "--json" in output and not output.lstrip().startswith("{")
    data = json.loads(success(workspace, "--json", "bills", "list"))["data"]
    assert [bill["name"] for bill in data["items"]] == ["--json"]


def test_human_output_does_not_emit_stored_terminal_controls(workspace):
    success(workspace, "init", "-y")
    description = "\x1b[31mBlood Orange\x1b[0m"
    created = json.loads(success(workspace, "companies", "create", "--name", "Example",
                                 "--description", description, "--json"))
    company_id = created["data"]["id"]
    detail = success(workspace, "companies", "get", company_id)
    assert "\x1b" not in detail and "Blood Orange" in detail
    original = json.loads(success(workspace, "companies", "get", company_id, "--json"))
    assert original["data"]["description"] == description


def test_skill_markdown_output_and_legacy_json_parity(workspace, monkeypatch):
    success(workspace, "init", "-y")
    _, original, _ = assert_json_parity(workspace, monkeypatch, "notes", "skill")
    markdown = json.loads(original)["data"]["markdown"]
    assert success(workspace, "notes", "skill").strip() == markdown.strip()

    application_skill = success(workspace, "skill")
    assert application_skill == legacy(workspace, monkeypatch, "skill").stdout
    structured = json.loads(success(workspace, "skill", "--json"))
    assert structured["status"] == "success"
    assert structured["data"]["text"] == application_skill


def test_interactive_confirmation_keeps_json_stdout_clean(workspace):
    args = ("init", "--json")
    code, stdout, stderr = invoke(workspace, *args)
    assert code == 1 and not stdout and len(stderr.splitlines()) == 1
    error = json.loads(stderr)
    assert (error["status"], error["code"], error["workspace"]["root"]) == (
        "error", "confirmation_required", str(workspace))
    assert not list(workspace.iterdir()) and not (Path.home() / ".cerebro").exists()

    for answer in ("n\n", "Y\n", "yes\n"):
        code, stdout, stderr = invoke(workspace, *args, stdin=answer)
        assert code == 1 and not stdout and json.loads(stderr)["code"] == "confirmation_required"
        assert not list(workspace.iterdir()) and not (Path.home() / ".cerebro").exists()

    with local_terminal():
        code, stdout, stderr = invoke(workspace, *args)
    assert code == 0 and not stderr and json.loads(stdout)["status"] == "success"
    assert "\x1b" not in stdout


@pytest.mark.parametrize("private_child,code", [(False, "unsafe_permissions"), (True, "recovery_initialization_failed")])
def test_init_explains_rejected_workspace_path(workspace, monkeypatch, private_child, code):
    shared = workspace / "shared"
    shared.mkdir(mode=0o700)
    shared.chmod(0o775)
    target = shared
    if private_child:
        target = shared / "private child"
        target.mkdir(mode=0o700)
    (target / "existing.txt").write_bytes(b"keep")
    monkeypatch.chdir(target)
    before = set(workspace.rglob("*"))
    status, stdout, stderr = invoke(None, "init", "--yes", "--json")
    error = json.loads(stderr)
    assert status == 1 and stdout == "" and error["code"] == code
    assert error["workspace"]["root"] == str(target) and error["unsafe_directory"] == str(shared)
    assert "0775" in error["message"] and str(shared) in error["message"]
    hint = error["recovery"]["hint"]
    assert "existing directory" in hint and "pwd -P" in hint and "cerebro init" in hint
    if private_child:
        assert "ancestor" in hint and error["domain_changes_may_be_committed"] is False
        assert target.stat().st_mode & 0o777 == 0o700
    assert shared.stat().st_mode & 0o777 == 0o775
    assert set(workspace.rglob("*")) == before and (target / "existing.txt").read_bytes() == b"keep"
    assert not (Path.home() / ".cerebro").exists()


def test_init_identifies_unsafe_ancestor_of_per_user_storage(tmp_path, monkeypatch):
    home = tmp_path / "shared home"
    home.mkdir(mode=0o700)
    home.chmod(0o775)
    target = home / "workspace"
    target.mkdir(mode=0o700)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.chdir(target)
    status, stdout, stderr = invoke(None, "init", "--yes", "--json")
    error = json.loads(stderr)
    assert status == 1 and not stdout and error["code"] == "recovery_initialization_failed"
    assert error["unsafe_directory"] == str(home) and error["workspace"]["root"] == str(target)
    assert str(home / ".cerebro") in error["recovery"]["hint"]
    assert "Changing the workspace alone" in error["recovery"]["hint"]
    assert set(home.rglob("*")) == {target} and home.stat().st_mode & 0o777 == 0o775


@pytest.mark.parametrize("operation", ["install", "uninstall"])
def test_extension_commands_explain_and_refuse_every_builtin(workspace, operation):
    help_text = " ".join(success(workspace, "modules", operation, "--help").split())
    for term in ("registered extension", "built-in modules", "cerebro init", "enable", "disable"):
        assert term in help_text.lower()
    success(workspace, "init", "--yes")
    before = {path: path.read_bytes() for path in workspace.rglob("*") if path.is_file()}
    options = ("--yes",) if operation == "install" else ()
    for name in sorted(MODULES):
        status, stdout, stderr = invoke(workspace, "modules", operation, name, *options, "--json", stdin="DELETE\n")
        assert status == 1 and not stdout and json.loads(stderr)["code"] == "builtin_module", name
    assert {path: path.read_bytes() for path in workspace.rglob("*") if path.is_file()} == before


def test_version_is_human_or_json_independent_of_flag_order(workspace, monkeypatch):
    monkeypatch.setattr(next_cli, "version", lambda _: "0.4.28")
    assert success(workspace, "--version").strip() == "Cerebro 0.4.28"
    for arguments in (("--json", "--version"), ("--version", "--json")):
        payload = json.loads(success(workspace, *arguments))
        assert payload == {"status": "success", "version": "0.4.28"}


@pytest.mark.parametrize("options", [(), ("--json",)])
def test_closed_output_pipe_has_no_traceback(workspace, options):
    read_end, write_end = os.pipe()
    os.close(read_end)
    with os.fdopen(write_end, "wb") as pipe:
        result = subprocess.run(
            [sys.executable, "-c",
             "import sys; from pathlib import Path; from cerebro.next_cli import main; "
             "main(Path(sys.argv[1]), sys.argv[2:])",
             str(workspace), "modules", "list", *options],
            stdout=pipe, stderr=subprocess.PIPE, text=True, timeout=10,
        )
    assert result.returncode == 1 and not result.stderr
