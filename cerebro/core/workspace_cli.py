"""Explicit workspace lifecycle commands with authorized production initialization."""

import json
import os
import stat
from pathlib import Path
from typing import Annotated

import click
import typer

from . import cli_decisions, workspaces
from .cli_common import JsonCommand, JsonGroup, module_error, resolve_workspace, workspace_selection, workspace_selectors
from .cli_decisions import FLAG_HELP, changed, decide
from .profiles import ProfileError, require_registration


app = typer.Typer(cls=JsonGroup, help="Create, register, list, activate and inspect independent workspaces.")


def _result(action):
    try:
        result = action()
    except (ProfileError, OSError) as exc:
        module_error(str(exc), getattr(exc, "code", "unsafe_path"), details=getattr(exc, "details", None))
    typer.echo(json.dumps({"status": "success", **result}, ensure_ascii=False))


def _directory_state(root, *, create):
    """A missing create destination and an inspected private empty directory are distinct."""
    from cerebro.mutation import _fingerprint
    from cerebro.workspace_recovery import RecoveryError, _absolute, _check_locked_path, _open_dir

    try:
        _absolute(root, missing=create)
        try:
            info = root.lstat()
        except FileNotFoundError:
            if not create:
                raise
            parent = root.parent
            while True:
                try:
                    info = parent.lstat()
                    break
                except FileNotFoundError:
                    parent = parent.parent
            return (True, parent, info.st_dev, info.st_ino)
        with _open_dir(root) as fd:
            current = os.fstat(fd)
            if not os.path.samestat(info, current):
                changed()
            empty = not os.listdir(fd)
            private = info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o700
            digest = None if empty else _fingerprint(root)
            _check_locked_path(root, fd)
        return (empty and private, info.st_dev, info.st_ino, info.st_ctime_ns, digest)
    except (OSError, RecoveryError, ValueError) as exc:
        raise ProfileError("Cannot verify the workspace directory or its contents.", "unsafe_path") from exc


def _authorize_directory(root, yes, *, create=False, name=None, register=False, initialize=False):
    root = root.absolute()
    if cli_decisions._terminal() is None:
        # Preserve existing non-interactive authorization and Core path diagnostics.
        result = decide(root, None, automation=yes, registration=False)
        if cli_decisions._terminal() is not None:
            changed()
        return result
    before = _directory_state(root, create=create)
    if register:
        message = "Register this directory and its contents. Existing data stays in place. No modules are initialized."
    elif initialize or not before[0]:
        message = ("Initialize built-in modules here. Existing contents enter workspace Recovery. "
                   "Existing data and access settings are retained.")
    else:
        message = None
    if not decide(root, message, registration=False, name=name):
        return False
    if before != _directory_state(root, create=create):
        changed()
    return True


def _register(name, directory, yes, *, create):

    def action():
        workspaces.validate_name(name)
        selector, selected_directory = workspace_selectors(directory)
        if selector is not None:
            raise ProfileError("Creation and registration require a directory, not --workspace.", "workspace_selector_conflict")
        root = selected_directory if selected_directory is not None else (workspaces.default_directory(name) if create else Path.cwd())
        if not _authorize_directory(root, yes, name=name, create=create, register=not create):
            return {"status": "cancelled"}
        entry = workspaces.register(name, root, create=create, initialize=create)
        return {"workspace": entry}

    _result(action)


def _init_path_hint(exc, root):
    from cerebro.recovery_storage import UnsafeStorageAncestor

    if isinstance(exc, UnsafeStorageAncestor):
        if exc.directory != root:
            return (f"Per-user storage at {exc.directory} depends on the rejected directory. "
                    "Ask its owner to review ownership and shared write access before retrying cerebro init. "
                    "Changing the workspace alone cannot secure per-user storage.")
        reason = "Recovery cannot trust the path through this ancestor, even if the workspace itself is private."
    elif exc.code == "unsafe_permissions" and exc.path == root:
        reason = "The selected workspace directory does not meet the ownership or write-permission requirements."
    else:
        return None
    return (f"{reason} Select an existing directory you own outside the rejected path, with trusted ancestors "
            "and no group or other write access. Change to that directory, check pwd -P, then run cerebro init. "
            "Using this exact path requires the owner's decision about shared access.")


