"""Named workspace registry and CLI selection; integrations use profiles directly."""

from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
from uuid import UUID

from .profiles import (
    ProfileError, _check_directory, _workspace_directory, _workspace_lock, register_profile,
    require_registration, resolve_workspace,
)


NAME = re.compile(r"[A-Za-z][A-Za-z0-9 _.-]{0,63}")


def validate_name(name):
    if (not isinstance(name, str) or not NAME.fullmatch(name) or name != name.strip()
            or name.endswith(".") or "  " in name):
        raise ProfileError("Use a workspace name of 1–64 ASCII characters, starting with a letter; letters, digits, spaces, _, . and - are allowed.",
                           "invalid_workspace_name")
    try:
        UUID(name)
    except ValueError:
        return name
    raise ProfileError("Workspace names must not be UUIDs.", "invalid_workspace_name")


def _xdg(variable, fallback):
    value = os.environ.get(variable) or str(Path.home() / fallback)
    path = Path(value)
    if not path.is_absolute() or any(char in value for char in "\x00\n\r"):
        raise ProfileError(f"{variable} must be an absolute canonical path.", "unsafe_path")
    if path.resolve() != path:
        raise ProfileError(f"{variable} must not contain symbolic links or noncanonical components.", "unsafe_path")
    return path / "cerebro"


def registry_path():
    return _xdg("XDG_STATE_HOME", ".local/state") / "workspaces.json"


def default_directory(name):
    return _xdg("XDG_DATA_HOME", ".local/share") / "workspaces" / validate_name(name)


def _mkdir(path, *, registry=False):
    """Create missing owned directories without accepting symlink destinations."""
    if path.resolve() != path:
        raise ProfileError("Use a canonical directory without symbolic links.", "unsafe_path")
    if not path.exists():
        _mkdir(path.parent, registry=registry)
        try:
            path.mkdir(mode=0o700)
        except FileExistsError:
            pass
    _check_directory(path.lstat(), private=False, path=path,
                     context="Workspace registry directory or ancestor" if registry else "Workspace directory",
                     recovery=("Inspect this path; request an owner-authorized targeted correction or choose a safe "
                               "XDG_STATE_HOME. No permissions were changed.") if registry else None)


@contextmanager
def _registry(*, write=False, persist_on_error=False):
    from .modules import _publish_file, _read_file

    path = registry_path()
    if write:
        # Match workspace registration's ordinary-user boundary before any writes.
        if os.getuid() == 0 or os.getuid() != os.geteuid():
            raise ProfileError("Workspace management requires an ordinary user without sudo.", "unsupported_identity")
        _mkdir(path.parent, registry=True)
    try:
        fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except FileNotFoundError:
        if write:
            raise
        yield {"schema_version": 1, "workspaces": [], "active": None}
        return
    except OSError as exc:
        raise ProfileError("Cannot safely access the workspace registry.", "unsafe_path") from exc
    try:
        _check_directory(os.fstat(fd), private=True, path=path.parent, context="Workspace registry directory",
                         recovery="Inspect this path; request an owner-authorized targeted correction or choose a safe XDG_STATE_HOME.")
        with _workspace_lock(fd, domain=False):
            try:
                record = _read_file(fd, path.name, missing=True)
            except OSError as exc:
                raise ProfileError("Cannot safely read the workspace registry.", "unsafe_path") from exc
            try:
                state = json.loads(record[0]) if record else {"schema_version": 1, "workspaces": [], "active": None}
                _validate_state(state)
            except (ValueError, TypeError, KeyError, UnicodeError, AttributeError, RecursionError) as exc:
                raise ProfileError("Workspace registry is invalid; no repair was attempted.", "invalid_workspace_registry") from exc
            initial = json.dumps(state, ensure_ascii=False, indent=2) + "\n"
            operation_error = None
            try:
                yield state
            except BaseException as error:
                if not persist_on_error:
                    raise
                operation_error = error
            if write:
                content = (json.dumps(state, ensure_ascii=False, indent=2) + "\n").encode()
                if operation_error is not None and content == initial.encode():
                    raise operation_error
                if record and record[0] == content:
                    return
                try:
                    _publish_file(fd, path.name, content, replace=True)
                except OSError:
                    # A directory fsync can fail after replacement. Restore the
                    # prior snapshot under the same lock before reporting failure.
                    try:
                        current = _read_file(fd, path.name, missing=True)
                        if current and current[0] == content:
                            if record:
                                _publish_file(fd, path.name, record[0], replace=True)
                            else:
                                os.unlink(path.name, dir_fd=fd)
                                os.fsync(fd)
                    except OSError as recovery:
                        raise ProfileError("Registry publication and rollback failed; inspect workspace list before retrying. Workspace data was preserved.",
                                           "workspace_registry_recovery_required") from recovery
                    raise
            if operation_error is not None:
                raise operation_error
    finally:
        os.close(fd)


