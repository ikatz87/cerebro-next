"""Native project and structured memory operations backed by Projects services."""

from cerebro.module_sdk import ModuleError
from cerebro.modules.projects import records, retrieval, revisions, service
from cerebro.modules.projects.fields import ProjectStatus, ProjectType, RecordType

from .references import entity_references
from .operations import Effect, Operation, OperationRegistry, Parameter


def _text(description, limit=None, *, nullable=False):
    return Parameter("string", description, nullable=nullable, min_length=1, max_length=limit)


def _choice(description, values, *, nullable=False):
    return Parameter("string", description, nullable=nullable, choices=tuple(str(value) for value in values))


_PROJECT_ID = _text("Exact project UUID returned by creation or search.", 36)
_RECORD_ID = _text("Exact project record UUID.", 36)
_REVISION_ID = _text("Exact revision UUID returned by record history.", 36)
_LIMIT = Parameter("integer", "Maximum results to return.", minimum=1, maximum=records.MAX_LIMIT)
_OFFSET = Parameter("integer", "Number of results to skip.", minimum=0, maximum=records.MAX_OFFSET)
_INCLUDE_DELETED = Parameter("boolean", "Include entries in Trash.")
_VIEW = _choice("Result detail. Standard includes a content preview.", records.View)
_SORT = _choice("Timestamp to sort newest first.", records.DateField)
_TYPES = Parameter("array", "Restrict results to these record types.",
                   items=_choice("Record type.", RecordType), max_items=len(RecordType))

_PROJECT_FIELDS = {
    "name": _text("Project name. Names can be shared by several projects.", 200),
    "status": _choice("Project work status.", ProjectStatus),
    "project_type": _choice("Project classification. Null clears it.", ProjectType, nullable=True),
    "description": _text("Project description. Null clears it.", 4096, nullable=True),
    "goal": _text("Project goal. Null clears it.", 4096, nullable=True),
    "notes": _text("Project-level notes. Null clears them.", 4096, nullable=True),
    "repository_url": _text("HTTP or HTTPS repository URL. Null clears it.", 2048, nullable=True),
    "local_path": _text("Literal project path reference. Null clears it.", 4095, nullable=True),
    "documentation_path": _text("Literal documentation path reference. Null clears it.", 4095, nullable=True),
}
_RECORD_FIELDS = {
    "record_type": _choice("Kind of structured project memory.", RecordType),
    "title": _text("Record title.", 200),
    "content": _text("Record text. Stored verbatim as data.", 65536),
    "source": _text("Source reference. Null clears it.", 4096, nullable=True),
}
_CHANGE_REASON = _text("Declared reason for the change.", 4096)
_CHANGE_FIELDS = {
    "expected_revision": Parameter("integer", "Current revision number required for a guarded change.", minimum=1),
    "changed_by": _text("Declared change author.", 200),
    "change_reason": _CHANGE_REASON,
}
_CONFIRMED = Parameter("boolean", "Set true after the user confirms this change.")
_LIFECYCLE = {
    "action": _choice("Move to recoverable Trash or restore.", ("trash", "restore")),
    "confirmed": _CONFIRMED,
}
_RECORD_FILTERS = {
    "types": _TYPES,
    "query": _text("Literal text in title, content, or source.", 4096),
    "from_date": _text("Inclusive start date or ISO UTC timestamp.", 32),
    "to_date": _text("Inclusive end date or ISO UTC timestamp.", 32),
    "date_field": _choice("Timestamp used by the date filter.", records.DateField),
    "limit": _LIMIT,
    "sort": _SORT,
    "view": _VIEW,
}


def _identified(key, handler):
    """Adapt an exact UUID argument to an existing service's positional identifier."""
    def call(root, **fields):
        identifier = fields.pop(key)
        return handler(root, identifier, **fields)

    return call


def _project_search(root, *, query=None, trash=False, limit=20):
    entries = service.list_projects(root, name=query, trash=trash, limit=limit)
    fields = ("id", "name", "status", "project_type", "updated_at", "deleted_at")
    return {"items": [{field: entry[field] for field in fields} for entry in entries],
            "count": len(entries), "limit": limit}


def _project_overview(root, project_id, *, detail="summary"):
    handler = retrieval.summary if detail == "summary" else retrieval.stats
    return handler(root, project_id)


def _require_confirmation(confirmed):
    if not confirmed:
        raise ModuleError("Explicit confirmation is required for this change.", "confirmation_required")


def _project_lifecycle(root, project_id, *, action, confirmed=False, expected_updated_at=None):
    if action == "restore":
        if confirmed or expected_updated_at is not None:
            raise ModuleError("Trash confirmation and timestamp apply only to moving a project to Trash.",
                              "invalid_arguments")
        return service.restore_project(root, project_id)
    _require_confirmation(confirmed)
    if expected_updated_at is None:
        raise ModuleError("Supply the project's reviewed updated_at value.", "invalid_arguments")
    return service.delete_project(root, project_id, expected_updated_at=expected_updated_at)


def _record_search(root, project_id, *, types=(), visibility="active", limit=retrieval.RECENT_LIMIT, offset=0,
                   sort=records.DateField.UPDATED, view=records.View.STANDARD, **filters):
    items = records.list_records(root, project_id=project_id, types=",".join(types) or None,
                                 include_deleted=visibility == "all", trash=visibility == "trash",
                                 limit=limit, offset=offset, sort=sort, view=view, **filters)
    return {"items": items, "count": len(items), "limit": limit, "offset": offset}


