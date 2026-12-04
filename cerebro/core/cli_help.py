"""Workspace-independent navigation for root help."""

from cerebro.modules.registration import get_module_registrations


def workspace_help():
    """Keep root help available without resolving a workspace or opening storage."""
    hidden = set(get_module_registrations()) | {"graph"}
    note = ("Inspect workspace availability with cerebro capabilities or cerebro modules list. "
            "Module commands remain accessible through cerebro MODULE --help.\n\n"
            "Run cerebro calendar now to read the clock in any directory.")
    return hidden, note