def _validate_state(state):
    if (not isinstance(state, dict) or set(state) != {"schema_version", "workspaces", "active"}
            or type(state["schema_version"]) is not int or state["schema_version"] != 1
            or not isinstance(state["workspaces"], list)):
        raise ValueError("Invalid schema")
    names, roots, ids = set(), set(), set()
    for entry in state["workspaces"]:
        if not isinstance(entry, dict) or set(entry) != {"name", "root", "profile_id", "uid"}:
            raise ValueError("Invalid entry")
        try:
            validate_name(entry["name"])
        except ProfileError as exc:
            raise ValueError("Invalid name") from exc
        root, identity = entry["root"], entry["profile_id"]
        if (not isinstance(root, str) or not Path(root).is_absolute() or str(Path(root)) != root
                or ".." in Path(root).parts or any(char in root for char in "\x00\n\r")
                or type(entry["uid"]) is not int or entry["uid"] != os.getuid()
                or not isinstance(identity, str) or entry["name"].casefold() in names
                or root in roots or str(UUID(identity)) in ids):
            raise ValueError("Conflicting identity")
        names.add(entry["name"].casefold())
        roots.add(root)
        ids.add(str(UUID(identity)))
    if state["active"] is not None and (not isinstance(state["active"], str) or str(UUID(state["active"])) not in ids):
        raise ValueError("Unknown active workspace")


def _validated(entry):
    root = resolve_workspace(Path(entry["root"]))
    profile = require_registration(root)
    if UUID(profile["profile_id"]) != UUID(entry["profile_id"]) or profile["uid"] != entry["uid"]:
        raise ProfileError("Workspace identity differs from the registry; no fallback or repair was attempted.", "profile_mismatch")
    return root


def _lookup(state, selector):
    try:
        identity = UUID(selector)
    except ValueError:
        identity = None
    matches = [entry for entry in state["workspaces"]
               if entry["name"].casefold() == selector.casefold() or UUID(entry["profile_id"]) == identity]
    if len(matches) != 1:
        raise ProfileError("No unique registered workspace matches this name or UUID.", "workspace_not_found")
    return matches[0]


def register(name, directory, *, create=False, initialize=False):
    """Consent is required by the CLI before entering this write operation."""
    validate_name(name)
    target = Path(directory).absolute()
    # Registry lock always precedes workspace locks. Retry can index a profile
    # published before interruption without regenerating its identity.
    with _registry(write=True, persist_on_error=True) as state:
        matches = [entry for entry in state["workspaces"] if entry["name"].casefold() == name.casefold()]
        if matches and matches[0]["root"] != str(target):
            raise ProfileError("Workspace name is already registered.", "workspace_name_conflict")
        by_root = next((entry for entry in state["workspaces"] if entry["root"] == str(target)), None)
        if by_root:
            _validated(by_root)
            if by_root["name"].casefold() != name.casefold():
                raise ProfileError("Workspace directory is already registered under another name.", "workspace_identity_conflict")
            result = dict(by_root)
            if initialize:
                from .initialization import initialize_workspace
                result["initialization"] = initialize_workspace(target)
            return result
        if create:
            # Never adopt a populated directory as a newly created workspace.
            if target.exists():
                resolve_workspace(target)
                if any(target.iterdir()):
                    raise ProfileError("Create requires a new or empty directory; use register for existing workspaces.", "workspace_exists")
            else:
                _mkdir(target)
        root = resolve_workspace(target)
        try:
            profile = require_registration(root)
        except ProfileError as exc:
            if exc.code != "workspace_not_registered":
                raise
            profile = None
            if os.path.lexists(root / ".cerebro"):
                with _workspace_directory(root) as (_, fd):
                    if os.listdir(fd):
                        raise ProfileError("Workspace data exists without registration; inspect or restore its identity before registering.",
                                           "invalid_profile") from exc
        else:
            if any(UUID(entry["profile_id"]) == UUID(profile["profile_id"]) for entry in state["workspaces"]):
                raise ProfileError("Workspace UUID is already registered at another root.", "workspace_identity_conflict")
        from .profiles import registration_scope
        with (registration_scope(root) if profile is None or initialize else nullcontext()):
            if profile is None:
                profile = register_profile(root)
            entry = {"name": name, "root": str(root), "profile_id": profile["profile_id"], "uid": profile["uid"]}
            result = dict(entry)
            state["workspaces"].append(entry)
            if initialize:
                from .initialization import initialize_workspace
                result["initialization"] = initialize_workspace(root)
            return result


