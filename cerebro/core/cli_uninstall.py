"""Remove only the running, manifest-backed user CLI installation."""

from contextlib import contextmanager
from dataclasses import dataclass
import json
import os
from pathlib import Path
import shlex
import shutil
import stat
import sys
from typing import Iterator


class CliUninstallError(Exception):
    """The installation could not be identified or safely removed."""


@dataclass(frozen=True)
class CliUninstallPlan:
    prefix: Path
    launcher: Path
    prefix_identity: tuple[int, int]
    launcher_identity: tuple[int, int]
    manifest_identity: tuple[int, int]

    def actions(self) -> tuple[str, ...]:
        return (
            f"Recursively remove CLI application: {self.prefix}",
            f"Remove CLI launcher: {self.launcher}",
            "Preserve workspace .cerebro directories, contacts, PATH, and shell configuration",
        )


def _absolute(value: str) -> Path:
    path = Path(value)
    if not path.is_absolute() or path == Path("/") or ".." in path.parts or any(c in value for c in "\n\r\x00"):
        raise CliUninstallError(f"Unsafe installation path: {value!r}")
    if str(path) != value:
        raise CliUninstallError(f"Non-canonical installation path: {value!r}")
    return path


def _identity(info: os.stat_result) -> tuple[int, int]:
    return info.st_dev, info.st_ino


def _check_directory(info: os.stat_result, path: Path) -> None:
    sticky_root = info.st_uid == 0 and info.st_mode & stat.S_ISVTX
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid not in (0, os.getuid())
            or info.st_mode & 0o022 and not sticky_root):
        raise CliUninstallError(f"Unsafe directory ownership or permissions: {path}")


@contextmanager
def _directory(path: Path) -> Iterator[int]:
    """Keep a verified directory descriptor; never follow ancestor symlinks."""
    fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        _check_directory(os.fstat(fd), Path("/"))
        current = Path("/")
        for part in path.parts[1:]:
            current /= part
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
            _check_directory(os.fstat(fd), current)
        yield fd
    finally:
        os.close(fd)


def _read_file(parent_fd: int, name: str, *, maximum: int = 16384) -> tuple[str, tuple[int, int]]:
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent_fd)
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_mode & 0o022 or info.st_nlink != 1 or info.st_size > maximum):
            raise CliUninstallError(f"Unsafe installation file: {name}")
        content = os.read(fd, maximum + 1)
        if len(content) > maximum:
            raise CliUninstallError(f"Installation file is too large: {name}")
        return content.decode("utf-8"), _identity(info)
    finally:
        os.close(fd)


def _launcher_content(prefix: Path) -> str:
    return (
        "#!/bin/sh\n# Cerebro user CLI launcher v1\n"
        "unset CEREBRO_SKILLS_DIR\n"
        f"export CEREBRO_HOME={shlex.quote(str(prefix))}\n"
        f"exec {shlex.quote(str(prefix / 'bin/python'))} -I -m cerebro \"$@\"\n"
    )


def _runtime_prefix() -> Path:
    prefix = _absolute(sys.prefix)
    if sys.prefix == sys.base_prefix:
        raise CliUninstallError("Run uninstall from a bundle-installed Cerebro virtual environment.")
    module = prefix / f"lib/python{sys.version_info.major}.{sys.version_info.minor}/site-packages/cerebro/core/cli_uninstall.py"
    if Path(__file__) != module:
        raise CliUninstallError("Source checkouts and non-bundle installations cannot uninstall the user CLI.")
    executable = _absolute(sys.executable)
    if executable.parent != prefix / "bin":
        raise CliUninstallError("The running interpreter does not belong to this installation.")
    return prefix


def _walk_error(error: OSError) -> None:
    raise error


