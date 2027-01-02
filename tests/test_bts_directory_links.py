"""Run domain, CLI and grant checks against synthetic stores without installation."""

from contextlib import closing
from hashlib import sha256
import json
import os
import sqlite3
from uuid import uuid4

import pytest

from cerebro.core.access import invocation_scope
from cerebro.core.graph import migrations, relationships
from cerebro.core.profiles import PROFILE_VERSION
from cerebro.module_sdk import Graph, ModuleError
from cerebro.modules.directory_types import prepare_directory_types
from cerebro.modules import contacts
from cerebro.modules.timeline import storage as timeline_storage
from cerebro.modules.companies import directory, service as organizations, storage as company_storage
from cerebro.modules.forge import storage as execution_storage
from cerebro.modules.places import service as places, storage as place_storage


def write_fixture(path, content):
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as out:
        out.write(content)


def make_workspace(tmp_path, *, company_version=2, include_places=True, include_execution=False,
                   seed_contact_vocabulary=False):
    """Only fixture DDL, inert receipt bytes and synthetic workspace metadata."""
    private = tmp_path / ".cerebro"
    private.mkdir(mode=0o700)
    (private / "modules").mkdir(mode=0o700)
    identity = str(uuid4())
    binding = (identity, str(tmp_path), os.getuid())
    profile = dict(root=str(tmp_path), workspace_root=str(tmp_path), uid=os.getuid(),
                   profile_id=identity, schema_version=PROFILE_VERSION)
    write_fixture(private / "profile.json", json.dumps(profile).encode())
    modules = {"companies": company_storage.SCHEMA_VERSION, "places": place_storage.SCHEMA_VERSION,
               "contacts": contacts.SCHEMA_VERSION, "timeline": timeline_storage.SCHEMA_VERSION}
    if not include_places:
        modules.pop("places")
    modules["companies"] = company_version
    if include_execution:
        modules.update(forge=1, workflows=1)
    code = b"# Inert synthetic receipt fixture.\n"
    for name, version in modules.items():
        data = private / name
        data.mkdir(mode=0o700)
        folder = private / "modules" / name
        folder.mkdir(mode=0o700)
        write_fixture(folder / "module.py", code)
        receipt = dict(module_path="module.py", associated_skill="SKILL.md", root=str(tmp_path),
                       profile_id=identity, skills_dir=str(tmp_path / "skills"), state="installed",
                       module_hash=sha256(code).hexdigest(), skill_hash=sha256(b"synthetic").hexdigest())
        write_fixture(folder / "module.json", json.dumps(receipt).encode())
        path = data / f"{name}.sqlite3"
        write_fixture(path, b"")
        with closing(sqlite3.connect(path)) as db, db:
            if name == "contacts":
                for sql in contacts.SCHEMA.values():
                    db.execute(sql)
                if seed_contact_vocabulary:
                    from cerebro.modules import contacts_relations_schema

                    contacts_relations_schema.seed(db)
                db.execute("INSERT INTO profile VALUES(1,?,?,?,?,'contacts')",
                           (str(tmp_path), os.getuid(), str(uuid4()), version))
            elif name == "timeline":
                for sql in timeline_storage.SCHEMA.values():
                    db.execute(sql)
                db.execute("INSERT INTO timeline_metadata VALUES(1,?,?,?,?)", (str(uuid4()), *binding))
                db.execute(f"PRAGMA user_version={version}")
            elif name == "companies" and version == 1:
                for sql in company_storage.SCHEMA_V1.values():
                    db.execute(sql)
                db.execute("INSERT INTO companies_metadata VALUES(1,?,?,?)", binding)
                db.execute("PRAGMA user_version=1")
            elif name in {"forge", "workflows"}:
                for sql in execution_storage.SCHEMA.values():
                    db.execute(sql)
                db.execute("INSERT INTO identity VALUES(?,?,?)", binding)
                db.execute("PRAGMA user_version=1")
            else:
                (company_storage if name == "companies" else place_storage)._initialize(db, binding)
    graph_path = private / "graph.sqlite3"
    write_fixture(graph_path, b"")
    with closing(sqlite3.connect(graph_path)) as db, db:
        migrations.migrate(db, initialize=lambda cx: cx.execute("INSERT INTO graph_meta VALUES(1,?,?,?,?,?)",
                           (str(uuid4()), *binding, migrations.utc_now())))
        for name, version in modules.items():
            if name in {"forge", "workflows"}:
                continue
            db.execute("INSERT INTO graph_modules VALUES(?,?,'installed','stable','stable')", (name, version))
    return tmp_path


@pytest.fixture
def root(tmp_path):
    return make_workspace(tmp_path)


