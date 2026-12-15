"""Conservative file-backed Hermes MCP setup using persistent A3 grants."""

from contextlib import contextmanager
from copy import deepcopy
import json
import os
from pathlib import Path
import re
import sys
import stat
from textwrap import indent
from uuid import uuid4

import yaml
from yaml.nodes import MappingNode, ScalarNode
from yaml.tokens import AliasToken, AnchorToken, TagToken

from cerebro.core.modules import MAX_FILE_SIZE, _publish_file
from cerebro.core.profiles import ProfileError, _check_directory, _workspace_lock, require_registration
from cerebro.core.workspaces import select
from . import mcp_bindings as bindings

SERVER = "cerebro"
LEGACY_SERVER = "cerebro-next"


def reject(message):
    raise ProfileError(message, "invalid_hermes_configuration")


def read_config(fd, name="config.yaml", *, missing=False):
    try:
        descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    except FileNotFoundError:
        if missing:
            return None
        raise
    with os.fdopen(descriptor, "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1
                or info.st_mode & 0o022 or info.st_size > MAX_FILE_SIZE):
            reject("Hermes configuration must be an owned regular file writable only by its owner.")
        content = stream.read(MAX_FILE_SIZE + 1)
        if len(content) > MAX_FILE_SIZE:
            reject("Hermes configuration is too large.")
        return content


def configure_parser(commands):
    for name in ("install", "update", "status", "uninstall"):
        parser = commands.add_parser(name, help=f"{name.capitalize()} managed Hermes MCP configuration.", allow_abbrev=False)
        parser.add_argument("--profile", required=True, help="Existing Hermes profile name, independent of workspace names.")
        parser.add_argument("--hermes-root", help="Explicit Hermes root; defaults to ~/.hermes. HERMES_HOME is not used.")
        if name in {"install", "update"}:
            parser.add_argument("--workspace", required=True)
            parser.add_argument("--module", action="append", help="Explicit module grant; repeat or use all. Required for a new binding.")
            parser.add_argument("--allow-write", action="store_true")
            parser.add_argument("--share", action="store_true")
        if name != "status":
            parser.add_argument("--yes", "-y", action="store_true")


@contextmanager
def profile_directory(options):
    if (os.environ.get("HERMES_CONFIG_BACKEND", "").strip().lower() not in {"", "file"}
            or os.environ.get("HERMES_MANAGED_DIR")
            or os.environ.get("HERMES_MANAGED", "").strip().lower() not in {"", "false", "0", "no", "off"}
            or os.path.lexists("/etc/hermes/config.yaml")):
        reject("Only unmanaged Hermes file configuration is supported; alternate backends/managed overlays are unsupported.")
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", options.profile):
        reject("Use an exact lowercase Hermes profile ID.")
    if not options.hermes_root and (os.environ.get("HERMES_HOME") or os.environ.get("HERMES_DATA_DIR_SUFFIX")):
        reject("Custom Hermes environment requires an explicit --hermes-root to avoid ambiguous profile selection.")
    root = Path(options.hermes_root) if options.hermes_root else Path.home() / ".hermes"
    if not root.is_absolute() or root.resolve() != root:
        reject("Use a canonical absolute Hermes root without symlinks.")
    path = root if options.profile == "default" else root / "profiles" / options.profile
    for parent in (root, *(() if path == root else (root / "profiles", path))):
        if parent.resolve() != parent:
            reject("Symlinked Hermes profiles are unsupported.")
        _check_directory(parent.stat(), private=False, path=parent, context="Hermes directory",
                         recovery="Inspect this Hermes path and request an owner-authorized targeted correction; no permissions were changed.")
    if options.profile != "default" and os.path.lexists(root / "profiles/.deleted" / options.profile):
        reject("Deleted Hermes profile cannot be configured.")
    # Hermes can load backend selectors from both root and profile dotenv files.
    # Do not execute dotenv content or disclose secrets; reject selector references.
    for directory in dict.fromkeys((root, path)):
        if os.path.lexists(directory / ".managed"):
            reject("Managed Hermes profiles are unsupported.")
        env_fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            dotenv = read_config(env_fd, ".env", missing=True)
            if dotenv and any(name in dotenv.upper() for name in
                              (b"HERMES_CONFIG_BACKEND", b"HERMES_MANAGED_DIR", b"HERMES_MANAGED")):
                reject("Hermes dotenv backend/managed selectors require manual configuration; no files were changed.")
        finally:
            os.close(env_fd)
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        _check_directory(os.fstat(fd), private=False, path=path, context="Hermes profile directory")
        with _workspace_lock(fd, domain=False):
            # Require a configuration file: an arbitrary directory is not a profile.
            read_config(fd)
            for alternative in ("config.yml", "config.json", "mcp.json"):
                if os.path.lexists(path / alternative):
                    reject("Conflicting or unsupported Hermes configuration file; inspect profile manually.")
            yield path, fd
    finally:
        os.close(fd)


