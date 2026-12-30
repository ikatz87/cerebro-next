"""Authoritative Timeline operations, with transactional hierarchy and Graph outbox."""

from contextlib import contextmanager
from uuid import uuid4

from cerebro.core.access import require_module, require_write
from cerebro.mutation import protect
from cerebro.module_sdk.workspace import _inspect_workspace
from cerebro.module_sdk import Graph, ModuleError

from . import validation as v
from .storage import database, graph_available


def record(row, *, full=False):
    fields = ("id", "kind", "title", "timeline_id", "parent_id", "branch_id", "status", "occurred_at",
              "started_at", "ended_at", "created_at", "updated_at", "deleted_at")
    result = {key: row[key] for key in fields if row[key] is not None}
    result["deleted_at"] = row["deleted_at"]
    result["entity_ref"] = f"timeline:{row['kind']}:{row['id']}"
    if full:
        result["description"] = row["description"]
    return result


def current(db, entity_id, kind=None, *, include_deleted=False):
    v.identifier(entity_id)
    row = db.execute("SELECT * FROM entities WHERE id=?", (entity_id,)).fetchone()
    if row is None or (kind is not None and row["kind"] != kind):
        v.invalid("Timeline entity was not found.", "timeline_entity_not_found")
    if row["deleted_at"] is not None and not include_deleted:
        v.invalid("Timeline entity is in Trash.", "timeline_entity_deleted")
    return dict(row)


def get_entity(root, entity_id, *, include_deleted=False, kind=None):
    require_module("timeline")
    v.boolean(include_deleted)
    with database(root) as db:
        row = current(db, entity_id, kind, include_deleted=include_deleted)
        result = record(row, full=True)
        if row["kind"] != "timeline":
            owner, parents = lineage(db, row, include_deleted=include_deleted)
            result["parent_path"] = breadcrumb(owner["title"], parents)
        return result


@contextmanager
def write(root, identifier):
    with _inspect_workspace(root) as canonical:
        result = {}
        with database(canonical, write=True) as db:
            yield db, result
        try:
            if not graph_available(canonical):
                raise ModuleError("Recover the existing Graph storage before synchronization.", "graph_not_initialized")
            Graph(canonical).sync("timeline")
        except Exception as exc:
            raise ModuleError(
                "The Timeline mutation committed. Run graph sync and reread the entity. Do not replay the write.",
                "graph_sync_pending", details={"id": identifier, "committed": True, "entity": result},
            ) from exc


def breadcrumb(title, parents):
    """Bound display context to the Timeline and the nearest two parent branches."""
    parts = [title]
    if len(parents) > 2:
        parts.append("…")
    parts.extend(parent["title"] for parent in parents[-2:])
    return " / ".join(part if len(part) <= 64 else part[:63] + "…" for part in parts)


def lineage(db, fields, *, include_deleted=False):
    owner = current(db, fields["timeline_id"], "timeline", include_deleted=include_deleted)
    parent_id = fields["parent_id"] if fields["kind"] == "branch" else fields["branch_id"]
    seen = {fields["id"]} if fields["kind"] == "branch" else set()
    parents = []
    while parent_id is not None:
        if parent_id in seen:
            v.invalid("Branch hierarchy must be acyclic.", "timeline_cycle")
        seen.add(parent_id)
        if len(seen) > v.TRAVERSAL_LIMIT:
            v.invalid("Hierarchy exceeds the safe traversal budget.", "timeline_traversal_limit")
        parent = current(db, parent_id, "branch", include_deleted=include_deleted)
        if parent["timeline_id"] != fields["timeline_id"]:
            v.invalid("Branch must belong to the same Timeline.", "timeline_ownership_mismatch")
        parents.append({"title": parent["title"]})
        parent_id = parent["parent_id"]
    parents.reverse()
    return owner, parents


def validate_ownership(db, fields):
    kind = fields["kind"]
    if kind == "timeline":
        if fields["started_at"] and fields["ended_at"] and (fields["started_at"][:10] > fields["ended_at"][:10]
                or (len(fields["started_at"]) > 10 and len(fields["ended_at"]) > 10
                    and fields["started_at"] > fields["ended_at"])):
            v.invalid("Timeline end precedes its start.", "invalid_timeline_date")
        return
    lineage(db, fields)


