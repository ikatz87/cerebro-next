"""Remove only the running, manifest-backed user CLI installation."""

from contextlib import contextmanager
from dataclasses import dataclass
import fcntl
import json
import os
from pathlib import Path
import shlex
import shutil
import stat
import sys
from typing import Iterator
from uuid import uuid4


class CliUninstallError(Exception):
    """The installation could not be identified or safely removed."""


@dataclass(frozen=True)
class CliUninstallPlan:
    prefix: Path
    launcher: Path
    prefix_identity: tuple[int, int]
    launcher_identity: tuple[int, int]
    manifest_identity: tuple[int, int]
    path_updates: tuple[tuple[str, str], ...] = ()

    def actions(self) -> tuple[str, ...]:
        return (
            f"Recursively remove CLI application: {self.prefix}",
            f"Remove CLI launcher: {self.launcher}",
            "Preserve workspace .cerebro directories, contacts, and unrelated shell configuration",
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
        f"exec {shlex.quote(str(prefix / 'bin/python'))} -I -B -m cerebro \"$@\"\n"
    )


def _valid_launcher(content: str, prefix: Path) -> bool:
    expected = _launcher_content(prefix)
    return content in (expected, expected.replace(" -I -B -m", " -I -m"))


def _verify_entries(prefix: Path, prefix_fd: int, entries: dict) -> None:
    """Traverse only receipt-listed directories; never enter unknown data trees."""
    if not isinstance(entries, dict) or not entries:
        raise CliUninstallError("Invalid Engine file inventory.")
    children: dict[str, set[str]] = {"": {"cerebro-install.json"}}
    for name, kind in entries.items():
        if not isinstance(name, str):
            raise CliUninstallError("Unsafe Engine inventory entry.")
        path = Path(name)
        if (path.is_absolute() or ".." in path.parts
                or str(path) != name or not isinstance(kind, str) or kind not in {"file", "directory", "link"}
                or ".cerebro" in path.parts):
            raise CliUninstallError("Unsafe Engine inventory entry.")
        parent = str(path.parent) if path.parent != Path(".") else ""
        if parent and entries.get(parent) != "directory":
            raise CliUninstallError("Incomplete Engine directory inventory.")
        children.setdefault(parent, set()).add(path.name)
        if kind == "directory":
            children.setdefault(name, set())
    device = os.fstat(prefix_fd).st_dev

    def check(directory_fd: int, relative: str) -> None:
        if set(os.listdir(directory_fd)) != children[relative]:
            raise CliUninstallError("Unrecognized or missing Engine files; unknown directories were not entered.")
        for name in children[relative]:
            if not relative and name == "cerebro-install.json":
                continue
            key = f"{relative}/{name}" if relative else name
            info = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
            expected = entries[key]
            actual = "link" if stat.S_ISLNK(info.st_mode) else "directory" if stat.S_ISDIR(info.st_mode) else "file"
            if (actual != expected or info.st_uid != os.getuid() or info.st_dev != device
                    or actual != "link" and info.st_mode & 0o022
                    or actual == "file" and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1)):
                raise CliUninstallError(f"Unsafe Engine inventory target: {key}")
        # Check all siblings first, then enter only verified, expected directories.
        for name in children[relative]:
            key = f"{relative}/{name}" if relative else name
            if entries.get(key) == "directory":
                child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory_fd)
                try:
                    check(child, key)
                finally:
                    os.close(child)

    check(prefix_fd, "")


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
        content, manifest_id = _read_file(prefix_fd, "cerebro-install.json", maximum=4 * 1024 * 1024)
        manifest = json.loads(content)
        if (not isinstance(manifest, dict) or manifest.get("application") != "cerebro-engine"
                or type(manifest.get("layout")) is not int or manifest["layout"] != 1
                or manifest.get("prefix") != str(prefix) or not isinstance(manifest.get("launcher"), str)):
            raise CliUninstallError("The installation manifest does not describe the running Cerebro CLI.")
        launcher = _absolute(manifest["launcher"])
        if launcher.name != "cerebro" or launcher == prefix or prefix in launcher.parents:
            raise CliUninstallError("The manifest must name an external cerebro launcher.")
        entries = manifest.get("entries")
        if entries is None:
            raise CliUninstallError("Engine file inventory is missing; no directories were scanned or removed.")
        _verify_entries(prefix, prefix_fd, entries)
        with _directory(launcher.parent) as launcher_parent:
            content, launcher_id = _read_file(launcher_parent, launcher.name)
            if not _valid_launcher(content, prefix):
                raise CliUninstallError("The launcher is modified or belongs to another installation.")
        updates = manifest.get("path_updates", [])
        if (not isinstance(updates, list) or any(
                not isinstance(item, dict) or set(item) != {"file", "block"}
                or not all(isinstance(value, str) for value in item.values()) for item in updates)):
            raise CliUninstallError("Invalid PATH configuration receipt.")
        return CliUninstallPlan(prefix, launcher, _identity(prefix_info), launcher_id, manifest_id,
                                tuple((item["file"], item["block"]) for item in updates))