def test_branches_authorization_retry_and_lifecycle(root, monkeypatch):
    from cerebro.core.entity import get_entity
    from cerebro.core.search import search_entities
    from cerebro.integrations.mcp_registry import production_registry
    from cerebro.native_tools import NativeToolEngine, Effect
    prepare_directory_types(root, apply=True)
    first = organizations.create_company(root, name="Same", emails=["legacy@example.org"], address="Legacy address")
    other = organizations.create_company(root, name="Same")
    online = organizations.create_company(root, name="Online")
    org, other_id = first["id"], other["id"]
    a, b, c, solo = [places.create_place(root, name="Market", address="Shared", city=city)
                     for city in ("Požarevac", "Požarevac", "Kragujevac", None)]
    with pytest.raises(ModuleError) as mismatch:
        directory.link_branch(root, org, a["id"], expected_legacy_address="Legacy address")
    assert mismatch.value.code == "legacy_target_conflict"
    fake_id = str(uuid4())
    with pytest.raises(ModuleError):
        directory.link_branch(root, org, fake_id)
    assert directory.list_branches(root, org)["total"] == 0

    original = relationships.create_relationship
    def interrupt(*args, **kwargs):
        original(*args, **kwargs)
        raise OSError("synthetic interruption after Graph commit")
    with monkeypatch.context() as patch:
        patch.setattr(relationships, "create_relationship", interrupt)
        with pytest.raises(ModuleError) as interrupted:
            directory.link_branch(root, org, a["id"])
        assert interrupted.value.code == "mutation_partial_commit"
    with pytest.raises(ModuleError) as pending:
        directory.list_branches(root, org)
    assert pending.value.code == "directory_link_pending"
    reserved = pending.value.details["relationship_uid"]
    assert Graph(root).relations(node="companies:company:" + org) == []
    retained = Graph(root).relations(node="companies:company:" + org, include_inactive=True)
    assert retained[0]["owner_state"] == "pending" and not retained[0]["usable"]
    with pytest.raises(ModuleError) as owner_required:
        relationships.delete_relationship(root, reserved)
    assert owner_required.value.code == "directory_link_required"
    from cerebro.recovery_validation import validate_snapshot
    state = validate_snapshot(root, root)
    assert any(issue["code"] == "PENDING_DIRECTORY_LINK" for issue in state["issues"])
    with monkeypatch.context() as patch:
        patch.setattr(relationships, "create_relationship", lambda *a, **kw: pytest.fail("replayed committed edge"))
        assert directory.link_branch(root, org, a["id"])["relationship_uid"] == reserved
    branches = [directory.link_branch(root, org, place["id"]) for place in (a, b, c)]
    uid, second, _ = [branch["relationship_uid"] for branch in branches]
    assert uid == reserved
    shared = directory.link_branch(root, other_id, a["id"])
    assert shared["relationship_uid"] != uid
    assert directory.list_branches(root, online["id"])["total"] == 0
    assert Graph(root).relations(node=solo["entity_ref"]) == []
    assert directory.list_branches(root, org, city="Požarevac")["total"] == 2
    assert directory.list_branches(root, org)["total"] == 3

    with pytest.raises(ModuleError, match="legacy"):
        directory.set_channel(root, org, purpose="complaint", kind="email", value="changed@example.org",
                              relationship_uid=uid, confirm_legacy=True)
    assert directory.get_branch(root, org, uid)["channels"] == []
    for _ in range(2):
        directory.set_channel(root, org, purpose="complaint", kind="email", value="legacy@example.org",
                              relationship_uid=uid, confirm_legacy=True)
    directory.set_channel(root, org, purpose="complaint", kind="email", value="central@example.org")
    organizations.update_company(root, org, emails=None)
    assert directory.complaint(root, org, city="Požarevac")["outcome"] == "selection_required"
    negative = directory.complaint(root, org, relationship_uid=second)
    assert negative["outcome"] == "no_local_channel"
    assert negative["local_channels"] == [] and negative["central_channels"][0]["value"] == "central@example.org"
    assert len(directory.get_branch(root, org, uid)["channels"]) == 1
    assert directory.get_branch(root, other_id, shared["relationship_uid"])["channels"] == []
    with invocation_scope({"companies", "places"}, {"read"}), pytest.raises(ModuleError) as write_denied:
        directory.update_branch(root, org, second, label="forbidden")
    assert write_denied.value.code == "not_authorized"
    assert directory.get_branch(root, org, second)["label"] is None
    with pytest.raises(ModuleError):
        directory.get_branch(root, other_id, uid)
    assert organizations.get_company(root, org)["address"] == "Legacy address"
    with invocation_scope({"companies"}, {"read"}):
        for read in (lambda: directory.list_branches(root, org), lambda: directory.get_branch(root, org, uid),
                     lambda: get_entity(root, a["entity_ref"]), lambda: search_entities(root, "Shared", modules=["places"])):
            with pytest.raises(ModuleError) as denied:
                read()
            assert denied.value.code == "module_not_authorized"
        graph = Graph(root)
        assert graph.relations(node="companies:company:" + org, include_inactive=True) == []
        assert graph.context("companies:company:" + org)["relationships"] == []
    read_only = NativeToolEngine(root, registry=production_registry(), allowed_modules={"companies", "places"},
                                 allowed_effects={Effect.READ}, authorization_first=True)
    assert read_only.execute("cerebro_companies_branch_link", {"company_id": org, "place_id": a["id"]})["status"] == "rejected"

    directory.link_lifecycle(root, org, uid, kind="HAS_BRANCH_AT", action="end")
    assert directory.list_branches(root, org)["total"] == 2
    assert directory.link_lifecycle(root, org, uid, kind="HAS_BRANCH_AT", action="restore")["relationship_uid"] == uid
    for delete, restore in ((lambda: places.set_deleted(root, a["id"], deleted=True),
                             lambda: places.set_deleted(root, a["id"], deleted=False)),
                            (lambda: organizations.delete_company(root, org), lambda: organizations.restore_company(root, org))):
        delete()
        with pytest.raises(ModuleError):
            directory.get_branch(root, org, uid)
        restore()
        assert directory.get_branch(root, org, uid)["channels"][0]["value"] == "legacy@example.org"


def test_employment_same_contact_retains_personal_and_native_relations(root):
    prepare_directory_types(root, apply=True)
    old, new = [organizations.create_company(root, name="Employer") for _ in range(2)]
    one = contacts.create_contact(root, "Person", email="personal@example.org")
    peer = contacts.create_contact(root, "Peer")
    contacts.update_contact(root, one["id"], relations=[{"target_id": peer["id"], "type": "Friend"}])
    ref = f"contacts:contact:{one['id']}"
    preview = contacts.deletion_preview(root, peer["id"])
    contacts.change_trash_state(root, peer["id"], delete=True, expected=preview)
    contacts.change_trash_state(root, peer["id"])
    retained_audit = contacts.contacts_audit(root)
    assert [event["operation"] for event in retained_audit] == ["DELETE", "RESTORE"]
    before = contacts.get_contact(root, one["id"], readonly=True)
    graph = Graph(root)
    person = graph.resolve(ref)
    first = directory.employ(root, old["id"], ref)
    second = directory.employ(root, new["id"], ref)
    assert first["target_node_uid"] == second["target_node_uid"] == person["node_uid"]
    directory.link_lifecycle(root, old["id"], first["relationship_uid"], kind="EMPLOYS", action="end")
    assert directory.employments(root, old["id"]) == []
    assert directory.employments(root, new["id"])[0]["relationship_uid"] == second["relationship_uid"]
    assert contacts.get_contact(root, one["id"], readonly=True) == before
    assert graph.resolve(ref) == person
    assert contacts.contacts_audit(root) == retained_audit
    with pytest.raises(ModuleError) as wrong:
        graph.relate(ref, "companies:company:" + new["id"], "EMPLOYS")
    assert wrong.value.code == "invalid_relationship_endpoint"