@protect
def create(root, *, kind, title, description=None, timeline_id=None, parent_id=None, branch_id=None,
           status="active", started_at=None, ended_at=None, occurred_at=None):
    if kind not in v.KINDS:
        v.invalid("Unsupported Timeline entity kind.")
    if status not in v.STATUSES:
        v.invalid("Unsupported Timeline status.")
    if kind == "timeline":
        if any(value is not None for value in (timeline_id, parent_id, branch_id, occurred_at)):
            v.invalid("A Timeline forbids timeline_id, parent_id, branch_id and occurred_at.",
                      field=next(key for key, value in {"timeline_id": timeline_id, "parent_id": parent_id, "branch_id": branch_id, "occurred_at": occurred_at}.items() if value is not None))
    else:
        v.identifier(timeline_id, field="timeline_id")
        if started_at is not None or ended_at is not None or status != "active":
            v.invalid("Only a Timeline has a lifecycle status and start/end dates.",
                      field="started_at" if started_at is not None else "ended_at" if ended_at is not None else "status")
        if kind == "branch" and (branch_id is not None or occurred_at is not None):
            v.invalid("A Branch forbids branch_id and occurred_at; use parent_id for its parent Branch.",
                      field="branch_id" if branch_id is not None else "occurred_at")
        if kind == "event" and (parent_id is not None or occurred_at is None):
            v.invalid("An Event requires historical occurred_at and forbids parent_id; use branch_id for its Branch.",
                      field="parent_id" if parent_id is not None else "occurred_at")
    for field, value in (("parent_id", parent_id), ("branch_id", branch_id)):
        if value is not None:
            v.identifier(value, field=field)
    identifier = str(uuid4())
    stamp = v.timestamp()
    fields = dict(id=identifier, kind=kind, title=v.text(title), description=v.text(description, 10000, nullable=True),
                  timeline_id=timeline_id, parent_id=parent_id, branch_id=branch_id,
                  status=status if kind == "timeline" else None, started_at=v.historical(started_at, field="started_at"),
                  ended_at=v.historical(ended_at, field="ended_at"), occurred_at=v.historical(occurred_at, field="occurred_at"),
                  created_at=stamp, updated_at=stamp, deleted_at=None)
    with write(root, identifier) as (db, result):
        validate_ownership(db, fields)
        db.execute(f"INSERT INTO entities ({', '.join(fields)}) VALUES ({', '.join('?' for _ in fields)})",
                   tuple(fields.values()))
        result.update(record(fields))
    return result


def require_update_access():
    require_module("timeline")
    require_write()


@protect
def update(root, entity_id, *, expected_updated_at=None, **changes):
    require_update_access()
    v.identifier(entity_id)
    if not changes:
        v.invalid("Supply at least one change.")
    with write(root, entity_id) as (db, result):
        old = current(db, entity_id)
        allowed = {"title", "description"} | {
            "timeline": {"status", "started_at", "ended_at"}, "branch": {"parent_id"},
            "event": {"branch_id", "occurred_at"},
        }[old["kind"]]
        if not changes.keys() <= allowed:
            v.invalid("Unsupported fields for this entity kind.")
        moving = any(key in changes and changes[key] != old[key] for key in ("branch_id", "parent_id"))
        if moving and expected_updated_at is None:
            v.invalid("A placement change requires the current updated_at from get.",
                      "timeline_entity_changed", field="expected_updated_at")
        if expected_updated_at is not None and old["updated_at"] != expected_updated_at:
            v.invalid("Entity changed. Reread it and review the correction.", "timeline_entity_changed",
                      field="expected_updated_at")
        if moving:
            validate_ownership(db, old)
        for key, value in changes.items():
            if key in {"title", "description"}:
                changes[key] = v.text(value, 200 if key == "title" else 10000, nullable=key == "description")
            elif key in {"started_at", "ended_at", "occurred_at"}:
                changes[key] = v.historical(value, field=key)
                if key == "occurred_at" and value is None:
                    v.invalid("An Event requires occurred_at.")
            elif key == "status" and value not in v.STATUSES:
                v.invalid("Unsupported Timeline status.")
        new = {**old, **changes, "updated_at": v.timestamp(old["updated_at"])}
        validate_ownership(db, new)
        db.execute(f"UPDATE entities SET {', '.join(key + '=?' for key in changes)}, updated_at=? WHERE id=?",
                   (*changes.values(), new["updated_at"], entity_id))
        result.update(record(new))
    return result


@protect
def lifecycle(root, entity_id, *, action, expected_updated_at=None):
    v.identifier(entity_id)
    if action not in ("delete", "restore"):
        v.invalid("Use delete or restore.")
    with write(root, entity_id) as (db, result):
        old = current(db, entity_id, include_deleted=True)
        deleting = action == "delete"
        if deleting and old["deleted_at"] is None:
            if expected_updated_at is None or expected_updated_at != old["updated_at"]:
                v.invalid("Review the current entity before deleting.", "timeline_entity_changed", field="expected_updated_at")
            if db.execute("SELECT 1 FROM entities WHERE deleted_at IS NULL AND "
                          "(timeline_id=? OR parent_id=? OR branch_id=?) LIMIT 1",
                          (entity_id, entity_id, entity_id)).fetchone():
                v.invalid("Delete or move active children and events first. No cascade is performed.",
                          "timeline_has_children")
        if not deleting:
            validate_ownership(db, old)
        if deleting != (old["deleted_at"] is not None):
            stamp = v.timestamp(old["updated_at"])
            old.update(updated_at=stamp, deleted_at=stamp if deleting else None)
            db.execute("UPDATE entities SET updated_at=?, deleted_at=? WHERE id=?",
                       (old["updated_at"], old["deleted_at"], entity_id))
        result.update(record(old))
    return result
