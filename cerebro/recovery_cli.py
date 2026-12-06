"""Public recovery commands backed by the central workspace catalog."""

from pathlib import Path
import sqlite3
import tarfile
from typing import Annotated

import click
import typer

from cerebro import recovery_retention as retention
from cerebro import recovery_snapshots as snapshots
from cerebro import workspace_recovery as backup
from cerebro.core import profiles
from cerebro.core.cli_common import JsonCommand, JsonGroup, module_error
from cerebro.mutation import reestablish_protection
from cerebro.recovery_storage import RecoveryStorage, _json


app = typer.Typer(cls=JsonGroup, help="Manage workspace recovery snapshots, backup settings and retention.")
WorkspaceID = Annotated[str, typer.Option(help="Workspace UUID from 'cerebro recovery catalog'.")]
GenerationID = Annotated[str, typer.Option(help="Recovery generation UUID.")]
WorkspacePath = Annotated[Path, typer.Option(help="Absolute registered workspace directory.")]
Yes = Annotated[bool, typer.Option("--yes", "-y", help="Explicitly authorize this operation as the workspace owner.")]


class RecoveryCommand(JsonCommand):
    """Accept explicit JSON output in both the native and managed launchers."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.params.append(click.Option(["--json"], is_flag=True, expose_value=False,
                                        help="Emit the structured JSON result."))


def _run(operation, /, *args, **kwargs):
    try:
        result = operation(*args, **kwargs)
    except (OSError, ValueError, TypeError, OverflowError, RecursionError, tarfile.TarError,
            sqlite3.Error, profiles.ProfileError, backup.RecoveryError, backup.ModuleError) as exc:
        code = getattr(exc, "code", "recovery_error")
        if code == "confirmation_required":
            typer.echo(_json({"status": code, "code": code, "message": str(exc)}).decode(), err=True, nl=False)
            raise typer.Exit(1) from exc
        module_error(str(exc), code)
    typer.echo(_json({"status": "success", **result}).decode(), nl=False)


@app.command("catalog", cls=RecoveryCommand)
def catalog():
    """List recovery workspace UUIDs and original paths."""
    _run(lambda: {"items": RecoveryStorage().catalog()})


@app.command("status", cls=RecoveryCommand)
def status(workspace_id: WorkspaceID):
    """Show effective settings, storage bytes and pending recovery."""
    _run(retention.status, workspace_id)


@app.command("configure", cls=RecoveryCommand)
def configure(
    workspace_id: WorkspaceID,
    automatic_backup: Annotated[bool | None, typer.Option("--automatic-backup/--no-automatic-backup")] = None,
    automatic_cleanup: Annotated[bool | None, typer.Option("--automatic-cleanup/--no-automatic-cleanup")] = None,
    keep_last: Annotated[int | None, typer.Option(min=0, help="Keep this many newest valid generations.")] = None,
    daily_days: Annotated[int | None, typer.Option(min=0, help="Keep one per UTC day for this many days.")] = None,
    weekly_weeks: Annotated[int | None, typer.Option(min=0, help="Keep one per UTC week for this many weeks.")] = None,
    monthly_months: Annotated[int | None, typer.Option(min=0, help="Keep one per UTC month for this many months.")] = None,
    yes: Yes = False,
):
    """Change this workspace's automatic backup and retention policy."""
    options = dict(automatic_backup=automatic_backup, automatic_cleanup=automatic_cleanup,
                   keep_last=keep_last, daily_days=daily_days, weekly_weeks=weekly_weeks,
                   monthly_months=monthly_months)
    _run(retention.configure, workspace_id, yes=yes, **{k: v for k, v in options.items() if v is not None})


@app.command("snapshot", cls=RecoveryCommand)
def snapshot(workspace: WorkspacePath):
    """Manually publish a full snapshot of a registered workspace."""
    _run(snapshots.snapshot, workspace)


@app.command("list", cls=RecoveryCommand)
def list_generations(workspace_id: WorkspaceID):
    """Verify and list valid and invalid generations."""
    _run(snapshots.generations, workspace_id)


@app.command("restore", cls=RecoveryCommand)
def restore(
    workspace_id: WorkspaceID,
    generation_id: Annotated[str | None, typer.Option(help="Generation UUID. Defaults to newest valid.")] = None,
    offline: Annotated[bool, typer.Option(help="Confirm all workspace processes are stopped.")] = False,
    replace: Annotated[bool, typer.Option(help="Replace an existing workspace and preserve the displaced copy.")] = False,
    yes: Yes = False,
):
    """Restore a verified generation to its original path."""
    _run(snapshots.restore, workspace_id, generation_id=generation_id, offline=offline, replace=replace, yes=yes)


@app.command("reprotect", cls=RecoveryCommand)
def reprotect(workspace: WorkspacePath):
    """Protect committed state and resolve pending recovery without replaying it."""
    _run(reestablish_protection, workspace)


@app.command("protect", cls=RecoveryCommand)
def protect(workspace_id: WorkspaceID, generation_id: GenerationID, yes: Yes = False):
    """Protect a valid generation from retention cleanup and history deletion."""
    _run(retention.protect_generation, workspace_id, generation_id, protect=True, yes=yes)


@app.command("unprotect", cls=RecoveryCommand)
def unprotect(workspace_id: WorkspaceID, generation_id: GenerationID, yes: Yes = False):
    """Remove manual protection from a generation."""
    _run(retention.protect_generation, workspace_id, generation_id, protect=False, yes=yes)


@app.command("cleanup", cls=RecoveryCommand)
def cleanup(
    workspace_id: WorkspaceID,
    plan_id: Annotated[str | None, typer.Option(help="Apply this exact preview. Omit to preview.")] = None,
    yes: Yes = False,
):
    """Preview exact generation IDs or authorize application of that preview."""
    _run(retention.cleanup, workspace_id, plan_id=plan_id, yes=yes)


@app.command("run-policy", cls=RecoveryCommand)
def run_policy(workspace_id: WorkspaceID, yes: Yes = False):
    """Explicitly execute the enabled automatic cleanup policy once."""
    _run(retention.cleanup, workspace_id, automatic=True, yes=yes)


@app.command("delete-history", cls=RecoveryCommand)
def delete_history(workspace_id: WorkspaceID, yes: Yes = False):
    """Delete recovery history and staging when no protected generations remain."""
    _run(snapshots.delete_history, workspace_id, yes=yes)
