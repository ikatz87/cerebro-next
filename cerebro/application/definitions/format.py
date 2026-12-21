"""Bounded JSON parsing and locally resolved Draft 2020-12 schemas."""

from decimal import Decimal, InvalidOperation
from functools import cache
from importlib.resources import files
import json

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

MAX_BYTES = 65_536
MAX_DEPTH = 32
MAX_NODES = 4096
MAX_MEMBERS = 128
MAX_STRING_LENGTH = 4096
MAX_NUMBER_LENGTH = 64
_SCHEMA_PREFIX = "urn:cerebro:definitions:1.0:"
_KINDS = ("module", "node", "workflow")


class DefinitionError(ValueError):
    """Stable failure code and location containing no document values."""

    def __init__(self, code, location="$"):
        self.code = code
        self.location = location
        super().__init__(f"{code} at {location}")


def _check_nesting(payload):
    depth = 0
    quoted = escaped = False
    for index, byte in enumerate(payload):
        if quoted:
            if escaped:
                escaped = False
            elif byte == 92:
                escaped = True
            elif byte == 34:
                quoted = False
        elif byte == 34:
            quoted = True
        elif byte in (91, 123):
            depth += 1
            if depth > MAX_DEPTH:
                raise DefinitionError("limit_exceeded", f"byte[{index}]")
        elif byte in (93, 125):
            depth -= 1
            if depth < 0:
                raise DefinitionError("invalid_json", f"byte[{index}]")


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise DefinitionError("duplicate_key")
        result[key] = value
    return result


def _number(token, convert):
    if len(token) > MAX_NUMBER_LENGTH:
        raise DefinitionError("limit_exceeded")
    try:
        result = convert(token)
    except InvalidOperation:
        raise DefinitionError("invalid_number") from None
    if isinstance(result, Decimal) and abs(result.as_tuple().exponent) > 324:
        raise DefinitionError("invalid_number")
    return result


def _constant(_token):
    raise DefinitionError("invalid_number")


def _check_string(value, location):
    if len(value) > MAX_STRING_LENGTH:
        raise DefinitionError("limit_exceeded", location)
    if any(0xD800 <= ord(character) <= 0xDFFF for character in value):
        raise DefinitionError("invalid_unicode", location)


def _check_complexity(document):
    pending = [(document, "$")]
    count = 0
    while pending:
        value, location = pending.pop()
        count += 1
        if count > MAX_NODES:
            raise DefinitionError("limit_exceeded", location)
        if type(value) is dict:
            if len(value) > MAX_MEMBERS:
                raise DefinitionError("limit_exceeded", location)
            for index, (key, child) in enumerate(value.items()):
                child_location = f"{location}.member[{index}]"
                _check_string(key, child_location)
                pending.append((child, child_location))
        elif type(value) is list:
            if len(value) > MAX_MEMBERS:
                raise DefinitionError("limit_exceeded", location)
            pending.extend((child, f"{location}[{index}]") for index, child in enumerate(value))
        elif type(value) is str:
            _check_string(value, location)


@cache
def _validators():
    directory = files(__package__).joinpath("schemas")
    schemas = {name: json.loads(directory.joinpath(f"{name}.json").read_text(encoding="utf-8"))
               for name in ("base", *_KINDS)}
    registry = Registry().with_resources(
        (_SCHEMA_PREFIX + name, Resource.from_contents(schema)) for name, schema in schemas.items()
    )
    return {kind: Draft202012Validator(schemas[kind], registry=registry) for kind in _KINDS}


def _safe_location(document, path):
    location = "$"
    for segment in path:
        if type(segment) is int:
            location += f"[{segment}]"
        else:
            location += f".member[{list(document).index(segment)}]"
        document = document[segment]
    return location


def load_definition(payload: bytes):
    """Parse one explicit definition. JSON paths report object member ordinals."""
    if type(payload) is not bytes:
        raise DefinitionError("invalid_payload")
    if len(payload) > MAX_BYTES:
        raise DefinitionError("limit_exceeded")
    _check_nesting(payload)
    try:
        document = json.loads(payload.decode("utf-8"), object_pairs_hook=_object, parse_constant=_constant,
                              parse_int=lambda token: _number(token, int),
                              parse_float=lambda token: _number(token, Decimal))
    except UnicodeDecodeError as exc:
        raise DefinitionError("invalid_unicode", f"byte[{exc.start}]") from None
    except json.JSONDecodeError as exc:
        raise DefinitionError("invalid_json", f"line[{exc.lineno}].column[{exc.colno}]") from None
    _check_complexity(document)
    if type(document) is not dict or "schema_version" not in document:
        raise DefinitionError("invalid_structure")
    if document["schema_version"] != "1.0":
        raise DefinitionError("unsupported_schema_version", "$.schema_version")
    kind = document.get("kind")
    if kind not in _KINDS:
        raise DefinitionError("invalid_kind", "$.kind")
    error = next(_validators()[kind].iter_errors(document), None)
    if error is not None:
        raise DefinitionError("invalid_structure", _safe_location(document, error.absolute_path))
    return document
