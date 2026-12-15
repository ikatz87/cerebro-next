"""Organization-owned branch details and explicit directory links."""

from contextlib import contextmanager
from uuid import uuid4

from cerebro.core.access import require_module, require_write
from cerebro.core.graph import relationships as edges
from cerebro.core.graph.resolver import source_lifecycle
from cerebro.core.modules import ensure_module_enabled
from cerebro.module_sdk import Graph, ModuleError
from cerebro.module_sdk.workspace import _inspect_workspace
from cerebro.modules.directory_types import DIRECTORY_TYPES
from cerebro.modules.graph_adapters import available_modules, entity_resolvers
from cerebro.modules.places.service import get_place
from cerebro.mutation import protect

from . import service
from .storage import transaction, SCHEMA_VERSION


@contextmanager
def _database(root, *, write=False):
    with transaction(root, write=write) as db:
        if db.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION:
            raise ModuleError("Confirm cerebro init to prepare directory storage.", "migration_required")
        yield db


def _access(module):
    require_module("companies")
    require_module(module)


def _definition(root, name):
    found = edges.get_type(root, name)
    if not found["builtin"] or found["symmetric"] or found["description"] != DIRECTORY_TYPES[name][2]:
        raise ModuleError("Directory relationship definition conflicts with this workspace.", "relationship_type_conflict")


def _org_ref(company_id):
    return "companies:company:" + service._identifier(company_id)


def _endpoints(root, source_ref, target_ref, relation_type):
    _definition(root, relation_type)
    graph = Graph(root)
    result = []
    for reference, constraint in zip((source_ref, target_ref), DIRECTORY_TYPES[relation_type][:2]):
        node = graph.resolve(reference)
        if (node["module_key"], node["entity_type"]) != constraint:
            raise ModuleError("Incorrect endpoint for this directed directory link.", "invalid_relationship_endpoint")
        if node["status"] != "active":
            raise ModuleError("Directory endpoints must be active.", "inactive_graph_node")
        result.append(node)
    return result


def _graph_edge(root, uid, kind, company_id):
    available = available_modules(root)
    lifecycle = source_lifecycle(root, adapters=entity_resolvers(), available_modules=available)
    return edges.get_owned_relationship(root, uid, kind, service._identifier(company_id),
                                        available_modules=available, node_status=lifecycle)


def _check_edge(edge, kind, source, target=None):
    endpoints = tuple((edge[side]["module_key"], edge[side]["entity_type"]) for side in ("source", "target"))
    if (edge["relation_type"] != kind or edge["symmetric"] or endpoints != DIRECTORY_TYPES[kind][:2]
            or edge["source"]["entity_uid"] != source
            or (target is not None and edge["target"]["entity_uid"] != target)):
        raise ModuleError("Relationship does not match the selected organization and endpoints.", "directory_link_conflict")


def _channels(db, owner, key):
    table, column = ("branch_channels", "relationship_uid") if owner == "branch" else ("organization_channels", "company_id")
    return [dict(row) for row in db.execute(f"SELECT purpose,kind,value FROM {table} WHERE {column}=? "
                                             "ORDER BY purpose,kind,value", (key,))]


def central_channels(root, company_id):
    require_module("companies")
    with _inspect_workspace(root), _database(root) as db:
        org = service._get(db, service._identifier(company_id))
        return {"entity_ref": _org_ref(org["id"]), "central_channels": _channels(db, "central", org["id"])}


def _local(db, company_id, uid):
    row = db.execute("SELECT * FROM organization_branches WHERE company_id=? AND relationship_uid=?",
                     (service._identifier(company_id), uid)).fetchone()
    if row is None:
        raise ModuleError("Branch was not found for this organization.", "branch_not_found")
    return dict(row)