@pytest.mark.parametrize("same_definition", [False, True])
def test_type_collision_is_atomic(root, same_definition):
    from cerebro.modules.directory_types import DIRECTORY_TYPES
    description = DIRECTORY_TYPES["HAS_BRANCH_AT"][2] if same_definition else "User-owned"
    relationships.create_type(root, "HAS_BRANCH_AT", symmetric=not same_definition, description=description)
    before = relationships.list_types(root)
    with pytest.raises(ModuleError) as conflict:
        prepare_directory_types(root, apply=True)
    assert conflict.value.code == "relationship_type_conflict" and relationships.list_types(root) == before


def test_legacy_inventory_and_nested_relationship_ceiling(root, monkeypatch, capsys):
    from io import StringIO
    import sys
    from cerebro.integrations import native_bridge
    prepare_directory_types(root, apply=True)
    company = organizations.create_company(root, name="Organization")["id"]
    place = places.create_place(root, name="Private address")
    directory.link_branch(root, company, place["id"])
    peer = contacts.create_contact(root, "Person")
    employment = directory.employ(root, company, f"contacts:contact:{peer['id']}")
    tool = "cerebro_companies_relationships"

    def request(payload, *selection):
        monkeypatch.setattr(sys, "stdin", StringIO(json.dumps(dict(protocol=1, **payload))))
        native_bridge.serve(root, [*selection, "--allow-effect", "read"])
        return json.loads(capsys.readouterr().out)

    inventory = request({"action": "discover"})["data"]["tools"]
    assert len(inventory) == 95
    assert all(item["group"] != "places" for item in inventory)
    definition = next(item for item in inventory if item["schema"]["name"] == tool)
    for selected in ([], ["--group", "companies"]):
        result = request({"action": "execute", "name": tool, "revision": definition["revision"],
                          "arguments": {"company_id": company, "include_inactive": True}}, *selected)
        assert result["status"] == "ok"
        assert [r["relationship_uid"] for r in result["data"]] == [employment["relationship_uid"]]


def test_persistent_mcp_old_grants_managed_update_and_revocation(root, tmp_path_factory, monkeypatch):
    import asyncio
    from copy import deepcopy
    from types import SimpleNamespace
    from mcp.types import CallToolRequestParams
    from cerebro.integrations import hermes_mcp, mcp_bindings as bindings, mcp_server

    prefix = tmp_path_factory.mktemp("synthetic-receipt")
    write_fixture(prefix / "next-installation.json", json.dumps({"prefix":str(prefix)}).encode())
    hermes = tmp_path_factory.mktemp("synthetic-client")
    profile = hermes / "profiles/review"
    profile.parent.mkdir(mode=0o700)
    profile.mkdir(mode=0o700)
    path = profile / "config.yaml"
    write_fixture(path, b"model: synthetic\n")
    client = f"hermes:{profile}"
    with monkeypatch.context() as patch:
        patch.setattr(bindings, "available_modules", lambda _: {"companies", "contacts"})
        old = bindings.authorize(prefix, root, client, ["all"], allow_write=True, share=True)
    options = SimpleNamespace(command="update", hermes_root=str(hermes), profile="review", workspace="Synthetic",
                              yes=True, module=None, allow_write=False, share=False)
    monkeypatch.setattr(hermes_mcp, "select", lambda *a: root)
    unchanged = hermes_mcp.execute(prefix, options)["binding"]
    assert unchanged == old
    assert hermes_mcp.execute(prefix, options)["binding"] == old
    company_only = bindings.authorize(prefix, root, "restricted", ["organizations"], share=True)
    assert company_only["modules"] == ["companies"]
    prepare_directory_types(root, apply=True)
    company = organizations.create_company(root, name="Organization")["id"]
    place = places.create_place(root, name="Private", city="Požarevac")
    link = directory.link_branch(root, company, place["id"])
    def run(awaitable):
        async def bounded():
            # Periodic bounded waits also work when thread wakeups are delayed.
            task = asyncio.create_task(awaitable)
            async with asyncio.timeout(20):
                while not task.done():
                    await asyncio.wait({task}, timeout=0.05)
                return task.result()
        return asyncio.run(bounded())

    async def call(server, tool, **kw):
        result = await server.get_request_handler("tools/call").handler(None, CallToolRequestParams(name=tool, arguments=kw))
        return result.structured_content
    async def check(binding):
        server = mcp_server.create_server(root, binding=binding, install_prefix=prefix)
        tools = (await server.get_request_handler("tools/list").handler(None, None)).tools
        names = {tool.name for tool in tools}
        assert names.isdisjoint({"cerebro_places_get", "cerebro_companies_branches", "cerebro_companies_branch_get"})
        for name, fields in (
                ("cerebro_companies_branches", {"company_id": company, "city": "Požarevac"}),
                ("cerebro_companies_branch_get", {"company_id": company, "relationship_uid":link["relationship_uid"]}),
                ("cerebro_entity_get", {"reference": place["entity_ref"]}),
                ("cerebro_search", {"query":"Private", "modules":["places"]}),
                ("cerebro_graph_context", {"node": link["relationship"]["target_node_uid"]})):
            denied = await call(server, name, **fields)
            assert denied["error"]["code"] == "module_not_authorized", denied
        result = await call(server, "cerebro_graph_context", node="companies:company:" + company)
        assert result["data"]["relationships"] == [] and result["data"]["candidates_examined"] == 0
        return server
    for modules in ((), ("all",)):
        unbound = mcp_server.create_server(root, modules=modules)
        denial = run(call(unbound, "cerebro_entity_get", reference=place["entity_ref"]))
        assert denial["error"]["code"] == "module_not_authorized"
        capabilities = run(call(unbound, "cerebro_capabilities"))["data"]
        assert "places" not in capabilities["authorized_modules"]
    previous = deepcopy(old)
    run(check(old))
    run(check(company_only))
    assert bindings.inspect(prefix, old["id"]) == {**previous, "status":"active"}
    updated = bindings.authorize(prefix, root, client, ["companies", "places"], share=True, identity=old["id"])
    instance = mcp_server.create_server(root, binding=updated, install_prefix=prefix)
    assert run(call(instance, "cerebro_places_get", place_id=place["id"]))["data"]["city"] == "Požarevac"
    async def standard_client():
        from mcp import ClientSession
        from mcp.shared.memory import create_client_server_memory_streams
        async with create_client_server_memory_streams() as (client_streams, server_streams):
            async with asyncio.TaskGroup() as tasks:
                serving = tasks.create_task(instance.run(*server_streams, instance.create_initialization_options()))
                try:
                    async with ClientSession(*client_streams) as session:
                        await session.initialize()
                        assert "cerebro_places_get" in {tool.name for tool in (await session.list_tools()).tools}
                        result = await session.call_tool("cerebro_places_get", {"place_id": place["id"]})
                        assert result.structured_content["data"]["entity_ref"] == place["entity_ref"]
                finally:
                    serving.cancel()
    run(standard_client())
    bindings.revoke(prefix, updated["id"])
    assert run(call(instance, "cerebro_places_get", place_id=place["id"]))["error"]["code"] == "binding_invalid"