def parse(content):
    """Reject ambiguous YAML before any mutation; preserve all unrelated root bytes."""
    try:
        text = content.decode("utf-8")
        if any(isinstance(token, (AliasToken, AnchorToken, TagToken)) for token in yaml.scan(text)):
            reject("YAML anchors, aliases and explicit tags are unsupported.")
        node = yaml.compose(text, Loader=yaml.SafeLoader)
        def check(item):
            if isinstance(item, MappingNode):
                keys = []
                for key, value in item.value:
                    if not isinstance(key, ScalarNode) or key.tag != "tag:yaml.org,2002:str" or key.value in keys or key.value == "<<":
                        reject("YAML requires unique string keys without merge directives.")
                    keys.append(key.value)
                    check(value)
            elif isinstance(getattr(item, "value", None), list):
                for value in item.value:
                    check(value)
        check(node)
        data = yaml.safe_load(text)
        if node is None:
            data = {}
        elif not isinstance(node, MappingNode) or (node.flow_style and node.value):
            reject("Use a block-style YAML root mapping.")
        if not isinstance(data, dict) or "mcpServers" in data:
            reject("Unsupported Hermes configuration shape.")
        servers = data.get("mcp_servers", {})
        if not isinstance(servers, dict) or any(not isinstance(v, dict) for v in servers.values()):
            reject("mcp_servers must be a mapping of server mappings.")
        section = next(((k, v) for k, v in node.value if k.value == "mcp_servers"), None) if node else None
        if section and (not isinstance(section[1], MappingNode) or (section[1].flow_style and section[1].value)):
            reject("mcp_servers must use block-style YAML.")
        return text, data, section
    except (yaml.YAMLError, UnicodeError, RecursionError) as exc:
        raise ProfileError("Unsupported or malformed Hermes YAML.", "invalid_hermes_configuration") from exc


def render(content, entry, *, server=SERVER):
    text, data, section = parse(content)
    expected = deepcopy(data)
    servers = expected.setdefault("mcp_servers", {})
    if entry is None:
        servers.pop(server, None)
    else:
        servers[server] = entry
    replacement = yaml.safe_dump({"mcp_servers": servers}, sort_keys=False, allow_unicode=True)
    if section and section[1].value:
        mapping = section[1]
        pairs = mapping.value
        index = next((i for i, (key, _) in enumerate(pairs) if key.value == server), None)
        def line_start(mark):
            return mark.index if mark.index == len(text) else mark.index - mark.column
        addition = indent(yaml.safe_dump({server: entry}, sort_keys=False, allow_unicode=True), "  ") if entry else ""
        if index is not None:
            start = line_start(pairs[index][0].start_mark)
            end = line_start(pairs[index + 1][0].start_mark if index + 1 < len(pairs) else mapping.end_mark)
            if entry is None and len(pairs) == 1:
                start = section[0].start_mark.index
                addition = "mcp_servers: {}\n"
            text = text[:start] + addition + text[end:]
        elif entry is not None:
            end = line_start(mapping.end_mark)
            addition = ("\n" if end and text[end-1] != "\n" else "") + addition
            text = text[:end] + addition + text[end:]
    elif section:
        start, end = section[0].start_mark.index, section[1].end_mark.index
        replacement = replacement.rstrip("\n")
        text = text[:start] + replacement + text[end:]
    else:
        node = yaml.compose(text, Loader=yaml.SafeLoader)
        if node and node.flow_style:
            text = text[:node.start_mark.index] + replacement.rstrip("\n") + text[node.end_mark.index:]
        else:
            text += ("\n" if text and not text.endswith("\n") else "") + replacement
    output = text.encode()
    if parse(output)[1] != expected:
        reject("Resulting configuration differs from the planned change.")
    return output