def branch_owner_state(root, edge):
    """Read completion by stable identity after Graph has authorized both endpoints."""
    _access("places")
    with _database(root) as db:
        row = _local(db, edge["source"]["entity_uid"], edge["relationship_uid"])
    if (row["source_node_uid"], row["target_node_uid"], row["place_id"]) != (
            edge["source_node_uid"], edge["target_node_uid"], edge["target"]["entity_uid"]):
        raise ModuleError("Branch identity differs from the Graph endpoints.", "directory_link_conflict")
    return row["state"]


def _branch_view(root, row, *, include_inactive):
    place = get_place(root, row["place_id"], include_deleted=True)
    if row["state"] == "pending":
        edge = edges.find_endpoint_relationship(root, row["source_node_uid"], row["target_node_uid"], "HAS_BRANCH_AT")
    else:
        edge = _graph_edge(root, row["relationship_uid"], "HAS_BRANCH_AT", row["company_id"])
    if edge:
        _check_edge(edge, "HAS_BRANCH_AT", row["company_id"], row["place_id"])
        if ((edge["source_node_uid"], edge["target_node_uid"]) != (row["source_node_uid"], row["target_node_uid"])
                or edge["relationship_uid"] != row["relationship_uid"]):
            raise ModuleError("Branch node identities differ from the original intent.", "directory_link_conflict")
    if row["state"] == "pending":
        raise ModuleError("Branch is pending. Inspect its IDs and resume the same organization/place pair.",
                          "directory_link_pending", details={k: row[k] for k in ("company_id", "place_id", "relationship_uid")})
    if not include_inactive and not edge["usable"]:
        raise ModuleError("Branch or endpoint is inactive.", "inactive_relationship")
    with _database(root) as db:
        channels = _channels(db, "branch", row["relationship_uid"])
    return {"relationship_uid": row["relationship_uid"], "organization_ref": _org_ref(row["company_id"]),
            "place": place, "label": row["label"], "working_hours": row["working_hours"],
            "channels": channels, "relationship": edge}


def get_branch(root, company_id, relationship_uid, *, include_inactive=False):
    _access("places")
    with _inspect_workspace(root):
        service.get_company(root, company_id, include_deleted=include_inactive)
        ensure_module_enabled(root, "places", require_receipt=True)
        with _database(root) as db:
            row = _local(db, company_id, relationship_uid)
        return _branch_view(root, row, include_inactive=include_inactive)


@protect
def link_branch(root, company_id, place_id, *, expected_legacy_address=None):
    """Reserve identity first. An identical explicit retry reconciles the two stores."""
    require_write()
    _access("places")
    company_id = service._identifier(company_id)
    place = get_place(root, place_id)
    source, target = _endpoints(root, _org_ref(company_id), place["entity_ref"], "HAS_BRANCH_AT")
    if target["entity_uid"] != place_id:
        raise ModuleError("Graph identity differs from the selected Place UUID.", "directory_link_conflict")
    if expected_legacy_address is not None:
        if not expected_legacy_address or service.get_company(root, company_id)["address"] != expected_legacy_address:
            raise ModuleError("The selected legacy address has changed.", "legacy_source_changed")
        if place["address"] != expected_legacy_address:
            raise ModuleError("The selected Place has a different address.", "legacy_target_conflict")
    with _database(root, write=True) as db:
        row = db.execute("SELECT * FROM organization_branches WHERE company_id=? AND place_id=?",
                         (company_id, place_id)).fetchone()
        if row is None:
            uid = uuid4().hex
            db.execute("INSERT INTO organization_branches(relationship_uid,company_id,place_id,source_node_uid,"
                       "target_node_uid,state) VALUES(?,?,?,?,?,'pending')",
                       (uid, company_id, place_id, source["node_uid"], target["node_uid"]))
            row = _local(db, company_id, uid)
    uid = row["relationship_uid"]
    if (row["source_node_uid"], row["target_node_uid"]) != (source["node_uid"], target["node_uid"]):
        raise ModuleError("Pending branch identity changed.", "directory_link_conflict")
    if row["state"] == "linked":
        return _branch_view(root, row, include_inactive=False)
    edge = edges.find_endpoint_relationship(root, source["node_uid"], target["node_uid"], "HAS_BRANCH_AT")
    if edge is None:
        edge = edges.create_relationship(root, source["node_uid"], target["node_uid"], "HAS_BRANCH_AT", reserved_uid=uid)
    if edge["relationship_uid"] != uid:
        raise ModuleError("The existing edge differs from the reserved branch UID.", "directory_link_conflict")
    _check_edge(edge, "HAS_BRANCH_AT", company_id, place_id)
    if not edge["usable"]:
        raise ModuleError("Pending branch edge is inactive. Inspect its retained state.", "inactive_relationship")
    with _database(root, write=True) as db:
        db.execute("UPDATE organization_branches SET state='linked' WHERE relationship_uid=? AND state='pending'", (uid,))
    return get_branch(root, company_id, uid)


