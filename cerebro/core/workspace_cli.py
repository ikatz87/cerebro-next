"""Explicit workspace lifecycle commands; no automatic module initialization."""

import json
from pathlib import Path
from typing import Annotated

import typer

from . import workspaces
from .cli_common import JsonCommand, JsonGroup, module_error, resolve_workspace, workspace_selectors
from .profiles import ProfileError, require_registration


app = typer.Typer(cls=JsonGroup, help="Create, register, list, activate and inspect independent workspaces.")


def _result(action):
    try:
        result = action()
    except (ProfileError, OSError) as exc:
        module_error(str(exc), getattr(exc, "code", "unsafe_path"))
    typer.echo(json.dumps({"status": "success", **result}, ensure_ascii=False))


def _register(name, directory, yes, *, create):
    from .main_router import confirm_operation

    def action():
        workspaces.validate_name(name)
        selector, selected_directory = workspace_selectors(directory)
        if selector is not None:
            raise ProfileError("Creation and registration require a directory, not --workspace.", "workspace_selector_conflict")
        root = selected_directory if selected_directory is not None else (workspaces.default_directory(name) if create else Path.cwd())
        if not yes and not confirm_operation(
            "Create and register this workspace? [y/N]" if create else "Register this workspace? [y/N]",
            {"Y", "y", "yes", "YES"}, require_input=True, nonblocking=True,
            workspace={"name": name, "root": str(root.absolute())},
        ):
            return {"status": "cancelled"}
        return {"workspace": workspaces.register(name, root, create=create)}

    _result(action)


@app.command("create", cls=JsonCommand)
def create(
    name: str,
    directory: Annotated[Path | None, typer.Option("--directory", "-d", help="New workspace location; defaults to XDG data storage.")] = None,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Authorize creation and registration.")] = False,
):
    """Create a named workspace without installing modules or activating it."""
    _register(name, directory, yes, create=True)


@app.command("register", cls=JsonCommand)
def register(
    name: str,
    directory: Annotated[Path | None, typer.Option("--directory", "-d", help="Existing canonical directory; defaults to exact CWD.")] = None,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Authorize registration without changing existing identity.")] = False,
):
    """Name an existing directory; retain its valid registration and data."""
    _register(name, directory, yes, create=False)


@app.command("list", cls=JsonCommand)
def listing():
    """Read registered names, identities, availability and active selection."""
    _result(lambda: {"workspaces": workspaces.list_workspaces()})


@app.command("activate", cls=JsonCommand)
def activate(
    selector: Annotated[str | None, typer.Argument(help="Registered name or UUID.")] = None,
    directory: Annotated[Path | None, typer.Option("--directory", "-d")] = None,
):
    """Atomically persist the active CLI workspace; never rebind integrations."""
    def action():
        named, selected_directory = workspace_selectors(directory)
        if selector is not None and named is not None and selector != named:
            raise ProfileError("Conflicting workspace selectors.", "workspace_selector_conflict")
        return {"workspace": workspaces.activate(selector or named, selected_directory)}
    _result(action)


@app.command("status", cls=JsonCommand)
def status():
    """Validate and identify the workspace selected for this CLI operation."""
    def action():
        root = resolve_workspace()
        profile = require_registration(root)
        return {"workspace": {"root": str(root), "profile_id": profile["profile_id"],
                              "uid": profile["uid"], "name": workspaces.name_for_root(root)}}
    _result(action)
