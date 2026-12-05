"""Registered workspace boundary shared by module-owned storage operations."""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from cerebro.core.profiles import _read_registration, _workspace_directory
from cerebro.mutation import mutation_scope


@contextmanager
def workspace(root: Path) -> Iterator[Path]:
    """Lock and validate a registered workspace; yield its canonical private path.

    Modules must additionally validate and pin their own files/directories without
    following links. This boundary does not grant access outside the workspace.
    """
    with mutation_scope(root), _workspace_directory(root) as (canonical, directory_fd):
        _read_registration(directory_fd, canonical)
        yield canonical