def init(
    yes: Annotated[bool, typer.Option("--yes", "-y", help=FLAG_HELP)] = False,
):
    """Initialize the current directory. A new, empty private workspace needs no terminal confirmation."""
    from .initialization import initialize_directory

    def action():
        if workspace_selectors() != (None, None):
            raise ProfileError("Run cerebro init in the intended directory without a selector.", "workspace_selector_conflict")
        root = Path.cwd()
        if not _authorize_directory(root, yes):
            return {"status": "cancelled", "root": str(root)}
        context = click.get_current_context().find_root()
        try:
            return {"workspace": initialize_directory(root, **(context.obj or {}))}
        except ProfileError as exc:
            hint = _init_path_hint(exc, root)
            if hint is None:
                raise
            module_error(
                str(exc), exc.code,
                details={**(exc.details or {}), "workspace": {"root": str(root)}, "unsafe_directory": str(exc.path)},
                recovery={"hint": hint},
            )

    _result(action)


@app.command("create", cls=JsonCommand)
def create(
    name: str,
    directory: Annotated[Path | None, typer.Option("--directory", "-d", help="New workspace location; defaults to XDG data storage.")] = None,
    yes: Annotated[bool, typer.Option("--yes", "-y", help=FLAG_HELP)] = False,
):
    """Create and initialize the production modules without activating the workspace."""
    _register(name, directory, yes, create=True)


