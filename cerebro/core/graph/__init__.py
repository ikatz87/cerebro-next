"""Workspace-local entity registry and module-independent synchronization."""

from .storage import ensure_graph, read_status

__all__ = ["ensure_graph", "read_status"]
