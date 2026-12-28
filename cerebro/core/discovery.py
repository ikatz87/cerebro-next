"""Workspace-independent skills, compact discovery and opt-in CLI schemas."""

from importlib.resources import files
import json
import sys

import click
import typer

from .access import require_local_owner
from .cli_common import JsonCommand, module_error, resolve_workspace
from .modules import list_modules, module_cli_metadata, module_skill_present
from .profiles import ProfileError, _database_present, _read_registration, _workspace_directory
from cerebro.modules.names import module_owner, public_name
from cerebro.modules.registration import get_module_registrations


def print_skill(name):
    typer.echo(files("cerebro").joinpath("skills", f"{name}.md").read_text(encoding="utf-8"), nl=False)


def _describe_command(ctx, path, preferred):
    """Read argument requirements from the registered command without invoking it."""
    for token in path:
        command = ctx.command.get_command(ctx, token)
        ctx = click.Context(command, parent=ctx, info_name=token)
    return _describe_parameters(command, path, preferred)


def _describe_parameters(command, path, preferred=None):
    parameters = []
    for param in command.params:
        option = param.opts[0] if isinstance(param, click.Option) else None
        name = option or param.name
        if not param.required and preferred is not None and name not in preferred:
            continue
        description = {"name": name, "required": param.required}
        if option is None:
            description["positional"] = True
        parameters.append(description)
    result = {"command": path}
    if parameters:
        result["parameters"] = parameters
    return result


def _parameter_schema(param):
    """Describe the parser, without resolving defaults, prompting or converting input."""
    option = isinstance(param, click.Option)
    result = {"name": param.opts[0] if option else param.name,
              "required": param.required, "type": param.type.name}
    if not option:
        result["positional"] = True
    else:
        if param.is_flag:
            result["flag"] = True
        if param.opts[1:]:
            result["aliases"] = param.opts[1:]
        if param.secondary_opts:
            result["secondary_options"] = param.secondary_opts
        if param.multiple:
            result["multiple"] = True
    if param.nargs != 1:
        result["nargs"] = param.nargs
    if param.metavar:
        result["metavar"] = param.metavar
    if isinstance(param.type, click.Choice):
        result["choices"] = [getattr(value, "value", value) for value in param.type.choices]
        result["case_sensitive"] = param.type.case_sensitive
    if isinstance(param.type, (click.IntRange, click.FloatRange)):
        result["type"] = "integer" if isinstance(param.type, click.IntRange) else "float"
        for bound in ("min", "max"):
            value = getattr(param.type, bound)
            if value is not None:
                result[bound] = value
                if getattr(param.type, f"{bound}_open"):
                    result[f"{bound}_open"] = True
    if help_text := getattr(param, "help", None):
        result["help"] = help_text
    return result


def _command_schema(command, path, *, record=False):
    parameters = []
    usage = ["cerebro", *path]
    output = []
    for param in command.params:
        if getattr(param, "hidden", False):
            continue
        if isinstance(param, click.Option) and param.opts[0] in {"--json", "--details"}:
            output.append(param.opts[0])
            continue
        item = _parameter_schema(param)
        # Bound record parsers collect occurrences to reject duplicate options.
        if record and item.pop("multiple", False):
            item["max_occurrences"] = 1
        parameters.append(item)
        label = param.metavar or param.name.upper()
        if item.get("positional"):
            usage.append(label if param.required else f"[{label}]")
        elif param.required:
            usage.append(item["name"])
            if not param.is_flag:
                usage.append(label)
    if output or any(not p["required"] and not p.get("positional") for p in parameters):
        usage.append("[OPTIONS]")
    result = {"command": path, "usage": " ".join(usage), "parameters": parameters,
              "output_options": output, "json": "--json" in output}
    if command.help:
        result["help"] = command.help
    return result


def _public_commands(command, path):
    """Walk the registered tree only. Some groups also implement an operation."""
    if command.hidden:
        return
    if not isinstance(command, click.Group) or command.invoke_without_command:
        yield path, command
    if isinstance(command, click.Group):
        for name, child in command.commands.items():
            yield from _public_commands(child, [*path, name])


