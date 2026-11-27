"""Local, provider-independent discovery and execution of native Cerebro tools."""

from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path

from cerebro.application.notes import register_notes
from cerebro.application.operations import Effect, Operation, OperationRegistry, WorkspaceContext, execute

__all__ = ["Effect", "NativeToolEngine", "ToolDefinition", "ToolRegistry"]


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    description: str
    group: str
    effect: Effect
    input_schema: dict

    def as_function_tool(self):
        """Return a standard function-calling envelope with an independent schema."""
        return {"type": "function", "function": {
            "name": self.name, "description": self.description, "parameters": deepcopy(self.input_schema),
        }}


def _definition(operation):
    return ToolDefinition(operation.name, operation.description, operation.group, operation.effect, operation.schema())


class ToolRegistry(OperationRegistry):
    """Register trusted Python handlers and publish their tool definitions."""

    def get_tool(self, name) -> ToolDefinition | None:
        operation = self.get(name)
        return _definition(operation) if operation is not None else None

    def list_tools(self, *, group=None) -> tuple[ToolDefinition, ...]:
        return tuple(map(_definition, self.list(group=group)))


class NativeToolEngine:
    """Dispatch structured calls inside one host-selected workspace."""

    def __init__(self, workspace: str | Path, *, allowed_effects=()):
        self._context = WorkspaceContext(workspace, frozenset(allowed_effects))
        self._registry = ToolRegistry()
        register_notes(self._registry)

    def list_tools(self, *, group=None) -> tuple[ToolDefinition, ...]:
        return self._registry.list_tools(group=group)

    def get_tool(self, name) -> ToolDefinition | None:
        return self._registry.get_tool(name)

    def execute(self, name, arguments) -> dict:
        operation: Operation | None = self._registry.get(name)
        if operation is None:
            return {"status": "rejected", "error": {
                "code": "unknown_tool", "message": "The tool is not registered.", "stage": "lookup",
            }}
        return execute(self._context, operation, arguments)