def list_branches(root, company_id, *, city=None, include_inactive=False):
    _access("places")
    with _inspect_workspace(root):
        org = service.get_company(root, company_id, include_deleted=include_inactive)
        ensure_module_enabled(root, "places", require_receipt=True)
        with _database(root) as db:
            rows = [dict(row) for row in db.execute("SELECT * FROM organization_branches WHERE company_id=? "
                                                   "ORDER BY relationship_uid", (org["id"],))]
        items = []
        query = service._fold(service._text(city, "city")) if city is not None else None
        for row in rows:
            try:
                view = _branch_view(root, row, include_inactive=include_inactive)
            except ModuleError as exc:
                if not include_inactive and exc.code == "inactive_relationship":
                    continue
                raise
            if query is None or query in service._fold(view["place"]["city"] or ""):
                items.append(view)
        return {"items": items, "total": len(items), "truncated": False}


@protect
def update_branch(root, company_id, relationship_uid, **fields):
    require_write()
    _access("places")
    if not fields or fields.keys() - {"label", "working_hours"}:
        raise ModuleError("Supply label or working_hours.", "invalid_arguments")
    company_id = service._identifier(company_id)
    fields = {key: service._text(value, key) if value is not None else None for key, value in fields.items()}
    get_branch(root, company_id, relationship_uid)
    with _database(root, write=True) as db:
        db.execute("UPDATE organization_branches SET " + ", ".join(f"{key}=?" for key in fields)
                   + " WHERE relationship_uid=? AND company_id=?", (*fields.values(), relationship_uid, company_id))
    return get_branch(root, company_id, relationship_uid)


@protect
def set_channel(root, company_id, *, purpose, kind, value, relationship_uid=None, remove=False,
                confirm_legacy=False):
    require_write()
    require_module("companies")
    if relationship_uid is not None:
        _access("places")
        get_branch(root, company_id, relationship_uid)
    purpose = service._text(purpose, "purpose")
    value = service._text(value, "value")
    if kind not in ("email", "phone"):
        raise ModuleError("Channel kind must be email or phone.", "invalid_arguments")
    if kind == "email":
        service._email(value)
    company_id = service._identifier(company_id)
    with _database(root, write=True) as db:
        record = service._get(db, company_id)
        if confirm_legacy and value not in record[{"phone": "phones", "email": "emails"}[kind]]:
            raise ModuleError("The exact selected legacy channel is no longer present.", "legacy_source_changed")
        if relationship_uid is None:
            table, column, identity = "organization_channels", "company_id", company_id
        else:
            table, column, identity = "branch_channels", "relationship_uid", relationship_uid
        values = (identity, purpose, kind, value)
        if remove:
            db.execute(f"DELETE FROM {table} WHERE {column}=? AND purpose=? AND kind=? AND value=?", values)
        else:
            db.execute(f"INSERT INTO {table} VALUES (?,?,?,?) ON CONFLICT DO NOTHING", values)
    return (central_channels(root, company_id) if relationship_uid is None else get_branch(root, company_id, relationship_uid))


