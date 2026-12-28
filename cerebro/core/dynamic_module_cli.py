"""Invocation-local bindings from active record contracts to the existing CLI."""

from copy import copy
import sys

from cerebro.modules.names import public_name
from cerebro.modules.registration import get_module_registrations
from .access import require_local_owner
from .cli_common import JsonGroup, module_error, resolve_workspace
from .profiles import ProfileError, require_registration


def _records(ctx):
    return ctx.find_root().command.commands["definitions"].commands["records"]


def available_commands(ctx, *, expected_root=None, expected_profile_id=None):
    """Return only unambiguous, executable CLI names for this workspace selection."""
    from cerebro.workspace_recovery import RecoveryError

    try:
        require_local_owner()
        # Capabilities has already checked the initialization marker and receipts.
        # Revalidate its pinned selection without opening domain databases.
        if expected_profile_id is not None and expected_root is None:
            return {}
        root = resolve_workspace(allow_incomplete=expected_profile_id is not None)
        if expected_root is not None and root != expected_root:
            return {}
        identity = require_registration(root)["profile_id"]
        if expected_profile_id is not None and identity != expected_profile_id:
            return {}
        from cerebro.application.definitions.record_host import RecordHost
        from cerebro.application.definitions.types import QUALIFIED_ID

        modules = RecordHost(identity).discover_modules(root)
    except (ProfileError, RecoveryError, OSError, ValueError):
        # Unregistered, incomplete or unverifiable workspaces expose no user commands.
        return {}

    reserved = set(ctx.find_root().command.commands)
    for owner in get_module_registrations():
        reserved.update((owner, public_name(owner)))
    records = _records(ctx).commands
    result = {}
    for name, operations in modules.items():
        if (name in reserved or not name.startswith(("user.", "demo."))
                or not QUALIFIED_ID.fullmatch(name)):
            continue
        commands = tuple(op.removeprefix("record.") for op in operations if op.startswith("record."))
        if commands and len(set(commands)) == len(operations) and all(cmd in records for cmd in commands):
            result[name] = commands
    return result


def inventory_entry(name, commands):
    return {
        "name": name, "command": name, "status": "active", "enabled": True, "available": True,
        "record_commands": list(commands), "management_command": ["definitions", "--help"],
        "description": f"cerebro {name} <operation>\nRecords: {', '.join(commands)}\n"
                       f"Help: cerebro {name} --help\n"
                       "Management: cerebro definitions --help",
    }


def bound_command(ctx, name, operation):
    """Adapt only the module argument or reference. Keep the original parser and handler."""
    source = _records(ctx).commands[operation]
    command = copy(source)
    if operation == "read":
        command.help = "Open the current record by its local ID in this module and workspace."
    command.params = []
    for param in source.params:
        if param.name == "module":
            continue
        if param.name == "reference":
            param = copy(param)
            param.name = "record_id"
            param.metavar = "RECORD_ID"
            param.help = "Local record ID from data.record.ref.record_id or the part after ':' in Reference."
        command.params.append(param)

    def invoke(**kwargs):
        if "record_id" in kwargs:
            record_id = kwargs.pop("record_id")
            if ":" in record_id:
                module_error("Supply only the local record ID.", "invalid_arguments")
            kwargs["reference"] = f"{name}:{record_id}"
        else:
            kwargs["module"] = name
        return source.callback(**kwargs)

    command.callback = invoke
    return command


def _unavailable():
    module_error("Record command unavailable. Check the selected workspace and current permissions.",
                 "operation_unavailable", recovery={"command": ["modules", "list"]})


class _ModuleGroup(JsonGroup):
    def get_command(self, ctx, cmd_name):
        if cmd_name not in self.commands:
            _unavailable()
        return super().get_command(ctx, cmd_name)


def resolve_module(ctx, name, args):
    """Build a short-lived group without changing the static root or its aliases."""
    from cerebro.cli_presentation import OutputStream

    records = _records(ctx)
    group = _ModuleGroup(name=name, no_args_is_help=True, rich_markup_mode=records.rich_markup_mode, help=(
        "Currently permitted record commands. Use cerebro definitions --help for management. "
        "Each request is checked again when executed."
    ))
    # Next parses output flags against the static tree before resolving any workspace.
    # Apply the same grammar to the bound arguments, including on a denied retry.
    bindings = {op: bound_command(ctx, name, op) for op in records.commands}
    if isinstance(sys.stdout, OutputStream):
        from cerebro.next_cli import _configure_output, _json_requested

        mode = sys.stdout.mode
        _configure_output(group, mode)
        group.commands = bindings
        mode.json = mode.json or _json_requested(group, args)
    commands = available_commands(ctx).get(name)
    if not commands:
        _unavailable()
    group.commands = {op: bindings[op] for op in commands}
    return group
