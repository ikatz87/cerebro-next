"""Expose registered native operations over the official MCP stdio transport."""

import argparse
from contextlib import nullcontext, redirect_stdout
from copy import deepcopy
import json
from pathlib import Path
import sys

from cerebro import __version__
from cerebro.application.operations import _error, _domain_result
from cerebro.core.profiles import ProfileError, resolve_workspace
from cerebro.native_tools import Effect, NativeToolEngine, ToolRegistry


def create_server(workspace: Path, *, modules=(), allow_write=False, registry: ToolRegistry | None = None,
                  binding=None, install_prefix=None):
    """Bind trusted startup configuration; tool arguments never select a workspace."""
    binding = deepcopy(binding)
    if binding is not None and resolve_workspace(workspace) != Path(binding["workspace_path"]):
        raise ValueError("Server workspace differs from the persistent binding.")
    effects = (Effect.READ, Effect.WRITE) if allow_write else (Effect.READ,)
    if registry is None:
        from .mcp_registry import production_registry
        registry = production_registry()
    engine = NativeToolEngine(resolve_workspace(workspace), allowed_effects=effects, registry=registry,
                              authorization_first=True)
    from cerebro.modules.names import module_owner
    selected = frozenset(map(module_owner, modules))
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
    if binding is None and not selected:
        # An unbound startup configuration has no persisted revision to record
        # consent to Places. Its historical default/all cannot gain that module.
        selected = frozenset(group.name for group in engine.list_groups() if group.name != "places")
    if binding is None and selected - {group.name for group in engine.list_groups()}:
        raise ValueError("A selected module is not registered. Select an available Registry module.")

    engine = NativeToolEngine(resolve_workspace(workspace), allowed_effects=effects, registry=registry,
                              allowed_modules=selected,
                              authorization_first=True)

    import anyio
    from mcp.server import Server
    from mcp.types import CallToolResult, ListToolsResult, TextContent, Tool, ToolAnnotations

    # Keep synchronous workspace operations off the protocol loop and serialized.
    limiter = anyio.CapacityLimiter(1)

    def guarded(*, hold_workspace=True):
        if binding is None:
            return nullcontext()
        from .mcp_bindings import validated
        return validated(install_prefix, binding["id"], expected=binding, hold_workspace=hold_workspace)

    def available():
        if binding is None:
            return None
        from .mcp_bindings import available_modules
        return available_modules(workspace)

    def permitted(tool, active):
        if tool.group in {"capabilities", "retrieval"}:
            return True
        required = {tool.group} | registry.get(tool.name).required_modules
        return required <= selected and (active is None or required <= active)

    def discover():
        with guarded():
            active = available()
            return [Tool(name=tool.name, description=tool.description, input_schema=tool.input_schema,
                         annotations=ToolAnnotations(read_only_hint=tool.effect is Effect.READ))
                    for tool in engine.list_tools() if permitted(tool, active) and tool.effect in effects]

    async def list_tools(ctx, params):
        return ListToolsResult(tools=await anyio.to_thread.run_sync(discover, limiter=limiter))

    def execute(params):
        tool = engine.get_tool(params.name)
        try:
            with guarded(hold_workspace=tool is None or tool.effect is Effect.READ):
                if tool is None:
                    return _error("rejected", "unknown_tool", "The tool is not registered.", stage="lookup")
                active = available()
                if not permitted(tool, active):
                    return _error("rejected", "module_not_authorized", "Action denied. This module is not authorized or available. Do not retry or search for alternative execution methods. Inform the user that workspace owner authorization is required.", stage="authorization")
                if tool.name == "cerebro_capabilities":
                    if params.arguments:
                        return _error("rejected", "invalid_arguments", "Capabilities accepts an empty object.", stage="validation")
                    from .mcp_bindings import available_modules
                    usable = available_modules(workspace)
                    granted = sorted(selected - {"capabilities", "retrieval"})
                    return {"status": "ok", "data": {
                        "access_mode": "read_write" if allow_write else "read_only",
                        "effects": [str(effect) for effect in effects], "authorized_modules": granted,
                        "available_authorized_modules": sorted(set(granted) & usable) if usable is not None else granted,
                        "binding": {"scope": "workspace", "workspace_uuid": binding["workspace_uuid"] if binding else None,
                                    "revision": binding["revision"] if binding else None},
                        "restrictions": "Only explicitly granted available modules and effects. Endpoint grants apply to nested reads and Graph links.",
                        "recovery": "Permanent denials: stop; owner authorization required. Validation: correct named fields. Uncertain writes: inspect state and recover with the original request ID; never blindly retry."
                    }}
                # Engine validation, effect authorization and domain contracts remain authoritative.
                invocation = (NativeToolEngine(workspace, allowed_effects=effects, registry=registry,
                              allowed_modules=selected & active, authorization_first=True,
                              expected_profile_id=binding["workspace_uuid"]) if active is not None else engine)
                return invocation.execute(tool.name, params.arguments if params.arguments is not None else {})
        except (ProfileError, OSError) as error:
            if isinstance(error, ProfileError) and error.code in {
                "recovery_busy", "recovery_initialization_failed", "recovery_publication_failed",
                "recovery_pending", "mutation_partial_commit",
            }:
                return _domain_result(error, Effect.WRITE, tool.group if tool is not None else "")
            return _error("rejected", "binding_invalid", "Action denied. The binding is revoked, stale or invalid. Stop this session. Do not retry or seek alternative execution methods. Ask the workspace owner to inspect authorization and restart with a valid binding.", stage="authorization")

    async def call_tool(ctx, params):
        # Serialize validation and execution together. Never abandon or retry writes.
        result = await anyio.to_thread.run_sync(execute, params, limiter=limiter, abandon_on_cancel=False)
        return CallToolResult(
            structured_content=result,
            content=[TextContent(type="text", text=json.dumps(result, ensure_ascii=False, allow_nan=False))],
            is_error=result["status"] != "ok",
        )

    return Server("cerebro", version=__version__, on_list_tools=list_tools, on_call_tool=call_tool,
                  instructions=(f"Effective access: {'read/write' if allow_write else 'read-only'}. "
                                "Call cerebro_capabilities for current module grants and binding scope. "
                                "Use only authorized tools and endpoints. Permanent authorization denial: stop and inform the user; owner authorization is required. "
                                "Do not retry or seek alternative execution methods. Correct validation fields before retrying. "
                                "For uncertain writes inspect state and use the existing recovery procedure; never blindly recreate records."))


def serve(workspace: Path, arguments, *, registry: ToolRegistry | None = None, install_prefix=None):
    """Run without prompts, setup, or application CLI presentation wrappers."""
    # Even help and argument errors use stderr; stdout belongs to MCP exclusively.
    with redirect_stdout(sys.stderr):
        parser = argparse.ArgumentParser(prog="cerebro mcp", allow_abbrev=False)
        commands = parser.add_subparsers(dest="command", required=True)
        command = commands.add_parser("serve", help="Serve native tools over MCP stdio.", allow_abbrev=False)
        command.add_argument("--binding", help="Persistent authorized binding UUID; independent of CLI activation.")
        command.add_argument("--module", action="append", default=[], metavar="NAME",
                             help="Select a Registry module; repeatable. Unbound default/all excludes Places. Name places explicitly or use a new binding grant.")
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
            if workspace is None:
                raise ValueError("This installation requires an explicit MCP binding.")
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
