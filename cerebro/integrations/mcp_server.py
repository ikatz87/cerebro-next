"""Expose registered native operations over the official MCP stdio transport."""

import argparse
from contextlib import redirect_stdout
import json
from pathlib import Path
import sys

from cerebro import __version__
from cerebro.core.profiles import ProfileError, resolve_workspace
from cerebro.native_tools import Effect, NativeToolEngine, ToolRegistry


def create_server(workspace: Path, *, modules=(), allow_write=False, registry: ToolRegistry | None = None):
    """Bind trusted startup configuration; tool arguments never select a workspace."""
    effects = (Effect.READ, Effect.WRITE) if allow_write else (Effect.READ,)
    engine = NativeToolEngine(resolve_workspace(workspace), allowed_effects=effects, registry=registry)
    selected = frozenset(modules)
    if "all" in selected:
        if selected != {"all"}:
            raise ValueError("Use --module all alone or select individual modules.")
        selected = frozenset()
    if selected - {group.name for group in engine.list_groups()}:
        raise ValueError("A selected module is not registered. Select an available Registry module.")

    import anyio
    from mcp.server import Server
    from mcp.types import CallToolResult, ListToolsResult, TextContent, Tool, ToolAnnotations

    # Keep synchronous workspace operations off the protocol loop and serialized.
    limiter = anyio.CapacityLimiter(1)

    async def list_tools(ctx, params):
        return ListToolsResult(tools=[
            Tool(name=tool.name, description=tool.description, input_schema=tool.input_schema,
                 annotations=ToolAnnotations(read_only_hint=tool.effect is Effect.READ))
            for tool in engine.list_tools()
            if (not selected or tool.group in selected) and tool.effect in effects
        ])

    async def call_tool(ctx, params):
        tool = engine.get_tool(params.name)
        if tool is None or (selected and tool.group not in selected):
            result = {"status": "rejected", "error": {
                "code": "unknown_tool", "message": "The requested tool is outside the selected modules.",
                "stage": "lookup",
            }}
        else:
            # Engine validation and authorization remain authoritative, including
            # direct calls to write operations omitted from read-only discovery.
            # Do not abandon or retry a write when the client cancels its request.
            result = await anyio.to_thread.run_sync(
                engine.execute, tool.name, params.arguments if params.arguments is not None else {},
                limiter=limiter, abandon_on_cancel=False,
            )
        return CallToolResult(
            structured_content=result,
            content=[TextContent(type="text", text=json.dumps(result, ensure_ascii=False, allow_nan=False))],
            is_error=result["status"] != "ok",
        )

    return Server("Cerebro", version=__version__, on_list_tools=list_tools, on_call_tool=call_tool)


def serve(workspace: Path, arguments, *, registry: ToolRegistry | None = None):
    """Run without prompts, setup, or application CLI presentation wrappers."""
    # Even help and argument errors use stderr; stdout belongs to MCP exclusively.
    with redirect_stdout(sys.stderr):
        parser = argparse.ArgumentParser(prog="cerebro-next mcp", allow_abbrev=False)
        commands = parser.add_subparsers(dest="command", required=True)
        command = commands.add_parser("serve", help="Serve native tools over MCP stdio.", allow_abbrev=False)
        command.add_argument("--module", action="append", default=[], metavar="NAME",
                             help="Select a Registry module; repeatable. Default: all modules.")
        command.add_argument("--allow-write", action="store_true", help="Authorize write operations in this process.")
        options = parser.parse_args(arguments)
        try:
            server = create_server(workspace, modules=options.module, allow_write=options.allow_write, registry=registry)
            import anyio
            from mcp.server.stdio import stdio_server
        except (ValueError, ProfileError) as exc:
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
