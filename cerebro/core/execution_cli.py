"""JSON CLI for the local execution operation registry."""

import json
from typing import Annotated

import typer

from cerebro.application.execution import registry
from cerebro.application.operations import Effect, WorkspaceContext, execute
from cerebro.modules.forge.executor import MAX_MESSAGE
from cerebro.modules.forge.values import read_selected
from .cli_common import JsonCommand, JsonGroup, module_error, module_result, resolve_workspace
from .access import require_local_owner
from .cli_decisions import decide
from .profiles import ProfileError, require_registration


def unique_pairs(items):
    result = {}
    for name, value in items:
        if name in result:
            raise ValueError("Duplicate JSON key.")
        result[name] = value
    return result


def invoke(operation, request):
    try:
        encoded = read_selected(request[1:], MAX_MESSAGE) if request.startswith("@") else request
        if len(encoded) > MAX_MESSAGE:
            raise ValueError
        arguments = json.loads(encoded, object_pairs_hook=unique_pairs, parse_constant=lambda value: int(value))
    except (ValueError, RecursionError, ProfileError) as exc:
        module_error("Supply a valid JSON request or @path to a regular JSON file.", getattr(exc, "code", "invalid_arguments"))
    if operation.local_owner:
        from .workflow_cli import invoke_plan
        return invoke_plan(operation, arguments)
    try:
        root = resolve_workspace()
        context = WorkspaceContext(root, frozenset(Effect))
        if operation.name == "forge_approve":
            require_local_owner()
            if problem := operation.validate(arguments):
                module_error(problem, "invalid_arguments")
            identity = require_registration(root)["profile_id"]
            context = WorkspaceContext(root, frozenset(Effect), expected_profile_id=identity)
            query = {key: arguments[key] for key in ("target", "version")}
            reviewed = execute(context, registry.get("forge_show"), query, require_active_module=True)
            if reviewed["status"] != "ok":
                module_error(reviewed["error"]["message"], reviewed["error"]["code"])
            tool = reviewed["data"]
            if tool["version"] != arguments["version"] or tool["fingerprint"] != arguments["fingerprint"]:
                module_error("Tool version or fingerprint changed. Review it again.", "definition_changed")
            message = (f"Approve Forge code {tool['name']} ({tool['id']}) version {tool['version']} "
                       "for execution under existing permissions. Nothing runs now.")
            if not decide(root, message, identity=identity):
                module_error("Forge approval cancelled.", "confirmation_required")
            # Re-resolve names as well as versions. The service verifies the exact digest under lock.
            if execute(context, registry.get("forge_show"), query, require_active_module=True) != reviewed:
                module_error("Tool changed. Review it again.", "definition_changed")
            arguments["target"] = tool["id"]
        response = execute(context, operation, arguments, require_active_module=operation.name == "forge_approve")
    except ProfileError as exc:
        module_error(str(exc), exc.code)
    if response["status"] != "ok":
        error = response["error"]
        module_error(error["message"], error["code"])
    result = response["data"]
    if isinstance(result, dict) and result.get("status") in {"failed", "interrupted"}:
        typer.echo(json.dumps({"status": result["status"], "operation": operation.name, "data": result},
                              ensure_ascii=False))
        raise typer.Exit(1)
    module_result(operation.name, lambda: result, workspace_required=False)


def handler(operation):
    def command(
        request: Annotated[str, typer.Option("--request", help="JSON object or @path to a JSON request file.")] = "{}",
        json_output: Annotated[bool, typer.Option("--json", help="Emit structured JSON.")] = False,
    ):
        invoke(operation, request)
    return command


def skill_handler(group):
    def show_skill():
        from cerebro.modules.forge.storage import read_skill
        try:
            typer.echo(read_skill(resolve_workspace(), group), nl=False)
        except ProfileError as exc:
            module_error(str(exc), exc.code)
    return show_skill


def register_execution_cli(app):
    for group, help_text in (
        ("forge", "Save, review, approve and execute versioned scripts."),
        ("workflows", "Compose Forge workflows or use plan-operations, plan-check and plan-save for record plans."),
    ):
        commands = typer.Typer(cls=JsonGroup, help=help_text)
        for operation in registry.list(group=group):
            name = operation.name.removeprefix(group + "_").replace("_", "-")
            help_text = operation.description
            if operation.name in {"workflows_plan_approve", "workflows_plan_revoke"}:
                help_text += (" A personal terminal command is sufficient for a manual read/count plan. "
                              "For code or a write proposal, type yes at the terminal.")
            elif operation.name in {"forge_approve", "workflows_plan_confirm"}:
                help_text += " Type yes at the local terminal. Enter cancels."
            if operation.local_owner:
                help_text += ' Use --request @file.json or JSON with "representation_version": 1. '
                help_text += "Required keys: " + ", ".join(operation.required) + "."
            commands.command(name, cls=JsonCommand, help=help_text)(handler(operation))

        commands.command("skill", cls=JsonCommand, help="Print module instructions.")(skill_handler(group))
        app.add_typer(commands, name=group)