def _project_context(root, project_id, *, types=(), **filters):
    return retrieval.context(root, project_id, types=",".join(types) or None, **filters)


def _record_lifecycle(root, record_id, *, action, confirmed=False, expected_revision=None, **change):
    if action == "restore":
        if confirmed:
            raise ModuleError("Trash confirmation applies only to moving a record to Trash.", "invalid_arguments")
        return records.restore_record(root, record_id, expected_revision=expected_revision, **change)
    _require_confirmation(confirmed)
    if expected_revision is None:
        raise ModuleError("Supply the record's reviewed revision number.", "invalid_arguments")
    return records.delete_record(root, record_id, expected_revision=expected_revision, **change)


def _rollback(root, record_id, *, confirmed, **change):
    _require_confirmation(confirmed)
    return revisions.rollback(root, record_id, **change)


def register_projects(registry: OperationRegistry):
    def register(name, description, effect, handler, parameters, required=(), *, min_properties=0):
        if name in {"create", "get", "search", "update", "lifecycle"}:
            handler = entity_references(handler, "projects", "project")
        elif name in {"overview", "context"}:
            handler = entity_references(handler, "projects", "project", paths=(("project",),))
        registry.register(Operation(f"cerebro_projects_{name}", description, "projects", effect,
                                    handler, parameters, required, min_properties=min_properties))

    project = {"project_id": _PROJECT_ID}
    record = {"record_id": _RECORD_ID}
    project_required = ("project_id",)
    record_required = ("record_id",)
    register("create", "Create a project and return its UUID.", Effect.WRITE,
             service.create_project, _PROJECT_FIELDS, ("name",))
    register("get", "Read one project by exact UUID.", Effect.READ, _identified("project_id", service.get_project),
             {**project, "include_deleted": _INCLUDE_DELETED}, project_required)
    register("search", "Find projects by name or list projects when the query is omitted.", Effect.READ,
             _project_search, {"query": _text("Case-insensitive project name substring.", 200),
                               "trash": Parameter("boolean", "Search only Trash."), "limit": _LIMIT})
    register("update", "Set or clear fields on one active project.", Effect.WRITE,
             _identified("project_id", service.update_project), {**project, **_PROJECT_FIELDS}, project_required,
             min_properties=2)
    register("lifecycle", "Move a confirmed project to Trash or restore its original UUID.", Effect.WRITE,
             _project_lifecycle, {**project, **_LIFECYCLE,
                                  "expected_updated_at": _text("Reviewed updated_at value for Trash.", 32)},
             (*project_required, "action"))
    register("overview", "Get a project's summary or detailed record statistics.", Effect.READ,
             _project_overview, {**project, "detail": _choice("Defaults to summary.", ("summary", "statistics"))},
             project_required)
    register("context", "Get project metadata and a bounded set of matching active records.", Effect.READ,
             _project_context, {**project, **_RECORD_FILTERS,
                                "max_chars": Parameter("integer", "Character budget for record text.",
                                                       minimum=1, maximum=retrieval.MAX_CHARS)}, project_required)

    register("record_create", "Store one typed record under an active project.", Effect.WRITE, records.create_record,
             {**project, **_RECORD_FIELDS, "created_by": _text("Declared original author.", 200),
              "change_reason": _CHANGE_REASON}, (*project_required, "record_type", "title", "content"))
    register("record_get", "Read a record and its current revision by exact UUID.", Effect.READ,
             _identified("record_id", records.get_record), {**record, "include_deleted": _INCLUDE_DELETED},
             record_required)
    register("record_search", "Find project records, or omit the query to list recent records.", Effect.READ,
             _record_search, {**project, **_RECORD_FILTERS, "offset": _OFFSET,
                              "visibility": _choice("Search active records, Trash, or both.",
                                                    ("active", "trash", "all"))}, project_required)
    register("record_update", "Edit supplied record fields and retain the previous revision.", Effect.WRITE,
             _identified("record_id", records.update_record), {**record, **_RECORD_FIELDS, **_CHANGE_FIELDS},
             record_required, min_properties=2)
    register("record_lifecycle", "Move a confirmed record to Trash or restore its original UUID.", Effect.WRITE,
             _record_lifecycle, {**record, **_LIFECYCLE, **_CHANGE_FIELDS}, (*record_required, "action"))
    register("record_history", "List historical snapshots of a record, newest revision first.", Effect.READ,
             _identified("record_id", revisions.history),
             {**record, "include_deleted": _INCLUDE_DELETED, "view": _VIEW, "limit": _LIMIT, "offset": _OFFSET},
             record_required)
    register("record_revision_get", "Read one immutable revision by exact UUID.", Effect.READ,
             _identified("revision_id", revisions.get_revision),
             {"revision_id": _REVISION_ID, "include_deleted": _INCLUDE_DELETED, "view": _VIEW}, ("revision_id",))
    rollback_fields = {**record, "to_revision": _REVISION_ID, **_CHANGE_FIELDS}
    register("record_rollback_preview", "Inspect the changes proposed by copying an earlier revision.", Effect.READ,
             _identified("record_id", revisions.preview_rollback), rollback_fields, (*record_required, "to_revision"))
    register("record_rollback", "Copy earlier content into a new revision after confirmation.", Effect.WRITE,
             _rollback, {**rollback_fields, "confirmed": _CONFIRMED},
             (*record_required, "to_revision", "expected_revision", "change_reason", "confirmed"))