def _discovery_inventory(root):
    """Check the initialization marker and receipts without opening domain databases."""
    from .graph.storage import FILENAME as graph_filename
    from .initialization import _read as read_initialization

    with _workspace_directory(root) as (canonical, fd):
        profile = _read_registration(fd, canonical)
        state = read_initialization(fd, canonical, profile)
        inventory = {row["name"]: row for row in list_modules(canonical)}
        if state:
            installed = all(inventory.get(name, {}).get("initialized") for name in state["modules"])
            if state["state"] != "ready" or not installed or not _database_present(fd, filename=graph_filename):
                raise ProfileError(
                    "Workspace initialization is incomplete; inspect workspace status before retrying cerebro init.",
                    "workspace_initialization_incomplete",
                )
        return profile["profile_id"], inventory


def _module_schema(context, entry, inventory, metadata):
    name, public = entry["name"], entry["command"]
    group = context.find_root().command.commands.get(public)
    active = {key for key, row in inventory.items() if row.get("available") and not row.get("disabled")}
    entry["available"] = name in active and group is not None and not group.hidden
    commands = entry["commands"] = []
    skill = entry["skill"]
    reader = group.commands.get("skill") if isinstance(group, click.Group) else None
    if not entry["available"] or not skill["available"] or reader is None or reader.hidden:
        skill["available"] = False
        skill.pop("command")
    if group is None or group.hidden:
        return
    if entry["available"]:
        if parameters := _command_schema(group, [public])["parameters"]:
            entry["group_parameters"] = parameters
    for path, command in _public_commands(group, [public]):
        # Calendar's host clock is independent of workspace initialization.
        if not entry["available"] and path != ["calendar", "now"]:
            continue
        if path == [public, "skill"] and not skill["available"]:
            continue
        key = " ".join(path[1:])
        operation = _command_schema(command, path)
        if preferred := metadata.get("preferred_parameters", {}).get(key):
            present = {item["name"] for item in operation["parameters"]}
            operation["preferred_parameters"] = [option for option in preferred if option in present]
        if prerequisites := metadata.get("prerequisites", {}).get(key):
            operation["prerequisites"] = prerequisites
        if name in {"forge", "workflows"}:
            from cerebro.application.execution import registry

            registered = registry.get(f"{name}_{key.replace('-', '_')}")
            if registered is not None:
                if not registered.required_modules <= active:
                    continue
                operation["request_schema"] = registered.schema()
                operation["effect"] = registered.effect.value
                for parameter in operation["parameters"]:
                    if parameter["name"] == "--request" and registered.required:
                        # Click accepts its empty default, but the operation requires JSON keys.
                        parameter["required_for_request"] = True
                        operation["usage"] = f"cerebro {public} {key} --request JSON [OPTIONS]"
        commands.append(operation)
    by_path = {tuple(item["command"]): item for item in commands}
    for kind, spec in metadata.get("retrieval", {}).items():
        path = [public, *spec["command"].split()]
        if reader := by_path.get(tuple(path)):
            hint = {**spec, "command": path}
            if "request_schema" in reader:
                hint["request_option"] = "--request"
            entry.setdefault("retrieval", {})[kind] = hint


