"""Read workspace availability for root help without invoking commands."""

from cerebro.modules.registration import get_module_registrations

from .cli_common import resolve_workspace
from .graph.migrations import SCHEMA_VERSION, validate_history
from .graph.storage import _metadata, _validate_schema, database
from .modules import list_modules
from .profiles import ProfileError, require_registration


def _graph_available(root):
    try:
        with database(root) as (connection, canonical, registration, _, _):
            if validate_history(connection) != SCHEMA_VERSION:
                raise ProfileError("Graph needs an upgrade.", "graph_upgrade_required")
            _validate_schema(connection)
            _metadata(connection, canonical, registration)
    except ProfileError as exc:
        if exc.code == "graph_not_initialized":
            return False, ""
        return False, f"Graph availability could not be verified ({exc.code})."
    return True, ""


def workspace_help(directory):
    """Return hidden command names and the root help footer."""
    hidden = set(get_module_registrations()) | {"graph"}
    note = ""
    try:
        root = resolve_workspace(directory)
        require_registration(root)
        hidden.difference_update(entry["name"] for entry in list_modules(root) if entry["status"] == "installed")
        graph, note = _graph_available(root)
        if graph:
            hidden.discard("graph")
    except (ProfileError, RecursionError) as exc:
        code = getattr(exc, "code", "invalid_profile")
        if code == "workspace_not_registered":
            note = "No workspace is registered at the selected directory."
        else:
            note = f"Workspace availability could not be verified ({code})."
    utility = "Run cerebro calendar now to read the clock in any directory."
    return hidden, f"{note}\n\n{utility}" if note else utility
