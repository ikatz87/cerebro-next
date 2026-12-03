"""Targeted, read-only module reference resolution without domain schema knowledge."""

from collections.abc import Mapping
from pathlib import Path
import re
from urllib.parse import unquote

from cerebro.core.profiles import ProfileError, _workspace_directory
from .protocol import EntityResolver
from .registry import get_node, resolve_entity


_IDENTIFIER = r"[a-z][a-z0-9_]{0,63}"
_REFERENCE = re.compile(rf"({_IDENTIFIER}):({_IDENTIFIER}):((?:[A-Za-z0-9._~@+\-]|%[0-9A-Fa-f]{{2}})+)")


def parse_reference(reference: str) -> tuple[str, str, str]:
    if not isinstance(reference, str) or len(reference) > 6144:
        raise ProfileError("Expected module:entity_type:local_id.", "invalid_entity_reference")
    match = _REFERENCE.fullmatch(reference)
    if match is None:
        raise ProfileError("Expected module:entity_type:local_id; percent-encode opaque ID punctuation/Unicode.",
                           "invalid_entity_reference")
    module, entity_type, token = match.groups()
    try:
        local_id = unquote(token, encoding="utf-8", errors="strict")
    except UnicodeError as exc:
        raise ProfileError("Entity reference contains invalid UTF-8.", "invalid_entity_reference") from exc
    if not local_id or len(local_id) > 512 or any(ord(char) < 32 or ord(char) == 127 for char in local_id):
        raise ProfileError("Local entity ID is empty, too long, or contains control characters.",
                           "invalid_entity_reference")
    return module, entity_type, local_id


def _adapter(module, adapters, available):
    adapter = adapters.get(module)
    if module not in available:
        reason = (f"No Graph entity resolver is declared for {module}."
                  if adapter is None else f"Module {module} is unavailable in this workspace.")
        raise ProfileError(f"{reason} Check cerebro capabilities for supported Graph types.",
                           "graph_module_unavailable")
    if adapter is None:
        raise ProfileError(f"Module {module} does not expose resolvable domain entities.",
                           "graph_resolution_unsupported")
    return adapter


def _availability(root, available):
    if available is None:
        from cerebro.core.modules import available_module_keys
        return available_module_keys(root)
    return available


def _result(root, module, resolved, available, *, require_active):
    if resolved is None:
        raise ProfileError("The referenced entity does not exist in its owning module.", "graph_entity_not_found")
    source = resolved.entity
    source_status = "active" if source.deleted_at is None else "soft_deleted"
    if require_active and source_status != "active":
        raise ProfileError("Relationship endpoints must be active entities.", "graph_node_inactive")
    try:
        node = resolve_entity(root, module, source.entity_type, source.entity_uid, available_modules=available)
    except ProfileError as exc:
        if exc.code != "graph_not_initialized":
            raise
        raise ProfileError(
            f"Graph is not initialized. Run cerebro modules install {module} to initialize it when authorized.",
            "graph_sync_required",
            details={"recovery": {"command": ["modules", "install", module],
                                  "hint": "Initialize Graph in the selected workspace with authorization."}},
        ) from exc
    if node is None or node["status"] != source_status or node["deleted_at"] != source.deleted_at:
        raise ProfileError("Entity registration is missing or stale; run cerebro graph sync.", "graph_sync_required")
    return {**node, "local_id": resolved.local_id}


def resolve_reference(root: Path, reference: str, *, adapters: Mapping[str, EntityResolver],
                      available_modules=None, require_active=False):
    module, entity_type, local_id = parse_reference(reference)
    from cerebro.core.access import require_module
    require_module(module)
    with _workspace_directory(root) as (canonical, _):
        available = _availability(canonical, available_modules)
        adapter = _adapter(module, adapters, available)
        resolved = adapter.resolve_local(canonical, entity_type, local_id)
        return _result(canonical, module, resolved, available, require_active=require_active)


def resolve_endpoint(root: Path, value: str, *, adapters: Mapping[str, EntityResolver], available_modules=None):
    """Creation/restore validates authoritative source even for a direct Graph UID."""
    with _workspace_directory(root) as (canonical, _):
        available = _availability(canonical, available_modules)
        if ":" in value:
            return resolve_reference(canonical, value, adapters=adapters, available_modules=available,
                                     require_active=True)
        node = get_node(canonical, value, available_modules=available)
        adapter = _adapter(node["module_key"], adapters, available)
        source = adapter.resolve_uid(canonical, node["entity_type"], node["entity_uid"])
        _check_uid_result(node, source)
        return _result(canonical, node["module_key"], source, available, require_active=True)



def _check_uid_result(node, resolved):
    if resolved is not None and (resolved.entity.entity_uid != node["entity_uid"]
                                 or resolved.entity.entity_type != node["entity_type"]):
        raise ProfileError("Module resolver returned a different entity identity.", "invalid_graph_entity")



def source_entities(root: Path, *, adapters: Mapping[str, EntityResolver], available_modules):
    """Cache read-only authoritative identities, including missing source rows."""
    cache = {}

    def lookup(node):
        module, kind, uid = identity = (node["module_key"], node["entity_type"], node["entity_uid"])
        if identity not in cache:
            adapter = adapters.get(module) if module in available_modules else None
            resolved = adapter.resolve_uid(root, kind, uid) if adapter is not None else None
            _check_uid_result(node, resolved)
            cache[identity] = resolved
        return cache[identity]

    return lookup


def source_lifecycle(root: Path, *, adapters: Mapping[str, EntityResolver], available_modules, lookup=None):
    """Build a cached verifier for Graph relationship endpoint lifecycle.

    A source read failure raises; it must never silently turn a stale active node usable.
    """
    if lookup is None:
        lookup = source_entities(root, adapters=adapters, available_modules=available_modules)

    def status(node):
        resolved = lookup(node)
        return ("unavailable" if resolved is None else
                "active" if resolved.entity.deleted_at is None else "soft_deleted")

    return status
