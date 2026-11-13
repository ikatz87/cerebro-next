"""Resolve the Hermes skills directory without modifying files."""

import os
from pathlib import Path
import stat

from .profiles import ProfileError, require_registration, resolve_workspace


def _validate_skills_path(path: Path) -> Path:
    """Reject relative paths, links, and unsafe existing directories."""
    if (not path.is_absolute() or '..' in path.parts or path == Path('/')
            or any(char in str(path) for char in '\x00\n\r')):
        raise ProfileError('Skills directory must be an absolute, non-root path without traversal.', 'invalid_skills_path')
    # Check ancestors before descending, without resolving a link into another profile.
    for candidate in reversed((path, *path.parents)):
        try:
            info = candidate.lstat()
        except FileNotFoundError:
            continue
        if not stat.S_ISDIR(info.st_mode):
            raise ProfileError('Skills path components must be directories without symbolic links.', 'invalid_skills_path')
    for candidate in (path, *path.parents):
        try:
            info = candidate.lstat()
        except FileNotFoundError:
            continue
        if not stat.S_ISDIR(info.st_mode):
            raise ProfileError('Skills path components must be directories.', 'invalid_skills_path')
        # The nearest existing directory must belong to the user or root.
        if (info.st_uid not in (os.getuid(), 0) or info.st_mode & 0o022):
            raise ProfileError('Skills directory must have safe ownership and permissions.', 'invalid_skills_path')
        break
    return path


def validate_skills_path(path: Path) -> Path:
    """Convert path access and resolution failures into a stable domain error."""
    try:
        return _validate_skills_path(path)
    except (OSError, ValueError, RuntimeError) as exc:
        raise ProfileError('Cannot safely resolve the skills directory.', 'invalid_skills_path') from exc


def workspace_skills_path(root: Path, path: Path) -> Path:
    """Validate containment before inspecting any configured skill directory."""
    workspace = resolve_workspace(root)
    # Compare lexical paths first: never inspect a path outside this workspace.
    if (not path.is_absolute() or ".." in path.parts or path == workspace
            or not path.is_relative_to(workspace)):
        raise ProfileError("Skills directory must be inside the current registered workspace.", "invalid_skills_path")
    if any(char in str(path) for char in "\x00\n\r"):
        raise ProfileError("Skills directory contains an invalid character.", "invalid_skills_path")
    validate_skills_path(path)
    for candidate in (path, *path.parents):
        if candidate == workspace:
            break
        if (candidate / ".cerebro").exists() or (candidate / ".cerebro").is_symlink():
            raise ProfileError("Skills directory must not enter another registered workspace.", "invalid_skills_path")
    return path


def _get_skills_dir(root: Path | None = None, *, require_registered: bool = True) -> Path:
    """Select skills only within the current explicitly registered workspace."""
    current = resolve_workspace(root)
    if require_registered:
        require_registration(current)
    override = os.environ.get('HERMES_SKILLS_DIR')
    if override is not None:
        if not override.strip():
            raise ProfileError('HERMES_SKILLS_DIR must not be empty.', 'invalid_skills_path')
        return workspace_skills_path(current, Path(override).expanduser())
    return workspace_skills_path(current, current / 'skills')


def get_skills_dir(root: Path | None = None, *, require_registered: bool = True) -> Path:
    """Report invalid profiles, environment settings, and user paths as domain errors."""
    try:
        return _get_skills_dir(root, require_registered=require_registered)
    except (OSError, ValueError, RuntimeError) as exc:
        raise ProfileError('Cannot safely resolve the skills directory.', 'invalid_skills_path') from exc
