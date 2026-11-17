"""Learning CLI presentation; all database access belongs to storage."""

import json
from pathlib import Path
from typing import Annotated

import typer

from cerebro.core.cli_common import JsonCommand, JsonGroup, module_error, resolve_workspace
from cerebro.core.profiles import ProfileError
from .service import learning_status, require_learning
from .skill import read_skill


app = typer.Typer(cls=JsonGroup, no_args_is_help=True,
                  help="Learning foundation: validate this workspace's database. Install with cerebro modules install learning.")


@app.callback()
def options(
    directory: Annotated[Path | None, typer.Option("--directory", "-d", help="Exact workspace directory; defaults to CWD.")] = None,
):
    """Use the existing workspace selection; no automatic initialization."""


@app.command("status", cls=JsonCommand)
def status(
    json_output: Annotated[bool, typer.Option("--json", help="Emit the stable structured status contract.")] = False,
):
    """Check identity, schema history and SQLite integrity without changing data."""
    try:
        result = learning_status(resolve_workspace())
    except (ProfileError, OSError) as exc:
        module_error(str(exc), getattr(exc, "code", "operation_failed"))
    if json_output:
        typer.echo(json.dumps({"status": "success", **result}, ensure_ascii=False))
    else:
        typer.echo(f"Learning: available, initialized\nSchema: {result['schema_version']}\n"
                   f"Migrations: valid\nIntegrity: {result['integrity']}\nDatabase: {result['database']}")


@app.command("skill", cls=JsonCommand)
def skill():
    """Read this workspace's editable Learning Markdown instructions."""
    try:
        typer.echo(read_skill(require_learning(resolve_workspace())))
    except (ProfileError, OSError) as exc:
        module_error(str(exc), getattr(exc, "code", "operation_failed"))
