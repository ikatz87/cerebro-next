"""Shared CLI workspace selection and structured argument errors."""

import json
from pathlib import Path

import click
import typer
from typer.core import TyperCommand, TyperGroup

if __package__:
    from .profiles import ProfileError
    from .profiles import resolve_workspace as resolve_selected_workspace
else:
    from profiles import ProfileError
    from profiles import resolve_workspace as resolve_selected_workspace


def resolve_workspace(root: Path | None = None) -> Path:
    """Use only the explicit directory or the exact current working directory."""
    context = click.get_current_context(silent=True)
    while root is None and context is not None:
        root = context.params.get("directory")
        context = context.parent
    return resolve_selected_workspace(root)


def module_error(message: str, code: str = "operation_failed", *, details: dict | None = None) -> None:
    payload = {"status": "error", "error": message, "message": message, "code": code}
    if details:
        payload = {**details, **payload}
    typer.echo(json.dumps(payload, ensure_ascii=False), err=True)
    raise typer.Exit(code=1)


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


def confirmed_trash(root, record_id, yes, get_record, delete_record, label, preview_field):
    from cerebro.core.main_router import confirm_operation

    if yes:
        return delete_record(root, record_id)
    record = get_record(root, record_id, include_deleted=True)
    if record["deleted_at"] is not None or confirm_operation(
        f"Move this {label} to recoverable Trash? [y/N]", {"y", "Y", "yes", "YES"},
        require_input=True, nonblocking=True, record={"id": record["id"], preview_field: record[preview_field]},
    ):
        return delete_record(root, record_id, expected_updated_at=record["updated_at"])
    return None


class JsonCommand(TyperCommand):
    """Return CLI argument errors as JSON for automated callers."""

    def parse_args(self, ctx, args):
        try:
            return super().parse_args(ctx, args)
        except click.UsageError as exc:
            module_error(exc.format_message(), "invalid_arguments")


class JsonGroup(TyperGroup):
    """Return group routing errors in the same JSON format as command errors."""

    def parse_args(self, ctx, args):
        try:
            return super().parse_args(ctx, args)
        except click.UsageError as exc:
            module_error(exc.format_message(), "invalid_arguments")

    def invoke(self, ctx):
        try:
            return super().invoke(ctx)
        except click.UsageError as exc:
            module_error(exc.format_message(), "invalid_arguments")
