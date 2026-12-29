"""Contacts operations over the existing workspace domain services."""

from importlib.resources import files

from cerebro.application.definitions.types import Port, ValueType

from cerebro.module_sdk import ModuleError
from cerebro.modules import contacts as service, contacts_groups as groups, contacts_relations as relations

from .references import entity_references
from .operations import (
    ArgumentError, Effect, Operation, OperationContract, OperationRegistry, Parameter, ReadOperationBinding,
)


_ID = Parameter("integer", "Workspace-local Contact ID; never a name.", minimum=1, maximum=9223372036854775807)
_TEXT = Parameter("string", "Text value.", min_length=1, max_length=10000)
_NAME = Parameter("string", "Registered group name.", min_length=1, max_length=100)
_RELATION = Parameter(
    "string", "Registered Contacts type ID, unambiguous name or alias from the contact's perspective. "
    "Use inverse:<id> for a directional inverse. Inspect the workspace vocabulary first.",
    min_length=1, max_length=100,
)
_LIMIT = Parameter("integer", "Maximum results; defaults to 50.", minimum=1, maximum=1000)
_FIELDS = {
    field: Parameter("string", "Text; null clears the field.", nullable=field != "name",
                     min_length=1, max_length=100 if field in {"name", "surname"} else
                     64 if field in service.PHONE_FIELDS else 10000)
    for field in sorted(service.EDITABLE_FIELDS - set(service.JSON_FIELDS) - {"is_favorite"})
}
_FIELDS.update({field: Parameter("array", "Replace values; empty list clears.", items=_NAME, max_items=1000)
                for field in ("groups", "tags")})
_FIELDS["is_favorite"] = Parameter("boolean", "Favorite status.")


# Only known, pre-commit rejections may publish corrective guidance. Never echo
# arbitrary database errors or user-provided names through the application API.
_RELATION_ERRORS = {
    "ambiguous_relation": ("relation_type", "Inspect ambiguous_inputs in the Contacts vocabulary. Ask which "
                           "role the user means and choose an explicit type ID or inverse:<id>."),
    "invalid_relation": ("relation_type", "Check distinct contact IDs, registered types, exclusions and any "
                         "event date. Use an active type for a new relationship."),
    "invalid_relation_type": ("type_id", "Check the type ID, direction and uniqueness of names and aliases."),
    "relation_conflict": ("expected_id", "The relationship changed. Reread both directions before deciding."),
    "exclusion_conflict": ("revision", "Preview the proposal again. Resolve conflicts only with explicit approval."),
    "contacts_preparation_required": ("workspace", "This Contacts schema requires separate preparation. "
                                       "Do not attempt automatic conversion."),
}


def _operation(name, description, effect, handler, parameters, required=(), minimum=0, *, required_effects=()):
    def invoke(root, **arguments):
        try:
            return handler(root, **arguments)
        except ModuleError as exc:
            if exc.code not in _RELATION_ERRORS:
                raise
            field, instruction = _RELATION_ERRORS[exc.code]
            if field == "relation_type" and field not in arguments:
                field = next((key for key in ("relation_types", "new_type", "first_type", "target_id", "proposal_id")
                              if key in arguments), field)
            raise ArgumentError(field, instruction, code=exc.code) from exc

    return Operation(f"cerebro_contacts_{name}", description, "contacts", effect,
                     invoke, parameters, required, minimum, required_effects=frozenset(required_effects))


def _brief(record):
    fields = ("id", "name", "surname", "phone", "email", "city", "company",
              "is_favorite", "updated_at", "deleted_at")
    return {"entity_ref": f"contacts:contact:{record['id']}",
            **{key: record[key] for key in fields if key in record}}


def _create(root, **fields):
    return _brief(service.create_contact(root, **fields))


def _update(root, contact_id, **fields):
    return _brief(service.update_contact(root, contact_id, **fields))


def _search(root, **arguments):
    return [_brief(item) for item in service.find_contacts(root, readonly=True, **arguments)]


