"""Local-owner CLI for records in an active module definition."""

import json
import sys
from typing import Annotated

import typer

from .access import require_local_owner
from .cli_common import JsonCommand, JsonGroup, module_error, resolve_workspace
from .profiles import ProfileError, require_registration


app = typer.Typer(
    cls=JsonGroup,
    help="Manage records as the local owner of a registered workspace with declarative Recovery protection. "
         "Each operation requires an enabled module, a matching declaration and current rights. "
         "The default draft omits search, update and delete. Copy Reference from create, list or search. "
         "Save a request ID before each write. Use the active definition revision and, for update or delete, "
         "the current record version. Delete moves one exact version to Trash directly at the owner's terminal.",
)
Module = Annotated[str, typer.Argument(help="Exact user.* or demo.* module ID.")]
Reference = Annotated[str, typer.Argument(help="Full MODULE:RECORD_ID from Reference in this workspace.")]
Revision = Annotated[int | None, typer.Option(
    "--revision", min=1, max=2147483647, help="Require this active definition revision. Defaults to the current one.",
)]
# Collect occurrences so a repeated option cannot silently replace an earlier write constraint.
WriteRevision = Annotated[list[int], typer.Option(
    "--revision", min=1, max=2147483647, help="Exact active definition revision (data.revision).",
)]
Version = Annotated[list[int], typer.Option(
    "--version", min=1, max=2**63 - 1, help="Expected record version from the last read (data.record.version).",
)]
RequestId = Annotated[list[str], typer.Option(
    "--request-id", help="Choose and save a new ID before submission (1-128 ASCII letters, digits, _ or -). "
                         "If the reply is lost, check Recovery and retry the exact request with the same ID.",
)]
Fields = Annotated[list[str], typer.Option(
    "--fields", metavar="JSON", help='One typed JSON object, e.g. \'{"label":"Hive"}\'. Use null only where allowed.',
)]
Filter = Annotated[list[str] | None, typer.Option(
    "--filter", metavar="FIELD:OP:JSON",
    help="""One top-level field. Use eq or numeric lt, lte, gt, gte. Quote JSON strings, e.g. 'label:eq:"Hive"'.""",
)]
Limit = Annotated[int, typer.Option("--limit", min=1, max=100, help="Maximum records per page.")]
Offset = Annotated[int, typer.Option("--offset", min=0, max=1_000_000, help="Use next_offset from the previous page.")]
JsonOption = Annotated[bool, typer.Option("--json", help="Emit the structured JSON result.")]


def _error(code, *, write=False):
    # Never echo a storage exception, a rejected value or another workspace's details.
    messages = {
        "not_authorized": "Only the local workspace owner can access these records.",
        "workspace_not_registered": "Select a registered workspace.",
        "workspace_not_found": "Select an existing workspace by exact name or UUID.",
        "profile_mismatch": "The workspace does not match its registered identity.",
        "operation_unavailable": "Check the exact module ID, availability, declared operation and current rights.",
        "definition_revision_conflict": "The definition revision changed. Start again with the active revision.",
        "record_not_found": "Record not found in the selected module and workspace.",
        "invalid_arguments": "Check the record reference, search text, page or single FIELD:OP:JSON condition.",
    }
    if write:
        messages.update({
            "invalid_arguments": "Check the full reference, request ID, revision, version and typed JSON fields. "
                                 "Supply each option once.",
            "record_revision_conflict": "The record changed. Read it again before making a new decision.",
            "request_conflict": "This request ID conflicts with an earlier request or a restore. Check current state.",
            "confirmation_required": "The proposal changed. Review the current target and retry.",
        })
    fallback = ("Write outcome unconfirmed. Check Recovery before retrying the exact request with the same ID."
                if write else "Cannot read records safely. Check the workspace and Recovery catalog.")
    module_error(messages.get(code, fallback), code)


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
    if data is None:
        payload.update(status="cancelled", data=None)
        if wrapped or json_output:
            typer.echo(json.dumps(payload))
        else:
            ResultRenderer(sys.stdout).render(payload, f"definitions records {operation}")
        raise typer.Exit(1)
    if json_output:
        typer.echo(json.dumps({**payload, "data": data}))
        return

    renderer = ResultRenderer(sys.stdout)
    payload["data"] = {key: data[key] for key in ("module_id", "revision", "request_id") if key in data}
    if wrapped:
        typer.echo(json.dumps(payload))
    else:
        renderer.render(payload, f"definitions records {operation}")

    if operation == "delete":
        typer.echo(f'Reference: {data["reference"]}')
        typer.echo(f'Moved version {data["expected_version"]} to Trash.')
        return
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


