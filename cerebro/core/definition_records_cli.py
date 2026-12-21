"""Read-only local-owner CLI for records in an active module definition."""

import json
import sys
from typing import Annotated

import typer

from .access import require_local_owner
from .cli_common import JsonCommand, JsonGroup, module_error, resolve_workspace
from .profiles import ProfileError, require_registration


app = typer.Typer(
    cls=JsonGroup,
    help="Read existing records as the local owner of a registered workspace. Each operation requires "
         "an enabled module, a matching declaration and current rights. Copy the Reference from list or "
         "search into read. The default draft does not declare search.",
)
Module = Annotated[str, typer.Argument(help="Exact user.* or demo.* module ID.")]
Revision = Annotated[int | None, typer.Option(
    "--revision", min=1, max=2147483647, help="Require this active definition revision. Defaults to the current one.",
)]
Filter = Annotated[list[str] | None, typer.Option(
    "--filter", metavar="FIELD:OP:JSON",
    help="""One condition. Use eq or numeric lt, lte, gt, gte. Quote JSON strings, e.g. 'label:eq:"Hive"'.""",
)]
Limit = Annotated[int, typer.Option("--limit", min=1, max=100, help="Maximum records per page.")]
Offset = Annotated[int, typer.Option("--offset", min=0, max=1_000_000, help="Use next_offset from the previous page.")]
JsonOption = Annotated[bool, typer.Option("--json", help="Emit the structured JSON result.")]


def _error(code):
    # Never echo a storage exception, a rejected value or another workspace's details.
    messages = {
        "not_authorized": "Only the local workspace owner can read these records.",
        "workspace_not_registered": "Select a registered workspace.",
        "workspace_not_found": "Select an existing workspace by exact name or UUID.",
        "profile_mismatch": "The workspace does not match its registered identity.",
        "operation_unavailable": "Check the exact module ID, availability, declared operation and current rights.",
        "definition_revision_conflict": "The definition revision changed. Start again with the active revision.",
        "record_not_found": "Record not found in the selected module and workspace.",
        "invalid_arguments": "Check the record reference, search text, page or single FIELD:OP:JSON condition.",
    }
    module_error(messages.get(code, "Cannot read records safely. Check the workspace and Recovery catalog."), code)


def _page(text, filters, limit, offset):
    query = {} if text is None else {"text": text}
    if filters:
        try:
            (condition,) = filters
            field, operator, encoded = condition.split(":", 2)
            value = json.loads(encoded)
        except (ValueError, RecursionError):
            _error("invalid_arguments")
        # Core validates the operator, field and JSON value against the active schema.
        query["filter"] = {operator: {field: value}}
    inputs = {"limit": limit, "offset": offset}
    if query:
        inputs["query"] = query
    return inputs


def _with_reference(record):
    ref = record["ref"]
    return {**record, "reference": f'{ref["module_id"]}:{ref["record_id"]}'}


def _emit(operation, data, json_output):
    from cerebro.cli_presentation import OutputStream, ResultRenderer

    # Next sets the leaf flag by default and selects the actual output mode
    # on the stream, including when --json is supplied on a parent group.
    wrapped = isinstance(sys.stdout, OutputStream)
    if wrapped:
        json_output = sys.stdout.mode.json
    payload = {"status": "success", "operation": f"definitions.records.{operation}"}
    if json_output:
        typer.echo(json.dumps({**payload, "data": data}))
        return

    renderer = ResultRenderer(sys.stdout)
    payload["data"] = {"module_id": data["module_id"], "revision": data["revision"]}
    if wrapped:
        typer.echo(json.dumps(payload))
    else:
        renderer.render(payload, f"definitions records {operation}")

    records = data["items"] if "items" in data else [data["record"]]
    for record in records:
        # Do not fold copyable references to the terminal width. Render user
        # field names like "items" as data, never as layout instructions.
        typer.echo(f'Reference: {record["reference"]}')
        renderer.fields({
            "version": record["version"], "definition_revision": record["definition_revision"],
            "created_at": record["created_at"], "updated_at": record["updated_at"],
            "fields": json.dumps(record["fields"], ensure_ascii=False),
        }, 1)
    if not records:
        typer.echo("No results.")
    if "next_offset" in data:
        offset = data["next_offset"]
        typer.echo("End of results." if offset is None else f"Next offset: {offset}")


def _run(operation, module, revision, json_output, *, record_id=None, **page):
    from cerebro.application.definitions.format import DefinitionError
    from cerebro.workspace_recovery import RecoveryError
    from .definition_cli_actions import _host

    try:
        require_local_owner()
        root = resolve_workspace()
        identity = require_registration(root)["profile_id"]
        host = _host(root, identity, module)
        if record_id is not None:
            inputs = {"ref": {"module_id": module, "record_id": record_id}}
        else:
            inputs = _page(**page)
        if revision is None:
            revision = host.active_revision(module)
        # RecordHost checks the revision and current authority together at dispatch.
        response = host.call(module, f"record.{operation}", inputs, revision=revision)
    except (ProfileError, DefinitionError) as exc:
        _error(exc.code)
    except (OSError, RecoveryError):
        _error("operation_failed")

    data = {"module_id": module, "revision": revision}
    if "record" in response:
        data["record"] = _with_reference(response["record"])
    else:
        data["items"] = [_with_reference(item) for item in response["items"]]
        data["next_offset"] = response["next_offset"]

    _emit(operation, data, json_output)


@app.command("read", cls=JsonCommand)
def read_record(
    reference: Annotated[str, typer.Argument(help="MODULE:RECORD_ID from Reference or data.items[].reference.")],
    revision: Revision = None, json_output: JsonOption = False,
):
    """Open the current record by its list or search reference in the same workspace."""
    module, _, record_id = reference.partition(":")
    _run("read", module, revision, json_output, record_id=record_id)


@app.command("list", cls=JsonCommand)
def list_records(module: Module, filters: Filter = None, limit: Limit = 25, offset: Offset = 0,
                 revision: Revision = None, json_output: JsonOption = False):
    """List a page of records, optionally matching one field condition."""
    _run("list", module, revision, json_output, text=None, filters=filters, limit=limit, offset=offset)


@app.command("search", cls=JsonCommand)
def search_records(module: Module, text: Annotated[str, typer.Argument(help="Literal search text, 1–256 characters.")],
                   filters: Filter = None, limit: Limit = 25, offset: Offset = 0,
                   revision: Revision = None, json_output: JsonOption = False):
    """Search only if record.search is declared. Text and the optional filter must both match."""
    _run("search", module, revision, json_output, text=text, filters=filters, limit=limit, offset=offset)
