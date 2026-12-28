"""Expose the packaged Cerebro CLI and its explicitly bound integrations."""

from contextlib import redirect_stderr, redirect_stdout
from importlib.metadata import version
import json
import sys

import click
from typer.main import get_command

from cerebro.cli_presentation import OutputMode, OutputStream
from cerebro.core.main_router import app
from cerebro.workspace_recovery import main as workspace_recovery


def _version_callback(mode):
    def show_version(ctx, param, value):
        if value and not ctx.resilient_parsing:
            installed = version("cerebro-next")
            if mode.json:
                click.echo(json.dumps({"status": "success", "version": installed}))
            else:
                click.echo(f"Cerebro {installed}")
            ctx.exit()
        return value

    return show_version


def _workspace_command(command, mode):
    # Preserve the legacy path query and recovery grammar alongside A1 commands.
    command.invoke_without_command = True

    @click.pass_context
    def selected_path(ctx):
        if ctx.invoked_subcommand is None:
            from cerebro.core.cli_common import resolve_workspace
            from cerebro.core.profiles import ProfileError
            from cerebro.core.cli_common import module_error
            try:
                workspace = resolve_workspace()
            except ProfileError as exc:
                module_error(str(exc), exc.code)
            if mode.json:
                click.echo(json.dumps({"status": "success", "workspace": str(workspace)}, ensure_ascii=False))
            else:
                click.echo(workspace)

    command.callback = selected_path
    for name in ("backup", "restore"):
        def recovery(ctx, operation=name):
            from cerebro.core.cli_common import workspace_selectors, module_error
            from cerebro.core.profiles import ProfileError
            from cerebro.core.workspaces import restore_target, select
            try:
                selector, directory = workspace_selectors()
                identity = None
                if operation == "restore":
                    workspace, identity = restore_target(selector, directory)
                else:
                    workspace = select(selector, directory, allow_incomplete=True)
            except ProfileError as exc:
                module_error(str(exc), exc.code)
            workspace_recovery([operation, *ctx.args], managed_workspace=workspace, expected_identity=identity)

        child = click.Command(name, callback=click.pass_context(recovery), add_help_option=False,
                              context_settings={"ignore_unknown_options": True, "allow_extra_args": True},
                              help=f"{name.capitalize()} the selected workspace using the existing recovery contract.")
        command.add_command(child)
    return command


def _configure_output(command, mode):
    def show_details(ctx, param, value):
        if value and not ctx.resilient_parsing:
            mode.details = True
            ctx.meta["cerebro_details"] = True

    if not any(isinstance(param, click.Option) and "--details" in param.opts for param in command.params):
        command.params.append(click.Option(
            ["--details"], is_flag=True, expose_value=False, callback=show_details,
            help="Show available IDs and technical fields in human output. --json takes precedence.",
        ))
    for param in command.params:
        if isinstance(param, click.Option) and "--json" in param.opts:
            # Use the existing structured result as input to either presentation.
            param.default = True
            break
    else:
        command.params.append(click.Option(
            ["--json"], is_flag=True, expose_value=False, help="Emit the structured JSON result.",
        ))

    context = click.Context(command)
    if help_option := command.get_help_option(context):
        callback = help_option.callback

        def show_help(ctx, param, value):
            if value and not ctx.resilient_parsing:
                mode.help = True
            return callback(ctx, param, value)

        help_option.callback = show_help

    if isinstance(command, click.Group):
        for child in command.commands.values():
            _configure_output(child, mode)


def _json_requested(command, arguments):
    """Read output preferences before parsing can emit diagnostics."""
    command_args = list(arguments)
    while command is not None and "--json" in command_args:
        # Use Click's option grammar so a value or a positional argument
        # spelled "--json" does not change presentation. Invocation still
        # validates all arguments with the original, strict contexts.
        context = click.Context(command, resilient_parsing=True, ignore_unknown_options=True)
        options, remaining, _ = command.make_parser(context).parse_args(command_args)
        if options.get("json") or options.get("json_output"):
            return True
        if not isinstance(command, click.Group) or not remaining:
            break
        command = command.commands.get(remaining[0])
        command_args = remaining[1:]
    return False


def _command_name():
    context = click.get_current_context(silent=True)
    if not context or not context.parent:
        return ""
    command = context.command_path.partition(" ")[2]
    if command == "workspace" and context.args and context.args[0] in {"backup", "restore"}:
        return f"{command} {context.args[0]}"
    return command


def _retired_tools_command(mode):
    message = ("The standalone Native Tools adapter has been retired. "
               "Run cerebro mcp --help for separate MCP onboarding and explicit grants.")

    def retired():
        mode.json = True
        from cerebro.core.cli_common import module_error

        module_error(message, "native_tools_retired",
                     recovery={"command": ["mcp", "--help"]})

    group = click.Group("tools", hidden=True, help=message, invoke_without_command=True)

    @click.pass_context
    def tools(ctx):
        if ctx.invoked_subcommand is None:
            retired()

    group.callback = tools
    for name in ("doctor", "install", "list", "status", "uninstall", "update"):
        group.add_command(click.Command(
            name, callback=retired, hidden=True, add_help_option=False,
            context_settings={"ignore_unknown_options": True, "allow_extra_args": True},
        ))
    return group


def main(workspace, arguments, *, install_prefix=None):
    mode = OutputMode()
    root = get_command(app)
    for name in ("service", "ps", "uninstall"):
        del root.commands[name]
    root.add_command(_workspace_command(root.commands["workspace"], mode))

    @click.command("mcp", help="Serve tools or manage bindings, client config, and Hermes setup.",
                   add_help_option=False,
                   context_settings={"ignore_unknown_options": True, "allow_extra_args": True})
    @click.pass_context
    def mcp(ctx):
        from cerebro.integrations.mcp_server import serve

        serve(workspace, ctx.args, install_prefix=install_prefix)

    root.add_command(mcp)
    root.add_command(_retired_tools_command(mode))
    options = {param.name: param for param in root.params}
    options["version"].callback = _version_callback(mode)
    _configure_output(root, mode)
    mode.json = _json_requested(root, arguments)

    stdout = OutputStream(sys.stdout, mode, _command_name)
    stderr = OutputStream(sys.stderr, mode, _command_name, stderr=True)
    try:
        with redirect_stdout(stdout), redirect_stderr(stderr):
            root.main(args=arguments, prog_name="cerebro",
                      obj={"install_prefix": install_prefix, "managed_workspace": workspace})
    finally:
        try:
            stdout.finish()
        except BrokenPipeError:
            # The deferred JSON write runs outside Typer's broken pipe handler.
            sys.stdout = click.utils.PacifyFlushWrapper(sys.stdout)
            raise SystemExit(1) from None
