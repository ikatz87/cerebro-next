"""Exercise the real MCP SDK over stdio and the existing managed launcher."""

import asyncio
from contextlib import asynccontextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import selectors
import shutil
import site
import subprocess
import sys
from types import SimpleNamespace
from uuid import uuid4

from mcp import Client
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.client.session import ClientSession
import pytest

from cerebro import __version__
from cerebro.core.modules import install_new_workspace_module
from cerebro.integrations import mcp_server
from cerebro.integrations.mcp_registry import production_registry
from cerebro.native_tools import Effect, NativeToolEngine
from scripts import next_install
from mcp_support import registry


PROJECT = Path(__file__).resolve().parents[1]


@pytest.fixture
def managed(tmp_path, monkeypatch):
    prefix = tmp_path / "managed"
    workspace = prefix / "workspace"
    original = next_install._ancestor_stat

    def owners(path):
        details = original(path)
        if path in {Path("/"), Path("/tmp")} and details.st_uid == 65534:
            return SimpleNamespace(st_uid=0, st_mode=details.st_mode)
        return details

    monkeypatch.setattr(next_install, "_ancestor_stat", owners)
    next_install._init(prefix, workspace)
    release = prefix / "releases" / f"ng-{'a' * 40}"
    python = release / "venv/bin/python"
    python.parent.mkdir(parents=True)
    python.symlink_to(Path(sys.executable).resolve())
    # Test-only trusted composition; use the real launcher and all Engine checks.
    bootstrap = (
        f"import sys; sys.path[:0] = {[str(PROJECT), str(PROJECT / 'tests'), *site.getsitepackages()]!r}\n"
        "from pathlib import Path\n"
        "from scripts import next_install\n"
        "from cerebro.integrations import mcp_registry\n"
        "from mcp_support import registry\n"
        "if '--fixture-registry' in sys.argv:\n"
        "    sys.argv.remove('--fixture-registry')\n"
        "    mcp_registry.production_registry = registry\n"
        "next_install._launch(Path(sys.argv[2]), sys.argv[3:])\n"
    )
    (release / "next_install.py").write_text(bootstrap)
    next_install._activate(prefix, release.name)
    return prefix / "bin/cerebro-next", workspace


def parameters(managed, *args, fixture=True, cwd=None):
    launcher, _ = managed
    return StdioServerParameters(command=str(launcher), args=[
        "mcp", "serve", *args, *(["--fixture-registry"] if fixture else []),
    ], cwd=cwd, env={"PYTHONDONTWRITEBYTECODE": "1", "XDG_STATE_HOME": os.environ["XDG_STATE_HOME"]})


@asynccontextmanager
async def connect(managed, *args, mode="legacy", **kwargs):
    async with asyncio.timeout(15):
        async with Client(parameters(managed, *args, **kwargs), mode=mode, read_timeout_seconds=5) as client:
            yield client


def envelope(result):
    assert len(result.content) == 1 and result.content[0].type == "text"
    assert json.loads(result.content[0].text) == result.structured_content
    assert result.is_error is (result.structured_content["status"] != "ok")
    return result.structured_content


@pytest.mark.parametrize("mode", ["legacy", "auto"])
@pytest.mark.parametrize("selection", [(), ("--module", "all"), ("--module", "probe", "--module", "future")])
def test_sdk_stdio_discovery_and_schema_consistency(managed, mode, selection):
    async def check():
        async with connect(managed, *selection, mode=mode) as client:
            definitions = (await client.list_tools()).tools
            expected = [tool for tool in NativeToolEngine(managed[1], registry=registry()).list_tools()
                        if tool.effect is Effect.READ]
            assert [(t.name, t.description, t.input_schema) for t in definitions] == [
                (t.name, t.description, t.input_schema) for t in expected
            ]
            assert all(t.annotations.read_only_hint is True for t in definitions)
            assert envelope(await client.call_tool("future_get")) == {"status": "ok", "data": {"text": ""}}
    asyncio.run(check())
    assert list(managed[1].iterdir()) == []


