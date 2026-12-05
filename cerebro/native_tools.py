"""Local, provider-independent discovery and execution of native Cerebro tools."""

from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path

from cerebro.application.tasks import register_tasks
from cerebro.application.calendar import register_calendar
from cerebro.application.contacts import register_contacts
from cerebro.application.companies import register_companies
from cerebro.application.learning import register_learning
from cerebro.application.notes import register_notes
from cerebro.application.projects import register_projects
from cerebro.application.timeline import register_timeline
from cerebro.application.context import register_context
from cerebro.application.operations import (
    Effect, Operation, OperationRegistry, WorkspaceContext, execute, valid_identifier,
)

__all__ = ["Effect", "NativeToolEngine", "ToolDefinition", "ToolGroup", "ToolRegistry"]


@dataclass(frozen=True)
class ToolGroup:
    name: str
    description: str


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

    def __init__(self):
        super().__init__()
        self._groups: dict[str, ToolGroup] = {}

    def register_group(self, group: ToolGroup):
        if not isinstance(group.description, str) or not group.description.strip():
            raise ValueError("Tool groups require a description.")
        if not valid_identifier(group.name) or group.name in self._groups:
            raise ValueError("Tool groups require a unique lowercase identifier.")
        self._groups[group.name] = group

    def list_groups(self) -> tuple[ToolGroup, ...]:
        names = self._groups.keys() | {operation.group for operation in self.list()}
        return tuple(self._groups.get(name, ToolGroup(name, name)) for name in sorted(names))

    def get_tool(self, name) -> ToolDefinition | None:
        operation = self.get(name)
        return _definition(operation) if operation is not None else None

    def list_tools(self, *, group=None) -> tuple[ToolDefinition, ...]:
        return tuple(map(_definition, self.list(group=group)))


def _production_registry():
    registry = ToolRegistry()
    registry.register_group(ToolGroup("learning", "Manage knowledge, study activity, and learning progress."))
    registry.register_group(ToolGroup("projects", "Manage projects, records, context, and revisions."))
    registry.register_group(ToolGroup("notes", "Create, retrieve, search and update workspace notes."))
    registry.register_group(ToolGroup("contacts", "Manage people, contact groups and relationships."))
    registry.register_group(ToolGroup("companies", "Manage organizations, contact details and relationships."))
    registry.register_group(ToolGroup("tasks", "Manage tasks, completion, activity statistics and lifecycle."))
    registry.register_group(ToolGroup("calendar", "Read time and manage calendar events and date ranges."))
    registry.register_group(ToolGroup("timeline", "Organize chronological history with optional branches and historical events."))
    register_tasks(registry)
    register_calendar(registry)
    register_contacts(registry)
    register_companies(registry)
    register_learning(registry)
    register_notes(registry)
    register_projects(registry)
    register_timeline(registry)
    register_context(registry)
    return registry


class NativeToolEngine:
    """Dispatch structured calls inside one host-selected workspace."""

    def __init__(self, workspace: str | Path, *, allowed_effects=(), registry: ToolRegistry | None = None, allowed_modules=None,
                 authorization_first=False, expected_profile_id=None):
        self._context = WorkspaceContext(workspace, frozenset(allowed_effects),
                                         None if allowed_modules is None else frozenset(allowed_modules),
                                         authorization_first, expected_profile_id)
        self._registry = _production_registry() if registry is None else registry

    def list_groups(self) -> tuple[ToolGroup, ...]:
        return self._registry.list_groups()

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