def _get(root, contact_id, include_deleted=False):
    record = service.get_contact(root, contact_id, include_deleted=include_deleted, readonly=True)
    record["entity_ref"] = f"contacts:contact:{record['id']}"
    record["relations"] = [{**item, "target_ref": f"contacts:contact:{item['target_id']}"}
                           for item in record["relations"]]
    return record


def _lifecycle(root, contact_id, action, expected_updated_at=None):
    if action == "restore":
        return _brief(service.change_trash_state(root, contact_id))
    preview = service.deletion_preview(root, contact_id)
    if expected_updated_at is None or preview["updated_at"] != expected_updated_at:
        raise ArgumentError("expected_updated_at", "Supply current updated_at from get before deleting; reread after a revision conflict.", code="contact_changed")
    return _brief(service.change_trash_state(root, contact_id, delete=True, expected=preview))


def _relations(root, contact_id, target_ids, relation_types):
    if len(target_ids) != len(relation_types):
        raise ModuleError("Supply one type for each target ID.", "invalid_contact")
    record = service.update_contact(root, contact_id, relations=[
        {"target_id": target, "type": kind} for target, kind in zip(target_ids, relation_types, strict=True)
    ])
    return {"id": record["id"], "entity_ref": f"contacts:contact:{record['id']}",
            "updated_at": record["updated_at"],
            "relations": [{**item, "target_ref": f"contacts:contact:{item['target_id']}"}
                          for item in record["relations"]]}


def _read(root, handler, **arguments):
    # Validate the current schema without permitting a read to migrate storage.
    with service._read_database(root):
        pass
    return handler(root, **arguments)


def _overview(root, detail="statistics", limit=50, offset=0):
    if detail == "list":
        page = service.page_contacts(root, limit=limit, offset=offset)
        return {**page, "items": [_brief(item) for item in page["items"]]}
    handlers = {"statistics": service.contacts_stats, "recent": service.recent_contacts,
                "trash": service.trash_contacts, "audit": service.contacts_audit}
    result = _read(root, handlers[detail], **({"limit": limit} if detail == "recent" else {}))
    if isinstance(result, list):
        if detail == "recent":
            return [_brief(item) for item in result[:limit]]
        if detail == "trash":
            return [{**item, "entity_ref": f"contacts:contact:{item['id']}"} for item in result[:limit]]
        return result[:limit]
    return result


def _group_read(root, name=None):
    return _read(root, groups.list_groups if name is None else groups.group_members,
                 **({} if name is None else {"name": name}))


def _group_write(root, action, name, contact_id=None, confirm=False):
    if action in {"add", "remove"}:
        if contact_id is None or confirm:
            raise ArgumentError("contact_id", "Membership add/remove requires contact_id and forbids confirm.", code="invalid_contact")
        return groups.change_membership(root, name, contact_id, remove=action == "remove")
    if contact_id is not None:
        raise ArgumentError("contact_id", "Allowed only for membership add/remove; omit for create/delete.", code="invalid_contact")
    if action == "create":
        return groups.create_group(root, name)
    if not confirm:
        raise ArgumentError("confirm", "Group delete requires confirm=true after inspecting memberships.", code="confirmation_required")
    return groups.delete_group(root, name, expected=groups.group_deletion_preview(root, name))


def _read_operations(*, mcp):
    yield _operation("search", "Find contacts; fuzzy query or literal filters. Returns candidates, never selects a name." if not mcp else "Search people: query alone uses existing fuzzy ranking; with other filters it matches literal full names. name accepts first/surname/full name; first_name/surname are separate. phone/email filter primary fields. Use overview detail=list to list without a query; use universal retrieval for explicit cross-module links.",
        Effect.READ, _search, {
            **{key: Parameter("string", "Search filter.", min_length=1, max_length=200) for key in
               ("query", "name", "first_name", "surname", "email", "phone", "city", "country", "company",
                "category", "tag", "group")},
            "relation_type": Parameter("string", "Registered Contacts type from the result's perspective. "
                                       "romantic_partner includes spouses. Match the same link as relation.",
                                       min_length=1, max_length=100),
            "favorite": Parameter("boolean", "Filter favorite status."), "relation": _ID, "limit": _LIMIT,
        }, minimum=1)
    yield _operation("get", "Read a contact and resolved current relationships by ID.", Effect.READ, _get,
        {"contact_id": _ID, "include_deleted": Parameter("boolean", "Include Trash.")}, ("contact_id",))
    yield _operation("overview", "Contact statistics, recent edits, Trash or audit history." if not mcp else "List all contacts without a query: detail=list, limit/offset; stable ID order and explicit pagination. Also statistics/recent/trash/audit.", Effect.READ, _overview,
        {"detail": Parameter("string", "View; defaults to statistics.", choices=("statistics", "recent", "trash", "audit", "list") if mcp else ("statistics", "recent", "trash", "audit")),
         "limit": _LIMIT, **({"offset": Parameter("integer", "Listing page offset; default 0.", minimum=0, maximum=1000000)} if mcp else {})})