def test_explicit_write_and_bound_workspace(managed, tmp_path, monkeypatch):
    other = tmp_path / "unrelated"
    other.mkdir(mode=0o700)
    (other / "probe.json").write_text('{"text":"other workspace"}')
    monkeypatch.setenv("HERMES_HOME", str(other))
    monkeypatch.setenv("HERMES_SKILLS_DIR", str(other))

    async def check():
        async with connect(managed, "--module", "probe", "--allow-write", cwd=other) as client:
            definitions = (await client.list_tools()).tools
            assert {tool.name for tool in definitions} == {
                tool.name for tool in NativeToolEngine(managed[1], registry=registry()).list_tools(group="probe")
            }
            assert next(t for t in definitions if t.name == "probe_set").annotations.read_only_hint is False
            assert envelope(await client.call_tool("probe_set", {"text": "Čačak 😀"}))["status"] == "ok"
            assert envelope(await client.call_tool("probe_get"))["data"] == {"text": "Čačak 😀"}
            bad = envelope(await client.call_tool("probe_set", {"text": "Denied", "workspace": str(other)}))
            assert bad["error"]["code"] == "invalid_arguments"
            outside = envelope(await client.call_tool("future_get"))
            assert outside["error"]["code"] == "module_not_authorized"
    asyncio.run(check())
    assert json.loads((other / "probe.json").read_text()) == {"text": "other workspace"}
    assert json.loads((managed[1] / "probe.json").read_text()) == {"text": "Čačak 😀"}


def test_timeline_context_reference_integration_stdio(managed):
    from tests.test_timeline import cli
    cli(managed[1], "modules", "install", "timeline", "--yes")
    cli(managed[1], "modules", "install", "contacts", "--yes")
    peer = NativeToolEngine(managed[1], allowed_effects=(Effect.WRITE,)).execute(
        "cerebro_contacts_create", {"name": "MCP reference"})["data"]

    async def check():
        async with connect(managed, "--module", "timeline", "--module", "contacts", "--allow-write", fixture=False) as client:
            tools = (await client.list_tools()).tools
            assert {tool.name for tool in tools} == {
                tool.name for tool in NativeToolEngine(managed[1], registry=production_registry()).list_tools()
                if tool.group in {"timeline", "contacts", "retrieval", "capabilities"}
            }
            created = envelope(await client.call_tool("cerebro_timeline_create", {"kind": "timeline", "title": "MCP history"}))
            assert created["status"] == "ok"
            item = created["data"]
            linked = envelope(await client.call_tool("cerebro_context_contacts", {
                "context_ref": item["entity_ref"], "entity_ref": peer["entity_ref"],
            }))
            assert linked["data"]["outcome"] == "linked"
            creation_args = {"context_ref": item["entity_ref"], "mode": "find_or_create",
                             "request_id": "mcp-durable-1", "name": "Unique durable person"}
            durable = envelope(await client.call_tool("cerebro_context_contacts", creation_args))
            assert durable["data"]["outcome"] == "linked"
            conflict = envelope(await client.call_tool("cerebro_context_contacts", {**creation_args, "name": "Different"}))
            assert conflict["error"]["code"] == "request_conflict"
            overview = envelope(await client.call_tool("cerebro_timeline_overview", {"entity_id": item["id"]}))
            assert overview["data"]["connections"]["total"] == 2
        async with connect(managed, "--module", "timeline", "--module", "contacts", "--allow-write", fixture=False) as client:
            replay = envelope(await client.call_tool("cerebro_context_contacts", creation_args))
            assert replay["data"] == durable["data"]
        async with connect(managed, "--module", "timeline", "--module", "contacts", fixture=False) as client:
            assert all(tool.annotations.read_only_hint for tool in (await client.list_tools()).tools)
            denied = envelope(await client.call_tool("cerebro_context_contacts", {
                "context_ref": item["entity_ref"], "entity_ref": peer["entity_ref"],
            }))
            assert denied["error"]["code"] == "not_authorized"
    asyncio.run(check())


def test_unauthorized_write_and_structured_errors(managed):
    async def check():
        async with connect(managed, "--module", "probe") as client:
            denied = envelope(await client.call_tool("probe_set", {"text": "Denied"}))
            assert denied["status"] == "rejected"
            assert denied["error"]["code"] == "not_authorized"
            assert denied["error"]["stage"] == "authorization"
            assert denied["error"]["retryability"] == "never"
            assert "Do not retry" in denied["error"]["message"]
            # Authorization precedes argument validation even for malformed forbidden writes.
            invalid = envelope(await client.call_tool("probe_set", {"text": 2}))
            assert invalid["error"]["code"] == "not_authorized"
            unknown = envelope(await client.call_tool("nonexistent"))
            assert unknown["error"]["code"] == "unknown_tool"
    asyncio.run(check())
    assert not list(managed[1].iterdir())


