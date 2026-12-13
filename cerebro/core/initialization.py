"""Explicit, resumable initialization of the approved production workspace set."""

import json
import os
from pathlib import Path

from cerebro.mutation import protect

from .profiles import ProfileError, _read_registration, _workspace_directory
from .modules import (
    _json, _publish_file, _read_file, _registration, _require_current_storage,
    install_module, list_modules, module_info, module_is_disabled,
)


ALPHA4_MODULES = (
    "assets", "bills", "calendar", "companies", "contacts", "learning",
    "links", "notes", "projects", "shopping", "tasks",
)
DEFAULT_MODULES = (*ALPHA4_MODULES, "timeline")
STATE_FILE = "initialization.json"


def _read(fd, canonical, profile):
    record = _read_file(fd, STATE_FILE, missing=True)
    if record is None:
        return None
    try:
        state = json.loads(record[0])
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise ProfileError("Workspace initialization state is invalid.", "invalid_initialization") from exc
    if (not isinstance(state, dict)
            or set(state) != {"version", "root", "profile_id", "modules", "state"}
            or type(state["version"]) is not int or state["version"] not in (1, 2)
            or state["root"] != str(canonical) or state["profile_id"] != profile["profile_id"]
            or state["modules"] != list(ALPHA4_MODULES if state["version"] == 1 else DEFAULT_MODULES)
            or state["state"] not in {"initializing", "ready"}):
        raise ProfileError("Workspace initialization state does not match this workspace.", "invalid_initialization")
    return state


def _graph_current(root):
    from .graph.registry import validate
    from .graph.storage import database
    with database(root) as (db, canonical, registration, *_):
        validate(db, canonical, registration)


def _module_current(root, name):
    registration = _registration(name)
    complete = registration.preflight_install(root) if registration.preflight_install else True
    _require_current_storage(root, name, complete)


def initialization_status(root):
    """Legacy registration remains usable; absence never schedules initialization."""
    with _workspace_directory(root) as (canonical, fd):
        profile = _read_registration(fd, canonical)
        state = _read(fd, canonical, profile)
        if state is None:
            return {"state": "not_requested", "ready": False, "pending_modules": []}
        entries = {entry["name"]: entry for entry in list_modules(canonical)}
        pending = [name for name in DEFAULT_MODULES if not entries.get(name, {}).get("initialized")]
        module_errors = {}
        for name in DEFAULT_MODULES:
            if name not in pending:
                try:
                    _module_current(canonical, name)
                except ProfileError as exc:
                    module_errors[name] = exc.code
                    pending.append(name)
        graph_error = None
        try:
            _graph_current(canonical)
        except ProfileError as exc:
            graph_error = exc.code
        ready = state["state"] == "ready" and not pending and not graph_error
        status = "ready" if ready else "incomplete"
        if state["version"] == 1 and state["state"] == "ready" and pending == ["timeline"] and not graph_error:
            status = "upgrade_required"
        return {"state": status, "ready": ready,
                "pending_modules": pending, "graph_error": graph_error, "module_errors": module_errors}


@protect
def initialize_workspace(root):
    """Caller must authorize initialization; retries retain all committed data."""
    from .profiles import _database_present

    with _workspace_directory(root) as (canonical, fd):
        profile = _read_registration(fd, canonical)
        state = _read(fd, canonical, profile)
        entries = {entry["name"]: entry for entry in list_modules(canonical)}
        previous_ready = state is not None and state["state"] == "ready"
        if _database_present(fd, filename="contacts.sqlite3"):
            raise ProfileError(f"Legacy Contacts storage must remain in place: {canonical / '.cerebro/contacts.sqlite3'}",
                               "migration_required")
        for name in DEFAULT_MODULES:
            entry = entries.get(name)
            if entry is None or entry["status"] == "invalid":
                raise ProfileError(f"Missing or invalid required module: {name}.", "workspace_initialization_incomplete")
            if not entry["initialized"]:
                was_ready = previous_ready and name in state["modules"]
                was_removed = entry.get("disabled") and entry["status"] == "available"
                if (was_ready or was_removed or "database" in entry.get("missing", ())
                        or module_is_disabled(canonical, name)):
                    raise ProfileError(f"Retained {name} storage requires owner recovery: {canonical / '.cerebro'}.",
                                       "workspace_initialization_incomplete")
            if entry["initialized"] or entry.get("data_present"):
                _module_current(canonical, name)
        retained_data = any(entry.get("data_present") for entry in entries.values())
        if previous_ready or retained_data or _database_present(fd, filename="graph.sqlite3"):
            _graph_current(canonical)
        if previous_ready and state["version"] == 2:
            return initialization_status(canonical)
        state = {"version": 2, "root": str(canonical), "profile_id": profile["profile_id"],
                 "modules": list(DEFAULT_MODULES), "state": "initializing"}
        _publish_file(fd, STATE_FILE, _json(state), replace=True)
        for name in DEFAULT_MODULES:
            if not entries[name]["initialized"]:
                install_module(canonical, name, allow_migrations=False)
        status = initialization_status(canonical)
        if status["pending_modules"] or status["graph_error"]:
            raise ProfileError(f"Workspace initialization is incomplete: {canonical}. Inspect workspace status.",
                               "workspace_initialization_incomplete", details={"initialization": status})
        _publish_file(fd, STATE_FILE, _json({**state, "state": "ready"}), replace=True)
        return {**status, "state": "ready", "ready": True}


def initialize_directory(root, *, install_prefix=None, managed_workspace=None):
    """Use local identity, honoring a retained named registration if present."""
    from .profiles import _workspace_lock, registration_scope, register_profile, require_registration
    from .workspaces import select
    from cerebro.integrations.mcp_bindings import storage_overlaps
    from cerebro.recovery_storage import RecoveryStorage

    root = select(directory=root, allow_incomplete=True)
    private = Path.home() / ".cerebro"
    if install_prefix is not None and root.is_relative_to(install_prefix):
        if root != managed_workspace:
            raise ProfileError(f"Choose a workspace outside the application installation: {root}", "unsafe_path")
        # Alpha 4 may own an already registered prefix/workspace. An empty
        # compatibility directory never authorizes a new workspace in the app.
        require_registration(root)
    recovery = RecoveryStorage().root
    if (root.is_relative_to(private) or private.is_relative_to(root) or ".cerebro" in root.parts
            or storage_overlaps(root) or recovery.is_relative_to(root) or root.is_relative_to(recovery)
            or (root / "next-installation.json").exists()):
        raise ProfileError(f"Choose a workspace separate from internal application storage: {root}", "unsafe_path")
    # Serialize first identities before Recovery reserves a UUID. HOME already
    # exists on the first run, so its advisory lock needs no marker or chmod.
    home_fd = os.open(Path.home(), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        with _workspace_lock(home_fd, domain=False):
            try:
                require_registration(root)
            except ProfileError as exc:
                if exc.code != "workspace_not_registered":
                    raise
                if os.path.lexists(root / ".cerebro"):
                    raise ProfileError(f"Retained storage has no workspace identity: {root / '.cerebro'}",
                                       "invalid_profile") from exc
                for name in DEFAULT_MODULES:
                    module_info(name)
            with registration_scope(root, require_unclaimed_path=True):
                profile = register_profile(root)
                return {"root": str(root), "profile_id": profile["profile_id"],
                        "initialization": initialize_workspace(root)}
    finally:
        os.close(home_fd)