def register_contacts(registry, *, mcp=False):
    def add(name, description, effect, handler, parameters, required=(), minimum=0):
        registry.register(_operation(name, description, effect, handler, parameters, required, minimum))

    for operation in _read_operations(mcp=mcp):
        registry.register(operation)
    add("create", "Create a contact; return its local ID and canonical entity_ref.", Effect.WRITE, _create, _FIELDS, ("name",))
    add("update", "Change supplied fields by ID; omitted fields stay unchanged.", Effect.WRITE, _update,
        {"contact_id": _ID, **_FIELDS}, ("contact_id",), 2)
    add("relations_replace", "Replace the contact's entire relationship collection, ending every omitted link. "
        "Empty arrays clear all. Use parallel arrays of distinct-contact targets and registered Contacts types. "
        "For a single role use relation_add, relation_replace or relation_end." if mcp else
        "Replace the entire Contacts relationship collection using registered types. Omitted links end. "
        "Empty parallel arrays clear all. Inspect the vocabulary with cerebro contacts relations types.",
        Effect.WRITE, _relations, {"contact_id": _ID,
            "target_ids": Parameter("array", "Related Contact IDs.", items=_ID, max_items=1000),
            "relation_types": Parameter("array", "One registered Contacts type per target, in order.",
                                        items=_RELATION, max_items=1000),
        }, ("contact_id", "target_ids", "relation_types"))
    add("relations_remove", "End every active relationship between two contacts and retain history.", Effect.WRITE, service.remove_relation,
        {"contact_id": _ID, "target_id": _ID}, ("contact_id", "target_id"))
    add("lifecycle", "Move to Trash or restore. Delete requires updated_at from get; never permanently deletes.",
        Effect.WRITE, _lifecycle, {"contact_id": _ID,
            "action": Parameter("string", "Lifecycle action.", choices=("delete", "restore")),
            "expected_updated_at": _TEXT}, ("contact_id", "action"))
    add("groups", "List registered groups, or members of one named group.", Effect.READ, entity_references(_group_read, "contacts", "contact", paths=(("members",),)), {"name": _NAME})
    add("group_update", "Create/delete a group or add/remove membership. Delete requires confirm=true.",
        Effect.WRITE, _group_write, {"name": _NAME, "contact_id": _ID,
            "action": Parameter("string", "Group action.", choices=("create", "delete", "add", "remove")),
            "confirm": Parameter("boolean", "Explicit approval to delete the group and its memberships.")}, ("name", "action"))


def _with_endpoints(handler):
    def annotate(row):
        return {**row, "entity_ref": f"contacts:contact:{row['contact_id']}",
                "target_ref": f"contacts:contact:{row['target_id']}"}

    def invoke(root, **arguments):
        result = handler(root, **arguments)
        for key in ("relationships", "conflicts"):
            if key in result:
                return {**result, key: [annotate(row) for row in result[key]]}
        return annotate(result)

    return invoke


