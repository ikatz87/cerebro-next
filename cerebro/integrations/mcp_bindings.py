"""Explicit, private MCP grants independent of CLI workspace activation."""

from contextlib import contextmanager
from copy import deepcopy
import json
import os
from pathlib import Path
from uuid import UUID, uuid4, uuid5, NAMESPACE_URL

from cerebro.core.modules import _publish_file, _read_file, list_modules
from cerebro.core.profiles import (
    ProfileError, _check_file, _workspace_directory, _workspace_lock,
    require_registration, resolve_workspace,
)
from cerebro.core.workspaces import _xdg, resource_directory, user_resource


def config_path():
    return user_resource("mcp/bindings.json", "XDG_CONFIG_HOME", ".config")


def storage_overlaps(workspace):
    """Include dormant legacy authorization storage that a restore could reintroduce."""
    paths = (config_path().parent, _xdg("XDG_CONFIG_HOME", ".config") / "mcp",
             Path.home() / ".cerebro/mcp")
    return any(path.is_relative_to(workspace) or workspace.is_relative_to(path) for path in paths)


def config_environment():
    path = config_path()
    if path == Path.home() / ".cerebro/mcp/bindings.json":
        return {"HOME": str(Path.home())}
    return {"XDG_CONFIG_HOME": str(path.parents[2])}