def complaint_recipient(items, central):
    if len(items) != 1:
        return {"outcome": "selection_required" if items else "no_matching_branch",
                "candidates": items, "total": len(items)}
    item = items[0]
    local = [channel for channel in item["channels"] if channel["purpose"] == "complaint"]
    return {"outcome": "local_channel" if local else "no_local_channel",
            "relationship_uid": item["relationship_uid"], "local_channels": local,
            "central_channels": [channel for channel in central if channel["purpose"] == "complaint"]}


def complaint(root, company_id, *, city=None, relationship_uid=None):
    _access("places")
    with _inspect_workspace(root):
        if relationship_uid is None:
            items = list_branches(root, company_id, city=city)["items"]
        else:
            if city is not None:
                raise ModuleError("Select a branch UID or a city filter.", "invalid_arguments")
            items = [get_branch(root, company_id, relationship_uid)]
        return complaint_recipient(items, central_channels(root, company_id)["central_channels"])


@protect
def employ(root, company_id, contact_ref):
    require_write()
    _access("contacts")
    source = _org_ref(company_id)
    _endpoints(root, source, contact_ref, "EMPLOYS")
    return Graph(root).relate(source, contact_ref, "EMPLOYS")


def employments(root, company_id, *, include_inactive=False, limit=50, offset=0):
    _access("contacts")
    _definition(root, "EMPLOYS")
    return Graph(root).relations(node=_org_ref(company_id), relation_type="EMPLOYS",
                                 include_inactive=include_inactive, limit=limit, offset=offset)


def directory_edge(root, company_id, relationship_uid, kind, *, include_inactive=False):
    if kind not in DIRECTORY_TYPES:
        raise ModuleError("Choose a directory relationship type.", "invalid_relationship_type")
    _access(DIRECTORY_TYPES[kind][1][0])
    with _inspect_workspace(root):
        _definition(root, kind)
        if kind == "HAS_BRANCH_AT":
            return get_branch(root, company_id, relationship_uid, include_inactive=include_inactive)["relationship"]
        service.get_company(root, company_id, include_deleted=include_inactive)
        edge = _graph_edge(root, relationship_uid, kind, company_id)
        _check_edge(edge, kind, service._identifier(company_id))
        if not include_inactive and not edge["usable"]:
            raise ModuleError("Employment or endpoint is inactive.", "inactive_relationship")
        return edge


@protect
def link_lifecycle(root, company_id, relationship_uid, *, kind, action):
    require_write()
    if action not in ("end", "restore"):
        raise ModuleError("Choose end or restore.", "invalid_arguments")
    edge = directory_edge(root, company_id, relationship_uid, kind, include_inactive=True)
    if any(edge[side]["status"] != "active" for side in ("source", "target")):
        raise ModuleError("Directory endpoints must be active.", "inactive_graph_node")
    if action == "end":
        return edges.delete_relationship(root, relationship_uid, _owner_checked=True)
    return edges.restore_relationship(root, relationship_uid, _owner_checked=True)


@protect
def confirm_legacy_detail(root, company_id, relationship_uid, *, field, expected_value):
    """Confirm one current source field for a selected branch. Preserve the original."""
    require_write()
    _access("places")
    with _inspect_workspace(root):
        branch = get_branch(root, company_id, relationship_uid)
        record = service.get_company(root, company_id)
        if field not in ("working_hours", "address"):
            raise ModuleError("Choose working_hours or address.", "invalid_arguments")
        if not expected_value or record[field] != expected_value:
            raise ModuleError("The exact legacy source no longer matches.", "legacy_source_changed")
        if field == "address":
            if branch["place"]["address"] != expected_value:
                raise ModuleError("The selected Place has a different address.", "legacy_target_conflict")
            return branch
        if branch["working_hours"] not in (None, expected_value):
            raise ModuleError("The selected branch already has different working hours.", "legacy_target_conflict")
        return update_branch(root, company_id, relationship_uid, working_hours=expected_value)
