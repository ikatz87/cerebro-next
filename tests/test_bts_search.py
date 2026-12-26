"""Public CLI search regressions in newly initialized synthetic workspaces."""

import unicodedata

import pytest
from cli_terminal import local_terminal

from test_forge_workflows import CLI
from test_projects import cli as cli


@pytest.fixture
def workspace(cli):
    cli("init", "--yes")
    return cli


@pytest.mark.parametrize("command", ["find", "search", "global"])
def test_contact_nickname(workspace, command):
    named = workspace("contacts", "create", "--name", "Jelena", "--surname", "Ilić",
                      "--nickname", "Trenerka")["contact"]["id"]
    other = workspace("contacts", "create", "--name", "Jelena", "--surname", "Ilić")["contact"]["id"]
    if command == "global":
        def hits(query):
            return [int(row["reference"].rsplit(":", 1)[1]) for row in
                    workspace("search", "--module", "contacts", "--query", query)["data"]["items"]]
    else:
        def hits(query):
            return [row["id"] for row in workspace("contacts", command, "--query", query)["contacts"]]
    assert sorted(hits("Jelena Ilić")) == sorted([named, other])
    assert hits("Trenerka") == [named]


@pytest.mark.parametrize("command", ["find", "search", "global"])
def test_asset_serial(workspace, command):
    workspace("assets", "types", "create", "Equipment")
    asset = workspace("assets", "create", "--name", "Router", "--type", "Equipment",
                      "--serial-number", "SN-7139")["data"]
    if command == "global":
        def hits(query):
            return [row["reference"].rsplit(":", 1)[1] for row in
                    workspace("search", "--module", "assets", "--query", query)["data"]["items"]]
    else:
        def hits(query):
            return [row["id"] for row in workspace("assets", command, "--query", query)["data"]["items"]]
    assert hits("SN-7139") == [asset["id"]]
    assert hits("SN-713") == []
    assert workspace("assets", "find", "--name", "SN-7139")["data"]["items"] == []


def test_human_text_search_pages_and_visibility(workspace, tmp_path_factory, monkeypatch):
    original = "Čačak Škola Željko Đorđe ć čekanja 42-7 %_"
    plain = "Cacak Skola Zeljko Djordje c cekanja 42-7 %_"
    similar = plain.replace("%_", "XY")
    workspace("assets", "types", "create", "Equipment")
    for module in ("notes", "contacts", "assets"):
        def create(text):
            if module == "notes":
                return workspace(module, "create", "--title", "Example",
                                 "--content", "Before " * 55 + text)["data"]["id"]
            if module == "contacts":
                return workspace(module, "create", "--name", text)["contact"]["id"]
            return workspace(module, "create", "--name", text, "--type", "Equipment")["data"]["id"]

        exact = create(plain)
        tolerant = create(original)
        create(similar)

        def local(command, query, *options):
            result = workspace(module, command, "--query", query, *options)
            return result["contacts"] if module == "contacts" else result["data"]["items"]

        def globally(query, *options):
            return workspace("search", "--query", query, "--module", module, *options)["data"]

        for command in ("find", "search"):
            assert [row["id"] for row in local(command, plain.upper())] == [exact, tolerant]
            assert [row["id"] for row in local(command, unicodedata.normalize("NFD", original))] == [
                tolerant, exact,
            ]
            for literal in ("%", "_"):
                assert {row["id"] for row in local(command, literal)} == {exact, tolerant}
        assert [row["id"] for row in local("search", plain, "--limit", "1")] == [exact]
        if module != "contacts":
            assert [row["id"] for row in local("search", plain, "--limit", "1", "--offset", "1")] == [tolerant]
            assert local("search", plain, "--limit", "1", "--offset", "2") == []
        assert [row["id"] for row in local("search", plain, "--limit", "2")] == [exact, tolerant]

        result = globally(plain, "--limit", "1")
        assert result["truncation"]["has_more"] is True
        assert [hit["reference"].rsplit(":", 1)[1] for hit in result["items"]] == [str(exact)]
        matches = globally(plain)["items"]
        assert [hit["reference"].rsplit(":", 1)[1] for hit in matches] == [str(exact), str(tolerant)]
        assert all(hit["module"] == module for hit in matches)
        if module == "notes":
            assert original in matches[1]["preview"]
        if module == "contacts":
            with local_terminal():
                workspace(module, "delete", tolerant)
        else:
            workspace(module, "delete", tolerant, "--yes")
        assert [row["id"] for row in local("find", plain)] == [exact]
        assert len(globally(plain)["items"]) == 1

    for module, code in (("notes", "invalid_arguments"), ("assets", "invalid_arguments"),
                         ("contacts", "invalid_contact")):
        workspace(module, "search", "--query", " ", error=code)
    workspace("search", "--query", " ", error="invalid_arguments")
    other = tmp_path_factory.mktemp("other-workspace")
    with monkeypatch.context() as context:
        context.chdir(other)
        workspace("init", "--yes")
    assert workspace("-d", other, "search", "--query", plain)["data"]["items"] == []