def test_uncertain_and_partially_committed_results_are_not_retried(managed):
    async def check():
        async with connect(managed, "--allow-write") as client:
            result = envelope(await client.call_tool("probe_uncertain"))
            assert result["status"] == "commit_unknown" and result["error"]["code"] == "internal_error"
            assert "Private" not in json.dumps(result)
            pending = envelope(await client.call_tool("probe_pending"))
            assert pending["status"] == "committed_pending_sync"
            assert pending["data"]["entity_ref"].startswith("projects:project:")
    asyncio.run(check())
    assert (managed[1] / "writes.log").read_text() == "committed\n"


def test_production_registry_read_write_and_isolation(managed, tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    install_new_workspace_module(managed[1], "notes")
    other = tmp_path / "second"
    other.mkdir(mode=0o700)
    install_new_workspace_module(other, "notes")

    async def check():
        async with connect(managed, "--module", "notes", "--allow-write", fixture=False, cwd=other) as client:
            created = envelope(await client.call_tool("cerebro_notes_create", {"title": "MCP", "content": "Živeli"}))
            assert created["status"] == "ok"
            identifier = created["data"]["id"]
            assert envelope(await client.call_tool("cerebro_notes_get", {"note_id": identifier}))["data"][
                "content"
            ] == "Živeli"
            result = NativeToolEngine(other, allowed_effects=(Effect.READ,)).execute(
                "cerebro_notes_get", {"note_id": identifier},
            )
            assert result["error"]["code"] == "note_not_found"
            missing = envelope(await client.call_tool("cerebro_notes_get", {"note_id": str(uuid4())}))
            assert missing["error"]["code"] == "note_not_found"
        async with connect(managed, "--module", "tasks", fixture=False) as client:
            expected = {t.name for t in NativeToolEngine(managed[1], registry=production_registry()).list_tools()
                        if t.group in {"tasks", "retrieval", "capabilities"}
                        if t.effect is Effect.READ}
            assert {t.name for t in (await client.list_tools()).tools} == expected
    asyncio.run(check())


@pytest.mark.parametrize("arguments", [
    ["serve", "--module", "missing"], ["serve", "--module", "all", "--module", "probe"],
    ["serve", "--group", "probe"], ["serve", "--workspace", "/tmp"], ["serve", "--allow-w"], [],
])
def test_invalid_startup_uses_stderr_without_writes(tmp_path, arguments, capsys):
    with pytest.raises(SystemExit) as error:
        mcp_server.serve(tmp_path, arguments, registry=registry())
    assert error.value.code == 2
    output = capsys.readouterr()
    assert output.out == "" and "error:" in output.err
    assert list(tmp_path.iterdir()) == []


def test_help_uses_stderr(tmp_path, capsys):
    with pytest.raises(SystemExit) as error:
        mcp_server.serve(tmp_path, ["serve", "--help"])
    assert error.value.code == 0
    output = capsys.readouterr()
    assert output.out == "" and "--module" in output.err and "--allow-write" in output.err


def test_symlink_workspace_is_rejected_before_startup(tmp_path):
    link = tmp_path / "alias"
    root = tmp_path / "real"
    root.mkdir(mode=0o700)
    link.symlink_to(root, target_is_directory=True)
    with pytest.raises(SystemExit) as error:
        mcp_server.serve(link, ["serve"], registry=registry())
    assert error.value.code == 2 and list(root.iterdir()) == []


def test_clean_protocol_stdout_diagnostics_and_eof(managed):
    params = parameters(managed)
    requests = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"},
        }},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "probe_noisy", "arguments": {}}},
    ]
    # Complete initialization before calling tools, and close stdin only after
    # the response: EOF disconnects the client and may cancel pending requests.
    with subprocess.Popen([params.command, *params.args], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                          env={**os.environ, **params.env}) as process:
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(process.stdout, selectors.EVENT_READ)

                def receive():
                    assert selector.select(timeout=15), "Timed out waiting for an MCP response."
                    return json.loads(process.stdout.readline())

                process.stdin.write(json.dumps(requests[0]) + "\n")
                process.stdin.flush()
                initialized = receive()
                assert initialized["id"] == 1 and initialized["result"]["serverInfo"]["name"] == "cerebro"
                process.stdin.write("".join(json.dumps(r) + "\n" for r in requests[1:]))
                process.stdin.flush()
                reply = receive()
            remaining, diagnostics = process.communicate(timeout=15)
            assert process.returncode == 0, diagnostics
            assert remaining == ""
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()
    messages = [initialized, reply]
    assert {message["id"] for message in messages} == {1, 2}
    reply, = [message["result"] for message in messages if message["id"] == 2]
    assert reply["structuredContent"] == json.loads(reply["content"][0]["text"])
    assert reply["structuredContent"]["data"] == {"text": "Živeli 😀"}
    assert "handler stdout" in diagnostics and "handler fd stdout" in diagnostics