@app.command("register", cls=JsonCommand)
def register(
    name: str,
    directory: Annotated[Path | None, typer.Option("--directory", "-d", help="Existing canonical directory; defaults to exact CWD.")] = None,
    yes: Annotated[bool, typer.Option("--yes", "-y", help=FLAG_HELP)] = False,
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
        root = resolve_workspace(allow_incomplete=True)
        profile = require_registration(root)
        from .initialization import initialization_status
        return {"workspace": {"initialization": initialization_status(root), "root": str(root), "profile_id": profile["profile_id"],
                              "uid": profile["uid"], "name": workspaces.name_for_root(root),
                              "source": workspace_selection().source}}
    _result(action)


def _confirm_migration(root, identity, message):
    def check_target():
        if (workspaces.select(*workspace_selectors(), allow_incomplete=True) != root
                or require_registration(root)["profile_id"] != identity):
            changed()

    # As for workspace initialization, normal ready-only selection rejects the
    # very workspace being prepared. Check its exact registration on both sides.
    check_target()
    if not decide(root, message, registration=False, identity=identity):
        return False
    check_target()
    return True


def _confirm_contacts_migration(root, plan):
    message = (
        "Migrate Contacts from schema 9 to 10 after a verified Recovery backup. "
        f"Preserve {plan['safe_count'] + len(plan['mapped'])} relationships, "
        f"including {len(plan['mapped'])} explicit mappings. Add {len(plan['new_types'])} custom types. "
        f"Plan SHA-256 {plan['fingerprint']}"
    )
    return _confirm_migration(root, plan["profile_id"], message)


def _migrate_tasks(root, preview):
    from cerebro.modules.tasks import migration
    from cerebro.mutation import current_scope, is_internal, mutation_scope
    from .initialization import initialization_status

    if current_scope() is not None or is_internal():
        raise ProfileError("Migration requires a separate local operation.", "mutation_scope_active")
    plan = migration.preview_migration(root)
    if preview:
        return {"preview": plan}
    if plan["blockers"]:
        migration.raise_blocked(plan)
    if not plan["changed"]:
        return {"migration": plan}
    action = ("Finish Tasks Graph registration for schema 2 without repeating the conversion"
              if plan["resume"] else "Migrate Tasks from schema 1 to 2")
    message = (
        f"{action} after a verified Recovery backup. Preserve all {plan['task_count']} tasks and deadlines. "
        f"Source SHA-256 {plan['source_fingerprint']}"
    )
    if not _confirm_migration(root, plan["profile_id"], message):
        return {"status": "cancelled"}

    with mutation_scope(root) as scope:
        backup = migration._apply_locked(scope, plan)
        status = initialization_status(root)
    if scope.generation is None:
        raise ProfileError("Recovery did not acknowledge the Tasks migration. Inspect Recovery before retrying.",
                           "recovery_publication_failed", details={"domain_changes_may_be_committed": True})
    return {"migration": {**plan, "ready": status["ready"]}, "backup": backup, "recovery": scope.generation}


@app.command("migrate", cls=JsonCommand)
def migrate(
    module: Annotated[str, typer.Option("--module", help="Module to inspect: contacts or tasks.")],
    mapping: Annotated[Path | None, typer.Option(
        "--mapping", help="Private JSON proposal outside the workspace. Required to apply Contacts only.",
    )] = None,
    preview: Annotated[bool, typer.Option("--preview", help="Inspect the migration without making changes.")] = False,
):
    """Local owner only. Preview Tasks schema 1 to 2 or Contacts schema 9 to 10.

    Omit --preview to review and confirm a change. Tasks requires a verified
    backup and can resume pending Graph registration after source verification.
    """
    from cerebro.modules import contacts_migration
    from cerebro.mutation import current_scope, is_internal, mutation_scope
    from .access import require_local_owner
    from .initialization import initialization_status

    def action():
        require_local_owner()
        if module == "tasks":
            if mapping is not None:
                raise ProfileError("Only Contacts accepts --mapping.", "invalid_arguments")
            return _migrate_tasks(resolve_workspace(allow_incomplete=True), preview)
        if module != "contacts":
            raise ProfileError("Use --module contacts or --module tasks.", "unsupported_module")
        root = resolve_workspace(allow_incomplete=True)
        plan = contacts_migration.preview_migration(root, mapping=mapping)
        if preview:
            return {"preview": plan}
        if plan.get("changed") is False:
            return {"migration": plan}
        if mapping is None or not plan["complete"]:
            raise ProfileError("Review --preview and supply a complete --mapping proposal.", "mapping_required")
        if current_scope() is not None or is_internal():
            raise ProfileError("Migration requires a separate local operation.", "mutation_scope_active")
        if not _confirm_contacts_migration(root, plan):
            return {"status": "cancelled"}

        with mutation_scope(root) as scope:
            backup = contacts_migration._convert_locked(scope, mapping, plan)
            status = initialization_status(root)
        if scope.generation is None:
            raise ProfileError("Recovery did not acknowledge the migration. Inspect the workspace before retrying.",
                               "recovery_publication_failed", details={"domain_changes_may_be_committed": True})
        return {
            "migration": {"module": module, "root": str(root), "profile_id": plan["profile_id"],
                          "source_schema": 9, "target_schema": 10, "source_fingerprint": plan["source_fingerprint"],
                          "fingerprint": plan["fingerprint"], "ready": status["ready"]},
            "backup": backup, "recovery": scope.generation,
        }

    _result(action)


@app.command("initialize", cls=JsonCommand)
def initialize(
    directory: Annotated[Path | None, typer.Option("--directory", "-d")] = None,
    yes: Annotated[bool, typer.Option("--yes", "-y", help=FLAG_HELP)] = False,
):
    """Explicitly initialize missing production modules; preserve existing identities."""
    def action():
        from .initialization import initialize_workspace
        root = resolve_workspace(directory, allow_incomplete=True)
        profile = require_registration(root)
        if not _authorize_directory(root, yes, initialize=True, name=profile["profile_id"]):
            return {"status": "cancelled"}
        if require_registration(root) != profile or workspaces.select(*workspace_selectors(directory), allow_incomplete=True) != root:
            changed()
        return {"initialization": initialize_workspace(root)}
    _result(action)