def _build_plan() -> CliUninstallPlan:
    if sys.platform != "linux" or not shutil.rmtree.avoids_symlink_attacks:
        raise CliUninstallError("Safe user CLI removal requires Linux fd-based directory removal.")
    if os.getuid() != os.geteuid() or os.geteuid() == 0:
        raise CliUninstallError("Run the CLI uninstaller as an ordinary user, without sudo.")
    prefix = _runtime_prefix()
    with _directory(prefix) as prefix_fd:
        prefix_info = os.fstat(prefix_fd)
        if prefix_info.st_uid != os.getuid() or prefix_info.st_mode & 0o022:
            raise CliUninstallError("The application directory must be owned by you and not writable by other users.")
        _read_file(prefix_fd, "pyvenv.cfg")
        content, manifest_id = _read_file(prefix_fd, "cerebro-install.json")
        manifest = json.loads(content)
        if (not isinstance(manifest, dict) or manifest.get("application") != "cerebro-engine"
                or type(manifest.get("layout")) is not int or manifest["layout"] != 1
                or manifest.get("prefix") != str(prefix) or not isinstance(manifest.get("launcher"), str)):
            raise CliUninstallError("The installation manifest does not describe the running Cerebro CLI.")
        launcher = _absolute(manifest["launcher"])
        if launcher.name != "cerebro" or launcher == prefix or prefix in launcher.parents:
            raise CliUninstallError("The manifest must name an external cerebro launcher.")
        # Refuse profiles created inside the application tree instead of deleting their data.
        for root, directories, files in os.walk(prefix, followlinks=False, onerror=_walk_error):
            for name in directories:
                child = Path(root) / name
                info = child.lstat()
                if not stat.S_ISLNK(info.st_mode) and info.st_dev != prefix_info.st_dev:
                    raise CliUninstallError(f"Mounted directories inside the application cannot be removed: {child}")
            if ".cerebro" in directories or ".cerebro" in files:
                raise CliUninstallError(f"Workspace data exists inside the application; move it out first: {root}/.cerebro")
        with _directory(launcher.parent) as launcher_parent:
            content, launcher_id = _read_file(launcher_parent, launcher.name)
            if content != _launcher_content(prefix):
                raise CliUninstallError("The launcher is modified or belongs to another installation.")
        return CliUninstallPlan(prefix, launcher, _identity(prefix_info), launcher_id, manifest_id)


def build_plan() -> CliUninstallPlan:
    """Validate the installed runtime and both targets without changing files."""
    try:
        return _build_plan()
    except (OSError, ValueError, UnicodeError) as exc:
        raise CliUninstallError(f"Cannot safely identify the CLI installation: {exc}") from exc


def execute_plan(plan: CliUninstallPlan) -> None:
    """Revalidate after confirmation, anchor removal to verified parent descriptors."""
    try:
        if build_plan() != plan:
            raise CliUninstallError("The installation changed after the removal plan was displayed.")
        with _directory(plan.prefix.parent) as prefix_parent, _directory(plan.launcher.parent) as launcher_parent:
            prefix_info = os.stat(plan.prefix.name, dir_fd=prefix_parent, follow_symlinks=False)
            content, launcher_id = _read_file(launcher_parent, plan.launcher.name)
            if (_identity(prefix_info) != plan.prefix_identity or not stat.S_ISDIR(prefix_info.st_mode)
                    or launcher_id != plan.launcher_identity or content != _launcher_content(plan.prefix)):
                raise CliUninstallError("An installation target changed before removal.")
            shutil.rmtree(plan.prefix.name, dir_fd=prefix_parent)
            # Keep the launcher until the complete application tree has been removed.
            content, launcher_id = _read_file(launcher_parent, plan.launcher.name)
            if launcher_id != plan.launcher_identity or content != _launcher_content(plan.prefix):
                raise CliUninstallError("Application removed, but the launcher changed; it was preserved.")
            os.unlink(plan.launcher.name, dir_fd=launcher_parent)
    except OSError as exc:
        raise CliUninstallError(f"Removal stopped; some application files may already be removed: {exc}") from exc


def build_workspace_plan(root: Path) -> CliUninstallPlan:
    """Restrict application removal to the current installation or registered workspace."""
    from .profiles import require_registration

    canonical = root.absolute()
    if canonical == Path('/') or canonical.resolve() != canonical:
        raise CliUninstallError('Use a canonical application directory or registered workspace.')
    plan = build_plan()
    if plan.prefix != canonical:
        if canonical not in plan.prefix.parents:
            raise CliUninstallError('The running Cerebro installation is outside the current workspace.')
        require_registration(canonical)
    return plan


def execute_workspace_plan(root: Path, plan: CliUninstallPlan) -> None:
    """Revalidate workspace boundaries immediately before removal."""
    if build_workspace_plan(root) != plan:
        raise CliUninstallError('The workspace installation changed after confirmation.')
    execute_plan(plan)
