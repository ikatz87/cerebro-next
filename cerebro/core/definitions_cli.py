"""Terminal commands for local-owner module definitions."""

import json
from pathlib import Path
from typing import Annotated

import typer

from .access import require_local_owner
from .cli_common import JsonCommand, JsonGroup, module_error, resolve_workspace
from .definition_records_cli import app as records_app
from .profiles import ProfileError, require_registration


app = typer.Typer(
    cls=JsonGroup,
    help="Manage user-defined modules as the local owner of a registered workspace. "
         "Drafts are JSON files. Review access with rights show. Comparing or activating a definition "
         "and working with records require one-time Recovery setup with prepare-recovery. "
         "Use the local terminal. Type yes for rights changes, activation, disable or enable.",
)
_CONTACTS_HELP = ("For builtin.contacts only definition.read, effect.read, record.list and record.history "
                  "are supported for Workflow counts.")
rights_app = typer.Typer(
    cls=JsonGroup,
    help="Manage rights as the local owner of a registered workspace. Use list for supported names and show "
         "for the current set and rights revision. Use replace for the entire new set or revoke to remove all "
         "rights. Both require that revision and terminal confirmation with yes. Neither activates or enables a module. "
         + _CONTACTS_HELP,
)
app.add_typer(rights_app, name="rights")
app.add_typer(records_app, name="records")
Module = Annotated[str, typer.Argument(help="Exact user.* or demo.* module ID.")]
RightsModule = Annotated[str, typer.Argument(help="Exact user.* or demo.* module ID, or builtin.contacts.")]
Source = Annotated[Path, typer.Argument(help="Existing UTF-8 JSON definition.")]
Destination = Annotated[Path, typer.Argument(help="New .json file. Existing paths are never replaced.")]
Revision = Annotated[int, typer.Argument(min=1, max=2147483647, help="Known current definition revision.")]
RightsRevision = Annotated[int, typer.Argument(min=0, help="Current rights revision from rights show. Starts at 0.")]
JsonOption = Annotated[bool, typer.Option("--json", help="Emit the structured JSON result.")]


def _recovery_error(code):
    messages = {
        "not_authorized": "Only the local workspace owner can prepare Recovery.",
        "workspace_not_registered": "Select a registered workspace.",
        "workspace_not_found": "Select an existing workspace by exact name or UUID.",
        "profile_mismatch": "The selected workspace does not match its Recovery registration.",
        "confirmation_required": "The target changed. Review the workspace again before retrying.",
        "declarative_publication_pending": "Recovery setup has already started or finished. "
                                           "This command cannot repeat or repair it.",
        "invalid_declarative_publication": "Recovery evidence is missing or inconsistent. Check the workspace binding.",
        "recovery_pending": "Resolve the pending Recovery operation before first setup.",
        "unbound_record_storage": "Existing record storage cannot be adopted by first setup.",
        "invalid_declarative_policy": "The saved rights could not be validated.",
        "recovery_busy": "Recovery is busy. Wait for the current operation to finish.",
    }
    module_error(messages.get(code, "Cannot safely prepare Recovery. Check the workspace and Recovery catalog."), code)


def _rights_error(code):
    # Storage exceptions and their details can contain private paths.
    messages = {
        "not_authorized": "Only the local workspace owner can manage rights.",
        "workspace_not_registered": "Select a registered workspace.",
        "workspace_not_found": "Select an existing workspace by exact name or UUID.",
        "profile_mismatch": "The workspace does not match its registered identity.",
        "invalid_module_identity": "Supply an exact user.* or demo.* module ID, or builtin.contacts.",
        "invalid_arguments": "Use one or more exact names from cerebro definitions rights list without duplicates. "
                             "Use revoke to remove all rights. " + _CONTACTS_HELP,
        "declarative_policy_conflict": "Rights changed. Run definitions rights show and review a new proposal.",
        "invalid_declarative_policy": "The saved rights could not be validated.",
        "confirmation_required": "Workspace changed. Select the workspace again and review a new proposal.",
        "rights_already_empty": "There are no rights to revoke.",
        "recovery_busy": "Recovery is busy. Inspect the rights after the current operation finishes.",
    }
    module_error(messages.get(code, "Cannot access rights safely. Check the workspace and Recovery catalog."), code)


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
        if action == "prepare-recovery":
            _recovery_error(exc.code)
        if action.startswith("rights."):
            _rights_error(exc.code)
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
        if action == "prepare-recovery":
            _recovery_error("operation_failed")
        if action.startswith("rights."):
            _rights_error("operation_failed")
        module_error(str(exc), "operation_failed")
    status = "preview" if action == "diff" else "success"
    if result is None:
        status = "cancelled"
    typer.echo(json.dumps({"status": status, "operation": f"definitions.{action}", "data": result}))
    if result is None:
        raise typer.Exit(1)


@app.command("prepare-recovery", cls=JsonCommand)
def prepare_recovery(json_output: JsonOption = False):
    """Prepare Recovery once for user modules in this registered workspace.

    Run directly at the owner's terminal. Grants no rights and activates no modules.
    Built-in writes and Recovery snapshots continue before and after activation.
    Existing or partial setup cannot be replaced or repaired here.
    """
    _run("prepare-recovery")


@rights_app.command("list", cls=JsonCommand)
def list_rights(json_output: JsonOption = False):
    """List supported rights, including those for internal operations. Use --help to find commands."""
    _run("rights.list")


@rights_app.command("show", cls=JsonCommand)
def show_rights(module: RightsModule, json_output: JsonOption = False):
    """Inspect one exact ID's rights and rights revision, even before activation."""
    _run("rights.show", module)


@rights_app.command("replace", cls=JsonCommand)
def replace_rights(module: RightsModule, rights_revision: RightsRevision,
                   rights: Annotated[list[str], typer.Argument(help="Complete nonempty set. " + _CONTACTS_HELP)],
                   json_output: JsonOption = False):
    """Replace the entire set after review. Omitted rights are removed. Use revoke to remove all."""
    _run("rights.replace", module, rights_revision, rights)


@rights_app.command("revoke", cls=JsonCommand)
def revoke_rights(module: RightsModule, rights_revision: RightsRevision, json_output: JsonOption = False):
    """Revoke all rights after review. Keep the definition and data."""
    _run("rights.revoke", module, rights_revision)


@app.command(cls=JsonCommand)
def draft(module: Module, destination: Destination,
          name: Annotated[str | None, typer.Option("--name", help="Display name. Defaults to the ID.")] = None,
          json_output: JsonOption = False):
    """Create a revision 1 file for record.create, record.read and record.list without activation or rights changes."""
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
    """List definition revisions only. Requires definition.read, definition.history and effect.read."""
    _run("history", module)


@app.command(cls=JsonCommand)
def export(module: Module, destination: Destination,
           revision: Annotated[int | None, typer.Option("--revision", min=1, max=2147483647,
                                                       help="Historical revision. Defaults to active.")] = None,
           json_output: JsonOption = False):
    """Save only the definition JSON. Requires definition.read and effect.read, plus definition.history for --revision."""
    _run("export", module, destination, revision)


@app.command(cls=JsonCommand)
def disable(module: Module, revision: Revision, json_output: JsonOption = False):
    """Confirm disabling a known revision. Keep records, links and grants."""
    _run("disable", module, revision, enabled=False)


@app.command(cls=JsonCommand)
def enable(module: Module, revision: Revision, json_output: JsonOption = False):
    """Confirm re-enabling a known disabled revision without changing grants."""
    _run("enable", module, revision, enabled=True)
