"""Explicit, resumable initialization of the approved production workspace set."""

import json

from cerebro.mutation import protect

from .profiles import ProfileError, _read_registration, _workspace_directory
from .modules import (
    _json, _publish_file, _read_file, _registration, _require_current_storage,
    install_module, list_modules,
)


DEFAULT_MODULES = (
    "assets", "bills", "calendar", "companies", "contacts", "learning",
    "links", "notes", "projects", "shopping", "tasks",
)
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
            or type(state["version"]) is not int or state["version"] != 1
            or state["root"] != str(canonical) or state["profile_id"] != profile["profile_id"]
            or state["modules"] != list(DEFAULT_MODULES)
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
        pending = [name for name in DEFAULT_MODULES if not entries[name].get("initialized")]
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
        return {"state": "ready" if state["state"] == "ready" and not pending and not graph_error else "incomplete",
                "ready": state["state"] == "ready" and not pending and not graph_error,
                "pending_modules": pending, "graph_error": graph_error, "module_errors": module_errors}


@protect
def initialize_workspace(root):
    """Caller must authorize initialization; retries retain all committed data."""
    with _workspace_directory(root) as (canonical, fd):
        profile = _read_registration(fd, canonical)
        state = _read(fd, canonical, profile)
        if state is None:
            state = {"version": 1, "root": str(canonical), "profile_id": profile["profile_id"],
                     "modules": list(DEFAULT_MODULES), "state": "initializing"}
        _publish_file(fd, STATE_FILE, _json({**state, "state": "initializing"}), replace=True)
        # Existing infrastructure may require an explicit graph sync, never migrate here.
        from .profiles import _database_present
        if _database_present(fd, filename="graph.sqlite3"):
            _graph_current(canonical)
        entries = {entry["name"]: entry for entry in list_modules(canonical)}
        for name in DEFAULT_MODULES:
            if entries[name].get("initialized"):
                _module_current(canonical, name)
            else:
                install_module(canonical, name, allow_migrations=False)
        _graph_current(canonical)
        entries = {entry["name"]: entry for entry in list_modules(canonical)}
        if any(not entries[name].get("initialized") for name in DEFAULT_MODULES):
            raise ProfileError("Workspace initialization is incomplete; retry workspace initialize --yes.",
                               "workspace_initialization_incomplete")
        _publish_file(fd, STATE_FILE, _json({**state, "state": "ready"}), replace=True)
        return initialization_status(canonical)
