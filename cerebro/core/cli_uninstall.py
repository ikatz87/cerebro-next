"""Remove only the running, manifest-backed user CLI installation."""

from contextlib import contextmanager
from dataclasses import dataclass
import fcntl
import json
import os
from pathlib import Path
import shlex
import re
import shutil
import stat
import sys
from typing import Iterator
from uuid import uuid4

from .. import install_layout as layout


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

    auxiliary: Path | None = None
    auxiliary_identity: tuple[int, int] | None = None
    managed_identity: tuple = ()
    preserve_legacy: bool = False

    def actions(self) -> tuple[str, ...]:
        return (
            (f"Remove managed releases and installation state from: {self.prefix}" if self.preserve_legacy
             else f"Recursively remove CLI application: {self.prefix}"),
            *((f"Remove workspace recovery launcher: {self.auxiliary}",) if self.auxiliary else ()),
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


def _path_records(receipt: dict) -> tuple[tuple[str, str], ...]:
    updates = receipt.get("path_updates", [])
    if (not isinstance(updates, list) or any(
            not isinstance(item, dict) or set(item) != {"file", "block"}
            or not all(isinstance(value, str) for value in item.values()) for item in updates)):
        raise CliUninstallError("Invalid PATH configuration receipt.")
    return tuple((item["file"], item["block"]) for item in updates)


def _managed_plan(root: Path, runtime: Path) -> CliUninstallPlan:
    with _directory(root) as root_fd, _directory(root / layout.MANAGEMENT) as management_fd:
        root_info = os.fstat(root_fd)
        if root_info.st_uid != os.getuid() or os.fstat(management_fd).st_dev != root_info.st_dev:
            raise CliUninstallError("The managed installation must be owned by you.")
        config_text, config_id = _read_file(management_fd, "installation.json", maximum=4 * 1024 * 1024)
        config = json.loads(config_text)
        if not isinstance(config, dict) or not isinstance(config.get("launcher"), str):
            raise CliUninstallError("Invalid installation configuration.")
        launcher = _absolute(config["launcher"])
        if (config.get("prefix") != str(root) or config.get("layout") != 2 or launcher.name != "cerebro"
                or launcher == root or root in launcher.parents or launcher.parent in root.parents):
            raise CliUninstallError("Invalid managed installation paths.")
        auxiliary = launcher.with_name("cerebro-workspace")
        with _directory(launcher.parent) as parent_fd:
            launcher_text, launcher_id = _read_file(parent_fd, launcher.name)
            auxiliary_text, auxiliary_id = _read_file(parent_fd, auxiliary.name)
            if (launcher_text != layout.launcher_content(root, launcher.name)
                    or auxiliary_text != layout.launcher_content(root, auxiliary.name)):
                raise CliUninstallError("A public launcher is modified or belongs to another installation.")
        target = os.readlink("current", dir_fd=root_fd)
        selected = layout.release_path(root, target)
        if selected == root:
            manager = os.readlink("manager", dir_fd=management_fd)
            selected = layout.release_path(root, manager)
        if selected != runtime:
            raise CliUninstallError("The active installation changed. Retry from the public launcher.")
        legacy = config.get("legacy")
        managed_names = {layout.MANAGEMENT, layout.RECEIPT, "current", "releases"}
        preserve_legacy = legacy is not None and "entries" not in legacy
        if legacy is not None and not preserve_legacy:
            layout.verify_entries(root_fd, legacy["entries"], extra=managed_names)
        elif not preserve_legacy and set(os.listdir(root_fd)) - managed_names:
            raise CliUninstallError("Unrecognized or missing Engine files; unknown directories were not entered.")
        # Verify every directory that will be recursively removed. Incomplete
        # attempts have no inventory and must be inspected and moved by the owner.
        manage_files = {"installation.json", "activation.json", "manager", ".cerebro-select", ".cerebro-restore"}
        for name in os.listdir(management_fd):
            info = os.stat(name, dir_fd=management_fd, follow_symlinks=False)
            link = name in {"manager", ".cerebro-select", ".cerebro-restore"}
            if ((name not in manage_files and not re.fullmatch(r"\.cerebro-write-[a-z0-9_]{8}", name))
                    or not (stat.S_ISLNK(info.st_mode) if link else stat.S_ISREG(info.st_mode))
                    or info.st_uid != os.getuid() or info.st_nlink != 1):
                raise CliUninstallError("Unknown installation state file; nothing was removed.")
        inventories = []
        with _directory(root / "releases") as releases_fd:
            if os.fstat(releases_fd).st_dev != root_info.st_dev:
                raise CliUninstallError("Installation releases cross a filesystem boundary.")
            for name in sorted(os.listdir(releases_fd)):
                release = layout.release_path(root, f"releases/{name}")
                with _directory(release) as release_fd:
                    if os.fstat(release_fd).st_dev != root_info.st_dev:
                        raise CliUninstallError("An installation release crosses a filesystem boundary.")
                    try:
                        receipt = layout.release_record(root, f"releases/{name}", config)
                    except FileNotFoundError as exc:
                        raise CliUninstallError(
                            f"An incomplete installation remains at {release}. Inspect and move it before removal."
                        ) from exc
                    layout.verify_entries(release_fd, receipt["entries"])
                    inventories.append((name, _identity(os.fstat(release_fd))))
        receipt_text, receipt_id = _read_file(root_fd, layout.RECEIPT, maximum=4 * 1024 * 1024)
        return CliUninstallPlan(
            root, launcher, _identity(root_info), launcher_id, receipt_id,
            _path_records(json.loads(receipt_text)), auxiliary, auxiliary_id,
            (config_id, target, tuple(inventories)), preserve_legacy,
        )


def _build_plan() -> CliUninstallPlan:
    if sys.platform != "linux" or not shutil.rmtree.avoids_symlink_attacks:
        raise CliUninstallError("Safe user CLI removal requires Linux fd-based directory removal.")
    if os.getuid() != os.geteuid() or os.geteuid() == 0:
        raise CliUninstallError("Run the CLI uninstaller as an ordinary user, without sudo.")
    prefix = _runtime_prefix()
    if prefix.parent.name == "releases" and layout.RELEASE_ID.fullmatch(prefix.name):
        return _managed_plan(prefix.parent.parent, prefix)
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
        layout.verify_entries(prefix_fd, entries)
        with _directory(launcher.parent) as launcher_parent:
            content, launcher_id = _read_file(launcher_parent, launcher.name)
            if not _valid_launcher(content, prefix):
                raise CliUninstallError("The launcher is modified or belongs to another installation.")
        return CliUninstallPlan(prefix, launcher, _identity(prefix_info), launcher_id, manifest_id,
                                _path_records(manifest))


def build_plan() -> CliUninstallPlan:
    """Validate the installed runtime and both targets without changing files."""
    try:
        return _build_plan()
    except (OSError, ValueError, UnicodeError, RecursionError) as exc:
        raise CliUninstallError(f"Cannot safely identify the CLI installation: {exc}") from exc


def execute_plan(plan: CliUninstallPlan, *, remove_path: bool = False) -> None:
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
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                if remove_path:
                    remove_path_configuration(plan)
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
            valid = (content == layout.launcher_content(plan.prefix, plan.launcher.name)
                     if plan.auxiliary else _valid_launcher(content, plan.prefix))
            if (_identity(prefix_info) != plan.prefix_identity or not stat.S_ISDIR(prefix_info.st_mode)
                    or launcher_id != plan.launcher_identity or not valid):
                raise CliUninstallError("An installation target changed before removal.")
            if plan.preserve_legacy:
                with _directory(plan.prefix) as root_fd:
                    config = layout.configuration(plan.prefix, plan.launcher)
                    layout.publish_record(plan.prefix / layout.RECEIPT, config["legacy"],
                                          scratch=plan.prefix / layout.MANAGEMENT)
                    os.unlink("current", dir_fd=root_fd)
                    shutil.rmtree("releases", dir_fd=root_fd)
                    shutil.rmtree(layout.MANAGEMENT, dir_fd=root_fd)
            else:
                shutil.rmtree(plan.prefix.name, dir_fd=prefix_parent)
            if plan.auxiliary:
                text, identity = _read_file(launcher_parent, plan.auxiliary.name)
                if identity != plan.auxiliary_identity or text != layout.launcher_content(plan.prefix, plan.auxiliary.name):
                    raise CliUninstallError("Application removed, but the workspace launcher changed; it was preserved.")
                os.unlink(plan.auxiliary.name, dir_fd=launcher_parent)
            # Keep the launcher until the complete application tree has been removed.
            content, launcher_id = _read_file(launcher_parent, plan.launcher.name)
            expected = (layout.launcher_content(plan.prefix, plan.launcher.name) if plan.auxiliary else None)
            unchanged = content == expected if plan.auxiliary else _valid_launcher(content, plan.prefix)
            if launcher_id != plan.launcher_identity or not unchanged:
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
