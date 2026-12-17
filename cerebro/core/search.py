"""Bounded cross-module search in the selected workspace."""

from itertools import zip_longest
from typing import Annotated

import typer

from cerebro.module_sdk.workspace import _inspect_workspace
from cerebro.modules.registration import get_module_registrations
from cerebro.modules.search import SEARCH_PREVIEW_LENGTH

from .cli_common import JsonCommand, module_result
from .entity import entity_reference, module_is_active
from .modules import list_modules
from .profiles import ProfileError


MAX_LIMIT = 50
MAX_QUERY_LENGTH = 200


def search_entities(root, query, *, modules=(), entity_types=(), limit=10):
    query = query.strip()
    if not 1 <= len(query) <= MAX_QUERY_LENGTH or not query.isprintable():
        raise ProfileError(f"Use 1–{MAX_QUERY_LENGTH} printable characters for --query.", "invalid_arguments")
    if type(limit) is not int or not 1 <= limit <= MAX_LIMIT:
        raise ProfileError(f"Use a result limit from 1 to {MAX_LIMIT}.", "invalid_arguments")

    from .access import require_module, module_allowed
    from cerebro.modules.names import module_owner, storage_entity_type
    modules = tuple(map(module_owner, modules))
    entity_types = tuple(map(storage_entity_type, entity_types))
    for module in modules:
        require_module(module)
    registrations = get_module_registrations()
    supported_types = {kind for registration in registrations.values() for kind in registration.searchers}
    if set(modules) - registrations.keys():
        raise ProfileError("Unknown module filter. See cerebro capabilities.", "unknown_module")
    if set(entity_types) - supported_types:
        raise ProfileError("Unknown searchable entity type. See cerebro capabilities.", "entity_type_unsupported")

    pages = []
    outcomes = []
    with _inspect_workspace(root) as canonical:
        inventory = {entry["name"]: entry for entry in list_modules(canonical)}
        for name, registration in sorted(registrations.items()):
            if not module_allowed(name):
                continue
            providers = {kind: search for kind, search in sorted(registration.searchers.items())
                         if not entity_types or kind in entity_types}
            entry = inventory[name]
            outcome = {"module": name, "status": "skipped"}
            outcomes.append(outcome)
            if modules and name not in modules:
                outcome["reason"] = "module_filtered"
            elif not registration.searchers:
                outcome["reason"] = "search_unsupported"
            elif not providers:
                outcome["reason"] = "entity_type_filtered"
            elif entry["status"] == "invalid":
                outcome.update(status="failed", code=entry["code"])
            elif not module_is_active(entry):
                outcome["reason"] = "module_not_installed"
            else:
                try:
                    module_pages = [
                        _search_type(canonical, name, kind, provider, query, limit + 1)
                        for kind, provider in providers.items()
                    ]
                except ProfileError as exc:
                    outcome.update(status="failed", code=exc.code)
                except Exception:
                    # Isolate provider faults and avoid exposing storage internals.
                    outcome.update(status="failed", code="search_failed")
                else:
                    outcome.update(status="searched", entity_types=list(providers))
                    pages.extend(module_pages)

    ranked = [item for group in zip_longest(*pages) for item in group if item is not None]
    has_more = len(ranked) > limit
    return {
        "items": ranked[:limit], "modules": outcomes, "limit": limit,
        "returned_count": min(len(ranked), limit),
        "truncation": {"has_more": has_more, "omitted_at_least": max(0, len(ranked) - limit)},
    }


def _search_type(root, module, kind, provider, query, limit):
    return [
        {
            "module": module,
            "entity_type": kind,
            "title": hit["title"][:120],
            "preview": hit["preview"][:SEARCH_PREVIEW_LENGTH],
            "reference": entity_reference(module, kind, hit["id"]),
        }
        for hit in provider(root, query, limit)
    ]


def register_search(app):
    @app.command("search", cls=JsonCommand)
    def search(
        query: Annotated[str, typer.Option(help="Text to search for in this workspace.")],
        module: Annotated[list[str] | None, typer.Option(help="Search only this module. Repeat to select multiple.")] = None,
        entity_type: Annotated[list[str] | None, typer.Option(help="Search only this entity type. Repeat to select multiple.")] = None,
        limit: Annotated[int, typer.Option(min=1, max=MAX_LIMIT, help="Maximum number of results.")] = 10,
    ):
        """Search installed modules for compact records and retrieval references."""
        module_result("search", search_entities, query, modules=module or (), entity_types=entity_type or (), limit=limit)
