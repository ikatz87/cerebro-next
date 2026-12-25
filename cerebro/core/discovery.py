"""Workspace-independent skills and compact metadata for public CLI operations."""

from importlib.resources import files
import json

import click
import typer

from .cli_common import JsonCommand, module_error, resolve_workspace
from .modules import list_modules, module_cli_metadata, module_skill_present
from .profiles import ProfileError, require_registration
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


def register_discovery(app):
    @app.command("skill", cls=JsonCommand)
    def skill():
        """Read the official Application Skill from the installation (Markdown)."""
        print_skill("application")

    @app.command("capabilities", cls=JsonCommand)
    def capabilities(
        context: typer.Context,
        module: str | None = typer.Option(None, "--module", help="Show operations for one module."),
    ):
        """Discover bundled commands and permitted workspace record commands."""
        from .dynamic_module_cli import available_commands, bound_command, inventory_entry

        module = module_owner(module)
        registrations = get_module_registrations()
        user_modules = {}
        inventory = {}
        workspace = {"registered": None}
        try:
            root = resolve_workspace()
            workspace["directory"] = str(root)
            try:
                require_registration(root)
            except ProfileError as exc:
                if exc.code != "workspace_not_registered":
                    raise
                workspace["registered"] = False
            else:
                workspace["registered"] = True
            inventory = {entry["name"]: entry for entry in list_modules(root)}
            if workspace["registered"] and module not in registrations:
                user_modules = available_commands(context, expected_root=root)
        except ProfileError as exc:
            workspace["error"] = {"code": exc.code, "message": str(exc)}
        if module is not None and module not in registrations and module not in user_modules:
            module_error("Unknown module. Run cerebro modules list for available commands.", "unknown_module")
        entries = []
        for name in [module] if module else [*sorted(registrations), *user_modules]:
            if name in user_modules:
                entry = inventory_entry(name, user_modules[name])
                if module:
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
            if name == "workflows":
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
            if module:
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
        typer.echo(json.dumps({"status": "success", "workspace": workspace,
                               "application_skill": ["skill"], "graph_skill": ["graph", "skill"],
                               "modules": entries}, ensure_ascii=False))
