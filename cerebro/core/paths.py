"""Resolve the Hermes skills directory without modifying files."""

import os
from pathlib import Path
import stat

from .profiles import ProfileError, require_registration


def _validate_skills_path(path: Path) -> Path:
    """Reject relative paths, links, and unsafe existing directories."""
    if (not path.is_absolute() or '..' in path.parts or path == Path('/')
            or any(char in str(path) for char in '\x00\n\r')):
        raise ProfileError('Skills directory must be an absolute, non-root path without traversal.', 'invalid_skills_path')
    if path.resolve() != path:
        raise ProfileError('Skills directory must not contain symbolic links.', 'invalid_skills_path')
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


def _get_skills_dir(root: Path | None = None) -> Path:
    """Select an explicit path, the active profile, then a standard Hermes directory."""
    override = os.environ.get('HERMES_SKILLS_DIR')
    if override is not None:
        if not override.strip():
            raise ProfileError('HERMES_SKILLS_DIR must not be empty.', 'invalid_skills_path')
        return validate_skills_path(Path(override).expanduser())
    current = Path.cwd() if root is None else Path(root).absolute()
    if current.resolve() != current:
        raise ProfileError('Use a canonical profile directory without symbolic links.', 'unsafe_path')
    for candidate in (current, *current.parents):
        if (candidate / '.cerebro').exists() or (candidate / '.cerebro').is_symlink():
            require_registration(candidate)
            return validate_skills_path(candidate / 'skills')
        if candidate.parent.name == 'profiles':
            return validate_skills_path(candidate / 'skills')
    default = Path.home() / '.hermes' / 'skills'
    system_home = Path('/opt/data/hermes')
    if not default.parent.exists() and system_home.is_dir():
        default = system_home / 'skills'
    return validate_skills_path(default)


def get_skills_dir(root: Path | None = None) -> Path:
    """Report invalid profiles, environment settings, and user paths as domain errors."""
    try:
        return _get_skills_dir(root)
    except (OSError, ValueError, RuntimeError) as exc:
        raise ProfileError('Cannot safely resolve the skills directory.', 'invalid_skills_path') from exc
