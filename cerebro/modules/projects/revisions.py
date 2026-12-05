"""History queries and content-only rollback for individual project records."""

from cerebro.mutation import protect
from cerebro.module_sdk import ModuleError

from . import records
from .records import PREVIEW_LENGTH, View
from .revision_storage import current_revision
from .service import _identifier
from .storage import transaction


HISTORY_LIMIT = 10


def _projection(view):
    view = View(view)
    short = "id, revision_number, operation, title, created_at, restored_from_revision_id"
    if view is View.SHORT:
        return short
    if view is View.STANDARD:
        return (f"{short}, record_type, substr(content, 1, {PREVIEW_LENGTH}) AS content_preview, "
                f"length(content) > {PREVIEW_LENGTH} AS content_truncated, "
                "source, changed_by, change_reason, record_deleted_at")
    return "*"


def _project_revision(row, parent, current, view):
    result = dict(row)
    result["is_current"] = row["id"] == current["current_revision_id"]
    if View(view) is View.STANDARD:
        result["content_truncated"] = bool(result["content_truncated"])
    if View(view) is View.FULL:
        result.update(project_id=parent["project_id"], record_created_by=parent["created_by"],
                      record_created_at=parent["created_at"])
    return result


@protect
def history(root, identifier, *, include_deleted=False, view=View.STANDARD, limit=HISTORY_LIMIT, offset=0):
    identifier = _identifier(identifier, "project record")
    records._validate_page(limit, offset)
    with transaction(root) as db:
        parent = records._get_record(db, identifier, include_deleted=include_deleted, view=View.SHORT)
        current = current_revision(db, identifier)
        if View(view) is View.FULL:
            parent.update(_original_metadata(db, identifier))
        rows = db.execute(
            f"SELECT {_projection(view)} FROM project_record_revisions WHERE record_id = ? "
            "ORDER BY revision_number DESC LIMIT ? OFFSET ?", (identifier, limit, offset),
        )
        items = [_project_revision(row, parent, current, view) for row in rows]
        return {"record_id": identifier, "project_id": parent["project_id"], **current,
                "total": current["current_revision_number"], "count": len(items),
                "limit": limit, "offset": offset, "items": items}


def _original_metadata(db, record_id):
    return db.execute("SELECT created_by, created_at FROM project_records WHERE id = ?", (record_id,)).fetchone()


def _find_revision(db, identifier, projection):
    row = db.execute(
        f"SELECT {projection} FROM project_record_revisions WHERE id = ?", (identifier,),
    ).fetchone()
    if row is None:
        raise ModuleError("Project record revision was not found in this workspace.", "revision_not_found")
    return row


@protect
def get_revision(root, identifier, *, include_deleted=False, view=View.FULL):
    identifier = _identifier(identifier, "project record revision")
    with transaction(root) as db:
        record_id = _find_revision(db, identifier, "record_id")["record_id"]
        parent = records._get_record(db, record_id, include_deleted=include_deleted, view=View.SHORT)
        current = current_revision(db, record_id)
        if View(view) is View.FULL:
            parent.update(_original_metadata(db, record_id))
        return _project_revision(_find_revision(db, identifier, _projection(view)), parent, current, view)


def _rollback_target(db, record_id, target_id):
    owner = _find_revision(db, target_id, "record_id")["record_id"]
    if owner != record_id:
        try:
            records._get_record(db, owner, view=View.SHORT)
        except ModuleError as exc:
            if exc.code not in {"record_deleted", "project_deleted"}:
                raise
            raise ModuleError("Project record revision was not found in this workspace.", "revision_not_found") from exc
        raise ModuleError("Target revision does not belong to this project record.", "revision_record_mismatch")
    return _find_revision(db, target_id, "revision_number, record_type, title, content, source")


def _target_identity(target_id, target):
    return {"target_revision_id": target_id, "target_revision_number": target["revision_number"]}


def _preview_value(value):
    if value is None:
        return None, False
    return value[:PREVIEW_LENGTH], len(value) > PREVIEW_LENGTH


@protect
def preview_rollback(root, identifier, *, to_revision, expected_revision=None, changed_by=None, change_reason=None):
    identifier = _identifier(identifier, "project record")
    target_id = _identifier(to_revision, "project record revision")
    records.validate_expected_revision(expected_revision)
    records.change_metadata(changed_by, change_reason)
    with transaction(root) as db:
        current = records._get_record(db, identifier)
        target = _rollback_target(db, identifier, target_id)
        changes = {}
        for field in records.EDITABLE_FIELDS:
            if current[field] != target[field]:
                before, before_truncated = _preview_value(current[field])
                after, after_truncated = _preview_value(target[field])
                changes[field] = {"current": before, "proposed": after,
                                  "current_truncated": before_truncated, "proposed_truncated": after_truncated}
        blocked_code = None
        if expected_revision is not None and expected_revision != current["current_revision_number"]:
            blocked_code = "revision_conflict"
        return {"record_id": identifier, "project_id": current["project_id"],
                "current_revision_id": current["current_revision_id"],
                "current_revision_number": current["current_revision_number"], **_target_identity(target_id, target),
                "changes": changes, "no_change": not changes, "can_execute": blocked_code is None,
                "blocked_code": blocked_code, "confirmation_required": True,
                "expected_revision_required": True, "change_reason_required": True}


def validate_rollback_arguments(expected_revision, change_reason):
    if expected_revision is None:
        raise ModuleError("Rollback execution requires --expected-revision.", "invalid_arguments")
    records.validate_expected_revision(expected_revision)
    if change_reason is None:
        raise ModuleError("Rollback execution requires --change-reason.", "invalid_arguments")
    records.change_metadata(None, change_reason)


@protect
def rollback(root, identifier, *, to_revision, expected_revision, changed_by=None, change_reason):
    identifier = _identifier(identifier, "project record")
    target_id = _identifier(to_revision, "project record revision")
    validate_rollback_arguments(expected_revision, change_reason)
    metadata = records.change_metadata(changed_by, change_reason)
    with transaction(root, write=True) as db:
        current = records._get_record(db, identifier)
        records.check_expected_revision(current, expected_revision)
        target = _rollback_target(db, identifier, target_id)
        changes = {field: target[field] for field in records.EDITABLE_FIELDS}
        restored = records._apply_content(db, current, changes, "rollback",
                                          restored_from_revision_id=target_id, **metadata)
        return {"record_id": identifier, "previous_revision_id": current["current_revision_id"],
                "previous_revision_number": current["current_revision_number"], **_target_identity(target_id, target),
                "current_revision_id": restored["current_revision_id"],
                "current_revision_number": restored["current_revision_number"],
                "no_change": restored["current_revision_id"] == current["current_revision_id"], "record": restored}
