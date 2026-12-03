"""Compact MCP-only Assets operations using the existing domain services."""

from cerebro.module_sdk import ModuleError
from cerebro.modules.assets import groups, properties, service
from .operations import ArgumentError, Effect, Operation, Parameter
from .references import entity_references


def text(description, nullable=False):
    return Parameter("string", description, nullable=nullable, max_length=4096)


def choice(description, *values):
    return Parameter("string", description, choices=values)


PAGE = {
    "limit": Parameter("integer", "Page size; defaults 20.", minimum=1, maximum=100),
    "offset": Parameter("integer", "Page offset; defaults 0.", minimum=0, maximum=100000),
}
VIEW = choice("Record detail; defaults standard.", "short", "standard", "full")
PROPERTIES = Parameter("array", "Custom property assignments using the field's string grammar: text, decimal integer, true/false, or YYYY-MM-DD.",
    max_items=100, items=Parameter("object", "One custom property.", properties={
        "name": text("Custom field name returned by catalog."), "value": text("Value in the field's string grammar.")}, required=("name", "value")))
ASSET_FIELDS = {
    "name": text("Asset name; required for create."),
    "asset_type": text("Asset Type name or UUID; required for create."),
    "group": text("Active group UUID or name."),
    "manufacturer": text("Manufacturer; null clears it.", True),
    "model": text("Model; null clears it.", True),
    "serial_number": text("Serial number; null clears it.", True),
    "location": text("Location; null clears it.", True),
    "description": text("Description; null clears it.", True),
    "properties": PROPERTIES,
}


def required(fields, *names):
    for name in names:
        if fields.get(name) is None:
            raise ArgumentError(name, "Required for the selected action.")


def only(fields, allowed):
    if unexpected := fields.keys() - set(allowed):
        field = min(unexpected)
        raise ArgumentError(field, "Forbidden for the selected action; omit it.")


def assignments(values):
    return tuple(f"{item['name']}={item['value']}" for item in values)


def query(root, *, action="list", **fields):
    if action == "get":
        only(fields, ("asset_id", "include_deleted"))
        required(fields, "asset_id")
        return service.get_asset(root, **fields)
    only(fields, ("name", "asset_type", "manufacturer", "model", "location", "status", "properties", "group", "ungrouped", "limit", "offset", "view"))
    fields["property_options"] = assignments(fields.pop("properties", ()))
    fields.setdefault("view", "standard")
    return service.list_assets(root, **fields)


def save(root, *, action, **fields):
    fields["property_options"] = assignments(fields.pop("properties", ()))
    if action == "create":
        only(fields, (*ASSET_FIELDS.keys() - {"properties"}, "property_options"))
        required(fields, "name", "asset_type")
        return service.create_asset(root, **fields)
    required(fields, "asset_id")
    if len(fields) == 2 and not fields["property_options"]:
        raise ModuleError("Supply at least one field to update.", "invalid_arguments")
    return service.update_asset(root, **fields)


def lifecycle(root, *, kind, action, entity_id, expected_updated_at=None):
    if action == "restore" and expected_updated_at is not None:
        raise ArgumentError("expected_updated_at", "Allowed only for delete; omit for restore.")
    handler = ({("asset", "delete"): service.delete_asset, ("asset", "restore"): service.restore_asset,
                ("group", "delete"): groups.delete_group, ("group", "restore"): groups.restore_group})[(kind, action)]
    fields = {"expected_updated_at": expected_updated_at} if action == "delete" else {}
    return entity_references(handler, "assets", kind)(root, entity_id, **fields)


def group_query(root, *, action="list", **fields):
    if action == "get":
        only(fields, ("group_id",))
        required(fields, "group_id")
        return groups.get_group_by_id(root, fields["group_id"])
    if action == "stats":
        only(fields, ("group_id", "limit", "offset"))
        if "group_id" in fields:
            fields["group"] = fields.pop("group_id")
        return groups.statistics(root, **fields)
    only(fields, ("query", "trash", "limit", "offset", "view"))
    fields.setdefault("view", "standard")
    return groups.list_groups(root, **fields)


def group_save(root, *, action, **fields):
    if action == "create":
        only(fields, ("name", "description"))
        required(fields, "name")
        return groups.create_group(root, **fields)
    required(fields, "group_id")
    fields["reference"] = fields.pop("group_id")
    return groups.update_group(root, **fields)


