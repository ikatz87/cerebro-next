"""Shared CLI workspace selection and structured argument errors."""

import json
from pathlib import Path

import click
import typer
from typer.core import TyperCommand, TyperGroup

if __package__:
    from .profiles import ProfileError
else:
    from profiles import ProfileError


def workspace_selectors(root=None):
    """Collect selectors at every supported CLI argument level."""
    context = click.get_current_context(silent=True)
    directories = [Path(root)] if root is not None else []
    selectors = []
    while context is not None:
        if (value := context.params.get("directory")) is not None:
            directories.append(Path(value))
        if (value := context.params.get("workspace")) is not None:
            selectors.append(value)
        context = context.parent
    if len({str(value.absolute()) for value in directories}) > 1 or len(set(selectors)) > 1:
        raise ProfileError("Conflicting workspace selectors.", "workspace_selector_conflict")
    if selectors and directories:
        raise ProfileError("Supply either --workspace or --directory, not both.", "workspace_selector_conflict")
    return selectors[0] if selectors else None, directories[0] if directories else None


def resolve_workspace(root: Path | None = None, *, allow_incomplete: bool = False) -> Path:
    """Resolve once per CLI selection; integrations use profiles directly."""
    from .workspaces import select, select_details

    selector, directory = workspace_selectors(root)
    context = click.get_current_context(silent=True)
    cache = context.find_root().meta.setdefault("cerebro_workspace_selection", {}) if context else {}
    key = (selector, str(directory.absolute()) if directory is not None else None, allow_incomplete)
    if key not in cache:
        cache[key] = select_details(selector, directory, allow_incomplete=allow_incomplete)
    else:
        # Activation in another process must not redirect an in-flight operation.
        select(directory=cache[key].root, allow_incomplete=allow_incomplete)
    if context:
        context.find_root().meta["cerebro_workspace"] = cache[key]
    return cache[key].root


def workspace_selection():
    """Return the bound CLI selection without discovering or opening storage."""
    context = click.get_current_context(silent=True)
    return context.find_root().meta.get("cerebro_workspace") if context else None



def _command_path(ctx):
    contexts = []
    while ctx is not None and ctx.parent is not None:
        contexts.append(ctx)
        ctx = ctx.parent
    contexts.reverse()
    # Keep the alias parent for workspace selection while recommending the
    # canonical domain path in diagnostics.
    if (len(contexts) >= 2 and contexts[0].info_name == "modules"
            and isinstance(contexts[1].command, TyperGroup) and contexts[1].command.hidden):
        contexts = contexts[1:]
    names = [context.info_name for context in contexts]
    if names and names[0] == "companies":
        names[0] = "organizations"
    return names


def recovery_hint(code, ctx=None):
    """Return safe next reads from the error and public command path."""
    if ctx is None:
        ctx = click.get_current_context(silent=True)
    path = _command_path(ctx)
    if code in {"workspace_not_registered", "module_not_installed"}:
        return {"command": ["capabilities"], "hint": "Check the exact workspace and module status. Use cerebro init to prepare built-in modules."}
    if code == "unsafe_permissions":
        return {"hint": "Use an existing directory owned by the ordinary user with no group or other write access. Cerebro storage requires private permissions."}
    if code == "unsafe_path":
        return {"hint": "Check the canonical directory and pass it before the command with -d. Use the owning ordinary user."}
    if code == "invalid_skills_path":
        return {"hint": "Check HERMES_SKILLS_DIR and any legacy skill directory. Use an absolute real directory inside the exact workspace, or unset the override to use the default."}
    if code == "asset_type_not_found":
        return {"command": ["assets", "types", "list"], "hint": "Select an existing Asset Type by name or UUID."}
    if code in {"invalid_entity_reference", "graph_entity_type_unsupported", "graph_resolution_unsupported",
                "graph_module_unavailable", "graph_entity_not_found"}:
        return {"command": ["capabilities"], "hint": "Check supported Graph types and module installation. Use module:entity_type:local_id for Graph and the owning module's local ID for records."}
    if code in {"graph_sync_required", "projects_schema_upgrade_required"}:
        return {"command": ["graph", "sync"], "hint": "Synchronize the selected workspace when authorized."}
    if code in {"invalid_uuid", "invalid_concept_id", "invalid_contact_id"} or (
        code.endswith("_not_found") and path and path[-1] in {"get", "show"}
        and path[0] not in {"graph", "modules"}
    ):
        return {"command": [*path, "--help"], "hint": "Use the owning module's record ID. If starting with a Graph node UID, read graph nodes get and use its retrieval arguments."}
    if code == "invalid_arguments":
        return {"command": [*path, "--help"]}
    return None