def list_workspaces():
    with _registry() as state:
        result = []
        for entry in state["workspaces"]:
            item = {**entry, "active": entry["profile_id"] == state["active"]}
            try:
                _validated(entry)
                from .initialization import initialization_status
                item["initialization"] = initialization_status(Path(entry["root"]))
                item["available"] = True
            except ProfileError as exc:
                item.update(available=False, code=exc.code)
            result.append(item)
        return result


def name_for_root(root):
    """Read a label without opening any unrelated workspace registration."""
    with _registry() as state:
        return next((entry["name"] for entry in state["workspaces"] if entry["root"] == str(root)), None)


@dataclass(frozen=True)
class WorkspaceSelection:
    root: Path
    source: str
    name: str | None


def _local_root(cwd):
    """Probe all supported layouts; ambiguity requires an explicit selector."""
    candidates = []
    for candidate, root in ((cwd / "workspace", cwd / "workspace"), (cwd / ".cerebro", cwd)):
        try:
            candidate.lstat()
        except FileNotFoundError:
            continue
        candidates.append(root)
    if cwd.name == ".cerebro":
        candidates.append(cwd.parent)
    if len(candidates) > 1:
        raise ProfileError("Multiple local workspace candidates detected. Use --workspace or --directory explicitly.",
                           "workspace_local_conflict")
    return candidates[0] if candidates else None


def _select(state, selector=None, directory=None, *, legacy=None, allow_missing_legacy=False, allow_incomplete=False):
    if selector is not None and directory is not None:
        raise ProfileError("Supply either --workspace or --directory, not both.", "workspace_selector_conflict")
    if selector is not None:
        entry = _lookup(state, selector)
        return WorkspaceSelection(_validated(entry), "EXPLICIT", entry["name"])
    if directory is not None:
        root = resolve_workspace(directory)
        source = "EXPLICIT"
    else:
        cwd = Path.cwd()
        # Inspect only these layouts. Even a dangling symlink is a candidate:
        # validation must reject it rather than redirect to the active workspace.
        local = _local_root(cwd)
        source = "LOCAL"
        if local is not None:
            root = resolve_workspace(local)
            require_registration(root)
            from .initialization import initialization_status
            status = initialization_status(root)
            if status["state"] == "incomplete" and not allow_incomplete:
                raise ProfileError("Local workspace initialization is incomplete; use workspace initialize --directory ROOT --yes explicitly.",
                                   "workspace_initialization_incomplete")
        elif state["active"] is not None:
            entry = _lookup(state, state["active"])
            return WorkspaceSelection(_validated(entry), "GLOBAL", entry["name"])
        else:
            # Existing launcher destinations and unregistered module installation
            # remain usable; domain access still requires local registration.
            if allow_missing_legacy and legacy is not None and not os.path.lexists(legacy):
                return WorkspaceSelection(Path(legacy).absolute(), source, None)
            root = resolve_workspace(legacy if legacy is not None else cwd)
    entry = next((item for item in state["workspaces"] if item["root"] == str(root)), None)
    if entry:
        _validated(entry)
    return WorkspaceSelection(root, source, entry["name"] if entry else None)


def select(selector=None, directory=None, *, legacy=None, allow_missing_legacy=False):
    return select_details(selector, directory, legacy=legacy, allow_missing_legacy=allow_missing_legacy).root


def select_details(selector=None, directory=None, *, legacy=None, allow_missing_legacy=False, allow_incomplete=False):
    # A registry identity at the selected root must agree with local metadata.
    try:
        with _registry() as state:
            return _select(state, selector, directory, legacy=legacy, allow_missing_legacy=allow_missing_legacy,
                           allow_incomplete=allow_incomplete)
    except OSError as exc:
        raise ProfileError("Cannot safely resolve the selected CLI workspace.", "unsafe_path") from exc


def activate(selector=None, directory=None):
    with _registry(write=True) as state:
        # Administrative activation retains its exact-CWD/active semantics;
        # local operation routing must not implicitly change activation.
        if selector is None and directory is None:
            cwd = Path.cwd()
            if os.path.lexists(cwd / ".cerebro") or state["active"] is None:
                directory = cwd
            else:
                selector = state["active"]
        root = _select(state, selector, directory).root
        require_registration(root)
        entry = next((item for item in state["workspaces"] if item["root"] == str(root)), None)
        if entry is None:
            raise ProfileError("Register a name for this workspace before activation.", "workspace_not_found")
        _validated(entry)
        state["active"] = entry["profile_id"]
        return dict(entry)
