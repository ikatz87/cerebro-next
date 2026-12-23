"""Metadata-only projection of an already approved Forge version for plan checks."""

from dataclasses import dataclass
from uuid import UUID

from cerebro.module_sdk import ModuleError
from cerebro.modules.forge import service as forge
from cerebro.modules.forge.values import ports


@dataclass(frozen=True)
class ToolPin:
    """The managed script reference alone cannot identify an approved Forge tool."""

    tool_id: str
    fingerprint: str


def _schema(specs):
    # File/Image carry content in Forge, while definitions carry references.
    # JSON has no declared shape. None of these is an implicit scalar adapter.
    kinds = {"Text": "string", "Boolean": "boolean", "Number": "number"}
    return {name: {"type": kinds[port["type"]], "required": port["required"]}
            for name, port in ports(specs).items()}


def describe_tool(details, version, pin):
    """Verify a trusted, current Forge details snapshot. Never return source or executor."""
    if type(details) is not dict or details.get("approved") is not True or type(pin) is not ToolPin:
        return None
    tool = {key: value for key, value in details.items() if key != "approved"}
    try:
        if (type(pin.tool_id) is not str or str(UUID(pin.tool_id)) != pin.tool_id
                or type(pin.fingerprint) is not str or pin.tool_id != tool["id"]
                or type(tool["name"]) is not str or type(tool["source"]) is not str
                or type(tool["executor"]) is not dict or type(tool["operations"]) is not list
                or type(tool["version"]) is not int or tool["version"] != version
                or pin.fingerprint != tool["fingerprint"] or tool["implementation"] != "Script"
                or type(tool["format"]) is not int or tool["format"] != 1):
            return None
        forge.validate_fingerprint(tool)
        operation, = tool["operations"]
        if operation["name"] != "run" or operation["role"] != "Node":
            return None
        return {
            **forge.tool_ref(tool),
            "inputs": _schema(operation["inputs"]),
            "outputs": _schema(operation["outputs"]),
        }
    except (KeyError, ValueError, TypeError, ModuleError, RecursionError):
        return None