def catalog(root, *, action="types", limit=50, offset=0, **fields):
    if action == "types":
        only(fields, ())
        items = service.list_types(root)
    elif action == "type":
        only(fields, ("type_id",))
        required(fields, "type_id")
        return service.get_type(root, fields["type_id"])
    else:
        only(fields, ("asset_type", "name") if action == "field" else ("asset_type",))
        required(fields, "asset_type")
        if action == "field":
            required(fields, "name")
            return service.get_field(root, **fields)
        items = service.list_fields(root, **fields)
    page = items[offset:offset + limit]
    return {"items": page, "matching_count": len(items), "returned_count": len(page), "limit": limit,
            "offset": offset, "next_offset": offset + len(page) if offset + len(page) < len(items) else None}


def catalog_write(root, *, action, **fields):
    required(fields, "name")
    if action == "create_type":
        only(fields, ("name", "description"))
        return service.create_type(root, **fields)
    required(fields, "asset_type", "data_type")
    return service.add_field(root, **fields)


def register_assets(registry):
    def add(name, description, effect, handler, fields, required=(), references=None):
        registry.register(Operation(f"cerebro_assets_{name}", description, "assets", effect,
            entity_references(handler, "assets", references) if references else handler, fields, required))
    add("query", "Get an Asset by UUID or list/search Assets without a query. Stable bounded pages; custom property filters use field grammar.", Effect.READ, query,
        {"action": choice("Defaults list. Get requires asset_id and accepts only include_deleted.", "get", "list"),
         "asset_id": text("Asset UUID, required for get."), "include_deleted": Parameter("boolean", "Include Trash in get."),
         **{key: value for key, value in ASSET_FIELDS.items() if key in ("name", "asset_type", "manufacturer", "model", "location", "group", "properties")},
         "ungrouped": Parameter("boolean", "Only Assets without a group; incompatible with group."),
         "status": choice("Defaults active.", "active", "soft_deleted", "all"), **PAGE, "view": VIEW}, references="asset")
    add("save", "Create or update an Asset. Create requires name and asset_type; update requires asset_id plus changed fields. Omitted fields are preserved.", Effect.WRITE, save,
        {"action": choice("Create or update.", "create", "update"), "asset_id": text("Asset UUID; update only."), **ASSET_FIELDS,
         "clear_group": Parameter("boolean", "Update only: remove group; incompatible with group."),
         "clear_properties": Parameter("array", "Update only: custom field names to clear.", items=text("Field name."), max_items=100)}, ("action",), "asset")
    add("lifecycle", "Soft-delete or restore an Asset or Asset Group. Group deletion requires no active members. Preserves records and Graph identities.", Effect.WRITE, lifecycle,
        {"kind": choice("Entity kind.", "asset", "group"), "action": choice("Lifecycle action.", "delete", "restore"),
         "entity_id": text("Exact entity UUID."), "expected_updated_at": text("Delete only: exact updated_at concurrency guard.")}, ("kind", "action", "entity_id"))
    add("groups", "Get an Asset Group by UUID, list/search groups, or read group statistics. Bounded pages; no mutation.", Effect.READ, group_query,
        {"action": choice("Defaults list. Get requires group_id. Stats accepts group_id and pagination.", "get", "list", "stats"),
         "group_id": text("Group UUID; required for get."), "query": text("Literal group name/description filter."),
         "trash": Parameter("boolean", "List Trash groups."), **PAGE, "view": VIEW}, references="group")
    add("group_save", "Create or update an Asset Group. Create requires name; update requires group_id and name or description.", Effect.WRITE, group_save,
        {"action": choice("Create or update.", "create", "update"), "group_id": text("Group UUID; update only."),
         "name": text("Group name; required for create."), "description": text("Group description; empty clears it.")}, ("action",), "group")
    add("catalog", "Read Asset Types and custom field definitions. Types/fields return bounded lists; type/field return one definition. Definitions are not Graph entities.", Effect.READ, catalog,
        {"action": choice("Defaults types. Type requires type_id; fields requires asset_type; field requires asset_type and name.", "types", "type", "fields", "field"),
         "type_id": text("Asset Type UUID for type lookup."), "asset_type": text("Asset Type name or UUID for field lookup."),
         "name": text("Custom field name for exact field lookup."), **PAGE})
    add("catalog_write", "Create an Asset Type or add a custom field definition. Existing properties use these definitions; no host files are accessed.", Effect.WRITE, catalog_write,
        {"action": choice("Create_type requires name; add_field also requires asset_type and data_type.", "create_type", "add_field"),
         "name": text("Type name or custom field name, depending on action."), "description": text("Optional description."),
         "asset_type": text("Owning Asset Type name or UUID; add_field only."),
         "data_type": choice("Custom field value grammar; add_field only.", *properties.DATA_TYPES)}, ("action", "name"))