def test_timeline_context_caller_and_invalid_employment_has_no_side_effects(tmp_path):
    from cerebro.integrations.mcp_registry import production_registry
    from cerebro.modules.timeline import service as timeline
    from cerebro.native_tools import Effect, NativeToolEngine
    root = make_workspace(tmp_path, seed_contact_vocabulary=True)
    prepare_directory_types(root, apply=True)
    event = timeline.create(root, kind="timeline", title="First")
    person = contacts.create_contact(root, "Contact")
    engine = NativeToolEngine(root, registry=production_registry(), allowed_modules={"timeline", "contacts", "companies"},
                              allowed_effects={Effect.READ, Effect.WRITE}, authorization_first=True)
    context = "timeline:timeline:" + event["id"]
    args = dict(context_ref=context, entity_ref=f"contacts:contact:{person['id']}", mode="link", relation_type="RELATED_TO")
    linked = engine.execute("cerebro_context_contacts", args)
    assert linked["status"] == "ok", linked
    assert engine.execute("cerebro_context_contacts", args)["data"]["relationship"] == linked["data"]["relationship"]
    path = root / ".cerebro/contacts/contacts.sqlite3"
    before = path.read_bytes()
    denied = engine.execute("cerebro_context_contacts", dict(mode="create", relation_type="EMPLOYS", context_ref=context,
                                                           request_id=str(uuid4()), name="Rejected"))
    assert denied["error"]["code"] == "invalid_relationship_endpoint", denied
    assert path.read_bytes() == before


def test_cli_alias_results_shared_selectors_and_place_discovery(root):
    from typer.testing import CliRunner
    from cerebro.core.main_router import app
    from cerebro.core.search import search_entities
    runner = CliRunner()
    org = organizations.create_company(root, name="Café", organization_type="institution", roles=["supplier", "customer"])
    def invoke(*args):
        result = runner.invoke(app, ["-d", str(root), *args])
        return result.exit_code, json.loads(result.output)
    for cmd in (["get", org["id"]], ["get", "broken"], ["find", "--role", "customer"]):
        results = [invoke(*path, *cmd) for path in (["organizations"], ["companies"], ["modules", "companies"])]
        assert results[0] == results[1] == results[2]
        code, payload = results[0]
        if cmd == ["get", "broken"]:
            assert code and payload["code"] == "invalid_uuid"
        elif cmd[0] == "find":
            assert code == 0 and [item["id"] for item in payload["data"]["items"]] == [org["id"]]
        else:
            assert code == 0 and payload["data"]["id"] == org["id"]
    ref = "companies:company:" + org["id"]
    matches = search_entities(root, "Café", modules=["organizations", "companies"], entity_types=["organization", "company"])
    assert [item["reference"] for item in matches["items"]] == [ref]
    for selector in ("companies", "organizations"):
        code, catalog = invoke("capabilities", "--module", selector)
        assert code == 0
        entry, = catalog["modules"]
        paths = [op["command"] for op in entry["entities"]["company"]["operations"]]
        assert ["organizations", "branch-link"] in paths
    code, data = invoke("places", "create", "--name", "Stand-alone")
    assert code == 0 and data["data"]["entity_ref"].startswith("places:place:")
    # Both public lifecycle commands call this guard before any workspace selection.
    from cerebro.core import main_router
    import click
    with pytest.raises(click.exceptions.Exit):
        main_router._require_extension("places")


