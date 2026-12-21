"""Terminal commands for local-owner module definitions."""

import json
from pathlib import Path
from typing import Annotated

import typer

from .access import require_local_owner
from .cli_common import JsonCommand, JsonGroup, module_error, resolve_workspace
from .profiles import ProfileError, require_registration


app = typer.Typer(
    cls=JsonGroup,
    help="Manage user-defined modules in the selected workspace. Drafts are ordinary JSON files. "
         "Workspace operations need prior grants. Activation, disable and enable require a fresh owner response.",
)
Module = Annotated[str, typer.Argument(help="Exact user.* or demo.* module ID.")]
Source = Annotated[Path, typer.Argument(help="Existing UTF-8 JSON definition.")]
Destination = Annotated[Path, typer.Argument(help="New .json file. Existing paths are never replaced.")]
Revision = Annotated[int, typer.Argument(min=1, max=2147483647, help="Known current definition revision.")]
JsonOption = Annotated[bool, typer.Option("--json", help="Emit the structured JSON result.")]


def _run(action, *args, **options):
    # Keep schema and publication machinery off the startup path of unrelated commands.
    from cerebro.application.definitions.format import DefinitionError
    from cerebro.workspace_recovery import RecoveryError
    from .definition_cli_actions import ACTIONS

    try:
        require_local_owner()
        root = resolve_workspace()
        identity = require_registration(root)["profile_id"]
        result = ACTIONS[action](root, identity, *args, **options)
    except DefinitionError as exc:
        module_error(f"Invalid module definition at {exc.location} ({exc.code}).", exc.code)
    except ProfileError as exc:
        messages = {
            "operation_unavailable": "Module unavailable. Check the exact ID, prior owner grants and availability.",
            "definition_revision_conflict": "Use the next revision after the active definition.",
            "incompatible_definition": "Keep existing fields and operations. New fields must be optional.",
            "module_availability_conflict": "Check the known revision and the expected enabled state.",
            "confirmation_required": "The proposal changed. Review it again and give a fresh confirmation.",
        }
        module_error(messages.get(exc.code, str(exc)), exc.code, details=exc.details)
    except UnicodeError:
        module_error("Use valid UTF-8 text.", "invalid_unicode")
    except (OSError, RecoveryError) as exc:
        module_error(str(exc), "operation_failed")
    status = "preview" if action == "diff" else "success"
    if result is None:
        status = "cancelled"
    typer.echo(json.dumps({"status": status, "operation": f"definitions.{action}", "data": result}))
    if result is None:
        raise typer.Exit(1)


@app.command(cls=JsonCommand)
def draft(module: Module, destination: Destination,
          name: Annotated[str | None, typer.Option("--name", help="Display name. Defaults to the ID.")] = None,
          json_output: JsonOption = False):
    """Create a revision 1 template without activating it or granting rights."""
    _run("draft", module, destination, name)


@app.command(cls=JsonCommand)
def edit(source: Source, destination: Destination,
         name: Annotated[str | None, typer.Option("--name", help="Change the display name.")] = None,
         add_field: Annotated[str | None, typer.Option("--add-field", help="Add an optional field as NAME:TYPE.")] = None,
         next_revision: Annotated[bool, typer.Option("--next", help="Increment the revision once.")] = False,
         json_output: JsonOption = False):
    """Edit a draft or export into a new file. Use a text editor for other JSON changes."""
    _run("edit", source, destination, name, add_field, next_revision)


@app.command(cls=JsonCommand)
def validate(source: Source, json_output: JsonOption = False):
    """Check the local JSON schema, module ID and operation pins. Use diff to check compatibility."""
    _run("validate", source)


@app.command(cls=JsonCommand)
def diff(source: Source, json_output: JsonOption = False):
    """Check the proposed revision and compare its JSON with the active definition."""
    _run("diff", source)


@app.command(cls=JsonCommand)
def activate(source: Source, json_output: JsonOption = False):
    """Review and explicitly confirm the exact new or changed definition in this process."""
    _run("activate", source)


@app.command(cls=JsonCommand)
def history(module: Module, json_output: JsonOption = False):
    """List definition revision numbers for one available module."""
    _run("history", module)


@app.command(cls=JsonCommand)
def export(module: Module, destination: Destination,
           revision: Annotated[int | None, typer.Option("--revision", min=1, max=2147483647,
                                                       help="Historical revision. Defaults to active.")] = None,
           json_output: JsonOption = False):
    """Save only the definition JSON without records, grants or host metadata."""
    _run("export", module, destination, revision)


@app.command(cls=JsonCommand)
def disable(module: Module, revision: Revision, json_output: JsonOption = False):
    """Confirm disabling a known revision. Keep records, links and grants."""
    _run("disable", module, revision, enabled=False)


@app.command(cls=JsonCommand)
def enable(module: Module, revision: Revision, json_output: JsonOption = False):
    """Confirm re-enabling a known disabled revision without changing grants."""
    _run("enable", module, revision, enabled=True)
