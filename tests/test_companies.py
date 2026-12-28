"""Companies acceptance through the public CLI and disposable workspaces."""

from contextlib import closing
import json
from pathlib import Path
import shutil
import sqlite3
import stat
from uuid import UUID, uuid4

import pytest
from typer.testing import CliRunner

from cerebro.core.main_router import app
from cerebro.module_sdk import GRAPH_PROTOCOL_VERSION, REQUIRED_CAPABILITIES, Graph, ModuleError


DATABASE = Path(".cerebro/companies/companies.sqlite3")
COMMANDS = ("create", "list", "get", "find", "update", "delete", "restore", "skill")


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
def cli(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    runner = CliRunner()

    def run(*args, input="", error=None, status="success", help_text=False):
        result = runner.invoke(app, list(map(str, args)), input=input)
        assert result.exit_code == (1 if error else 0), (args, result.output, result.exception)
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
            return response
        response = json.loads(result.stdout)
        assert response["status"] == status
        return response

    return run


@pytest.fixture
def companies(cli):
    cli("modules", "install", "companies", "--yes")

    def run(*args, **kwargs):
        return cli("companies", *args, **kwargs)

    return run


def _create(companies, name="Fenix", *args):
    return companies("create", "--name", name, *args)["data"]


def _outbox(path):
    with closing(sqlite3.connect(path)) as db:
        return dict(db.execute("SELECT entity_uid, revision FROM graph_outbox"))


def test_install_authorization_schema_reinstall_and_data_preservation(cli, tmp_path):
    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    inventory = cli("modules", "list", "--json")["modules"]
    company_entry = next(entry for entry in inventory if entry["name"] == "companies")
    assert company_entry["status"] == "available"
    assert company_entry["integration"] == {
        "module_key": "companies", "module_version": "1.0.0", "graph_protocol": GRAPH_PROTOCOL_VERSION,
        "entity_types": ["company"], "capabilities": list(REQUIRED_CAPABILITIES), "compatibility": "supported",
    }
    cli("companies", "list", error="workspace_not_registered")
    cli("modules", "install", "companies", "-d", tmp_path, error="confirmation_required")
    cli("modules", "install", "companies", "-d", tmp_path, input=f"D\n{other}\n", error="confirmation_required")
    cli("modules", "install", "companies", input="N\n", status="cancelled")
    assert list(tmp_path.iterdir()) == [other]
    assert list(other.iterdir()) == []

    installed = cli("modules", "install", "companies", input="yes\n")
    assert installed["schema_version"] == 1 and installed["installation"] == "installed"
    path = tmp_path / DATABASE
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (1,)
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type = 'table'")}
        assert tables == {"companies", "companies_metadata", "company_values", "graph_outbox"}
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    graph = cli("graph", "status")["data"]
    assert graph["schema_version"] == 4
    assert {module["module_name"] for module in graph["modules"]} == {"companies"}
    assert cli("graph", "nodes", "list", "--module", "companies")["data"] == []

    active = cli("modules", "companies", "create", "--name", "Active", "--role", "supplier")["data"]
    trashed = cli("companies", "create", "--name", "Trashed", "--phone", "+381 12 123456")["data"]
    trashed = cli("companies", "delete", trashed["id"], "-y")["data"]
    skill = path.parent / "skills/skill.md"
    skill.write_text("# Local Companies instructions\n", encoding="utf-8")
    original = path.read_bytes()
    nodes = ("graph", "nodes", "list", "--module", "companies", "--status", "all")
    before = cli(*nodes)["data"]
    assert cli("modules", "install", "companies")["installation"] == "already_installed"
    assert path.read_bytes() == original
    assert cli("modules", "uninstall", "companies", input="DELETE\n")["data_preserved"]
    cli("companies", "list", error="module_not_installed")
    assert all(node["status"] == "unavailable" for node in cli(*nodes)["data"])
    assert path.read_bytes() == original
    cli("modules", "install", "companies")
    assert cli("companies", "get", active["id"])["data"] == active
    assert cli("companies", "get", trashed["id"], "--include-deleted")["data"] == trashed
    assert cli("companies", "skill")["data"]["markdown"] == "# Local Companies instructions\n"
    assert cli(*nodes)["data"] == before
    assert path.read_bytes() == original


def test_crud_replaces_and_clears_values_and_retains_uuid(companies):
    original = _create(
        companies, "Fenix", "--type", "Bookstore", "--role", "Supplier", "--role", "Customer",
        "--role", "supplier", "--phone", "+381 (12) 123-456", "--phone", "012-987-654",
        "--phone", "+381 (12) 123-456", "--email", "orders@example.com", "--email", "info@example.com",
        "--email", "orders@example.com", "--website", "https://example.org/catalog",
        "--address", "Požarevac, Serbia", "--working-hours", "Mon-Fri 08:00-19:00",
        "--description", "Bookstore and stationery supplier", "--notes", "Printing paper\nČuvati račun.",
    )
    company_id = original["id"]
    assert str(UUID(company_id)) == company_id and UUID(company_id).version == 4
    assert original["created_at"] == original["updated_at"] and original["created_at"].endswith("Z")
    assert original["deleted_at"] is None
    assert original["name"] == "Fenix" and original["organization_type"] == "Bookstore"
    assert len(original["roles"]) == 2 and {role.casefold() for role in original["roles"]} == {"supplier", "customer"}
    assert sorted(original["phones"]) == ["+381 (12) 123-456", "012-987-654"]
    assert sorted(original["emails"]) == ["info@example.com", "orders@example.com"]
    assert original["address"] == "Požarevac, Serbia" and original["notes"] == "Printing paper\nČuvati račun."
    assert original["working_hours"] == "Mon-Fri 08:00-19:00"
    assert companies("get", company_id) == {"status": "success", "operation": "get", "data": original}

    updated = companies(
        "update", company_id, "--name", "Fenix Plus", "--phone", "012-987-654",
        "--email", "info@example.com", "--role", "Partner", "--clear", "working_hours",
        "--clear", "website", "--clear", "organization_type",
    )["data"]
    assert updated == {
        **original, "name": "Fenix Plus", "phones": ["012-987-654"], "emails": ["info@example.com"],
        "roles": updated["roles"], "working_hours": None, "website": None,
        "organization_type": None, "updated_at": updated["updated_at"],
    }
    assert [role.casefold() for role in updated["roles"]] == ["partner"]
    assert updated["updated_at"] > original["updated_at"]
    assert companies("update", company_id)["data"] == updated

    cleared = companies("update", company_id, "--clear", "roles", "--clear", "phones", "--clear", "emails")["data"]
    assert cleared == {**updated, "phones": [], "roles": [], "emails": [], "updated_at": cleared["updated_at"]}
    assert companies("delete", company_id, error="confirmation_required")["code"] == "confirmation_required"
    companies("delete", company_id, input="yes\n", error="confirmation_required")
    deleted = companies("delete", company_id, "--yes")["data"]
    assert deleted == {**cleared, "deleted_at": deleted["updated_at"], "updated_at": deleted["updated_at"]}
    assert deleted["deleted_at"] > cleared["updated_at"]
    assert companies("delete", company_id)["data"] == deleted
    companies("get", company_id, error="company_deleted")
    companies("update", company_id, "--name", "Hidden", error="company_deleted")
    assert companies("get", company_id, "--include-deleted")["data"] == deleted
    assert companies("list")["data"]["items"] == []
    assert companies("find", "--status", "soft_deleted", "--name", "Fenix")["data"]["items"] == [deleted]
    assert companies("list", "--status", "all")["data"]["items"] == [deleted]
    restored = companies("restore", company_id)["data"]
    assert restored == {**cleared, "updated_at": restored["updated_at"]}
    assert restored["updated_at"] > deleted["updated_at"]
    assert companies("restore", company_id)["data"] == restored


def test_duplicate_names_and_literal_unicode_and_search(companies):
    first = _create(
        companies, "Straße", "--type", "Électronique", "--role", "Štampa", "--role", "Supplier",
        "--phone", "+381 12 111", "--email", "service@example.org", "--website", "https://example.org/a_b",
        "--address", "Požarevac",
    )
    other = _create(companies, "Straße", "--type", "Électronique", "--role", "Supplier",
                    "--website", "https://example.org/axb", "--address", "Požarevac")
    assert first["id"] != other["id"]
    filters = ("--name", "STRASSE", "--type", "e\u0301LECTRON", "--role", "ŠTAMPA", "--role", "SUPPLIER",
               "--phone", "12 11", "--email", "SERVICE@", "--website", "example.org/a_b", "--address", "POŽARE")
    assert companies("find", *filters)["data"]["items"] == [first]
    assert companies("find", "--website", "a_b")["data"]["items"] == [first]
    assert companies("find", "--role", "sup")["data"]["items"] == []
    assert companies("find", "--role", "supplier", "--role", "customer")["data"]["items"] == []
    assert companies("find", "--name", "' OR 1=1 --")["data"]["items"] == []
    result = companies("list", "--role", "supplier")["data"]["items"]
    assert {record["id"] for record in result} == {first["id"], other["id"]}
    assert companies("list", "--role", "supplier")["data"]["items"] == result


def test_find_supports_many_role_filters_without_a_query_depth_error(companies):
    options = [argument for index in range(1000) for argument in ("--role", f"role-{index}")]
    record = _create(companies, "Many roles", *options)
    assert len(record["roles"]) == 1000
    assert companies("find", *options, "--role", "ROLE-0")["data"]["items"] == [record]
    assert companies("find", *options, "--role", "missing-role")["data"]["items"] == []


def test_validation_and_failed_multifield_updates_leave_data_unchanged(companies, tmp_path):
    for options, error in (
        ((), "invalid_arguments"),
        (("--name", " "), "invalid_arguments"),
        (("--name", "Invalid", "--email", "orders.example.com"), "invalid_email"),
        (("--name", "Invalid", "--email", "orders @example.com"), "invalid_email"),
        (("--name", "Invalid", "--website", "file:///tmp/site"), "invalid_url"),
        (("--name", "Invalid", "--website", "https:///no-host"), "invalid_url"),
    ):
        companies("create", *options, error=error)
    assert companies("list")["data"]["items"] == []
    companies("get", "not-a-uuid", error="invalid_uuid")
    companies("get", uuid4(), error="company_not_found")
    original = _create(companies, "Fenix", "--role", "supplier", "--email", "info@example.org")
    path = tmp_path / DATABASE
    before = path.read_bytes()
    companies("update", original["id"], "--name", "Partial", "--email", "bad", error="invalid_email")
    companies("update", original["id"], "--name", "Partial", "--website", "broken", error="invalid_url")
    companies("update", original["id"], "--role", "customer", "--clear", "roles", error="invalid_arguments")
    assert companies("get", original["id"])["data"] == original
    assert path.read_bytes() == before and _outbox(path) == {}


def test_transaction_rolls_back_on_collection_write_failure(companies, tmp_path, monkeypatch):
    original = _create(companies, "Original", "--role", "supplier", "--phone", "012-123")
    path = tmp_path / DATABASE
    before = path.read_bytes()
    connect = sqlite3.connect

    def deny_collection_insert(database, *args, **kwargs):
        db = connect(database, *args, **kwargs)
        if str(database).endswith("/companies.sqlite3?mode=rw"):
            db.set_authorizer(
                lambda action, table, *_: sqlite3.SQLITE_DENY
                if action == sqlite3.SQLITE_INSERT and table == "company_values" else sqlite3.SQLITE_OK
            )
        return db

    with monkeypatch.context() as patches:
        patches.setattr(sqlite3, "connect", deny_collection_insert)
        companies("update", original["id"], "--name", "Partial", "--role", "customer",
                  error="companies_database_error")
    assert companies("get", original["id"])["data"] == original
    assert path.read_bytes() == before and _outbox(path) == {}


def test_workspace_and_database_binding_are_isolated(cli, companies, tmp_path):
    other = tmp_path / "other"
    other.mkdir(mode=0o700)
    cli("modules", "install", "companies", "-d", other, "-y")
    first = _create(companies, "Fenix", "--email", "one@example.org")
    assert cli("companies", "-d", other, "list")["data"]["items"] == []
    cli("companies", "-d", other, "get", first["id"], error="company_not_found")
    cli("graph", "-d", other, "nodes", "resolve", f"companies:company:{first['id']}", error="graph_entity_not_found")
    second = cli("companies", "-d", other, "create", "--name", "Fenix")["data"]
    assert first["id"] != second["id"]
    assert companies("get", first["id"])["data"] == first

    source, copied = tmp_path / DATABASE, other / DATABASE
    shutil.copyfile(source, copied)
    before = copied.read_bytes()
    cli("companies", "-d", other, "list", error="companies_profile_mismatch")
    cli("modules", "install", "companies", "-d", other, error="companies_profile_mismatch")
    assert copied.read_bytes() == before

    source.chmod(0o644)
    companies("list", error="unsafe_database")
    source.chmod(0o600)
    with closing(sqlite3.connect(source)) as db, db:
        db.execute("PRAGMA user_version=2")
    before = source.read_bytes()
    companies("list", error="companies_schema_unsupported")
    cli("modules", "install", "companies", error="companies_schema_unsupported")
    assert source.read_bytes() == before


def test_graph_resolves_directed_cross_module_relationships_and_retains_them(cli, companies):
    company = _create(companies, "Fenix", "--role", "supplier")
    other = _create(companies, "Elektro Plus", "--email", "office@example.org")
    company_ref, other_ref = (f"companies:company:{record['id']}" for record in (company, other))

    def graph(*args, **kwargs):
        return cli("graph", *args, **kwargs)["data"]

    def relate(left, right, kind, **kwargs):
        return graph("relate", "create", "--from", left, "--to", right, "--type", kind, **kwargs)

    node = graph("nodes", "resolve", company_ref)
    assert node == {
        "node_uid": node["node_uid"], "module_key": "companies", "entity_type": "company",
        "entity_uid": company["id"], "local_id": company["id"], "status": "active",
        "created_at": company["created_at"], "updated_at": company["updated_at"], "deleted_at": None,
        "reference": company_ref,
        "retrieval": {"command": ["organizations", "get"],
                      "arguments": [{"name": "company_id", "type": "uuid", "value": company["id"]}]},
    }
    graph("nodes", "resolve", "companies:company:bad-uuid", error="invalid_entity_reference")
    graph("nodes", "resolve", f"companies:person:{company['id']}", error="graph_entity_type_unsupported")
    relate(company_ref, "contacts:contact:1", "RELATED_TO", error="graph_module_unavailable")
    assert companies("get", company["id"])["data"] == company
    assert graph("relations", "list", "--node", company_ref) == []

    for module in ("contacts", "links", "assets", "learning"):
        cli("modules", "install", module)
    person = cli("contacts", "create", "--name", "Marko")["contact"]
    link = cli("links", "create", "--url", "https://example.org/", "--title", "Fenix Catalogue")["data"]
    cli("assets", "types", "create", "Printer")
    asset = cli("assets", "create", "Office printer", "--type", "Printer")["data"]
    concept = cli("learning", "concepts", "create", "Letterpress")["data"]
    contact_ref = f"contacts:contact:{person['id']}"
    relate(contact_ref, company_ref, "RECOMMENDED", error="relationship_type_not_found")
    meanings = {
        "OWNER_OF": "The person owns the organization.",
        "RECOMMENDED": "The person recommended the organization.",
        "EMPLOYEE_OF": "The person works for the organization.",
    }
    by_type = {}
    for kind, description in meanings.items():
        registered = graph("types", "create", kind, "--description", description)
        assert registered["directed"] and registered["description"] == description
        assert graph("types", "get", kind) == registered
        edge = relate(contact_ref, company_ref, kind)
        assert edge["source"]["module_key"] == "contacts" and edge["target"]["entity_uid"] == company["id"]
        assert edge["target_node_uid"] == node["node_uid"] and edge["relation_type"] == kind
        by_type[kind] = edge
    assert len({edge["relationship_uid"] for edge in by_type.values()}) == len(meanings)
    assert relate(by_type["RECOMMENDED"]["source_node_uid"], node["node_uid"], "RECOMMENDED") == by_type["RECOMMENDED"]
    assert graph("relations", "list", "--type", "RECOMMENDED") == [by_type["RECOMMENDED"]]
    assert graph("context", "--node", contact_ref, "--direction", "in", "--type", "RECOMMENDED")["relationships"] == []
    outgoing = graph("context", "--node", contact_ref, "--direction", "out", "--type", "RECOMMENDED")["relationships"]
    assert [edge["relationship_uid"] for edge in outgoing] == [by_type["RECOMMENDED"]["relationship_uid"]]

    targets = (f"links:link:{link['id']}", f"assets:asset:{asset['id']}",
               f"learning:concept:{concept['id']}", other_ref)
    edges = [relate(company_ref, target, "RELATED_TO") for target in targets]
    identifiers = {edge["relationship_uid"] for edge in [*edges, *by_type.values()]}
    relate(company_ref, f"links:link:{uuid4()}", "RELATED_TO", error="graph_entity_not_found")
    updated = companies("update", company["id"], "--role", "partner")["data"]
    assert graph("nodes", "resolve", company_ref) == {**node, "updated_at": updated["updated_at"]}
    assert {edge["relationship_uid"] for edge in graph("relations", "list", "--node", company_ref)} == identifiers

    deleted = companies("delete", company["id"], "-y")["data"]
    assert graph("nodes", "resolve", company_ref) == {
        **node, "status": "soft_deleted", "updated_at": deleted["updated_at"], "deleted_at": deleted["deleted_at"],
        "retrieval": {**node["retrieval"], "flags": ["--include-deleted"]},
    }
    assert [record["entity_uid"] for record in graph("nodes", "list", "--module", "companies")] == [other["id"]]
    relate(company_ref, other_ref, "USES", error="graph_node_inactive")
    assert graph("relations", "list", "--node", company_ref) == []
    inactive = graph("relations", "list", "--node", company_ref, "--include-inactive")
    assert {edge["relationship_uid"] for edge in inactive} == identifiers
    assert all(edge["status"] == "active" and not edge["usable"] for edge in inactive)
    restored = companies("restore", company["id"])["data"]
    assert restored == {**updated, "updated_at": restored["updated_at"]}
    assert graph("nodes", "resolve", company_ref) == {**node, "updated_at": restored["updated_at"]}
    active = graph("relations", "list", "--node", company_ref)
    assert {edge["relationship_uid"] for edge in active} == identifiers and all(edge["usable"] for edge in active)

    cli("modules", "uninstall", "companies", input="DELETE\n")
    graph("nodes", "resolve", company_ref, error="graph_module_unavailable")
    retained = graph("relations", "list", "--node", node["node_uid"], "--include-inactive")
    assert {edge["relationship_uid"] for edge in retained} == identifiers
    assert all(not edge["usable"] for edge in retained)
    cli("modules", "install", "companies")
    assert graph("nodes", "resolve", company_ref) == {**node, "updated_at": restored["updated_at"]}
    assert graph("relations", "list", "--node", company_ref) == active
    assert graph("check")["integrity"] == "ok"


def test_graph_delivery_retries_before_graph_commit_and_before_outbox_ack(cli, companies, tmp_path, monkeypatch):
    from cerebro.modules.companies.graph_adapter import CompaniesSession

    def fail(*args):
        raise ModuleError("Simulated Graph delivery failure.", "graph_error")

    path = tmp_path / DATABASE
    with monkeypatch.context() as patches:
        patches.setattr(Graph, "sync", fail)
        pending_create = companies("create", "--name", "Pending", "--phone", "+381 12 123",
                                   error="graph_sync_pending")
    company_id = pending_create["id"]
    assert pending_create["committed"] is True and "cerebro graph sync" in pending_create["message"]
    original = companies("get", company_id)["data"]
    assert original["phones"] == ["+381 12 123"]
    ref = f"companies:company:{company_id}"
    cli("graph", "nodes", "resolve", ref, error="graph_sync_required")
    assert set(_outbox(path)) == {company_id}
    cli("graph", "sync")
    node = cli("graph", "nodes", "resolve", ref)["data"]
    assert _outbox(path) == {}

    with monkeypatch.context() as patches:
        patches.setattr(CompaniesSession, "acknowledge", fail)
        pending_update = companies("update", company_id, "--phone", "+381 64 123", error="graph_sync_pending")
    updated = companies("get", company_id)["data"]
    assert pending_update["committed"] is True and pending_update["id"] == company_id
    assert updated["phones"] == ["+381 64 123"] and updated["updated_at"] > original["updated_at"]
    assert set(_outbox(path)) == {company_id}
    delivered = {**node, "updated_at": updated["updated_at"]}
    assert cli("graph", "nodes", "resolve", ref)["data"] == delivered
    assert cli("graph", "reconcile")["data"]["inspected"]["pending_events"] == 1
    cli("graph", "sync")
    cli("graph", "sync")
    assert cli("graph", "nodes", "resolve", ref)["data"] == delivered
    assert _outbox(path) == {}
    assert cli("graph", "check")["data"]["integrity"] == "ok"


def test_pending_delete_hides_relationship_and_graph_repair_backs_up_outbox(cli, companies, tmp_path, monkeypatch):
    first, second = (_create(companies, name) for name in ("Fenix", "Elektro Plus"))
    first_ref, second_ref = (f"companies:company:{record['id']}" for record in (first, second))
    edge = cli("graph", "relate", "create", "--from", first_ref, "--to", second_ref, "--type", "USES")["data"]
    node_uid = edge["source_node_uid"]

    def fail(*args):
        raise ModuleError("Simulated Graph outage.", "graph_error")

    with monkeypatch.context() as patches:
        patches.setattr(Graph, "sync", fail)
        companies("delete", first["id"], "-y", error="graph_sync_pending")
    path = tmp_path / DATABASE
    pending = _outbox(path)
    assert set(pending) == {first["id"]}
    deleted = companies("get", first["id"], "--include-deleted")["data"]
    assert cli("graph", "nodes", "get", node_uid)["data"]["status"] == "active"
    cli("graph", "nodes", "resolve", first_ref, error="graph_sync_required")
    cli("graph", "relate", "create", "--from", node_uid, "--to", second_ref, "--type", "DEPENDS_ON",
        error="graph_node_inactive")
    assert cli("graph", "relations", "list", "--node", node_uid)["data"] == []
    retained = cli("graph", "relations", "get", edge["relationship_uid"], "--include-inactive")["data"]
    assert retained["status"] == "active" and not retained["usable"]

    cli("graph", "repair", "--apply")
    backup, = (tmp_path / ".cerebro").rglob("companies-before-repair-*.sqlite3")
    assert stat.S_IMODE(backup.stat().st_mode) == 0o600
    assert _outbox(backup) == pending and _outbox(path) == {}
    with closing(sqlite3.connect(backup)) as db:
        assert db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert db.execute("SELECT deleted_at FROM companies WHERE id=?", (first["id"],)).fetchone() == (
            deleted["deleted_at"],
        )
    assert cli("graph", "nodes", "resolve", first_ref)["data"]["status"] == "soft_deleted"
    companies("restore", first["id"])
    assert cli("graph", "relations", "get", edge["relationship_uid"])["data"] == edge


def test_cli_help_and_workspace_skill(cli):
    cli("init", "--yes")
    for name in ("organizations", "companies"):
        help_text = cli(name, "--help", help_text=True)
        assert all(command in help_text for command in COMMANDS)
        for command in COMMANDS:
            assert "Usage" in cli(name, command, "--help", help_text=True)
        update_help = cli(name, "update", "--help", help_text=True)
        assert "--clear" in update_help and "--role" in update_help and "--phone" in update_help
    markdown = cli("organizations", "skill")["data"]["markdown"]
    assert cli("companies", "skill")["data"]["markdown"] == markdown
    commands = markdown.replace(' -d "$WORKSPACE"', "")
    assert all(f"cerebro organizations {command}" in commands for command in COMMANDS if command != "skill")
    assert "companies:company:" in commands and "cerebro graph sync" in commands
