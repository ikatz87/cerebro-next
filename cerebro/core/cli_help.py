"""Workspace-independent navigation for root help."""

def workspace_help():
    """Keep root help available without resolving a workspace or opening storage."""
    hidden = {"graph"}
    note = ("Inspect workspace availability with cerebro capabilities or cerebro modules list. "
            "Use cerebro MODULE --help for domain commands. "
            "For user modules, cerebro modules list shows current record commands. "
            "Run cerebro definitions --help for management.\n\n"
            "Run cerebro calendar now to read the clock in any directory.")
    return hidden, note
