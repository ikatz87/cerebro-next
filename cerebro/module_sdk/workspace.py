"""Registered workspace boundary shared by module-owned storage operations."""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from cerebro.core.profiles import _read_registration, _workspace_directory


@contextmanager
def workspace(root: Path) -> Iterator[Path]:
    """Lock and validate a registered workspace; yield its canonical private path.

    Modules must additionally validate and pin their own files/directories without
    following links. This boundary does not grant access outside the workspace.
    """
    with _workspace_directory(root, write=True) as (canonical, directory_fd):
        _read_registration(directory_fd, canonical)
        yield canonical


@contextmanager
def _inspect_workspace(root: Path) -> Iterator[Path]:
    """Hold a coherent workspace read without opening the recovery catalog."""
    with _workspace_directory(root) as (canonical, directory_fd):
        _read_registration(directory_fd, canonical)
        yield canonical
