"""Learning operations independent of CLI presentation."""

from contextlib import contextmanager

from cerebro.mutation import protect
from cerebro.core.modules import ensure_module_enabled, list_modules
from cerebro.core.profiles import ProfileError, require_registration, resolve_workspace
from cerebro.module_sdk.workspace import _inspect_workspace, workspace

from .storage import install_storage, read_status


@protect
def install_learning(root):
    return install_storage(resolve_workspace(root))


def require_learning(root):
    root = resolve_workspace(root)
    require_registration(root)
    ensure_module_enabled(root, "learning")
    entry = next(item for item in list_modules(root) if item["name"] == "learning")
    if entry["status"] != "installed":
        raise ProfileError(entry.get("error", "Learning is not installed or is incomplete; run cerebro modules install learning."),
                           entry.get("code", "module_not_installed"))
    return root


@contextmanager
def installed_workspace(root, *, write=False):
    with (workspace(root) if write else _inspect_workspace(root)) as canonical:
        require_learning(canonical)
        yield canonical


def learning_status(root):
    return read_status(require_learning(root))
