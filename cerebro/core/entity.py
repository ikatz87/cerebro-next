"""Workspace-local retrieval through trusted module readers."""

import re
from urllib.parse import quote

import typer

from cerebro.module_sdk.workspace import _inspect_workspace
from cerebro.modules.registration import get_module_registrations

from .cli_common import JsonCommand, JsonGroup, module_result
from .graph.resolver import parse_reference
from .modules import list_modules, module_cli_metadata
from .profiles import ProfileError


def entity_reference(module, entity_type, local_id):
    return f"{module}:{entity_type}:{quote(str(local_id), safe='')}"


def module_is_active(entry):
    return not entry.get("disabled") and (entry["status"] == "installed" or entry.get("legacy_database", False))


def get_entity(root, reference, *, include_deleted=False):
    module, kind, local_id = parse_reference(reference)
    from .access import require_module
    require_module(module)
    registration = get_module_registrations().get(module)
    if registration is None:
        raise ProfileError("Unknown entity module.", "unknown_module")
    reader = registration.readers.get(kind)
    spec = module_cli_metadata(module).get("retrieval", {}).get(kind)
    if reader is None or spec is None:
        raise ProfileError("The module does not expose a reader for this entity type.", "entity_type_unsupported")
    if spec["type"] == "positive_integer":
        if not re.fullmatch(r"[1-9][0-9]{0,18}", local_id) or int(local_id) > 2**63 - 1:
            raise ProfileError("Expected a positive SQLite integer for the local ID.", "invalid_entity_reference")
        local_id = int(local_id)

    with _inspect_workspace(root) as canonical:
        entry = next(entry for entry in list_modules(canonical) if entry["name"] == module)
        if entry["status"] == "invalid":
            raise ProfileError("Module installation cannot be safely inspected.", entry["code"])
        if not module_is_active(entry):
            raise ProfileError(f"Module {module} is unavailable in this workspace.", "module_not_installed")

        if spec.get("deleted_flag"):
            record = reader(canonical, local_id, include_deleted=include_deleted)
        else:
            if include_deleted and not spec.get("includes_deleted"):
                raise ProfileError("The entity type does not support Trash retrieval.", "invalid_arguments")
            record = reader(canonical, local_id)
            if not include_deleted and record.get("deleted_at") is not None:
                raise ProfileError("The entity is in Trash. Use --include-deleted to read it.", "entity_deleted")

    return {"module": module, "entity_type": kind, "reference": entity_reference(module, kind, record["id"]),
            "record": record}


def register_entity(app):
    entity = typer.Typer(cls=JsonGroup, help="Read a record by its canonical entity reference.")
    app.add_typer(entity, name="entity")

    @entity.command("get", cls=JsonCommand)
    def get(reference: str, include_deleted: bool = False):
        """Retrieve a record using MODULE:ENTITY_TYPE:LOCAL_ID."""
        module_result("get", get_entity, reference, include_deleted=include_deleted)