def test_historic_init_plan_preserves_disabled_receipts_outbox_and_recovery(tmp_path, monkeypatch):
    from cerebro.core import initialization as init
    from cerebro.core.modules import list_modules, set_module_enabled
    from cerebro.core.profiles import require_registration
    from cerebro.recovery_storage import PendingOperation, RecoveryStorage
    from cerebro.recovery_validation import validate_snapshot
    root = make_workspace(tmp_path, company_version=1, include_places=False)
    identity = require_registration(root)["profile_id"]
    data = root / ".cerebro/companies/companies.sqlite3"
    org, deleted = str(uuid4()), str(uuid4())
    with closing(sqlite3.connect(data)) as db, db:
        for uid, when in ((org, None), (deleted, "2025-01-03")):
            db.execute("INSERT INTO companies(id,name,address,created_at,updated_at,deleted_at) VALUES(?,?,?,?,?,?)",
                       (uid, "Legacy", "Unstructured", "2025-01-01", "2025-01-02", when))
        db.execute("INSERT INTO company_values VALUES(?,?,?,?)", (org, "emails", "old@example.org", "old@example.org"))
    from cerebro.core.graph.registry import apply_entities, get_node
    from cerebro.modules.companies.graph_adapter import CompaniesAdapter, CompaniesSession
    with closing(sqlite3.connect(root / ".cerebro/graph.sqlite3")) as db, db:
        with company_storage.transaction(root) as source:
            apply_entities(db, CompaniesAdapter(), list(CompaniesSession(source).entities()))
    person = contacts.create_contact(root, "Original", email="personal@example.org")
    reference = "companies:company:" + org
    original_node = Graph(root).resolve(reference)
    person_ref = f"contacts:contact:{person['id']}"
    original_person = Graph(root).resolve(person_ref)
    retained_link = Graph(root).relate(reference, person_ref, "RELATED_TO")
    instructions = root / ".cerebro/companies/skills"
    instructions.mkdir(mode=0o700)
    write_fixture(instructions / "skill.md", b"Private customized instructions.")
    # Exercise the real disabled marker, with the existing receipt and initialized data.
    set_module_enabled(root, "companies", False)
    state = dict(version=2, root=str(root), profile_id=identity, modules=list(init.TIMELINE_MODULES), state="ready")
    marker = root / ".cerebro/initialization.json"
    write_fixture(marker, json.dumps(state).encode())
    entries = {e["name"]: e for e in list_modules(root)}
    # Unrelated built-ins were validated in the previous release. Model their ready
    # receipts without invoking any module installation, and exercise directory storage directly.
    for name in init.TIMELINE_MODULES:
        if not entries[name]["initialized"]:
            entries[name].update(status="installed", initialized=True)
    check_module = init._module_current
    monkeypatch.setattr(init, "list_modules", lambda _: list(entries.values()))
    monkeypatch.setattr(init, "_module_current", lambda path, key: check_module(path, key) if key == "companies" else None)
    def snapshot():
        return {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}
    before = snapshot()
    historic = validate_snapshot(root, root)
    assert historic["databases"]["companies"]["schema_version"] == 1
    assert init.initialization_status(root)["state"] == "upgrade_required"
    assert init._module_plan(root, state, entries) == (True, ["places", "forge", "workflows"])
    assert entries["companies"]["disabled"]
    assert snapshot() == before
    with monkeypatch.context() as damaged:
        damaged.setitem(entries["places"], "status", "invalid")
        damaged.setitem(entries["places"], "code", "unsafe_module")
        result = init.initialization_status(root)
        assert result["state"] == "incomplete"
        assert result["module_errors"]["places"] == "unsafe_module" and snapshot() == before
    broken = entries | {"contacts": dict(status="incomplete", initialized=False)}
    with pytest.raises(ModuleError) as error:
        init._module_plan(root, state, broken)
    assert error.value.code == "workspace_initialization_incomplete" and snapshot() == before

    storage = RecoveryStorage()
    storage.register(root)
    pending = PendingOperation(identity, str(uuid4()), str(uuid4()), "mutation")
    with storage.workspace(identity) as catalog:
        catalog.begin(pending)
    with pytest.raises(ModuleError) as refused:
        company_storage.upgrade_schema(root)
    assert refused.value.code == "recovery_pending" and snapshot() == before
    from cerebro.mutation import reestablish_protection
    reestablish_protection(root)
    with closing(sqlite3.connect(data)) as db:
        retained_outbox = db.execute("SELECT * FROM graph_outbox ORDER BY entity_uid").fetchall()
    company_storage.upgrade_schema(root)
    with closing(sqlite3.connect(data)) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 2
        assert db.execute("SELECT * FROM graph_outbox ORDER BY entity_uid").fetchall() == retained_outbox
        assert db.execute("SELECT address FROM companies WHERE id=?", (org,)).fetchone()[0] == "Unstructured"
        assert db.execute("SELECT deleted_at FROM companies WHERE id=?", (deleted,)).fetchone()[0] == "2025-01-03"
        assert db.execute("SELECT count(*) FROM organization_branches").fetchone()[0] == 0
    after = snapshot()
    assert {key for key in after if after[key] != before[key]} == {data.relative_to(root)}
    assert set(after) == set(before)
    company_storage.upgrade_schema(root)
    assert snapshot() == after and require_registration(root)["profile_id"] == identity
    assert init._module_plan(root, state, entries) == (False, ["places", "forge", "workflows"])
    assert get_node(root, original_node["node_uid"])["entity_uid"] == org
    assert Graph(root).resolve(person_ref) == original_person
    retained = relationships.get_relationship(root, retained_link["relationship_uid"], include_inactive=True)
    assert retained["source_node_uid"] in {original_node["node_uid"], original_person["node_uid"]}
    assert {retained[k] for k in ("source_node_uid", "target_node_uid")} == {
        original_node["node_uid"], original_person["node_uid"]}



@pytest.mark.parametrize("version", [1, 2])
def test_confirmed_transition_and_repeat_keep_historic_identity(tmp_path, tmp_path_factory, monkeypatch, version):
    from cerebro.core import initialization as init
    from cerebro.core.modules import list_modules, set_module_enabled
    from cerebro.core.profiles import require_registration

    root = make_workspace(tmp_path, company_version=1, include_execution=True)
    identity = require_registration(root)["profile_id"]
    person = contacts.create_contact(root, "Existing", email="private@example.org")
    set_module_enabled(root, "companies", False)
    private = root / ".cerebro"
    marker = private / "initialization.json"
    previous = init.VERSION_MODULES[version]
    historic_state = dict(version=version, root=str(root), profile_id=identity,
                          modules=list(previous), state="ready")
    write_fixture(marker, json.dumps(historic_state).encode())
    missing = [name for name in init.DEFAULT_MODULES if name not in previous]
    fixture_store = tmp_path_factory.mktemp("prepared-fixture")
    graph = private / "graph.sqlite3"
    with closing(sqlite3.connect(graph)) as db, db:
        for name in missing:
            (private / name).rename(fixture_store / name)
            (private / "modules" / name).rename(fixture_store / (name + "-receipt"))
            db.execute("DELETE FROM graph_modules WHERE module_name=?", (name,))

    other_owners = set(previous) - {"companies", "places", "contacts", "timeline"}
    def fixture_inventory(path):
        inventory = list_modules(path)
        for entry in inventory:
            if entry["name"] in other_owners:
                entry.update(status="installed", initialized=True)
        return inventory

    initializing_state = dict(version=4, root=str(root), profile_id=identity,
                              modules=list(init.DEFAULT_MODULES), state="initializing")

    def seed_module(path, name, *, allow_migrations):
        assert path == root and name == missing[len(prepared)] and allow_migrations is False
        assert json.loads(marker.read_text()) == initializing_state
        (fixture_store / name).rename(private / name)
        (fixture_store / (name + "-receipt")).rename(private / "modules" / name)
        graph_schemas = {"timeline": timeline_storage.SCHEMA_VERSION, "places": place_storage.SCHEMA_VERSION}
        if name in graph_schemas:
            with closing(sqlite3.connect(graph)) as db, db:
                db.execute("INSERT INTO graph_modules VALUES(?,?,'installed','stable','stable')", (name, graph_schemas[name]))
        prepared.append(name)

    prepared = []
    original_check = init._module_current
    monkeypatch.setattr(init, "list_modules", fixture_inventory)
    monkeypatch.setattr(init, "_module_current", lambda path, name: None if name in other_owners else original_check(path, name))
    monkeypatch.setattr(init, "install_module", seed_module)
    assert init.initialization_status(root)["state"] == "upgrade_required" and prepared == []
    assert json.loads(marker.read_text()) == historic_state
    assert init.initialize_workspace(root)["ready"] and prepared == missing
    assert json.loads(marker.read_text()) == {**initializing_state, "state": "ready"}
    assert next(entry for entry in list_modules(root) if entry["name"] == "companies")["disabled"]
    assert contacts.get_contact(root, person["id"])["email"] == "private@example.org"
    def snapshot():
        return {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}
    after = snapshot()
    assert init.initialize_workspace(root)["ready"] and prepared == missing
    assert snapshot() == after and require_registration(root)["profile_id"] == identity


