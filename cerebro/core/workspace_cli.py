"""Explicit workspace lifecycle commands with authorized production initialization."""

import json
from pathlib import Path
from typing import Annotated

import typer

from . import workspaces
from .cli_common import JsonCommand, JsonGroup, module_error, resolve_workspace, workspace_selection, workspace_selectors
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
            "Create, register and initialize production modules in this workspace? [y/N]" if create else "Register this workspace? [y/N]",
            {"Y", "y", "yes", "YES"}, require_input=True, nonblocking=True,
            workspace={"name": name, "root": str(root.absolute())},
        ):
            return {"status": "cancelled"}
        entry = workspaces.register(name, root, create=create)
        if create:
            from .initialization import initialize_workspace
            entry["initialization"] = initialize_workspace(Path(entry["root"]))
        return {"workspace": entry}

    _result(action)


@app.command("create", cls=JsonCommand)
def create(
    name: str,
    directory: Annotated[Path | None, typer.Option("--directory", "-d", help="New workspace location; defaults to XDG data storage.")] = None,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Authorize creation, registration and production module initialization.")] = False,
):
    """Create and initialize the production modules without activating the workspace."""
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
        from .initialization import initialization_status
        return {"workspace": {"initialization": initialization_status(root), "root": str(root), "profile_id": profile["profile_id"],
                              "uid": profile["uid"], "name": workspaces.name_for_root(root),
                              "source": workspace_selection().source}}
    _result(action)


@app.command("initialize", cls=JsonCommand)
def initialize(
    directory: Annotated[Path | None, typer.Option("--directory", "-d")] = None,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Authorize production module initialization or retry.")] = False,
):
    """Explicitly initialize missing production modules; preserve existing identities."""
    def action():
        from .initialization import initialize_workspace
        from .main_router import confirm_operation
        root = resolve_workspace(directory, allow_incomplete=True)
        if not yes and not confirm_operation(
            "Initialize production modules in this workspace? [y/N]", {"Y", "y", "yes", "YES"},
            require_input=True, nonblocking=True, workspace={"root": str(root)},
        ):
            return {"status": "cancelled"}
        require_registration(root)
        return {"initialization": initialize_workspace(root)}
    _result(action)