def test_low_level_sdk_client_initializes_and_shuts_down(managed):
    async def check():
        async with asyncio.timeout(15):
            async with stdio_client(parameters(managed)) as streams:
                async with ClientSession(*streams) as session:
                    await session.initialize()
                    assert (await session.list_tools()).tools
                    assert envelope(await session.call_tool("probe_get"))["status"] == "ok"
    asyncio.run(check())


@pytest.fixture(scope="module")
def offline_runtime(tmp_path_factory):
    tmp_path = tmp_path_factory.mktemp("mcp-offline")
    wheels = Path(os.environ.get("CEREBRO_TEST_WHEEL_SOURCE", PROJECT / ".artifacts/next-wheels"))
    runtime = tmp_path / "runtime"
    subprocess.run([sys.executable, "-I", "-m", "venv", str(runtime)], check=True, timeout=30)
    python = runtime / "bin/python"
    pip = [str(python), "-I", "-m", "pip", "--isolated", "--disable-pip-version-check"]
    installed = subprocess.run([
        *pip, "install", "--no-index", "--no-cache-dir", "--only-binary=:all:", "--require-hashes",
        "--find-links", str(wheels), "-r", str(PROJECT / "scripts/requirements-runtime.txt"),
    ], capture_output=True, text=True, timeout=60)
    assert installed.returncode == 0, installed.stdout + installed.stderr
    subprocess.run([*pip, "check"], check=True, capture_output=True, text=True, timeout=15)

    # Build an application wheel only in scratch space, never a VM candidate.
    source = tmp_path / "source"
    source.mkdir()
    shutil.copytree(PROJECT / "cerebro", source / "cerebro", ignore=shutil.ignore_patterns("__pycache__"))
    for name in ("pyproject.toml", "README.md"):
        shutil.copyfile(PROJECT / name, source / name)
    # Match the existing Next builder's distribution metadata transformation.
    metadata = source / "pyproject.toml"
    content = metadata.read_text().replace('name = "cerebro-engine"', 'name = "cerebro-next"', 1)
    content = re.sub(r"(?ms)^\[project\.scripts\]\n.*?(?=^\[|\Z)", "", content)
    metadata.write_text(content)
    output = tmp_path / "application"
    subprocess.run([
        sys.executable, "-I", "-m", "pip", "--isolated", "wheel", "--no-index", "--no-cache-dir",
        "--no-deps", "--no-build-isolation", "--wheel-dir", str(output), str(source),
    ], check=True, capture_output=True, text=True, timeout=30)
    wheel, = output.glob("cerebro_next-*.whl")
    requirements = tmp_path / "application.txt"
    requirements.write_text(f"cerebro-next=={__version__} --hash=sha256:{hashlib.sha256(wheel.read_bytes()).hexdigest()}\n")
    subprocess.run([
        *pip, "install", "--no-index", "--no-cache-dir", "--require-hashes", "--find-links", str(output),
        "--find-links", str(wheels), "-r", str(requirements), "-r", str(PROJECT / "scripts/requirements-runtime.txt"),
    ], check=True, capture_output=True, text=True, timeout=30)
    prefix = tmp_path / "managed"
    workspace = prefix / "workspace"
    original = next_install._ancestor_stat

    def owners(path):
        info = original(path)
        if path in {Path("/"), Path("/tmp")} and info.st_uid == 65534:
            return SimpleNamespace(st_uid=0, st_mode=info.st_mode)
        return info

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(next_install, "_ancestor_stat", owners)
        next_install._init(prefix, workspace)
    release = prefix / "releases" / f"ng-{'b' * 40}"
    release.mkdir(mode=0o700)
    (release / "venv").symlink_to(runtime, target_is_directory=True)
    shutil.copyfile(PROJECT / "scripts/next_install.py", release / "next_install.py")
    next_install._activate(prefix, release.name)
    return prefix / "bin/cerebro-next", workspace, python