def test_before_graph_commit_retry_foreign_id_and_generic_edge_visibility(root, tmp_path_factory, monkeypatch):
    from cerebro.recovery_validation import validate_snapshot
    prepare_directory_types(root, apply=True)
    company = organizations.create_company(root, name="Confirmed")
    here = places.create_place(root, name="Place")
    remote = make_workspace(tmp_path_factory.mktemp("foreign-directory"))
    elsewhere = places.create_place(remote, name="Place")
    graph = Graph(root)
    with pytest.raises(ModuleError):
        directory.link_branch(root, company["id"], elsewhere["id"])
    with pytest.raises(ModuleError) as owner_required:
        graph.relate("companies:company:" + company["id"], here["entity_ref"], "HAS_BRANCH_AT")
    assert owner_required.value.code == "directory_link_required"
    assert directory.list_branches(root, company["id"])["total"] == 0
    def interrupt(*args, **kwargs):
        raise OSError("synthetic interruption before Graph commit")
    with monkeypatch.context() as patch:
        patch.setattr(relationships, "create_relationship", interrupt)
        with pytest.raises(ModuleError) as partial:
            directory.link_branch(root, company["id"], here["id"])
        assert partial.value.code == "mutation_partial_commit"
    with pytest.raises(ModuleError) as pending:
        directory.list_branches(root, company["id"])
    uid = pending.value.details["relationship_uid"]
    assert graph.relations(node=here["entity_ref"], include_inactive=True) == []
    assert validate_snapshot(root, root)["state"] == "recoverable_pending"
    branch = directory.link_branch(root, company["id"], here["id"])
    assert uid == branch["relationship_uid"] and validate_snapshot(root, root)["state"] == "synchronized"
    assert graph.relations(node=here["entity_ref"])[0]["owner_state"] == "linked"
    places.set_deleted(root, here["id"], deleted=True)
    with pytest.raises(ModuleError):
        directory.link_lifecycle(root, company["id"], uid, kind="HAS_BRANCH_AT", action="end")
    assert not graph.relations(node="companies:company:" + company["id"])
    assert graph.relations(node=here["entity_ref"], include_inactive=True)[0]["status"] == "active"


def test_archive_validation_place_schema_and_unsafe_location(root):
    from cerebro.workspace_recovery import _validate_workspace
    place = places.create_place(root, name="Confirmed", longitude=0, latitude=0)
    assert _validate_workspace(root, root)["directory_recovery"]["state"] == "synchronized"
    source = root / ".cerebro/places/places.sqlite3"
    saved = source.with_suffix(".retained")
    source.rename(saved)
    source.symlink_to(saved)
    before = saved.read_bytes()
    with pytest.raises(ModuleError):
        places.update_place(root, place["id"], city="Changed")
    assert before == saved.read_bytes()
    source.unlink()
    saved.rename(source)
    with closing(sqlite3.connect(source)) as db, db:
        db.execute("CREATE TABLE unsupported(value)")
    before = source.read_bytes()
    with pytest.raises(ModuleError) as unsafe_schema:
        _validate_workspace(root, root)
    assert unsafe_schema.value.code == "invalid_places_schema" and source.read_bytes() == before


def test_authorized_deleted_missing_and_scoped_uid_denials(root):
    from cerebro.integrations.mcp_registry import production_registry
    from cerebro.native_tools import Effect, NativeToolEngine
    prepare_directory_types(root, apply=True)
    company = organizations.create_company(root, name="Scoped")
    place = places.create_place(root, name="Scoped Place")
    edge = directory.link_branch(root, company["id"], place["id"])["relationship_uid"]
    missing = str(uuid4())
    engine = NativeToolEngine(root, registry=production_registry(), allowed_modules={"places", "companies"},
                              allowed_effects={Effect.READ}, authorization_first=True)
    places.set_deleted(root, place["id"], deleted=True)
    for ref, code in ((place["entity_ref"], "place_deleted"), ("places:place:" + missing, "place_not_found")):
        assert engine.execute("cerebro_entity_get", dict(reference=ref))["error"]["code"] == code
    with invocation_scope({"companies"}, {"read"}):
        for uid in (edge, missing):
            with pytest.raises(ModuleError) as denied:
                relationships.get_relationship(root, uid, include_inactive=True)
            assert denied.value.code == "module_not_authorized"
    with invocation_scope({"companies", "contacts"}, {"read"}), pytest.raises(ModuleError) as scoped_missing:
        directory.directory_edge(root, company["id"], missing, "EMPLOYS")
    assert scoped_missing.value.code == "relationship_not_found"
    with pytest.raises(ModuleError) as absent:
        relationships.get_relationship(root, missing, include_inactive=True)
    assert absent.value.code == "relationship_not_found"