def register_contact_relationships(registry):
    """Compose application/MCP operations separately from the frozen Native manifest."""
    def add(name, description, effect, handler, parameters, required=()):
        # Mutations also return domain data, including interval or definition details.
        registry.register(_operation(name, description, effect, handler, parameters, required,
                                     required_effects=(Effect.READ,)))

    type_id = Parameter("string", "Stable technical ID matching [a-z][a-z0-9_]{0,63}.", min_length=1, max_length=64)
    label = Parameter("string", "Display text or alias, unique across types and directions.", min_length=1, max_length=100)
    definition = {"type_id": type_id, "name": label, "inverse": Parameter(
        "string", "Inverse display name for a directional type.", min_length=1, max_length=100)}
    add("relation_types", "List Contacts types, directions, aliases, retirement and active exclusions in this workspace. "
        "Contacts relationships are separate from Graph edges.", Effect.READ, relations.vocabulary, {})
    add("relation_register", "Register a type only after an explicit user decision. Omit inverse for symmetry.",
        Effect.WRITE, relations.register_type, definition, ("type_id", "name"))
    add("relation_rename", "Rename display text without changing type identity, symmetry or relationships.",
        Effect.WRITE, relations.rename_type, definition, ("type_id", "name"))
    add("relation_alias", "Register another exact name for the selected type and direction.",
        Effect.WRITE, relations.add_alias, {"type_id": type_id, "alias": label,
            "inverse": Parameter("boolean", "Use the inverse direction. Defaults to false.")}, ("type_id", "alias"))
    add("relation_retire", "Retire a type for future writes. Existing relationships remain readable.",
        Effect.WRITE, relations.retire_type, {"type_id": type_id}, ("type_id",))

    pair = {"contact_id": _ID, "target_id": _ID}
    event = Parameter("string", "Known event date (YYYY-MM-DD). Omit if unknown.", min_length=10, max_length=10)
    expected = Parameter("integer", "Active relationship row ID from cerebro_contacts_relations.",
                         minimum=1, maximum=9223372036854775807)
    add("relations", "Read relationships from contact_id's perspective. Optionally restrict to one target. "
        "Inspect both directions and the current row ID before replacement or ending.",
        Effect.READ, _with_endpoints(relations.relationships), {**pair,
            "history": Parameter("boolean", "Explicitly request relationship history. Defaults to current only.")},
        ("contact_id",))
    add("relation_add", "Add one compatible relationship. Discover registered types with cerebro_contacts_relation_types.",
        Effect.WRITE, _with_endpoints(relations.add_relation),
        {**pair, "relation_type": _RELATION, "event_date": event}, ("contact_id", "target_id", "relation_type"))
    add("relation_replace", "Atomically end the expected role and begin the authorized replacement. "
        "Preserve independent roles. Reread after a conflict.",
        Effect.WRITE, _with_endpoints(relations.replace_relation),
        {**pair, "old_type": _RELATION, "new_type": _RELATION, "expected_id": expected, "event_date": event},
        ("contact_id", "target_id", "old_type", "new_type", "expected_id"))
    add("relation_end", "End only the expected relationship, retaining its history.",
        Effect.WRITE, _with_endpoints(relations.end_relation),
        {**pair, "relation_type": _RELATION, "expected_id": expected, "event_date": event},
        ("contact_id", "target_id", "relation_type", "expected_id"))

    proposal = Parameter("integer", "Workspace exclusion proposal ID.", minimum=1, maximum=9223372036854775807)
    add("exclusion_propose", "Propose excluding two Contacts types for a pair. Active rules stay unchanged.",
        Effect.WRITE, relations.propose_exclusion, {"first_type": type_id, "second_type": type_id,
            "allow": Parameter("boolean", "Propose removing the exclusion instead. Defaults to false.")},
        ("first_type", "second_type"))
    add("exclusion_preview", "Read the current revision and conflicting pairs. Preview never authorizes edits.",
        Effect.READ, _with_endpoints(relations.preview_exclusion), {"proposal_id": proposal}, ("proposal_id",))
    add("exclusion_activate", "Activate a reviewed proposal only if the revision still matches and conflicts are clear.",
        Effect.WRITE, relations.activate_exclusion, {"proposal_id": proposal,
            "revision": Parameter("integer", "Revision from the latest preview.", minimum=1, maximum=9223372036854775807)},
        ("proposal_id", "revision"))


def _search_inputs(inputs):
    if not {"name", "query"} & inputs.keys():
        raise ArgumentError("name", "Provide name or query.")
    return {"limit": 50, **inputs}


