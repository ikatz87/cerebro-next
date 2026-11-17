"""Learning operations independent of CLI presentation."""

from cerebro.core.modules import list_modules
from cerebro.core.profiles import ProfileError, require_registration, resolve_workspace
from .storage import install_storage, read_status


def install_learning(root):
    return install_storage(resolve_workspace(root))


def require_learning(root):
    root = resolve_workspace(root)
    require_registration(root)
    entry = next(item for item in list_modules(root) if item["name"] == "learning")
    if entry["status"] != "installed":
        raise ProfileError(entry.get("error", "Learning is not installed or is incomplete; run cerebro modules install learning."),
                           entry.get("code", "module_not_installed"))
    return root


def learning_status(root):
    return read_status(require_learning(root))