def test_confirmed_legacy_structuring_and_explicit_contact_place_type(root):
    prepare_directory_types(root, apply=True)
    company = organizations.create_company(root, name="Institution", address="Main 7", working_hours="Weekdays")
    place = places.create_place(root, name="Branch", address="Main 7")
    person = contacts.create_contact(root, "Independent")
    ref = f"contacts:contact:{person['id']}"
    graph = Graph(root)
    assert graph.relations(node=ref) == []
    with pytest.raises(ModuleError) as changed:
        directory.link_branch(root, company["id"], place["id"], expected_legacy_address="Main 8")
    assert changed.value.code == "legacy_source_changed" and directory.list_branches(root, company["id"])["total"] == 0
    arguments = (root, company["id"], place["id"])
    uid = directory.link_branch(*arguments, expected_legacy_address="Main 7")["relationship_uid"]
    assert directory.link_branch(*arguments, expected_legacy_address="Main 7")["relationship_uid"] == uid
    original = organizations.get_company(root, company["id"])
    fields = (root, company["id"], uid)
    with pytest.raises(ModuleError) as stale:
        directory.confirm_legacy_detail(*fields, field="working_hours", expected_value="Weekend")
    assert stale.value.code == "legacy_source_changed"
    for _ in range(2):
        assert directory.confirm_legacy_detail(*fields, field="working_hours", expected_value="Weekdays")["working_hours"] == "Weekdays"
    directory.update_branch(*fields, working_hours="9-17")
    with pytest.raises(ModuleError) as conflict:
        directory.confirm_legacy_detail(*fields, field="working_hours", expected_value="Weekdays")
    assert conflict.value.code == "legacy_target_conflict"
    assert directory.get_branch(*fields)["working_hours"] == "9-17"
    assert organizations.get_company(root, company["id"]) == original
    discover = {t["name"]: t for t in relationships.list_types(root)}
    assert discover["RELATED_TO"]["symmetric"] and discover["EMPLOYS"]["target_constraint"]["module_key"] == "contacts"
    with pytest.raises(ModuleError) as invalid:
        graph.relate(ref, place["entity_ref"], "EMPLOYS")
    assert invalid.value.code == "invalid_relationship_endpoint" and graph.relations(node=ref) == []
    linked = graph.relate(ref, place["entity_ref"], "RELATED_TO")
    assert graph.relations(node=ref)[0]["relationship_uid"] == linked["relationship_uid"]


def test_branch_rejects_noncanonical_place_id_before_reservation(root):
    from typer.testing import CliRunner
    from cerebro.core.main_router import app
    from cerebro.integrations.mcp_registry import production_registry
    from cerebro.native_tools import Effect, NativeToolEngine
    from cerebro.recovery_validation import validate_snapshot

    prepare_directory_types(root, apply=True)
    org = organizations.create_company(root, name="Selected")["id"]
    control = organizations.create_company(root, name="Unchanged")["id"]
    place = places.create_place(root, name="Shared place")
    identifier = place["id"]
    retained = directory.link_branch(root, control, identifier)["relationship_uid"]
    directory.set_channel(root, control, relationship_uid=retained, purpose="complaint", kind="email",
                          value="control@example.org")

    def source_bytes():
        return {p.relative_to(root): p.read_bytes() for p in root.rglob("*.sqlite3")}

    before = source_bytes()
    for token in (identifier.replace("-", "%2D"), identifier.replace("-", ""), "{" + identifier + "}",
                  "00000000-AAAA-4000-8000-000000000000", " " + identifier, place["entity_ref"]):
        with pytest.raises(ModuleError) as rejected:
            directory.link_branch(root, org, token)
        assert source_bytes() == before, token
        assert rejected.value.code == "invalid_uuid", token
    encoded = identifier.replace("-", "%2D")
    result = CliRunner().invoke(app, ["-d", str(root), "organizations", "branch-link", org, encoded])
    assert result.exit_code == 1 and json.loads(result.stderr)["code"] == "invalid_uuid"
    engine = NativeToolEngine(root, registry=production_registry(), allowed_modules={"companies", "places"},
                              allowed_effects={Effect.READ, Effect.WRITE}, authorization_first=True)
    rejected = engine.execute("cerebro_companies_branch_link", {"company_id": org, "place_id": encoded})
    assert rejected["status"] == "rejected" and rejected["error"]["code"] == "invalid_uuid"
    assert source_bytes() == before
    assert directory.list_branches(root, org)["total"] == 0
    branch = directory.link_branch(root, org, identifier)
    repeated = directory.link_branch(root, org, identifier)
    assert repeated == branch and branch["relationship_uid"] != retained
    assert branch["place"]["id"] == branch["relationship"]["target"]["entity_uid"] == identifier
    assert not branch["channels"] and directory.list_branches(root, org)["total"] == 1
    assert directory.get_branch(root, control, retained)["channels"][0]["value"] == "control@example.org"
    assert validate_snapshot(root, root)["state"] == "synchronized"


@pytest.mark.parametrize("action", ["update", "delete", "restore"])
def test_place_retry_reports_pending_until_outbox_is_delivered(root, monkeypatch, action):
    from cerebro.core.graph.registry import get_node
    from cerebro.integrations.mcp_registry import production_registry
    from cerebro.native_tools import Effect, NativeToolEngine

    place = places.create_place(root, name="Harbor")
    uid = place["id"]
    if action == "restore":
        places.set_deleted(root, uid, deleted=True)
    original = places.get_place(root, uid, include_deleted=True)
    old_node = Graph(root).resolve(place["entity_ref"])
    engine = NativeToolEngine(root, registry=production_registry(), allowed_modules={"places"},
                              allowed_effects={Effect.READ, Effect.WRITE}, authorization_first=True)
    tool, fields = (("cerebro_places_update", {"name": "New harbor"}) if action == "update" else
                    ("cerebro_places_lifecycle", {"action": action, "expected_updated_at": original["updated_at"]}))
    def invoke():
        return engine.execute(tool, {"place_id": uid, **fields})

    def outbox():
        with place_storage.transaction(root) as db:
            return dict(db.execute("SELECT entity_uid,revision FROM graph_outbox"))

    def fail_delivery(self, module):
        assert module == "places"
        raise OSError("Synthetic Graph delivery unavailable")

    with monkeypatch.context() as fault:
        fault.setattr(Graph, "sync", fail_delivery)
        first = invoke()
        assert first["status"] == "committed_pending_sync" and first["error"]["code"] == "graph_sync_pending"
        assert first["data"] == {"id": uid, "entity_ref": place["entity_ref"]}
        committed = places.get_place(root, uid, include_deleted=True)
        assert committed["updated_at"] != original["updated_at"] and committed["created_at"] == original["created_at"]
        waiting = outbox()
        assert waiting.keys() == {uid} and get_node(root, old_node["node_uid"])["updated_at"] == old_node["updated_at"]
        retry = invoke()
        assert retry["status"] == first["status"] and retry["error"]["code"] == first["error"]["code"]
        assert retry["data"] == first["data"] and outbox() == waiting
        assert places.get_place(root, uid, include_deleted=True) == committed

    healthy = invoke()
    assert healthy["status"] == "ok" and healthy["data"] == committed and outbox() == {}
    node = get_node(root, old_node["node_uid"])
    assert (node["entity_uid"], node["updated_at"], node["deleted_at"]) == (uid, committed["updated_at"], committed["deleted_at"])
    assert node["status"] == ("soft_deleted" if action == "delete" else "active")
    with monkeypatch.context() as guard:
        guard.setattr(Graph, "sync", lambda *_: pytest.fail("A healthy no-op has no delivery to attempt"))
        assert invoke() == healthy
    assert places.list_places(root, include_deleted=True)["total"] == 1


