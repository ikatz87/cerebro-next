"""Expose the packaged Cerebro CLI inside the managed Next workspace."""

from importlib.metadata import version
from pathlib import Path

import click
from typer.main import get_command

from cerebro.core.cli_common import managed_workspace
from cerebro.core.main_router import app, install_module
from cerebro.workspace_recovery import main as workspace_recovery


def _version(ctx, param, value):
    if value and not ctx.resilient_parsing:
        click.echo(f"Cerebro Next {version('cerebro-next')}")
        ctx.exit()


def _directory_option(workspace):
    def validate(ctx, param, value):
        if value is not None and not ctx.resilient_parsing and Path(value).absolute() != workspace:
            raise click.BadParameter("Use the managed workspace reported by cerebro-next workspace.", ctx, param)
        return value

    return validate


def _workspace_command(workspace):
    # Keep recovery's existing options, validation and help for both subcommands.
    @click.command("workspace", help="Print the managed workspace path or run backup/restore.",
                   context_settings={"ignore_unknown_options": True, "allow_extra_args": True},
                   add_help_option=False)
    @click.pass_context
    def command(ctx):
        if ctx.args:
            workspace_recovery(ctx.args, managed_workspace=workspace)
        else:
            click.echo(workspace)

    return command


@click.command("setup-notes", help="Authorize Notes setup in the managed workspace.")
@click.option("--yes", "-y", is_flag=True, help="Authorize registration and installation.")
def setup_notes(yes):
    if not yes:
        raise click.UsageError("Specify --yes to authorize Notes setup.")
    install_module(module="notes", directory=None, yes=True)


def main(workspace, arguments):
    root = get_command(app)
    for name in ("service", "ps", "uninstall"):
        del root.commands[name]
    root.add_command(_workspace_command(workspace))
    root.add_command(setup_notes)
    options = {param.name: param for param in root.params}
    options["version"].callback = _version
    options["directory"].callback = _directory_option(workspace)
    root.help = root.help.replace("cerebro ", "cerebro-next ")

    token = managed_workspace.set(workspace)
    try:
        root.main(args=arguments, prog_name="cerebro-next")
    finally:
        managed_workspace.reset(token)