def entry_for(prefix, binding, *, server=SERVER):
    args = ["mcp", "serve", "--binding", binding["id"]]
    if "write" in binding["effects"]:
        args.append("--allow-write")
    return {"command": str(Path(prefix) / "bin" / server), "args": args,
            "env": bindings.config_environment()}


def legacy_conflicts(data):
    """Find recognizable unmanaged Cerebro launchers without executing wrappers."""
    conflicts = []
    signature = re.compile(r"(?i)(?:^|[^a-z0-9])cerebro(?:[-_.][a-z0-9]+)*(?:$|[^a-z0-9])")
    for name, entry in data.get("mcp_servers", {}).items():
        if name in {SERVER, LEGACY_SERVER}:
            continue  # The exact managed key has stricter receipt/binding checks.
        command, args = entry.get("command"), entry.get("args", [])
        values = ([command] if isinstance(command, str) else [])
        if isinstance(args, list):
            values.extend(value for value in args if isinstance(value, str))
        elif isinstance(args, str):
            values.append(args)
        if any(signature.search(value) for value in values):
            conflicts.append(name)
    return sorted(conflicts)


def publish(fd, original, output):
    if read_config(fd) != original:
        reject("Hermes configuration changed concurrently; retry after inspecting it.")
    backup = f"config.yaml.cerebro-backup-{uuid4()}"
    _publish_file(fd, backup, original)
    # Hermes does not participate in our lock. Recheck immediately before replace.
    if read_config(fd) != original:
        reject("Hermes configuration changed after backup; no replacement attempted.")
    try:
        _publish_file(fd, "config.yaml", output, replace=True)
        if read_config(fd) != output:
            reject("Configuration changed during validation; inspect backup before retrying.")
        parse(output)
    except OSError as exc:
        raise ProfileError(f"Configuration publication interrupted; inspect {backup} and retry the same command. "
                           "Binding may already be persisted or revoked.", "hermes_recovery_required") from exc
    return backup


