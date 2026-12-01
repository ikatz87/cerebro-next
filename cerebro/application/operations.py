"""Operation registration, argument validation, authorization and execution."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
import json
from pathlib import Path
import re
from types import MappingProxyType
from uuid import UUID

from cerebro.core.profiles import resolve_workspace
from cerebro.module_sdk import ModuleError


class Effect(StrEnum):
    READ = "read"
    WRITE = "write"


@dataclass(frozen=True)
class WorkspaceContext:
    """Trusted host configuration shared by operations in one workspace."""

    root: Path | str
    allowed_effects: frozenset[Effect] = frozenset()

    def __post_init__(self):
        if isinstance(self.root, str) and not self.root.strip():
            raise ValueError("Select an explicit workspace path.")
        effects = frozenset(self.allowed_effects)
        if any(not isinstance(effect, Effect) for effect in effects):
            raise ValueError("Workspace grants must be Effect values.")
        object.__setattr__(self, "root", Path(self.root).absolute())
        object.__setattr__(self, "allowed_effects", effects)


@dataclass(frozen=True)
class Parameter:
    type: str
    description: str
    nullable: bool = False
    min_length: int | None = None
    max_length: int | None = None
    minimum: int | None = None
    maximum: int | None = None
    items: "Parameter | None" = None
    max_items: int | None = None
    choices: tuple[str, ...] = ()

    def __post_init__(self):
        if self.type not in ("string", "integer", "boolean", "array"):
            raise ValueError("Unsupported parameter type.")

    def schema(self):
        schema = {"type": [self.type, "null"] if self.nullable else self.type, "description": self.description}
        for key, value in (
            ("minLength", self.min_length), ("maxLength", self.max_length), ("minimum", self.minimum),
            ("maximum", self.maximum), ("maxItems", self.max_items),
        ):
            if value is not None:
                schema[key] = value
        if self.items is not None:
            schema["items"] = self.items.schema()
        if self.choices:
            schema["enum"] = [*self.choices, None] if self.nullable else list(self.choices)
        return schema

    def accepts(self, value):
        if value is None:
            return self.nullable
        if self.type == "integer" and type(value) is float and value.is_integer():
            value = int(value)
        if type(value) is not {"string": str, "integer": int, "boolean": bool, "array": list}[self.type]:
            return False
        if self.type == "string":
            return ((self.min_length is None or len(value) >= self.min_length)
                    and (self.max_length is None or len(value) <= self.max_length)
                    and (not self.choices or value in self.choices))
        if self.type == "integer":
            return ((self.minimum is None or value >= self.minimum)
                    and (self.maximum is None or value <= self.maximum))
        if self.type == "array":
            return ((self.max_items is None or len(value) <= self.max_items)
                    and (self.items is None or all(self.items.accepts(item) for item in value)))
        return True

    def normalize(self, value):
        if self.type == "integer" and type(value) is float:
            return int(value)
        if self.type == "array" and self.items is not None and value is not None:
            return [self.items.normalize(item) for item in value]
        return value


@dataclass(frozen=True)
class Operation:
    name: str
    description: str
    group: str
    effect: Effect
    handler: Callable[..., dict]
    parameters: Mapping[str, Parameter] = field(default_factory=dict)
    required: tuple[str, ...] = ()
    min_properties: int = 0
    required_effects: frozenset[Effect] = frozenset()

    def __post_init__(self):
        object.__setattr__(self, "parameters", MappingProxyType(dict(self.parameters)))
        object.__setattr__(self, "required_effects", frozenset(self.required_effects))
        if any(not isinstance(effect, Effect) for effect in self.required_effects):
            raise ValueError("Required effects must be Effect values.")

    def schema(self):
        return {
            "type": "object", "additionalProperties": False,
            "properties": {name: parameter.schema() for name, parameter in self.parameters.items()},
            "required": list(self.required), "minProperties": self.min_properties,
        }

    def validate(self, arguments):
        if type(arguments) is not dict:
            return "Arguments must be an object."
        if arguments.keys() - self.parameters.keys():
            return "Unexpected arguments were supplied."
        if missing := set(self.required) - arguments.keys():
            return f"Required argument is missing: {min(missing)}."
        if len(arguments) < self.min_properties:
            return "Additional arguments are required."
        for name, value in arguments.items():
            if not self.parameters[name].accepts(value):
                return f"Argument does not match its schema: {name}."
        return None


_IDENTIFIER = re.compile(r"[a-z][a-z0-9_]{0,63}")


def valid_identifier(name):
    return isinstance(name, str) and _IDENTIFIER.fullmatch(name) is not None


class OperationRegistry:
    """Register trusted Python operations and discover them in name order."""

    def __init__(self):
        self._operations: dict[str, Operation] = {}

    def register(self, operation: Operation):
        if not valid_identifier(operation.name) or not valid_identifier(operation.group):
            raise ValueError("Operation names and groups must be lowercase identifiers.")
        if operation.name in self._operations:
            raise ValueError(f"Duplicate operation: {operation.name}")
        if not isinstance(operation.effect, Effect) or not callable(operation.handler):
            raise ValueError("Operations require an effect and a callable handler.")
        if not set(operation.required) <= operation.parameters.keys():
            raise ValueError("Required arguments must have parameter definitions.")
        self._operations[operation.name] = operation

    def get(self, name):
        return self._operations.get(name) if type(name) is str else None

    def list(self, *, group=None):
        return tuple(operation for _, operation in sorted(self._operations.items())
                     if group is None or operation.group == group)


# Translate only known domain codes. Exception text and details may contain local paths.
_DOMAIN_REJECTIONS = {
    "invalid_arguments": "One or more arguments violate Notes rules.",
    "invalid_uuid": "A valid Note UUIDv4 is required.",
    "invalid_pagination": "Pagination is outside the supported range.",
    "note_not_found": "The note was not found in this workspace.",
    "note_deleted": "The note is in Trash.",
    "module_not_installed": "Notes is not installed in this workspace.",
    "module_disabled": "The module is disabled in this workspace.",
    "workspace_not_registered": "The workspace is not registered.",
    "workspace_busy": "The workspace is busy.",
    "unsupported_identity": "The workspace requires an ordinary user.",
    "unsafe_permissions": "Workspace permissions are unsafe.",
    "invalid_profile": "Workspace registration is invalid.",
    "profile_mismatch": "Workspace registration does not match.",
    "notes_profile_mismatch": "Notes storage belongs to a different workspace or owner.",
    "notes_schema_unsupported": "Notes storage requires a newer version.",
    "invalid_notes_schema": "Notes storage has an incompatible schema.",
    "invalid_module": "Notes module configuration is invalid.",
    "invalid_skills_path": "The installed module has an unsafe skills directory.",
    "unsafe_module": "Notes module storage is unsafe.",
    "unsafe_database": "Notes database storage is unsafe.",
    "modified_module": "A managed Notes module file was modified.",
}
_VALIDATION_CODES = {"invalid_arguments", "invalid_uuid", "invalid_pagination"}


# Expected pre-commit rejections from the public Learning and Projects services.
# Publish codes with fixed messages. Domain exception text can include local data.
_VALIDATION_BY_GROUP = {
    "learning": frozenset("""
        invalid_concept_id invalid_area_id invalid_parent_id invalid_session_id invalid_evidence_id
        invalid_concept invalid_area invalid_session invalid_evidence_title invalid_evidence_type
        invalid_evidence_field invalid_search_query invalid_source_kind invalid_source_ref
        invalid_request_id invalid_activity_at invalid_occurred_at invalid_duration_minutes
        invalid_actor_kind invalid_actor_ref invalid_progress_reason invalid_progress_status
        invalid_content_revision invalid_verifier empty_search
    """.split()),
    "projects": frozenset({"invalid_url", "invalid_path"}),
    "contacts": frozenset({"invalid_contact", "invalid_relation", "invalid_group"}),
    "companies": frozenset({"invalid_email", "invalid_url", "invalid_entity_reference", "invalid_relationship_type"}),
}
_REJECTIONS_BY_GROUP = {
    "learning": frozenset("""
        concept_not_found area_not_found parent_not_found session_not_found evidence_not_found
        concept_deleted area_deleted parent_deleted session_deleted evidence_deleted
        name_conflict area_changed concept_changed content_revision_conflict idempotency_conflict
        already_active area_cycle area_hierarchy_limit area_has_active_children area_has_active_concepts
        invalid_area_hierarchy inconsistent_progress learning_upgrade_required learning_profile_mismatch
        invalid_learning_schema confirmation_required
    """.split()),
    "projects": frozenset("""
        project_not_found project_deleted project_changed record_not_found record_deleted record_not_deleted
        record_changed revision_not_found revision_record_mismatch revision_conflict confirmation_required
        projects_profile_mismatch projects_schema_unsupported projects_schema_upgrade_required invalid_projects_schema
    """.split()),
}
_REJECTIONS_BY_GROUP.update({
    "timeline": frozenset("""
        timeline_entity_not_found timeline_entity_deleted timeline_entity_changed timeline_has_children
        timeline_cycle timeline_ownership_mismatch timeline_traversal_limit invalid_timeline_hierarchy
        timeline_output_budget timeline_profile_mismatch timeline_schema_unsupported invalid_timeline_schema
    """.split()),
    "contacts_context": frozenset("""
        invalid_entity_reference graph_entity_not_found graph_module_unavailable graph_sync_required
        graph_node_inactive inactive_graph_node module_unavailable relationship_type_not_found
        invalid_relationship_type relationship_deleted inactive_relationship
        contact_not_found contact_deleted invalid_context_target
    """.split()),
    "contacts": frozenset("request_conflict contact_not_found contact_deleted duplicate_contact contact_changed already_deleted "
                          "already_active group_not_found group_already_exists group_changed confirmation_required".split()),
    "companies": frozenset("company_not_found company_deleted company_changed companies_profile_mismatch "
                           "companies_schema_unsupported invalid_companies_schema graph_entity_not_found graph_node_inactive "
                           "graph_sync_required graph_module_unavailable graph_resolution_unsupported "
                           "graph_node_not_found relationship_type_not_found relationship_deleted".split()),
})
_REJECTIONS_BY_GROUP["contacts"] |= _REJECTIONS_BY_GROUP.pop("contacts_context")
_VALIDATION_BY_GROUP["timeline"] = frozenset({"invalid_timeline_date"})
for _group, _entity in (("tasks", "task"), ("calendar", "event")):
    _VALIDATION_BY_GROUP[_group] = frozenset({
        "invalid_timestamp", "invalid_time_range", "invalid_timezone", "invalid_date", "invalid_stats_period",
    })
    _REJECTIONS_BY_GROUP[_group] = frozenset({
        f"{_entity}_not_found", f"{_entity}_deleted", f"{_entity}_changed", "task_finished",
        f"{_group}_profile_mismatch", f"{_group}_schema_unsupported", f"invalid_{_group}_schema",
    })
_STORAGE_ERRORS = {"notes_database_error", "timeline_database_error", "learning_database_error", "projects_database_error", "unsafe_path"}


def _committed_entity(exc, group):
    if group == "contacts":
        details = exc.details or {}
        identifier = details.get("id")
        if details.get("committed") is True and type(identifier) is int and 0 < identifier <= 9223372036854775807:
            return {"id": identifier, "entity_ref": f"contacts:contact:{identifier}"}
        return None
    if group == "learning":
        identifier = getattr(exc, "concept_id", None)
    else:
        details = exc.details
        identifier = details.get("id") if isinstance(details, dict) and details.get("committed") is True else None
    if isinstance(identifier, str):
        try:
            parsed = UUID(identifier)
        except ValueError:
            return None
        if parsed.version == 4 and str(parsed) == identifier:
            entity_type = {
                "learning": "concept", "projects": "project", "companies": "company",
                "notes": "note", "tasks": "task", "calendar": "event",
            }[group]
            return {"id": identifier, "entity_ref": f"{group}:{entity_type}:{identifier}"}
    return None


def _error(status, code, message, *, stage="execution", data=None):
    result = {"status": status, "error": {"code": code, "message": message, "stage": stage}}
    if data is not None:
        result["data"] = data
    return result


def _failure(effect, code="internal_error"):
    if effect is Effect.WRITE:
        return _error("commit_unknown", code, "The write outcome is unknown. Verify workspace state before retrying.")
    return _error("internal_error", code, "The operation could not complete.")


def _json_data(data):
    return json.loads(json.dumps(data, allow_nan=False))


def _domain_result(exc, effect, group):
    if group == "contacts" and exc.code in {"context_incomplete", "context_uncertain"}:
        return _error("incomplete" if exc.code == "context_incomplete" else "commit_unknown", exc.code,
                      "Contextual operation did not complete. Inspect state and explicitly retry the identical request.",
                      data=_json_data((exc.details or {}).get("result")))
    if exc.code == "graph_sync_pending" and group == "timeline":
        details = exc.details or {}
        entity = details.get("entity")
        return _error("committed_pending_sync", exc.code,
                      "The Timeline mutation committed. Run graph sync; do not recreate the entity.",
                      data=_json_data(entity) if isinstance(entity, dict) else None)
    if exc.code == "graph_sync_pending" and effect is Effect.WRITE:
        if group in {"contacts", "companies", "learning", "projects", "tasks", "calendar"}:
            return _error(
                "committed_pending_sync", exc.code, "The write committed. Graph synchronization is pending.",
                data=_committed_entity(exc, group),
            )
        # Only the committed Notes record is public, never arbitrary exception details.
        try:
            note = _json_data((exc.details or {}).get("note"))
        except (AttributeError, TypeError, ValueError, RecursionError):
            note = None
        identity = _committed_entity(exc, "notes")
        if identity is not None and isinstance(note, dict) and note.get("id") == identity["id"]:
            note = {**note, "entity_ref": identity["entity_ref"]}
        return _error("committed_pending_sync", exc.code, "The note committed. Graph synchronization is pending.",
                      data=note)
    if exc.code in _DOMAIN_REJECTIONS:
        stage = "validation" if exc.code in _VALIDATION_CODES else "execution"
        message = _DOMAIN_REJECTIONS[exc.code]
        if group != "notes":
            message = {
                "invalid_arguments": "One or more arguments violate domain rules.",
                "invalid_uuid": "A valid entity UUID is required.",
                "module_not_installed": "The module is not installed in this workspace.",
                "invalid_module": "Module configuration is invalid.",
                "unsafe_module": "Module storage is unsafe.",
                "unsafe_database": "Database storage is unsafe.",
                "modified_module": "A managed module file was modified.",
            }.get(exc.code, message)
        return _error("rejected", exc.code, message, stage=stage)
    if exc.code in _VALIDATION_BY_GROUP.get(group, ()):
        return _error("rejected", exc.code, "One or more arguments violate domain rules.", stage="validation")
    if exc.code in _REJECTIONS_BY_GROUP.get(group, ()):
        message = f"{exc.code.replace('_', ' ').capitalize()}."
        return _error("rejected", exc.code, message)
    if exc.code in _STORAGE_ERRORS:
        return _failure(effect, exc.code)
    return _failure(effect)


def execute(context: WorkspaceContext, operation: Operation, arguments):
    """Validate and authorize before accessing workspace state."""
    if problem := operation.validate(arguments):
        return _error("rejected", "invalid_arguments", problem, stage="validation")
    if not ({operation.effect} | operation.required_effects) <= context.allowed_effects:
        return _error("rejected", "not_authorized", "This operation effect is not authorized.", stage="authorization")
    try:
        root = resolve_workspace(context.root)
    except ModuleError as exc:
        if exc.code == "unsafe_path":
            return _error("rejected", "unsafe_path", "The configured workspace cannot be accessed.")
        return _domain_result(exc, Effect.READ, operation.group)
    try:
        fields = {name: operation.parameters[name].normalize(value) for name, value in arguments.items()}
        return {"status": "ok", "data": _json_data(operation.handler(root, **fields))}
    except ModuleError as exc:
        return _domain_result(exc, operation.effect, operation.group)
    except Exception:
        return _failure(operation.effect)
