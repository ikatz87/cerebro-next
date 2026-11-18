"""Workspace-local Graph infrastructure; no module adapters or retrieval yet."""

from .storage import ensure_graph, read_status

__all__ = ["ensure_graph", "read_status"]