def installation_identity(prefix):
    """Keep identity stable across releases, but reject a replaced installation receipt."""
    prefix = Path(prefix)
    if not prefix.is_absolute() or prefix.resolve() != prefix:
        raise ProfileError("Use a canonical installation prefix.", "invalid_binding")
    descriptor = os.open(prefix / "next-installation.json", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(descriptor)
        _check_file(info)
        receipt = json.loads(os.read(descriptor, 65537))
        if receipt.get("prefix") != str(prefix):
            raise ValueError("Installation prefix mismatch")
    except (ValueError, AttributeError) as exc:
        raise ProfileError("Invalid installation receipt.", "invalid_binding") from exc
    finally:
        os.close(descriptor)
    return {"prefix": str(prefix), "id": str(uuid5(NAMESPACE_URL, f"cerebro:{prefix}:{info.st_dev}:{info.st_ino}:{info.st_uid}"))}


def _uuid(value):
    return isinstance(value, str) and str(UUID(value)) == value


def _validate(state):
    if (not isinstance(state, dict) or set(state) != {"schema_version", "bindings"}
            or type(state["schema_version"]) is not int or state["schema_version"] != 1
            or not isinstance(state["bindings"], list)):
        raise ValueError("Invalid binding store")
    ids = set()
    fields = {"schema_version", "id", "revision", "installation", "workspace_uuid", "workspace_path",
              "owner_uid", "client_profile", "modules", "effects", "state", "sharing_authorized"}
    for binding in state["bindings"]:
        if (not isinstance(binding, dict) or set(binding) != fields
                or type(binding["schema_version"]) is not int or binding["schema_version"] != 1
                or not _uuid(binding["id"]) or binding["id"] in ids
                or type(binding["revision"]) is not int or binding["revision"] < 1
                or not _uuid(binding["workspace_uuid"])
                or type(binding["owner_uid"]) is not int or binding["owner_uid"] != os.getuid()
                or not isinstance(binding["client_profile"], str) or not binding["client_profile"].strip()
                or binding["client_profile"] != binding["client_profile"].strip()
                or len(binding["client_profile"]) > 200
                or any(c in binding["client_profile"] for c in "\x00\n\r")
                or binding["state"] not in ("enabled", "revoked")
                or type(binding["sharing_authorized"]) is not bool):
            raise ValueError("Invalid binding")
        ids.add(binding["id"])
        root = binding["workspace_path"]
        installation = binding["installation"]
        if (not isinstance(root, str) or not Path(root).is_absolute() or str(Path(root)) != root
                or ".." in Path(root).parts or any(c in root for c in "\x00\n\r")
                or not isinstance(installation, dict) or set(installation) != {"prefix", "id"}
                or not _uuid(installation["id"]) or not isinstance(installation["prefix"], str)
                or not Path(installation["prefix"]).is_absolute()):
            raise ValueError("Invalid bound identity")
        for key in ("modules", "effects"):
            values = binding[key]
            if (not isinstance(values, list) or not values or any(not isinstance(x, str) for x in values)
                    or values != sorted(set(values))):
                raise ValueError("Explicit nonempty grants required")
        if (set(binding["effects"]) - {"read", "write"} or "read" not in binding["effects"]
                or any(name == "all" or not name.isidentifier() or not name.isascii() or not name.islower()
                       for name in binding["modules"])):
            raise ValueError("Invalid grants")


@contextmanager
def store(*, write=False):
    """Serialize administration and requests; publish only complete validated snapshots."""
    path = config_path()
    empty = {"schema_version": 1, "bindings": []}
    if os.getuid() == 0 or os.getuid() != os.geteuid():
        raise ProfileError("MCP bindings require an ordinary user.", "unsupported_identity")
    with resource_directory(path, write=write) as fd:
        if fd is None:
            yield empty
            return
        with _workspace_lock(fd, domain=False):
            record = _read_file(fd, path.name, missing=True)
            try:
                state = json.loads(record[0]) if record else empty
                _validate(state)
            except (ValueError, TypeError, KeyError, AttributeError, RecursionError) as exc:
                raise ProfileError("Invalid MCP binding store; no repair was attempted.", "invalid_binding") from exc
            yield state
            if write:
                _validate(state)
                content = (json.dumps(state, indent=2) + "\n").encode()
                if record and record[0] == content:
                    return
                try:
                    _publish_file(fd, path.name, content, replace=True)
                except OSError:
                    # Replacement can precede a directory-fsync failure. Restore
                    # the previous complete grant snapshot while still locked.
                    try:
                        current = _read_file(fd, path.name, missing=True)
                        if current and current[0] == content:
                            if record:
                                _publish_file(fd, path.name, record[0], replace=True)
                            else:
                                os.unlink(path.name, dir_fd=fd)
                                os.fsync(fd)
                    except OSError as recovery:
                        raise ProfileError("Binding publication and rollback failed; inspect grants before retrying.",
                                           "binding_recovery_required") from recovery
                    raise


def lookup(state, identity):
    matches = [item for item in state["bindings"] if item["id"] == identity]
    if len(matches) != 1:
        raise ProfileError("Unknown MCP binding identity.", "binding_not_found")
    return matches[0]


def available_modules(root):
    return {item["name"] for item in list_modules(root)
            if item["available"] and item["name"] not in {"forge", "workflows"}}


def _grants(root, modules):
    available = available_modules(root)
    from cerebro.modules.names import module_owner
    selected = available if modules == ["all"] else set(map(module_owner, modules))
    if not selected or not selected <= available:
        raise ProfileError("Select explicit available MCP modules, or all alone.", "invalid_binding_grants")
    return sorted(selected)


def authorize(prefix, root, client_profile, modules, *, allow_write=False, share=False, identity=None,
              expected_workspace_uuid=None, expected_revision=None):
    installation = installation_identity(prefix)
    root = resolve_workspace(Path(root))
    with store(write=True) as state:
        with _workspace_directory(root):
            profile = require_registration(root)
            if expected_workspace_uuid is not None and profile["profile_id"] != expected_workspace_uuid:
                raise ProfileError("Workspace identity changed since the configuration plan.", "binding_mismatch")
            grants = _grants(root, modules)
            previous = lookup(state, identity) if identity else None
            if previous and previous["state"] == "revoked":
                raise ProfileError("MCP binding is permanently revoked; create a new binding.", "binding_revoked")
            if expected_revision is not None and (previous is None or previous["revision"] != expected_revision):
                raise ProfileError("MCP binding changed after the grant plan. Review its latest revision.", "binding_changed")
            if previous and (previous["installation"] != installation
                             or previous["workspace_uuid"] != profile["profile_id"]
                             or previous["workspace_path"] != str(root)
                             or previous["client_profile"] != client_profile):
                raise ProfileError("A binding identity cannot be reassigned; create a new binding.", "binding_mismatch")
            conflicts = [b for b in state["bindings"] if b["workspace_uuid"] == profile["profile_id"]
                         and b["state"] == "enabled" and b["client_profile"] != client_profile]
            if conflicts and not share:
                raise ProfileError("Workspace is bound to another client profile; explicit sharing authorization is required.",
                                   "sharing_authorization_required")
            binding = {"schema_version": 1, "id": identity or str(uuid4()),
                       "revision": previous["revision"] + 1 if previous else 1,
                       "installation": installation, "workspace_uuid": profile["profile_id"],
                       "workspace_path": str(root), "owner_uid": profile["uid"],
                       "client_profile": client_profile, "modules": grants,
                       "effects": ["read", "write"] if allow_write else ["read"],
                       "state": "enabled", "sharing_authorized": share}
            # Validate before modifying even the in-memory store.
            _validate({"schema_version": 1, "bindings": [binding]})
            if previous:
                state["bindings"].remove(previous)
            state["bindings"].append(binding)
            return deepcopy(binding)


def inspect(prefix, identity=None):
    with store() as state:
        installation = installation_identity(prefix)
        records = [lookup(state, identity)] if identity is not None else state["bindings"]
        results = []
        for record in records:
            binding = deepcopy(record)
            if binding["state"] == "revoked":
                binding["status"] = "revoked"
            elif binding["installation"] == installation:
                binding["status"] = "active"
            else:
                binding["status"] = "stale"
            results.append(binding)
        return results[0] if identity is not None else results


def revoke(prefix, identity, *, expected_installation_id=None):
    with store(write=True) as state:
        binding = lookup(state, identity)
        installation = installation_identity(prefix)
        current = binding["installation"] == installation
        if expected_installation_id is None:
            if not current:
                raise ProfileError("Binding belongs to another installation; inspect its installation ID before stale revocation.",
                                   "binding_mismatch")
        elif current or binding["installation"]["id"] != expected_installation_id:
            raise ProfileError("Expected another installation matching the binding's recorded installation ID.",
                               "binding_mismatch")
        # The locked store validates file ownership and each record's owner UID.
        if binding["state"] != "revoked":
            binding.update(state="revoked", revision=binding["revision"] + 1)
        return deepcopy(binding)


@contextmanager
def validated(prefix, identity, *, expected=None, hold_workspace=True):
    """Hold grants and workspace locks through execution; updates invalidate old processes."""
    with store() as state:
        binding = lookup(state, identity)
        if binding["state"] != "enabled":
            raise ProfileError("MCP binding is revoked.", "binding_revoked")
        if expected is not None and binding != expected:
            raise ProfileError("MCP binding changed; restart using the authorized configuration.", "binding_changed")
        if binding["installation"] != installation_identity(prefix):
            raise ProfileError("MCP installation identity differs.", "binding_mismatch")
        root = resolve_workspace(Path(binding["workspace_path"]))
        with _workspace_directory(root):
            profile = require_registration(root)
            if profile["profile_id"] != binding["workspace_uuid"] or profile["uid"] != binding["owner_uid"]:
                raise ProfileError("MCP workspace identity differs.", "binding_mismatch")
            if hold_workspace:
                yield deepcopy(binding)
                return
        yield deepcopy(binding)


def configuration(prefix, identity):
    with validated(prefix, identity) as binding:
        args = ["mcp", "serve", "--binding", binding["id"]]
        if "write" in binding["effects"]:
            args.append("--allow-write")
        return {"mcpServers": {"cerebro": {
            "command": str(Path(prefix) / "bin/cerebro"), "args": args,
            "env": config_environment(),
        }}}
