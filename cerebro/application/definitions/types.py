"""Strict, immutable port types shared by definitions and operation contracts."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
import math
import re
from types import MappingProxyType

IDENTIFIER = re.compile(r"[a-z][a-z0-9_]{0,63}")
QUALIFIED_ID = re.compile(r"[a-z][a-z0-9_]{0,63}(?:\.[a-z][a-z0-9_]{0,63}){1,3}")
_OPAQUE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}")
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_SCALARS = {"null", "string", "boolean", "integer", "number", "date", "record", "artifact", "file", "image"}


@dataclass(frozen=True)
class ValueType:
    kind: str
    nullable: bool = False
    items: "ValueType | None" = None
    fields: Mapping[str, "Port"] = field(default_factory=dict)

    def __post_init__(self):
        if self.kind not in _SCALARS | {"array", "object"} or type(self.nullable) is not bool:
            raise ValueError("Invalid value type.")
        if (self.kind == "array") != isinstance(self.items, ValueType):
            raise ValueError("Arrays require an item type.")
        if self.kind != "array" and self.items is not None:
            raise ValueError("Only arrays can declare items.")
        if self.kind != "object" and self.fields:
            raise ValueError("Only objects can declare fields.")
        object.__setattr__(self, "fields", freeze_ports(self.fields))

    @classmethod
    def from_schema(cls, spec):
        return cls(spec["type"], spec.get("nullable", False),
                   cls.from_schema(spec["items"]) if "items" in spec else None,
                   ports_from_schema(spec.get("fields", {})))

    def accepts(self, value):
        if value is None:
            return self.nullable or self.kind == "null"
        match self.kind:
            case "string":
                return type(value) is str
            case "boolean":
                return type(value) is bool
            case "integer":
                return type(value) is int
            case "number":
                return (type(value) is int or type(value) is float and math.isfinite(value)
                        or type(value) is Decimal and value.is_finite())
            case "date":
                if type(value) is not str or not _DATE.fullmatch(value):
                    return False
                try:
                    date.fromisoformat(value)
                except ValueError:
                    return False
                return True
            case "record":
                return (type(value) is dict and value.keys() == {"module_id", "record_id"}
                        and _matches(QUALIFIED_ID, value["module_id"]) and _matches(_OPAQUE_ID, value["record_id"]))
            case "artifact" | "file" | "image":
                return (type(value) is dict and value.keys() == {"artifact_id", "kind"}
                        and _matches(_OPAQUE_ID, value["artifact_id"])
                        and type(value["kind"]) is str and value["kind"] in {"artifact", "file", "image"}
                        and (self.kind == "artifact" or value["kind"] == self.kind))
            case "array":
                return type(value) is list and all(self.items.accepts(item) for item in value)
            case "object":
                return (type(value) is dict and value.keys() <= self.fields.keys()
                        and all(name in value or not port.required for name, port in self.fields.items())
                        and all(self.fields[name].value_type.accepts(item) for name, item in value.items()))
            case _:
                return False

    def can_flow_to(self, target):
        if self.kind == "null":
            return target.kind == "null" or target.nullable
        if self.nullable and not target.nullable:
            return False
        if (self.kind, target.kind) in {("integer", "number"), ("file", "artifact"), ("image", "artifact")}:
            return True
        if self.kind != target.kind:
            return False
        if self.kind == "array":
            return self.items.can_flow_to(target.items)
        if self.kind == "object":
            return ports_flow(self.fields, target.fields)
        return True


@dataclass(frozen=True)
class Port:
    value_type: ValueType
    required: bool = True

    def __post_init__(self):
        if not isinstance(self.value_type, ValueType) or type(self.required) is not bool:
            raise ValueError("Invalid port.")


def _matches(pattern, value):
    return type(value) is str and pattern.fullmatch(value) is not None


def freeze_ports(ports):
    if len(ports) > 64 or any(not _matches(IDENTIFIER, name) or not isinstance(port, Port)
                              for name, port in ports.items()):
        raise ValueError("Invalid port map.")
    return MappingProxyType(dict(ports))


def ports_from_schema(spec):
    return {name: Port(ValueType.from_schema(port), port.get("required", True)) for name, port in spec.items()}


def ports_flow(sources, targets):
    return (
        sources.keys() <= targets.keys()
        and all(not port.required or name in sources and sources[name].required for name, port in targets.items())
        and all(port.value_type.can_flow_to(targets[name].value_type) for name, port in sources.items())
    )