def _read(host, operation, module, revision, record_id, **page):
    if record_id is not None:
        inputs = {"ref": {"module_id": module, "record_id": record_id}}
    else:
        inputs = _page(**page)
    if revision is None:
        revision = host.active_revision(module)
    response = host.call(module, f"record.{operation}", inputs, revision=revision)
    data = {"module_id": module, "revision": revision}
    if record_id is not None:
        return {**data, "record": response["record"]}
    return {**data, "items": response["items"], "next_offset": response["next_offset"]}


def _run(operation, module, revision, json_output, *, record_id=None, **options):
    from cerebro.application.definitions.format import DefinitionError
    from cerebro.workspace_recovery import RecoveryError
    from .definition_cli_actions import _host

    write = operation in {"create", "update", "delete"}
    try:
        require_local_owner()
        root = resolve_workspace()
        identity = require_registration(root)["profile_id"]
        host = _host(root, identity, module)
        if write:
            from .definition_record_writes_cli import write_record

            data = write_record(host, root, identity, operation, module, revision, record_id, **options)
        else:
            data = _read(host, operation, module, revision, record_id, **options)
    except (ProfileError, DefinitionError) as exc:
        _error(exc.code, write=write)
    except (OSError, RecoveryError):
        _error("operation_failed", write=write)

    if data and "record" in data:
        data["record"] = _with_reference(data["record"])
    elif data and "items" in data:
        data["items"] = [_with_reference(item) for item in data["items"]]

    _emit(operation, data, json_output)


@app.command("read", cls=JsonCommand)
def read_record(
    reference: Annotated[str, typer.Argument(
        help="MODULE:RECORD_ID from Reference, data.record.reference or data.items[].reference.",
    )],
    revision: Revision = None, json_output: JsonOption = False,
):
    """Open the current record using its create, list or search reference in the same workspace."""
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
    """Requires record.search. Match case-sensitive text in a top-level string value and any supplied filter."""
    _run("search", module, revision, json_output, text=text, filters=filters, limit=limit, offset=offset)


@app.command("create", cls=JsonCommand)
def create_record(module: Module, fields: Fields, revision: WriteRevision, request_id: RequestId,
                  json_output: JsonOption = False):
    """Supply all required fields. Save the returned Reference and version. Also requires record.read and effect.read."""
    _run("create", module, revision, json_output, fields=fields, request_id=request_id)


@app.command("update", cls=JsonCommand)
def update_record(reference: Reference, fields: Fields, revision: WriteRevision, version: Version,
                  request_id: RequestId, json_output: JsonOption = False):
    """Replace one or more fields. Omitted fields stay unchanged. Also requires record.read and effect.read rights."""
    module, _, record_id = reference.partition(":")
    _run("update", module, revision, json_output, record_id=record_id, version=version,
         fields=fields, request_id=request_id)


@app.command("delete", cls=JsonCommand)
def delete_record(reference: Reference, revision: WriteRevision, version: Version, request_id: RequestId,
                  json_output: JsonOption = False):
    """Move this exact record version to Trash. Run directly at the owner's terminal. No permanent deletion."""
    module, _, record_id = reference.partition(":")
    _run("delete", module, revision, json_output, record_id=record_id, version=version, request_id=request_id)
