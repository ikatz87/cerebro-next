"""Operation registration, argument validation, authorization and execution."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
import json
from pathlib import Path
import re
from types import MappingProxyType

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
                    and (self.max_length is None or len(value) <= self.max_length))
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

    def __post_init__(self):
        object.__setattr__(self, "parameters", MappingProxyType(dict(self.parameters)))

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


def _domain_result(exc, effect):
    if exc.code == "graph_sync_pending" and effect is Effect.WRITE:
        # Only the committed Notes record is public, never arbitrary exception details.
        try:
            note = _json_data((exc.details or {}).get("note"))
        except (AttributeError, TypeError, ValueError, RecursionError):
            note = None
        return _error("committed_pending_sync", exc.code, "The note committed. Graph synchronization is pending.",
                      data=note)
    if exc.code in _DOMAIN_REJECTIONS:
        stage = "validation" if exc.code in _VALIDATION_CODES else "execution"
        return _error("rejected", exc.code, _DOMAIN_REJECTIONS[exc.code], stage=stage)
    if exc.code in {"notes_database_error", "unsafe_path"}:
        return _failure(effect, exc.code)
    return _failure(effect)


def execute(context: WorkspaceContext, operation: Operation, arguments):
    """Validate and authorize before accessing workspace state."""
    if problem := operation.validate(arguments):
        return _error("rejected", "invalid_arguments", problem, stage="validation")
    if operation.effect not in context.allowed_effects:
        return _error("rejected", "not_authorized", "This operation effect is not authorized.", stage="authorization")
    try:
        root = resolve_workspace(context.root)
    except ModuleError as exc:
        if exc.code == "unsafe_path":
            return _error("rejected", "unsafe_path", "The configured workspace cannot be accessed.")
        return _domain_result(exc, Effect.READ)
    try:
        fields = {name: operation.parameters[name].normalize(value) for name, value in arguments.items()}
        return {"status": "ok", "data": _json_data(operation.handler(root, **fields))}
    except ModuleError as exc:
        return _domain_result(exc, operation.effect)
    except Exception:
        return _failure(operation.effect)