def test_offline_runtime_installation(offline_runtime):
    launcher, workspace, python = offline_runtime
    subprocess.run([str(python), "-I", "-m", "pip", "--isolated", "check"],
                   check=True, capture_output=True, text=True, timeout=15)
    result = subprocess.run([str(python), "-I", "-c",
                             "from importlib.metadata import version; from mcp.server import Server; "
                             "from cerebro.integrations.mcp_server import create_server; "
                             "assert version('mcp') == '2.3.0'; "
                             f"assert version('cerebro-next') == {__version__!r}"],
                            cwd=workspace, check=True, capture_output=True, text=True, timeout=15)
    assert result.stdout == "" and result.stderr == ""
    help_result = subprocess.run([str(launcher), "mcp", "serve", "--help"],
                                 check=True, capture_output=True, text=True, timeout=15)
    assert help_result.stdout == "" and "--module" in help_result.stderr
    assert not list(workspace.iterdir())


def test_offline_installed_launcher_stdio(offline_runtime):
    launcher, workspace, _ = offline_runtime
    async def check():
        async with asyncio.timeout(15):
            async with Client(StdioServerParameters(command=str(launcher), args=["mcp", "serve"],
                                                    env={"XDG_STATE_HOME": os.environ["XDG_STATE_HOME"]})) as client:
                tools = (await client.list_tools()).tools
                expected = [t for t in NativeToolEngine(workspace, registry=production_registry()).list_tools() if t.effect is Effect.READ]
                assert {t.name for t in tools} == {t.name for t in expected}
    asyncio.run(check())
    assert not list(workspace.iterdir())


@pytest.fixture
def inline_worker(monkeypatch):
    """Unit tests isolate the offload boundary; stdio tests use the real worker."""
    async def inline(function, *args, **kwargs):
        return function(*args)
    monkeypatch.setattr("anyio.to_thread.run_sync", inline)


def test_adapter_dispatch_preserves_engine_results(tmp_path, inline_worker):
    from mcp.types import CallToolRequestParams

    catalog = registry()
    reader = mcp_server.create_server(tmp_path, modules=["probe"], registry=catalog)
    writer = mcp_server.create_server(tmp_path, allow_write=True, registry=catalog)

    async def check():
        async def call(server, name, arguments=None):
            return envelope(await server.get_request_handler("tools/call").handler(
                None, CallToolRequestParams(name=name, arguments=arguments),
            ))
        assert (await call(reader, "probe_get")) == {"status": "ok", "data": {"text": ""}}
        assert (await call(reader, "probe_set", {"text": "Denied"}))["error"]["code"] == "not_authorized"
        assert (await call(reader, "future_get"))["error"]["code"] == "module_not_authorized"
        assert (await call(writer, "probe_set", {"text": "Živeli"}))["status"] == "ok"
        assert (await call(reader, "probe_get"))["data"] == {"text": "Živeli"}
        assert (await call(writer, "probe_set", {"text": 1}))["error"]["code"] == "invalid_arguments"
        assert (await call(writer, "probe_uncertain"))["status"] == "commit_unknown"
        assert (await call(writer, "probe_pending"))["status"] == "committed_pending_sync"
    asyncio.run(check())
    assert (tmp_path / "writes.log").read_text() == "committed\n"


def test_adapter_discovers_new_module_without_special_cases(tmp_path):
    from cerebro.application.operations import Operation, Parameter

    catalog = registry()
    server = mcp_server.create_server(tmp_path, registry=catalog)
    catalog.register(Operation("new_tool", "A newly composed tool.", "new_module", Effect.READ, lambda root: {},
                               {"choice": Parameter("string", "A static choice.", choices=("one", "two"))}))

    async def check():
        result = await server.get_request_handler("tools/list").handler(None, None)
        expected = NativeToolEngine(tmp_path, registry=catalog).list_tools()
        assert [(t.name, t.description, t.input_schema) for t in result.tools] == [
            (t.name, t.description, t.input_schema) for t in expected if t.effect is Effect.READ
        ]
    asyncio.run(check())
    assert not list(tmp_path.iterdir())