def build_plan() -> CliUninstallPlan:
    """Validate the installed runtime and both targets without changing files."""
    try:
        return _build_plan()
    except (OSError, ValueError, UnicodeError, RecursionError) as exc:
        raise CliUninstallError(f"Cannot safely identify the CLI installation: {exc}") from exc


def execute_plan(plan: CliUninstallPlan) -> None:
    """Serialize removal with installer activation and rollback."""
    try:
        with _directory(plan.prefix.parent) as parent_fd:
            name = f".{plan.prefix.name}-install.lock"
            fd = os.open(name, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600, dir_fd=parent_fd)
            try:
                info = os.fstat(fd)
                if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                        or info.st_mode & 0o077 or info.st_nlink != 1):
                    raise CliUninstallError("Unsafe Engine installation lock; no installation removed.")
                fcntl.flock(fd, fcntl.LOCK_EX)
                _execute_plan(plan)
            finally:
                os.close(fd)
    except OSError as exc:
        raise CliUninstallError(f"Cannot lock the Engine installation for removal: {exc}") from exc


def _execute_plan(plan: CliUninstallPlan) -> None:
    """Revalidate after confirmation, anchor removal to verified parent descriptors."""
    try:
        if build_plan() != plan:
            raise CliUninstallError("The installation changed after the removal plan was displayed.")
        with _directory(plan.prefix.parent) as prefix_parent, _directory(plan.launcher.parent) as launcher_parent:
            prefix_info = os.stat(plan.prefix.name, dir_fd=prefix_parent, follow_symlinks=False)
            content, launcher_id = _read_file(launcher_parent, plan.launcher.name)
            if (_identity(prefix_info) != plan.prefix_identity or not stat.S_ISDIR(prefix_info.st_mode)
                    or launcher_id != plan.launcher_identity or not _valid_launcher(content, plan.prefix)):
                raise CliUninstallError("An installation target changed before removal.")
            shutil.rmtree(plan.prefix.name, dir_fd=prefix_parent)
            # Keep the launcher until the complete application tree has been removed.
            content, launcher_id = _read_file(launcher_parent, plan.launcher.name)
            if launcher_id != plan.launcher_identity or not _valid_launcher(content, plan.prefix):
                raise CliUninstallError("Application removed, but the launcher changed; it was preserved.")
            os.unlink(plan.launcher.name, dir_fd=launcher_parent)
    except OSError as exc:
        raise CliUninstallError(f"Removal stopped; some application files may already be removed: {exc}") from exc


def remove_path_configuration(plan: CliUninstallPlan) -> None:
    """Remove only exact, installer-owned blocks from trusted shell startup files."""
    if build_plan() != plan:
        raise CliUninstallError("The installation changed before PATH removal.")
    allowed = {Path.home() / name for name in (".profile", ".bash_profile", ".bash_login", ".bashrc", ".zshrc")}
    quoted = shlex.quote(str(plan.launcher.parent))
    expected = ("\n# Cerebro CLI PATH\n"
                f'case ":$PATH:" in\n    *:{quoted}:*) ;;\n'
                f'    *) export PATH={quoted}:"$PATH" ;;\nesac\n')
    for value, block in plan.path_updates:
        path = _absolute(value)
        if path not in allowed or block != expected:
            raise CliUninstallError("Untrusted PATH configuration receipt; shell settings preserved.")
        try:
            with _directory(path.parent) as parent:
                content, identity = _read_file(parent, path.name, maximum=4 * 1024 * 1024)
                if content.count(block) != 1:
                    continue  # Missing or edited blocks belong to the user now.
                temporary = f".cerebro-path-{uuid4()}"
                try:
                    info = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
                    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                                 stat.S_IMODE(info.st_mode), dir_fd=parent)
                    with os.fdopen(fd, "wb") as stream:
                        stream.write(content.replace(block, "", 1).encode("utf-8"))
                        stream.flush()
                        os.fchmod(stream.fileno(), stat.S_IMODE(info.st_mode))
                    current, current_id = _read_file(parent, path.name, maximum=4 * 1024 * 1024)
                    if current_id != identity or current != content:
                        raise CliUninstallError("Shell configuration changed before PATH removal.")
                    os.replace(temporary, path.name, src_dir_fd=parent, dst_dir_fd=parent)
                finally:
                    try:
                        os.unlink(temporary, dir_fd=parent)
                    except FileNotFoundError:
                        pass
        except FileNotFoundError:
            continue