def _contact_projection(record):
    contact_id = record["id"]
    reference = record["entity_ref"]
    if (type(contact_id) is not int or not _ID.accepts(contact_id)
            or reference != f"contacts:contact:{contact_id}" or record.get("deleted_at") is not None):
        raise ValueError("Invalid active contact identity.")
    return {"id": contact_id, "name": record["name"], "entity_ref": reference}


def _read_projection(record, arguments):
    contact = _contact_projection(record)
    if contact["id"] != arguments["contact_id"]:
        raise ValueError("Unexpected contact identity.")
    return {"contact": contact}


def _project_items(items, limit):
    if type(items) is not list or len(items) > limit:
        raise ValueError("Invalid Contacts result list.")
    return [_contact_projection(item) for item in items]


def _search_projection(items, arguments):
    return {"items": _project_items(items, arguments["limit"])}


def _list_projection(page, arguments):
    items = _project_items(page["items"], arguments["limit"])
    next_offset, has_more = page["next_offset"], page["has_more"]
    ids = [item["id"] for item in items]
    if (ids != sorted(set(ids)) or type(has_more) is not bool
            or (has_more and (len(items) != arguments["limit"] or type(next_offset) is not int
                              or next_offset != arguments["offset"] + len(items)))
            or (not has_more and next_offset is not None)):
        raise ValueError("Invalid Contacts page.")
    return {"items": items, "next_offset": next_offset, "has_more": has_more}


class _WorkflowContactsRead(ReadOperationBinding):
    """Only the packaged get and active-list bindings opt into Workflow reads."""

    def workflow_page(self, context, inputs):
        # Keep total private to the run. The original contract exposes only
        # items, next_offset and has_more.
        from dataclasses import replace

        def project(page, arguments):
            if (type(page["total"]) is not int or type(page["offset"]) is not int
                    or type(page["limit"]) is not int or page["offset"] != arguments["offset"]
                    or page["limit"] != arguments["limit"]):
                raise ValueError("Invalid Contacts pagination.")
            return {**_list_projection(page, arguments), "total": page["total"]}

        return replace(self, project=project)(context, inputs)


def compose_declarative_contacts(*, access, registry=None):
    """Load the packaged pilot definitions with authority supplied by the host."""
    from cerebro.application.definitions.store import DefinitionStore

    if registry is None:
        registry = OperationRegistry()
    operations = {operation.name: operation for operation in _read_operations(mcp=True)}
    module = ("builtin.contacts", 1)
    integer = ValueType("integer")
    string = ValueType("string")
    contact = ValueType("object", fields={"id": Port(integer), "name": Port(string), "entity_ref": Port(string)})
    items = Port(ValueType("array", items=contact))
    limit = Port(integer, required=False)
    bindings = (
        ("record.read", "get", {"contact_id": Port(integer)}, {"contact": Port(contact)},
         lambda inputs: {**inputs, "include_deleted": False}, _read_projection),
        ("record.search", "search", {"name": Port(string, required=False), "query": Port(string, required=False),
                                     "limit": limit}, {"items": items}, _search_inputs, _search_projection),
        ("record.list", "overview", {"limit": limit, "offset": Port(integer, required=False)},
         {"items": items, "next_offset": Port(ValueType("integer", nullable=True)),
          "has_more": Port(ValueType("boolean"))},
         lambda inputs: {"limit": 50, "offset": 0, **inputs, "detail": "list"}, _list_projection),
    )
    for contract_id, tool, inputs, outputs, arguments, project in bindings:
        operation = operations[f"cerebro_contacts_{tool}"]
        contract = OperationContract(contract_id, 1, "contacts", Effect.READ, inputs, outputs,
                                     frozenset({contract_id}), frozenset({"internal"}))
        binding = _WorkflowContactsRead if contract_id in {"record.read", "record.list"} else ReadOperationBinding
        registry.register_contract(contract, binding(module, operation, arguments, project))
    store = DefinitionStore(registry)
    resources = files("cerebro.application.definitions").joinpath("contacts")
    for resource in ("module.json", "read.json", "search.json", "list.json"):
        store.register(resources.joinpath(resource).read_bytes(), access=access)
    return store