def register_discovery(app):
    @app.command("skill", cls=JsonCommand)
    def skill():
        """Read the official Application Skill from the installation (Markdown)."""
        print_skill("application")

    @app.command("capabilities", cls=JsonCommand)
    def capabilities(
        context: typer.Context,
        module: str | None = typer.Option(None, "--module", help="Show operations for one module."),
        schema: bool = typer.Option(False, "--schema", help=(
            "Describe available CLI commands, parameters and retrieval. Use --module MODULE --schema --json. "
            "Discovery grants no permissions."
        )),
        json_output: bool = typer.Option(False, "--json", help="Emit the structured JSON result."),
    ):
        """Discover bundled commands and permitted workspace record commands."""
        from .dynamic_module_cli import available_commands, bound_command, inventory_entry

        if schema:
            from cerebro.cli_presentation import OutputStream

            machine = sys.stdout.mode.json if isinstance(sys.stdout, OutputStream) else json_output
            if not module or not machine:
                module_error("Use cerebro capabilities --module MODULE --schema --json.", "invalid_arguments")
            # CLI parsers include local-only commands. Transport grants describe a
            # different surface and cannot safely be inferred from CLI syntax.
            try:
                require_local_owner()
            except ProfileError as exc:
                module_error(str(exc), exc.code)

        module = module_owner(module)
        registrations = get_module_registrations()
        user_modules = {}
        inventory = {}
        workspace = {"registered": None}
        try:
            # Ordinary selection performs a full domain integrity preflight.
            # Discovery uses the same selector and validates metadata only.
            root = resolve_workspace(allow_incomplete=True)
            try:
                identity, inventory = _discovery_inventory(root)
            except ProfileError as exc:
                if exc.code != "workspace_not_registered":
                    raise
                workspace["registered"] = False
                inventory = {entry["name"]: entry for entry in list_modules(root)}
            else:
                workspace["registered"] = True
                if module not in registrations:
                    user_modules = available_commands(context, expected_root=root, expected_profile_id=identity)
            workspace["directory"] = str(root)
        except ProfileError as exc:
            workspace["error"] = {"code": exc.code, "message": str(exc)}
        if module is not None and module not in registrations and module not in user_modules:
            module_error("Unknown module. Run cerebro modules list for available commands.", "unknown_module")
        entries = []
        for name in [module] if module else [*sorted(registrations), *user_modules]:
            if name in user_modules:
                entry = inventory_entry(name, user_modules[name])
                if schema:
                    entry["commands"] = [
                        _command_schema(bound_command(context, name, op), [name, op], record=True)
                        for op in user_modules[name]
                    ]
                    if "read" in user_modules[name]:
                        entry["retrieval"] = {"record": {"command": [name, "read"], "argument": "record_id"}}
                elif module:
                    operations = [_describe_parameters(bound_command(context, name, op), [name, op])
                                  for op in user_modules[name]]
                    entry["entities"] = {"record": {"operations": operations}}
                else:
                    entry["entity_types"] = ["record"]
                    entry["details_command"] = ["capabilities", "--module", name]
                entries.append(entry)
                continue
            command_name = public_name(name)
            graph = registrations[name].declaration
            metadata = module_cli_metadata(name)
            if name == "workflows" and not schema:
                from cerebro.application.execution import registry
                plans = [op.name.removeprefix("workflows_").replace("_", "-")
                         for op in registry.list(group=name) if op.local_owner]
                metadata = {**metadata, "entities": {**metadata["entities"], "plan": plans}}
            status = inventory.get(name, {})
            skill = {"command": [command_name, "skill"], "requires_installation": True, "available": False}
            if status.get("status") == "installed" or status.get("legacy_database"):
                try:
                    skill["available"] = module_skill_present(root, name)
                except (ProfileError, OSError) as exc:
                    skill["error"] = getattr(exc, "code", "unsafe_path")
            entry = {"name": name, "command": command_name, "status": status.get("status", "unknown"), "skill": skill,
                     "graph_entity_types": list(graph.entity_types)}
            entry["searchable_entity_types"] = sorted(registrations[name].searchers)
            if "code" in status:
                entry["installation_error"] = status["code"]
            if schema:
                _module_schema(context, entry, inventory, metadata)
            elif module:
                entry["entities"] = {}
                for kind, commands in metadata.get("entities", {}).items():
                    operations = []
                    for command in commands:
                        preferred = metadata.get("preferred_parameters", {}).get(command, ())
                        operation = _describe_command(context.parent, [command_name, *command.split()], preferred)
                        if name in {"forge", "workflows"}:
                            from cerebro.application.execution import registry
                            registered = registry.get(f"{name}_{command.replace('-', '_')}")
                            if registered is not None:
                                operation["request_schema"] = registered.schema()
                                operation["effect"] = registered.effect.value
                        prerequisites = metadata.get("prerequisites", {}).get(command)
                        if prerequisites:
                            operation["prerequisites"] = prerequisites
                        operations.append(operation)
                    retrieval = metadata.get("retrieval", {}).get(kind)
                    entry["entities"][kind] = {"operations": operations}
                    if retrieval:
                        entry["entities"][kind]["retrieval"] = {
                            **retrieval, "command": [command_name, *retrieval["command"].split()],
                        }
            else:
                entry["entity_types"] = list(metadata.get("entities", {}))
                entry["details_command"] = ["capabilities", "--module", command_name]
            entries.append(entry)
        result = {"status": "success", "workspace": workspace,
                  "application_skill": ["skill"], "graph_skill": ["graph", "skill"], "modules": entries}
        if schema:
            result["verification"] = (
                "Check status and result. Read the exact returned ID in this workspace using the matching retrieval "
                "or specific permitted reader. Compare every requested value and both relationship endpoints. "
                "Report any missing evidence. Capability does not grant permission."
            )
        typer.echo(json.dumps(result, ensure_ascii=False, separators=(",", ":") if schema else None))