def module_error(message: str, code: str = "operation_failed", *, details: dict | None = None,
                 exit_code: int = 1, recovery: dict | None = None) -> None:
    payload = {"status": "error", "error": message, "message": message, "code": code}
    if recovery is None:
        recovery = recovery_hint(code)
    if recovery:
        payload["recovery"] = recovery
    if details:
        payload = {**details, **payload}
    typer.echo(json.dumps(payload, ensure_ascii=False), err=True)
    raise typer.Exit(code=exit_code)


def argument_error(exc, ctx, *, exit_code=1):
    details = {}
    path = _command_path(ctx)
    param = getattr(exc, "param", None)
    if param is not None:
        expected = {"name": param.name, "type": param.type.name}
        if param.name == "contact_id" and path and path[-1] == "get":
            expected = {"name": "contact_id", "type": "positive_integer",
                        "hint": "Use the Contacts local_id from the Graph retrieval hint."}
        details["expected"] = expected
    module_error(exc.format_message(), "invalid_arguments", details=details, exit_code=exit_code,
                 recovery=recovery_hint("invalid_arguments", ctx))


def select_name(positional: str | None, named: str | None) -> str:
    """Accept one display name from the preferred flag or the legacy argument."""
    if (positional is None) == (named is None):
        module_error("Supply one name with --name NAME or the positional NAME.", "invalid_arguments")
    return named if named is not None else positional


def select_query(query: str | None, legacy: str | None, legacy_label: str) -> str | None:
    """Add a preferred search option while preserving the legacy input."""
    if query is not None and legacy is not None:
        module_error(f"Supply either --query or {legacy_label}.", "invalid_arguments")
    return query if query is not None else legacy


def module_result(operation, action, *args, items=False, workspace_required=True, **kwargs):
    try:
        action_args = (resolve_workspace(), *args) if workspace_required else args
        data = action(*action_args, **kwargs)
    except (ProfileError, OSError) as exc:
        module_error(str(exc), getattr(exc, "code", "operation_failed"), details=getattr(exc, "details", None))
    if data is None:
        payload = {"status": "cancelled", "operation": operation}
    else:
        payload = {"status": "success", "operation": operation, "data": {"items": data} if items else data}
    typer.echo(json.dumps(payload, ensure_ascii=False))


def confirmed_trash(root, record_id, yes, get_record, delete_record, *, dependents=None):
    """Keep optimistic concurrency for one exact record and review any wider effect."""
    from .cli_decisions import decide, reviewed_change, workspace_evidence

    def read():
        return get_record(root, record_id, include_deleted=True)

    def delete(record):
        return delete_record(root, record_id, expected_updated_at=record["updated_at"])

    if dependents is None:
        record = read()
        if record["deleted_at"] is None:
            decide(root, None, automation=yes)
        return delete(record)

    def inspect():
        record = read()
        consequence = None if record["deleted_at"] else dependents(root, record)
        return record, consequence, workspace_evidence(root) if consequence else None

    return reviewed_change(root, inspect, lambda state: state[1], lambda state: delete(state[0]),
                           automation=yes, direct=lambda state: state[0]["deleted_at"] is not None)


class JsonCommand(TyperCommand):
    """Return CLI argument errors as JSON for automated callers."""

    def parse_args(self, ctx, args):
        try:
            return super().parse_args(ctx, args)
        except click.UsageError as exc:
            argument_error(exc, ctx)


class JsonGroup(TyperGroup):
    """Return group routing errors in the same JSON format as command errors."""

    def parse_args(self, ctx, args):
        try:
            return super().parse_args(ctx, args)
        except click.UsageError as exc:
            argument_error(exc, ctx)

    def invoke(self, ctx):
        try:
            return super().invoke(ctx)
        except click.UsageError as exc:
            argument_error(exc, ctx)