def execute(prefix, options):
    bindings.installation_identity(prefix)
    with profile_directory(options) as (path, fd):
        original = read_config(fd)
        _, data, _ = parse(original)
        if conflicts := legacy_conflicts(data):
            raise ProfileError("Likely conflicting unmanaged Cerebro MCP server entries: "
                               + ", ".join(conflicts) + ". Recognizable command/argument or wrapper configuration requires manual inspection. "
                               "Back up config.yaml, inspect the launcher and workspace/grants, then manually remove or disable only "
                               "the confirmed legacy entry using Hermes configuration procedures. Rerun setup afterward; "
                               "no binding or configuration was changed.", "legacy_mcp_conflict")
        client = f"hermes:{path}"
        if len(client) > 200:
            reject("Hermes profile path exceeds the binding client identity limit.")
        with bindings.store() as state:
            matches = [deepcopy(b) for b in state["bindings"] if b["client_profile"] == client]
        active = [b for b in matches if b["state"] == "enabled"]
        if len(active) > 1:
            reject("Multiple active bindings for this Hermes profile; use binding administration.")
        servers = data.get("mcp_servers", {})
        if SERVER in servers and LEGACY_SERVER in servers:
            reject("Both cerebro and cerebro-next entries exist; resolve the configuration conflict.")
        # Retain the key and launcher of existing managed profiles across upgrades.
        server = LEGACY_SERVER if LEGACY_SERVER in servers else SERVER
        current = servers.get(server)
        previous = active[0] if active else None
        if current is not None:
            owned = [b for b in matches if any(entry_for(prefix, {**b, "effects": effects}, server=server) == current
                                               for effects in (["read"], ["read", "write"]))
                     and b["installation"] == bindings.installation_identity(prefix)]
            if len(owned) != 1 or (previous and previous["id"] != owned[0]["id"]):
                reject(f"Conflicting or edited {server} server; no configuration was changed.")
            previous = owned[0]
        if previous and previous["installation"] != bindings.installation_identity(prefix):
            reject("Profile binding belongs to another installation.")
        if options.command == "status":
            health = "absent"
            if previous:
                health = "revoked" if previous["state"] == "revoked" else "configuration_pending"
                if previous["state"] == "enabled":
                    with bindings.validated(prefix, previous["id"]):
                        pass
                    if current == entry_for(prefix, previous, server=server):
                        health = "configured"
            return {"profile_path": str(path), "state": health, "binding": previous}
        if options.command == "uninstall":
            plan = {"profile_path": str(path), "action": "uninstall", "binding": previous}
            print(json.dumps({"plan": plan}), file=sys.stderr)
            if not options.yes:
                raise ProfileError("Specify --yes to remove managed configuration and revoke its binding.", "confirmation_required")
            output = render(original, None, server=server) if current is not None else None
            # Revoke first: interrupted removal leaves a fail-closed, retryable entry.
            if previous and previous["state"] == "enabled":
                bindings.revoke(prefix, previous["id"])
            backup = publish(fd, original, output) if output is not None else None
            return {"state": "uninstalled", "backup": backup}
        if previous and previous["state"] == "revoked":
            reject("Managed binding is permanently revoked; use mcp uninstall to remove its entry, then install a fresh grant.")
        # Validate the complete intended YAML edit before persisting any authorization.
        render(original, current or {"command": "pending", "args": []}, server=server)
        root = select(options.workspace, None)
        profile = require_registration(root)
        if options.command == "update" and not previous:
            reject("No managed installation to update; use mcp install.")
        if previous is None and not options.module:
            raise ProfileError("Specify --module for a new binding; use --module all to authorize the available set.",
                               "invalid_binding_grants")
        retain_scope = previous is not None and not options.module
        modules = previous["modules"] if retain_scope else bindings._grants(root, options.module)
        allow_write = options.allow_write or (retain_scope and "write" in previous["effects"])
        share = options.share or (retain_scope and previous["sharing_authorized"])
        effects = ["read", "write"] if allow_write else ["read"]
        if previous and (previous["workspace_uuid"] != profile["profile_id"] or previous["workspace_path"] != str(root)):
            reject("Workspace identity cannot be rebound; explicitly uninstall first, then install the selected workspace.")
        plan = {"profile_path": str(path), "workspace_path": str(root), "workspace_uuid": profile["profile_id"],
                "modules": modules, "effects": effects, "sharing_authorized": share}
        print(json.dumps({"plan": plan}), file=sys.stderr)
        if not options.yes:
            raise ProfileError("Specify --yes to authorize the displayed complete grant and configuration plan.", "confirmation_required")
        same = (previous and previous["state"] == "enabled" and previous["modules"] == modules
                and previous["effects"] == effects and previous["sharing_authorized"] == share)
        if same:
            with bindings.validated(prefix, previous["id"], expected=previous):
                binding = previous
        else:
            binding = bindings.authorize(prefix, root, client, modules, allow_write=allow_write,
                                         share=share, identity=previous["id"] if previous else None,
                                         expected_workspace_uuid=profile["profile_id"],
                                         expected_revision=previous["revision"] if previous else None)
        entry = entry_for(prefix, binding, server=server)
        backup = None
        if current != entry:
            backup = publish(fd, original, render(original, entry, server=server))
        return {"state": "configured", "plan": plan, "binding": binding, "backup": backup}
