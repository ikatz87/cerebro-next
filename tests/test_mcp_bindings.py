"""A3 persistent grants, live invalidation and workspace isolation."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from types import SimpleNamespace

from mcp.types import CallToolRequestParams
import pytest

from test_mcp_server import managed as managed

from cerebro.core import modules, profiles, workspaces
from cerebro.integrations import mcp_bindings as bindings, mcp_server
from cerebro.modules.notes import service, queries


@pytest.fixture
def environment(tmp_path, monkeypatch):
    for key in ("HOME", "XDG_CONFIG_HOME", "XDG_STATE_HOME", "XDG_DATA_HOME"):
        directory = tmp_path / key.lower()
        directory.mkdir(mode=0o700)
        monkeypatch.setenv(key, str(directory))
    monkeypatch.chdir(tmp_path)
    prefix = tmp_path / "installation"
    prefix.mkdir(mode=0o700)
    receipt = prefix / "next-installation.json"
    receipt.write_text(json.dumps({"prefix": str(prefix)}))
    receipt.chmod(0o600)
    roots = []
    for name in ("First", "Second"):
        root = tmp_path / name
        root.mkdir(mode=0o700)
        workspaces.register(name, root)
        modules.install_new_workspace_module(root, "notes")
        roots.append(root)
    return SimpleNamespace(prefix=prefix, first=roots[0], second=roots[1])


def grant(env, *, root=None, client="client-one", modules=("notes",), **kwargs):
    return bindings.authorize(env.prefix, root or env.first, client, list(modules), **kwargs)


def server(env, binding, **kwargs):
    return mcp_server.create_server(Path(binding["workspace_path"]), binding=binding,
                                    install_prefix=env.prefix, **kwargs)


async def call(instance, name, /, **arguments):
    result = await instance.get_request_handler("tools/call").handler(
        None, CallToolRequestParams(name=name, arguments=arguments))
    assert json.loads(result.content[0].text) == result.structured_content
    assert result.is_error == (result.structured_content["status"] != "ok")
    return result.structured_content


async def discover(instance):
    return (await instance.get_request_handler("tools/list").handler(None, None)).tools


def test_cli_cannot_use_a_binding_id_or_read_its_data_implicitly(environment, capsys):
    from cerebro.next_cli import main

    env = environment
    binding = grant(env, allow_write=True)
    private_title = "Synthetic MCP record"
    stored = asyncio.run(call(server(env, binding, allow_write=True), "cerebro_notes_create",
                              title=private_title, content="Bound workspace only"))
    assert stored["status"] == "ok"
    workspaces.activate("First")
    for selectors, expected in (([], "workspace_not_registered"), (["-w", binding["id"]], "workspace_not_found")):
        with pytest.raises(SystemExit) as stopped:
            main(env.first, ["--json", *selectors, "notes", "list"], install_prefix=env.prefix)
        output = capsys.readouterr()
        assert stopped.value.code != 0 and expected in output.err
        assert private_title not in output.out + output.err


def test_persistence_identity_and_no_cli_activation_dependency(environment, monkeypatch):
    env = environment
    first = grant(env, allow_write=True)
    second = grant(env, root=env.second, client="client-two", allow_write=True)
    with bindings.store() as state:
        assert state["bindings"] == [first, second]
    assert first["schema_version"] == first["revision"] == 1
    assert first["workspace_uuid"] == profiles.require_registration(env.first)["profile_id"]
    assert first["workspace_path"] == str(env.first)
    assert first["owner_uid"] == profiles.require_registration(env.first)["uid"]
    assert first["installation"] == second["installation"]
    assert first["id"] != second["id"]
    assert bindings.config_path().stat().st_mode & 0o777 == 0o600
    one, two = server(env, first, allow_write=True), server(env, second, allow_write=True)

    async def check():
        workspaces.activate("Second")
        monkeypatch.chdir(env.second)
        # An unrelated child directory cannot redirect the owner CLI or a binding.
        (env.second / "workspace").mkdir(mode=0o700)
        assert workspaces.select() == env.second
        a = await call(one, "cerebro_notes_create", title="Only A", content="first")
        b = await call(two, "cerebro_notes_create", title="Only B", content="second")
        assert a["status"] == b["status"] == "ok"
        workspaces.activate("First")
        assert (await call(two, "cerebro_notes_get", note_id=b["data"]["id"]))["data"]["title"] == "Only B"
        assert (await call(one, "cerebro_notes_get", note_id=b["data"]["id"]))["status"] == "rejected"
        # A restart resolves persistent UUID/path, never the administrative alias.
        with workspaces._registry(write=True) as state:
            state["workspaces"][0]["name"] = "Renamed"
        with bindings.validated(env.prefix, first["id"]) as persisted:
            restarted = server(env, persisted)
        assert (await call(restarted, "cerebro_notes_get", note_id=a["data"]["id"]))["status"] == "ok"
    asyncio.run(check())


def test_effects_modules_transport_and_no_implicit_new_grants(environment):
    env = environment
    binding = grant(env)
    reader = server(env, binding)
    note = service.create_note(env.first, title="Read", content="Only")

    async def check():
        assert all(t.annotations.read_only_hint for t in await discover(reader))
        assert (await call(reader, "cerebro_notes_get", note_id=note["id"]))["status"] == "ok"
        assert (await call(reader, "cerebro_notes_create", title="Denied", content="No"))["error"]["code"] == "not_authorized"
        assert (await call(reader, "cerebro_tasks_search"))["error"]["code"] == "module_not_authorized"
        assert (await call(reader, "cerebro_notes_get", note_id=note["id"], workspace=str(env.second)))["error"]["code"] == "invalid_arguments"
        modules.install_new_workspace_module(env.first, "tasks")
        assert all(t.name.startswith("cerebro_notes_") or t.name in {"cerebro_capabilities", "cerebro_search", "cerebro_entity_get", "cerebro_graph_context"} for t in await discover(reader))
        modules.set_module_enabled(env.first, "tasks", False)
        modules.set_module_enabled(env.first, "tasks", True)
        assert (await call(reader, "cerebro_tasks_search"))["error"]["code"] == "module_not_authorized"
        modules.set_module_enabled(env.first, "notes", False)
        assert {t.name for t in await discover(reader)} == {"cerebro_capabilities", "cerebro_search", "cerebro_entity_get", "cerebro_graph_context"}
        assert (await call(reader, "cerebro_notes_get", note_id=note["id"]))["error"]["code"] == "module_not_authorized"
        modules.set_module_enabled(env.first, "notes", True)
        assert (await call(reader, "cerebro_notes_get", note_id=note["id"]))["status"] == "ok"
    asyncio.run(check())
    with pytest.raises(ValueError, match="write access exceeds"):
        server(env, binding, allow_write=True)
    with pytest.raises(ValueError, match="modules exceed"):
        server(env, binding, modules=["tasks"])
    writable = grant(env, identity=binding["id"], allow_write=True)
    narrowed = server(env, writable)
    assert asyncio.run(call(narrowed, "cerebro_notes_create", title="Denied", content="Read transport"))["error"]["code"] == "not_authorized"


def test_revisions_and_permanent_revocation(environment):
    env = environment
    initial = grant(env, allow_write=True)
    old = server(env, initial, allow_write=True)
    replacement = grant(env, identity=initial["id"])
    assert replacement["revision"] == 2
    assert asyncio.run(call(old, "cerebro_notes_create", title="Denied", content="Stale"))["error"]["code"] == "binding_invalid"
    with pytest.raises(profiles.ProfileError, match="changed"):
        with bindings.validated(env.prefix, initial["id"], expected=initial):
            pass
    current = server(env, replacement)
    revoked = bindings.revoke(env.prefix, initial["id"])
    assert revoked["revision"] == 3 and revoked["state"] == "revoked"
    assert asyncio.run(call(current, "cerebro_notes_search", query="x"))["error"]["code"] == "binding_invalid"
    with pytest.raises(profiles.ProfileError, match="revoked"):
        bindings.configuration(env.prefix, initial["id"])
    with pytest.raises(profiles.ProfileError, match="permanently revoked"):
        grant(env, identity=initial["id"])
    assert bindings.revoke(env.prefix, initial["id"]) == revoked
    restored = grant(env)
    assert restored["id"] != initial["id"] and restored["revision"] == 1
    assert asyncio.run(call(current, "cerebro_notes_search", query="x"))["error"]["code"] == "binding_invalid"
    assert asyncio.run(call(server(env, restored), "cerebro_notes_search", query="x"))["status"] == "ok"


def test_sharing_requires_explicit_grant_even_readonly(environment):
    env = environment
    grant(env)
    with pytest.raises(profiles.ProfileError) as problem:
        grant(env, client="other-client")
    assert problem.value.code == "sharing_authorization_required"
    shared = grant(env, client="other-client", share=True)
    assert shared["sharing_authorized"]
    with pytest.raises(profiles.ProfileError, match="sharing"):
        grant(env, identity=shared["id"], client="other-client")
    assert grant(env, identity=shared["id"], client="other-client", share=True)["revision"] == 2
    with pytest.raises(profiles.ProfileError, match="reassigned"):
        grant(env, identity=shared["id"], root=env.second, client="other-client", share=True)


@pytest.mark.parametrize("change", ["uuid", "path", "owner", "missing", "symlink", "installation"])
def test_identity_mismatch_fails_without_fallback(environment, change):
    env = environment
    binding = grant(env)
    instance = server(env, binding)
    workspaces.activate("Second")
    metadata = env.first / ".cerebro/profile.json"
    if change in {"uuid", "owner", "path"}:
        record = json.loads(metadata.read_text())
        if change == "uuid":
            record["profile_id"] = profiles.require_registration(env.second)["profile_id"]
        elif change == "owner":
            record["uid"] += 1
        else:
            record["root"] = str(env.second)
        metadata.write_text(json.dumps(record))
    elif change == "missing":
        env.first.rename(env.first.with_name("Moved"))
    elif change == "symlink":
        env.first.rename(env.first.with_name("Moved"))
        env.first.symlink_to(env.second, target_is_directory=True)
    else:
        receipt = env.prefix / "next-installation.json"
        receipt.rename(env.prefix / "retained-receipt.json")
        receipt.write_text(json.dumps({"prefix": str(env.prefix)}))
        receipt.chmod(0o600)
    assert asyncio.run(call(instance, "cerebro_notes_search", query="x"))["error"]["code"] == "binding_invalid"
    with pytest.raises((profiles.ProfileError, OSError)):
        with bindings.validated(env.prefix, binding["id"]):
            pass


@pytest.mark.parametrize("corrupt", ["schema", "revision", "effects", "wildcard", "all", "permissions", "symlink"])
def test_unsafe_or_malformed_store_is_rejected(environment, corrupt):
    env = environment
    binding = grant(env)
    path = bindings.config_path()
    if corrupt in {"permissions", "symlink"}:
        if corrupt == "permissions":
            path.chmod(0o644)
        else:
            target = path.with_name("retained.json")
            path.rename(target)
            path.symlink_to(target)
    else:
        state = json.loads(path.read_text())
        if corrupt == "schema":
            state["schema_version"] = 2
        else:
            key, value = {"revision": ("revision", True), "effects": ("effects", ["admin"]),
                          "wildcard": ("modules", ["*"]), "all": ("modules", ["all"])}[corrupt]
            state["bindings"][0][key] = value
        path.write_text(json.dumps(state))
    with pytest.raises((profiles.ProfileError, OSError)):
        with bindings.validated(env.prefix, binding["id"]):
            pass


def test_generic_configuration_and_consent(environment, capsys):
    env = environment
    arguments = ["binding", "create", "--workspace", "First", "--client-profile", "generic:work", "--module", "notes"]
    with pytest.raises(SystemExit):
        mcp_server.serve(env.second, arguments, install_prefix=env.prefix)
    result = json.loads(capsys.readouterr().out)
    assert result["code"] == "confirmation_required"
    assert not bindings.config_path().exists()
    mcp_server.serve(env.second, [*arguments, "--yes"], install_prefix=env.prefix)
    created = json.loads(capsys.readouterr().out)["data"]
    mcp_server.serve(env.second, ["config", "--binding", created["id"]], install_prefix=env.prefix)
    configuration = json.loads(capsys.readouterr().out)["data"]
    entry = configuration["mcpServers"]["cerebro"]
    assert entry["command"] == str(env.prefix / "bin/cerebro")
    assert entry["args"] == ["mcp", "serve", "--binding", created["id"]]
    assert entry["env"] == {"HOME": str(Path.home())}
    assert bindings.authorize(env.prefix, env.first, "generic:work", ["all"])["modules"] == ["notes"]


def test_serialized_authorization_blocks_revocation_until_operation_completes(environment):
    from threading import Event
    env = environment
    binding = grant(env)
    entered, release, revoking = Event(), Event(), Event()

    def operation():
        with bindings.validated(env.prefix, binding["id"], expected=binding):
            entered.set()
            assert release.wait(3)

    def revoke():
        revoking.set()
        return bindings.revoke(env.prefix, binding["id"])

    with ThreadPoolExecutor(2) as pool:
        running = pool.submit(operation)
        assert entered.wait(3)
        pending = pool.submit(revoke)
        assert revoking.wait(3)
        assert not pending.done()
        release.set()
        running.result(timeout=3)
        assert pending.result(timeout=3)["state"] == "revoked"


def test_concurrent_cli_service_and_mcp_preserve_all_writes(environment):
    from cerebro.recovery_snapshots import generations
    from cerebro.recovery_storage import RecoveryStorage, RecoveryStorageError

    env = environment
    binding = grant(env, allow_write=True)
    instance = server(env, binding, allow_write=True)
    identity = profiles.require_registration(env.first)["profile_id"]
    before = len(generations(identity)["valid"])

    def cli_writes():
        acknowledged = []
        for index in range(8):
            try:
                acknowledged.append(service.create_note(env.first, title=f"CLI {index}", content="synthetic"))
            except RecoveryStorageError as error:
                # REC-1 UUID locks are deliberately fail-fast. A rejected
                # contender has not changed domain data and must not be retried.
                assert error.code == "recovery_busy"
                assert error.details["domain_changes_may_be_committed"] is False
        return acknowledged

    async def check():
        acknowledged = []
        with ThreadPoolExecutor(1) as pool:
            pending = pool.submit(cli_writes)
            for index in range(8):
                result = await call(instance, "cerebro_notes_create", title=f"MCP {index}", content="synthetic")
                if result["status"] == "ok":
                    acknowledged.append(result["data"])
                else:
                    assert result["status"] == "rejected", result
                    assert result["error"]["code"] == "recovery_busy", result
                    assert result["error"]["domain_changes_may_be_committed"] is False
            return acknowledged + pending.result(timeout=10)

    acknowledged = asyncio.run(check())
    assert acknowledged
    records = queries.list_notes(env.first, limit=100)
    assert records["matching_count"] == len(acknowledged)
    assert {(item["id"], item["title"]) for item in records["items"]} == {
        (item["id"], item["title"]) for item in acknowledged}
    report = generations(identity)
    assert not report["invalid"]
    assert len(report["valid"]) == before + len(acknowledged)
    with RecoveryStorage().workspace(identity) as recovery:
        assert recovery.pending() is None


def test_graph_wide_tools_do_not_expand_partial_module_grants(environment):
    from cerebro.modules.companies import service as companies
    from cerebro.modules.contacts import create_contact

    env = environment
    modules.install_new_workspace_module(env.first, "companies")
    modules.install_new_workspace_module(env.first, "contacts")
    company = companies.create_company(env.first, name="Granted company")
    contact = create_contact(env.first, name="Restricted person")
    partial = grant(env, modules=["companies"], allow_write=True)
    instance = server(env, partial, allow_write=True)

    async def check():
        names = {tool.name for tool in await discover(instance)}
        assert {"cerebro_companies_create", "cerebro_companies_relationships", "cerebro_companies_relate"} <= names
        allowed = await call(instance, "cerebro_companies_relationships", company_id=company["id"])
        assert allowed["status"] == "ok"
        denied = await call(instance, "cerebro_companies_relate", company_id=company["id"],
                            target=f"contacts:contact:{contact['id']}", relation_type="RELATED_TO")
        assert denied["error"]["code"] == "module_not_authorized"
        assert denied["error"]["retryability"] == "never"
        complete = grant(env, modules=["all"], allow_write=True, identity=partial["id"])
        expanded = server(env, complete, allow_write=True)
        names = {tool.name for tool in await discover(expanded)}
        assert "cerebro_context_contacts" in names
        linked = await call(expanded, "cerebro_companies_relate", company_id=company["id"],
                            target=f"contacts:contact:{contact['id']}", relation_type="RELATED_TO")
        assert linked["status"] == "ok"
    asyncio.run(check())


def test_live_stdio_uses_generic_configuration(environment, managed):
    from mcp import Client
    from mcp.client.stdio import StdioServerParameters
    # Reuse the existing trusted managed launcher fixture, not a transport mock.
    launcher, legacy_workspace = managed
    env = environment
    prefix = launcher.parent.parent
    binding = bindings.authorize(prefix, env.first, "stdio:one", ["notes"], allow_write=True)
    entry = next(iter(bindings.configuration(prefix, binding["id"])["mcpServers"].values()))
    # The explicit binding must work even when the legacy destination disappears.
    legacy_workspace.rename(legacy_workspace.with_name("retained-workspace"))

    async def check():
        async with asyncio.timeout(20):
            async with Client(StdioServerParameters(**entry, cwd=str(env.second)), read_timeout_seconds=5) as client:
                names = {tool.name for tool in (await client.list_tools()).tools}
                assert "cerebro_notes_create" in names
                response = await client.call_tool("cerebro_notes_create", {"title": "Stdio", "content": "Only first"})
                assert response.structured_content["status"] == "ok"
                workspaces.activate("Second")
                assert (await client.call_tool("cerebro_notes_search", {"query": "Stdio"})).structured_content["data"]["matching_count"] == 1
                bindings.revoke(prefix, binding["id"])
                assert (await client.call_tool("cerebro_notes_search", {"query": "Stdio"})).structured_content["error"]["code"] == "binding_invalid"
    asyncio.run(check())
    assert queries.list_notes(env.second)["matching_count"] == 0


@pytest.mark.parametrize("existing", [False, True])
def test_failed_publication_restores_previous_grants(environment, monkeypatch, existing):
    env = environment
    original = grant(env) if existing else None
    publish = bindings._publish_file
    calls = 0

    def fail_after_replace(*args, **kwargs):
        nonlocal calls
        calls += 1
        publish(*args, **kwargs)
        if calls == 1:
            raise OSError("Simulated directory fsync failure")

    monkeypatch.setattr(bindings, "_publish_file", fail_after_replace)
    with pytest.raises(OSError):
        grant(env, allow_write=True, identity=original["id"] if original else None)
    with bindings.store() as state:
        assert state["bindings"] == ([original] if original else [])


def test_installed_verification_harness_uses_real_launcher(managed, tmp_path):
    import subprocess
    import sys
    script = Path(__file__).resolve().parents[1] / "scripts/check_mcp_bindings.py"
    # The synthetic managed launcher uses this checkout, not an installed wheel.
    # Expose the same package to the Notes fixture only in this source test.
    bootstrap = (
        "import runpy, sys\n"
        "sys.path.insert(0, sys.argv.pop(1))\n"
        "import cerebro\n"
        "sys.path.pop(0)\n"
        "runpy.run_path(sys.argv.pop(1), run_name='__main__')\n"
    )
    result = subprocess.run([sys.executable, "-I", "-B", "-c", bootstrap, str(script.parents[1]),
                             str(script), "--launcher", str(managed[0])],
                            cwd=tmp_path, text=True, capture_output=True, timeout=120)
    assert result.returncode == 0, (result.stdout, result.stderr)
    report = json.loads(result.stdout)
    assert report["status"] == "ok"
    assert "disabled modules hidden and rejected; enable preserves fixed grants" in report["checks"]


def test_server_rejects_mismatched_trusted_workspace(environment):
    env = environment
    binding = grant(env)
    with pytest.raises(ValueError, match="workspace differs"):
        mcp_server.create_server(env.second, binding=binding, install_prefix=env.prefix)


def test_unavailable_modules_cannot_receive_grants(environment):
    env = environment
    for selection in (["unknown"], ["tasks"], ["all", "notes"]):
        with pytest.raises(profiles.ProfileError, match="available MCP modules"):
            grant(env, modules=selection)
    modules.set_module_enabled(env.first, "notes", False)
    with pytest.raises(profiles.ProfileError, match="available MCP modules"):
        grant(env)
    with bindings.store() as state:
        assert state["bindings"] == []


def test_bound_publication_failure_is_explicit_and_preserves_grant(environment, monkeypatch):
    import errno
    import sqlite3

    from cerebro import recovery_snapshots

    env = environment
    binding = grant(env, allow_write=True)
    instance = server(env, binding, allow_write=True)
    identity = profiles.require_registration(env.first)["profile_id"]
    previous = recovery_snapshots.generations(identity)

    def full(*args, **kwargs):
        raise OSError(errno.ENOSPC, "Synthetic publication disk full")

    monkeypatch.setattr(recovery_snapshots, "_snapshot_locked", full)

    async def check():
        result = await call(instance, "cerebro_notes_create", title="Committed once", content="Preserve")
        assert result["status"] == "error", result
        assert result["error"]["code"] == "recovery_publication_failed", result
        assert result["error"]["domain_changes_may_be_committed"] is True
        assert result["error"]["retry_original_operation"] is False
        with sqlite3.connect(env.first / ".cerebro/notes/notes.sqlite3") as db:
            rows = db.execute("SELECT id, title FROM notes").fetchall()
        assert len(rows) == 1 and rows[0][1] == "Committed once"
        # A recovery failure does not revoke or invalidate the persistent grant.
        inspected = await call(instance, "cerebro_notes_get", note_id=rows[0][0])
        assert inspected["status"] == "ok", inspected
        blocked = await call(instance, "cerebro_notes_create", title="Must not run", content="No replay")
        assert blocked["error"]["code"] == "recovery_pending", blocked
        assert blocked["error"]["retry_original_operation"] is False
        with sqlite3.connect(env.first / ".cerebro/notes/notes.sqlite3") as db:
            assert db.execute("SELECT count(*) FROM notes").fetchone()[0] == 1

    asyncio.run(check())
    assert recovery_snapshots.generations(identity) == previous


def test_stale_binding_owner_revocation_and_manual_reconnection(environment, managed):
    import subprocess

    from mcp import Client
    from mcp.client.stdio import StdioServerParameters

    launcher, _ = managed
    prefix = launcher.parent.parent

    def cli(*args, code=None):
        result = subprocess.run([launcher, "mcp", *args], capture_output=True, text=True, timeout=20)
        payload = json.loads(result.stdout)
        assert result.returncode == (1 if code else 0), (payload, result.stderr)
        if code:
            assert payload["code"] == code
            return result
        return payload["data"]

    def create(profile, *options):
        return cli("binding", "create", "--workspace", "First", "--client-profile",
                   profile, "--module", "notes", "--yes", *options)

    original = create("before", "--allow-write")
    identity = original["id"]
    previous_installation = original["installation"]["id"]
    assert cli("binding", "show", identity)["status"] == "active"
    previous_entry = cli("config", "--binding", identity)["mcpServers"]["cerebro"]

    # Model a clean reinstall at the same prefix with a newly created receipt.
    receipt = prefix / "next-installation.json"
    replacement = receipt.with_suffix(".replacement")
    replacement.write_bytes(receipt.read_bytes())
    replacement.chmod(0o600)
    replacement.replace(receipt)

    assert cli("binding", "list")[0]["status"] == "stale"
    cli("config", "--binding", identity, code="binding_mismatch")
    stale_server = subprocess.run([previous_entry["command"], *previous_entry["args"]],
                                  capture_output=True, text=True, timeout=10)
    assert stale_server.returncode != 0 and not stale_server.stdout
    assert "installation identity differs" in stale_server.stderr
    cli("binding", "revoke", identity, "--yes", code="binding_mismatch")
    stale_revoke = ("binding", "revoke", identity, "--expected-installation-id", previous_installation)
    preview = cli(*stale_revoke, code="confirmation_required")
    assert json.loads(preview.stderr)["plan"]["binding"]["status"] == "stale"
    unrelated = cli("binding", "create", "--workspace", "Second", "--client-profile",
                    "unrelated", "--module", "notes", "--yes")
    cli("binding", "create", "--workspace", "First", "--client-profile", "after",
        "--module", "notes", "--yes", code="sharing_authorization_required")
    current_installation = unrelated["installation"]["id"]
    cli("binding", "revoke", identity, "--expected-installation-id", current_installation,
        "--yes", code="binding_mismatch")
    cli("binding", "revoke", unrelated["id"], "--expected-installation-id", current_installation,
        "--yes", code="binding_mismatch")
    assert cli("binding", "show", identity)["revision"] == original["revision"]

    path = bindings.config_path()
    foreign = json.loads(path.read_text())
    foreign["bindings"][0]["owner_uid"] += 1
    saved = path.read_bytes()
    path.write_text(json.dumps(foreign))
    cli(*stale_revoke, "--yes", code="invalid_binding")
    assert json.loads(path.read_text()) == foreign
    path.write_bytes(saved)

    revoked = cli(*stale_revoke, "--yes")
    assert revoked["revision"] == original["revision"] + 1
    assert cli(*stale_revoke, "--yes") == revoked
    assert cli("binding", "show", identity)["status"] == "revoked"
    cli("config", "--binding", identity, code="binding_revoked")
    cli("binding", "update", identity, "--workspace", "First", "--client-profile", "before",
        "--module", "notes", "--yes", code="binding_revoked")
    assert cli("binding", "show", unrelated["id"]) == {**unrelated, "status": "active"}

    fresh = create("after")
    assert fresh["id"] != identity and fresh["revision"] == 1
    assert fresh["installation"]["id"] == current_installation
    assert fresh["modules"] == ["notes"] and fresh["effects"] == ["read"]
    entry = cli("config", "--binding", fresh["id"])["mcpServers"]["cerebro"]
    entry["env"]["XDG_STATE_HOME"] = str(environment.first.parent / "xdg_state_home")

    async def check():
        async with Client(StdioServerParameters(**entry), read_timeout_seconds=5) as client:
            names = {tool.name for tool in (await client.list_tools()).tools}
            assert "cerebro_notes_search" in names and "cerebro_notes_create" not in names
            result = await client.call_tool("cerebro_notes_search", {"query": "synthetic"})
            assert result.structured_content["status"] == "ok"

    asyncio.run(check())
