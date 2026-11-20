"""Shared CLI workspace selection and structured argument errors."""

import json
from pathlib import Path

import click
import typer
from typer.core import TyperCommand, TyperGroup

if __package__:
    from .profiles import resolve_workspace as resolve_selected_workspace
else:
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