def _pending_branch(root, org, place, monkeypatch, *, after_commit=False):
    original = relationships.create_relationship
    def interrupt(*args, **kwargs):
        if after_commit:
            original(*args, **kwargs)
        raise OSError("Synthetic branch interruption")

    with monkeypatch.context() as fault:
        fault.setattr(relationships, "create_relationship", interrupt)
        with pytest.raises(ModuleError) as interrupted:
            directory.link_branch(root, org, place)
    assert interrupted.value.code == "mutation_partial_commit"
    with pytest.raises(ModuleError) as pending:
        directory.list_branches(root, org)
    assert pending.value.code == "directory_link_pending"
    return pending.value.details["relationship_uid"]


@pytest.mark.parametrize(("column", "replacement"), [
    ("source_node_uid", "other_org"), ("target_node_uid", "other_place"),
    ("target_node_uid", "org"), ("source_node_uid", "missing"), ("target_node_uid", "missing"),
])
def test_recovery_rejects_wrong_reserved_node_before_edge(root, monkeypatch, column, replacement):
    from cerebro.recovery_validation import GraphIdentityConflict, validate_snapshot

    prepare_directory_types(root, apply=True)
    org, other_org = [organizations.create_company(root, name="Organization")["id"] for _ in range(2)]
    place, other_place = [places.create_place(root, name="Place") for _ in range(2)]
    graph = Graph(root)
    candidates = {"org": graph.resolve("companies:company:" + org)["node_uid"],
                  "other_org": graph.resolve("companies:company:" + other_org)["node_uid"],
                  "other_place": graph.resolve(other_place["entity_ref"])["node_uid"], "missing": uuid4().hex}
    uid = _pending_branch(root, org, place["id"], monkeypatch)
    assert validate_snapshot(root, root)["state"] == "recoverable_pending"
    assert graph.relations(node=place["entity_ref"], include_inactive=True) == []
    data = root / ".cerebro/companies/companies.sqlite3"
    with closing(sqlite3.connect(data)) as db, db:
        db.execute(f"UPDATE organization_branches SET {column}=? WHERE relationship_uid=?", (candidates[replacement], uid))
    before = {path: path.read_bytes() for path in root.rglob("*.sqlite3")}
    with pytest.raises(GraphIdentityConflict):
        validate_snapshot(root, root)
    assert all(path.read_bytes() == contents for path, contents in before.items())


@pytest.mark.parametrize("stage", ["before_graph", "after_graph", "linked"])
def test_recovery_retains_directory_nodes_across_lifecycle(root, monkeypatch, stage):
    from cerebro.core.modules import set_module_enabled
    from cerebro.recovery_validation import validate_snapshot

    prepare_directory_types(root, apply=True)
    org = organizations.create_company(root, name="Company")["id"]
    place = places.create_place(root, name="Original")
    if stage == "linked":
        uid = directory.link_branch(root, org, place["id"])["relationship_uid"]
    else:
        uid = _pending_branch(root, org, place["id"], monkeypatch, after_commit=stage == "after_graph")
    expected = "synchronized" if stage == "linked" else "recoverable_pending"
    def check():
        assert validate_snapshot(root, root)["state"] == expected
        with closing(sqlite3.connect(root / ".cerebro/graph.sqlite3")) as db:
            count = db.execute("SELECT count(*) FROM graph_relationships WHERE relationship_uid=?", (uid,)).fetchone()[0]
            assert count == int(stage != "before_graph")
    check()
    places.set_deleted(root, place["id"], deleted=True)
    organizations.delete_company(root, org)
    check()
    for module in ("places", "companies"):
        set_module_enabled(root, module, False)
    check()


def test_recovery_distinguishes_absent_node_store_and_unreadable_graph(root, monkeypatch):
    from cerebro import recovery_validation as recovery

    prepare_directory_types(root, apply=True)
    org = organizations.create_company(root, name="Organization")["id"]
    graph = root / ".cerebro/graph.sqlite3"
    graph_before_place = graph.read_bytes()
    place = places.create_place(root, name="Place")
    target_uid = Graph(root).resolve(place["entity_ref"])["node_uid"]
    uid = _pending_branch(root, org, place["id"], monkeypatch)
    source = root / ".cerebro/places/places.sqlite3"
    retained = source.with_suffix(".saved")
    source.rename(retained)
    without_places = recovery.validate_snapshot(root, root)
    assert without_places["state"] == "recoverable_incomplete"
    assert {"code": "MISSING_AUTHORITATIVE_DATABASE", "module": "places"} in without_places["issues"]
    assert not any(issue["code"] == "MISSING_BRANCH_NODE" for issue in without_places["issues"])
    retained.rename(source)
    # Use the same workspace's earlier synthetic Graph with no such Place node.
    graph.write_bytes(graph_before_place)
    state = recovery.validate_snapshot(root, root)
    assert state["state"] == "recoverable_incomplete"
    assert {"code": "MISSING_BRANCH_NODE", "module": "places", "relationship_uid": uid, "node_uid": target_uid} in state["issues"]
    original_connect = recovery._connect
    def unreadable(path):
        if path == graph:
            raise PermissionError("Synthetic unreadable Graph")
        return original_connect(path)
    with monkeypatch.context() as fault:
        fault.setattr(recovery, "_connect", unreadable)
        with pytest.raises(PermissionError):
            recovery.validate_snapshot(root, root)
    graph.rename(graph.with_suffix(".saved"))
    absent = recovery.validate_snapshot(root, root)
    assert absent["state"] == "recoverable_incomplete"
    assert {"code": "MISSING_GRAPH_DATABASE", "module": "places"} in absent["issues"]
    assert not any(issue["code"] == "MISSING_BRANCH_NODE" for issue in absent["issues"])
