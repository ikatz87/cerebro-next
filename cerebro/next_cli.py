"""Expose the packaged Cerebro CLI inside the managed Next workspace."""

from contextlib import redirect_stderr, redirect_stdout
from importlib.metadata import version
import json
from pathlib import Path
import sys

import click
from typer.main import get_command

from cerebro.cli_presentation import OutputMode, OutputStream
from cerebro.core.cli_common import managed_workspace
from cerebro.core.main_router import app, install_module
from cerebro.workspace_recovery import main as workspace_recovery


def _version_callback(mode):
    def show_version(ctx, param, value):
        if value and not ctx.resilient_parsing:
            installed = version("cerebro-next")
            if mode.json:
                click.echo(json.dumps({"status": "success", "version": installed}))
            else:
                click.echo(f"Cerebro Next {installed}")
            ctx.exit()
        return value

    return show_version


def _directory_option(workspace):
    def validate(ctx, param, value):
        if value is not None and not ctx.resilient_parsing and Path(value).absolute() != workspace:
            raise click.BadParameter("Use the managed workspace reported by cerebro-next workspace.", ctx, param)
        return value

    return validate


def _workspace_command(workspace, mode):
    # Keep recovery's existing options, validation and help for both subcommands.
    @click.command("workspace", help="Print the managed workspace path or run backup/restore.",
                   context_settings={"ignore_unknown_options": True, "allow_extra_args": True},
                   add_help_option=False)
    @click.pass_context
    def command(ctx):
        if ctx.args:
            if "--help" in ctx.args or "-h" in ctx.args:
                mode.help = True
            workspace_recovery(ctx.args, managed_workspace=workspace)
        elif mode.json:
            click.echo(json.dumps({"status": "success", "workspace": str(workspace)}, ensure_ascii=False))
        else:
            click.echo(workspace)

    return command


def _setup_notes_command():
    @click.command("setup-notes", help="Authorize Notes setup in the managed workspace.")
    @click.option("--yes", "-y", is_flag=True, help="Authorize registration and installation.")
    def command(yes):
        if not yes:
            raise click.UsageError("Specify --yes to authorize Notes setup.")
        install_module(module="notes", directory=None, yes=True)

    return command


def _configure_output(command, mode):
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
    command = context.command_path.removeprefix("cerebro-next ")
    if command == "workspace" and context.args and context.args[0] in {"backup", "restore"}:
        return f"{command} {context.args[0]}"
    return command


def main(workspace, arguments, *, install_prefix=None):
    mode = OutputMode()
    root = get_command(app)
    for name in ("service", "ps", "uninstall"):
        del root.commands[name]
    root.add_command(_workspace_command(workspace, mode))
    root.add_command(_setup_notes_command())
    from cerebro.tool_manager_cli import tools_command

    root.add_command(tools_command(workspace, install_prefix, mode))
    options = {param.name: param for param in root.params}
    options["version"].callback = _version_callback(mode)
    options["directory"].callback = _directory_option(workspace)
    root.help = root.help.replace("cerebro ", "cerebro-next ")
    _configure_output(root, mode)
    mode.json = _json_requested(root, arguments)

    token = managed_workspace.set(workspace)
    stdout = OutputStream(sys.stdout, mode, _command_name)
    stderr = OutputStream(sys.stderr, mode, _command_name, stderr=True)
    try:
        with redirect_stdout(stdout), redirect_stderr(stderr):
            root.main(args=arguments, prog_name="cerebro-next")
    finally:
        try:
            stdout.finish()
        except BrokenPipeError:
            # The deferred JSON write runs outside Typer's broken pipe handler.
            sys.stdout = click.utils.PacifyFlushWrapper(sys.stdout)
            raise SystemExit(1) from None
        finally:
            managed_workspace.reset(token)