@pytest.mark.parametrize(("module", "entity_type", "create", "search", "paged"), [
    ("organizations", "organization", ("create", "--name"), ("search",), False),
    ("tasks", "task", ("create", "--title", "Example", "--description"), ("search",), True),
    ("places", "place", ("create", "--name", "Example", "--city"), ("search",), True),
    ("bills", "bill", ("create", "--name"), ("search",), False),
    ("calendar", "event", ("create", "--title", "Example", "--start-at", "2026-12-14T10:00Z", "--location"),
     ("search", "--from", "2026-12-14", "--to", "2026-12-14", "--view", "short"), True),
    ("learning", "concept", ("concepts", "create", "--name"), ("search",), True),
    ("links", "link", ("create", "--url", "https://example.org/{index}", "--title"), ("search",), False),
    ("projects", "project", ("create", "--name"), ("search",), False),
    ("timeline", "timeline", ("create",), ("search",), True),
    ("shopping", "list", ("create", "--name"), None, False),
    ("shopping", "item", ("add", "--list", "{parent}", "--name"), ("search", "--list", "{parent}"), True),
    ("projects", "project_record", ("records", "create", "--project-id", "{parent}", "--type", "finding",
                                    "--title", "Example", "--source", "Čač-izvor", "--content"),
     ("records", "search", "--project-id", "{parent}"), True),
])
def test_discovery_in_local_and_global_search(workspace, module, entity_type, create, search, paged):
    parent = workspace(module, "create", "--name", "Parent")["data"]["id"] if "{parent}" in create else None

    def record(text, index):
        args = [arg.format(parent=parent, index=index) for arg in create]
        return workspace(module, *args, text)["data"]["id"]

    exact = record("Cacak Djordje %_", 1)
    tolerant = record("Čačak Đorđe %_", 2)
    record_id = record("Čačak Đorđe XY", 3)

    def local(term, *options):
        args = [arg.format(parent=parent) for arg in search]
        return [row["id"] for row in workspace(module, *args, "--query", term, *options)["data"]["items"]]

    def globally(term, *options):
        return [row["reference"].rsplit(":", 1)[1] for row in workspace(
            "search", "--module", module, "--entity-type", entity_type, "--query", term, *options)["data"]["items"]]

    for hits in (local, globally) if search else (globally,):
        assert hits("Cacak Djordje %_") == [exact, tolerant]
        assert hits(unicodedata.normalize("NFD", "Čačak Đorđe %_")) == [tolerant, exact]
        assert set(hits("%")) == {exact, tolerant}
        assert set(hits("_")) == {exact, tolerant}
        assert hits("\u030c") == []
    assert globally("Cacak Djordje %_", "--limit", "1") == [exact]
    if paged:
        assert local("Cacak Djordje %_", "--limit", "1", "--offset", "1") == [tolerant]
    if entity_type == "project_record":
        for hits in (local, globally):
            assert set(hits("Čač-izvor")) == {exact, tolerant, record_id}
            assert hits("Cac-izvor") == []


def test_link_observations_and_literal_filters(workspace):
    link = workspace("links", "create", "--url", "https://example.org/Čačak", "--title", "Example",
                     "--description", "Čačak")["data"]["id"]
    observation = workspace("links", "observations", "create", "--link", link,
                            "--content", "U Čačku %_")["data"]["id"]
    assert [row["id"] for row in workspace(
        "links", "observations", "find", "--link", link, "--text", "Cacku %_")["data"]["items"]] == [observation]
    assert workspace("links", "search", "--url", "Cacak")["data"]["items"] == []
    assert workspace("links", "search", "--description", "Cacak")["data"]["items"] == []
    assert workspace("links", "search", "--url", "Čačak")["data"]["items"][0]["id"] == link
    assert workspace("search", "--module", "links", "--query", "Cacku")["data"]["items"] == []


def test_execution_metadata_only(tmp_path):
    cli = CLI(tmp_path)

    def request(module, command, **arguments):
        return cli.call(module, command, request=arguments)

    tool = request("forge", "create", name="Tool", description="Čačak Đorđe %_",
                   source="def run(inputs):\n    # HiddenMarker\n    return {}\n", inputs={}, outputs={})
    cli.approve(tool)
    trigger = request("workflows", "trigger-create", name="Čačak Đorđe %_", fields={})
    flow = request("workflows", "save", name="Čačak Đorđe %_", trigger_target=trigger["id"],
                   steps=[{"target": tool["id"], "links": {}}])

    for module, command, kind, expected in (
        ("forge", "list", "tool", tool),
        ("workflows", "trigger-list", "trigger", trigger),
        ("workflows", "list", "workflow", flow),
    ):
        for term in ("Cacak Djordje %_", unicodedata.normalize("NFD", "Čačak Đorđe %_"), "%", "_"):
            assert [item["id"] for item in request(module, command, query=term)] == [expected["id"]]
            assert [row["reference"].rsplit(":", 1)[1] for row in cli.call(
                "search", "--module", module, "--entity-type", kind, "--query", term)["items"]] == [
                expected["id"],
            ]
        for term in ("HiddenMarker", "\u030c"):
            assert request(module, command, query=term) == []
            assert not cli.call("search", "--module", module, "--entity-type", kind, "--query", term)["items"]


def test_combining_mark_keeps_literal_meaning(workspace):
    match = workspace("tasks", "create", "--title", "x\u030c")["data"]["id"]
    workspace("tasks", "create", "--title", "Čačak")
    workspace("tasks", "create", "--title", "Plain")
    term = "\u030c"
    local = workspace("tasks", "search", "--query", term)["data"]["items"]
    globally = workspace("search", "--module", "tasks", "--query", term)["data"]["items"]
    assert [row["id"] for row in local] == [match]
    assert [row["reference"].rsplit(":", 1)[1] for row in globally] == [match]
