"""Expose registered native operations over the official MCP stdio transport."""

import argparse
from contextlib import nullcontext, redirect_stdout
from copy import deepcopy
import json
from pathlib import Path
import sys

from cerebro import __version__
from cerebro.core.profiles import ProfileError, resolve_workspace
from cerebro.native_tools import Effect, NativeToolEngine, ToolRegistry


def create_server(workspace: Path, *, modules=(), allow_write=False, registry: ToolRegistry | None = None,
                  binding=None, install_prefix=None):
    """Bind trusted startup configuration; tool arguments never select a workspace."""
    binding = deepcopy(binding)
    if binding is not None and resolve_workspace(workspace) != Path(binding["workspace_path"]):
        raise ValueError("Server workspace differs from the persistent binding.")
    effects = (Effect.READ, Effect.WRITE) if allow_write else (Effect.READ,)
    engine = NativeToolEngine(resolve_workspace(workspace), allowed_effects=effects, registry=registry)
    selected = frozenset(modules)
    if binding is not None:
        authorized = frozenset(binding["modules"])
        if selected and selected != {"all"} and not selected <= authorized:
            raise ValueError("Transport modules exceed the persistent binding grant.")
        selected = authorized if not selected or selected == {"all"} else selected
        if allow_write and "write" not in binding["effects"]:
            raise ValueError("Transport write access exceeds the persistent binding grant.")
    if binding is None and "all" in selected:
        if selected != {"all"}:
            raise ValueError("Use --module all alone or select individual modules.")
        selected = frozenset()
    if binding is None and selected - {group.name for group in engine.list_groups()}:
        raise ValueError("A selected module is not registered. Select an available Registry module.")

    import anyio
    from mcp.server import Server
    from mcp.types import CallToolResult, ListToolsResult, TextContent, Tool, ToolAnnotations

    # Keep synchronous workspace operations off the protocol loop and serialized.
    limiter = anyio.CapacityLimiter(1)

    def guarded():
        if binding is None:
            return nullcontext()
        from .mcp_bindings import validated
        return validated(install_prefix, binding["id"], expected=binding)

    def available():
        if binding is None:
            return None
        from .mcp_bindings import available_modules
        return available_modules(workspace)

    def permitted(tool, active):
        # These existing operations can expose or mutate arbitrary Graph endpoints.
        # A partial module grant must not become workspace-wide Graph authority.
        graph_wide = {"cerebro_companies_relationships", "cerebro_companies_relate",
                      "cerebro_context_contacts", "cerebro_timeline_context"}
        if binding is not None and tool.name in graph_wide and not active <= selected:
            return False
        return ((not selected or tool.group in selected)
                and (active is None or tool.group in active))

    def discover():
        with guarded():
            active = available()
            return [Tool(name=tool.name, description=tool.description, input_schema=tool.input_schema,
                         annotations=ToolAnnotations(read_only_hint=tool.effect is Effect.READ))
                    for tool in engine.list_tools() if permitted(tool, active) and tool.effect in effects]

    async def list_tools(ctx, params):
        return ListToolsResult(tools=await anyio.to_thread.run_sync(discover, limiter=limiter))

    def execute(params):
        try:
            with guarded():
                tool = engine.get_tool(params.name)
                if tool is None or not permitted(tool, available()):
                    return {"status": "rejected", "error": {
                        "code": "unknown_tool", "message": "The requested tool is outside the selected modules.",
                        "stage": "lookup",
                    }}
                # Engine validation, effect authorization and domain contracts remain authoritative.
                return engine.execute(tool.name, params.arguments if params.arguments is not None else {})
        except (ProfileError, OSError):
            return {"status": "rejected", "error": {
                "code": "binding_invalid", "message": "The MCP binding is no longer valid; inspect its administration state.",
                "stage": "authorization",
            }}

    async def call_tool(ctx, params):
        # Serialize validation and execution together. Never abandon or retry writes.
        result = await anyio.to_thread.run_sync(execute, params, limiter=limiter, abandon_on_cancel=False)
        return CallToolResult(
            structured_content=result,
            content=[TextContent(type="text", text=json.dumps(result, ensure_ascii=False, allow_nan=False))],
            is_error=result["status"] != "ok",
        )

    return Server("Cerebro", version=__version__, on_list_tools=list_tools, on_call_tool=call_tool)


def serve(workspace: Path, arguments, *, registry: ToolRegistry | None = None, install_prefix=None):
    """Run without prompts, setup, or application CLI presentation wrappers."""
    # Even help and argument errors use stderr; stdout belongs to MCP exclusively.
    with redirect_stdout(sys.stderr):
        parser = argparse.ArgumentParser(prog="cerebro-next mcp", allow_abbrev=False)
        commands = parser.add_subparsers(dest="command", required=True)
        command = commands.add_parser("serve", help="Serve native tools over MCP stdio.", allow_abbrev=False)
        command.add_argument("--binding", help="Persistent authorized binding UUID; independent of CLI activation.")
        command.add_argument("--module", action="append", default=[], metavar="NAME",
                             help="Select a Registry module; repeatable. Default: all modules.")
        command.add_argument("--allow-write", action="store_true", help="Authorize write operations in this process.")
        from .mcp_admin import configure_parser, emit
        configure_parser(commands)
        options = parser.parse_args(arguments)
    if options.command != "serve":
        code = emit(install_prefix, options)
        if code:
            raise SystemExit(code)
        return
    with redirect_stdout(sys.stderr):
        try:
            binding = None
            if options.binding:
                if install_prefix is None:
                    raise ValueError("Persistent bindings require a managed installation.")
                from .mcp_bindings import validated
                with validated(install_prefix, options.binding) as binding:
                    workspace = Path(binding["workspace_path"])
            server = create_server(workspace, modules=options.module, allow_write=options.allow_write, registry=registry,
                                   binding=binding, install_prefix=install_prefix)
            import anyio
            from mcp.server.stdio import stdio_server
        except (ValueError, ProfileError, OSError) as exc:
            parser.error(str(exc))
        except ImportError:
            parser.error("MCP runtime dependencies are unavailable. Install the complete pinned offline runtime.")

    async def run():
        # The SDK owns the wire descriptors and redirects ordinary stdout to
        # stderr, including writes made by handlers and their subprocesses.
        async with stdio_server() as (reader, writer):
            await server.run(reader, writer, server.create_initialization_options())

    try:
        anyio.run(run)
    except KeyboardInterrupt:
        pass
