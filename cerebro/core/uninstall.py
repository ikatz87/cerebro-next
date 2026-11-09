"""Explicit, fail-closed lifecycle removal. No plugin or third-party imports."""

from contextlib import contextmanager
from dataclasses import dataclass
import os
from pathlib import Path
import pwd
import shutil
import stat
from typing import Iterator

if __package__:
    from .service_manager import ServiceManager
else:
    from service_manager import ServiceManager


INSTALL_DIR = Path("/opt/cerebro")
UNIT_PATH = Path("/etc/systemd/system/cerebro.service")
WRAPPER_PATH = Path("/usr/local/bin/cerebro")


class UninstallError(Exception):
    """An unsafe target or unsuccessful operation stopped removal."""


@dataclass(frozen=True)
class UserIdentity:
    uid: int
    name: str
    home: Path


@dataclass(frozen=True)
class UninstallPlan:
    installation: Path
    unit: Path
    wrapper: Path
    user: UserIdentity | None
    data_dirs: tuple[Path, ...]

    def actions(self) -> list[str]:
        actions = ["Stop and disable cerebro.service (unless already absent)", f"Remove unit: {self.unit}", "Reload systemd"]
        actions.extend(f"Purge user data: {path}" for path in self.data_dirs)
        actions.extend([f"Recursively remove installation and everything stored inside: {self.installation}", f"Remove wrapper: {self.wrapper}"])
        if not self.data_dirs:
            actions.append("Preserve user data outside the installation directory")
        actions.append("Preserve shared systemd journal and all other users' data")
        return actions


def invoking_user() -> UserIdentity:
    """Use passwd, never HOME; require consistent sudo identity for root purge."""
    if os.getuid() != os.geteuid():
        raise UninstallError("Setuid execution is unsupported.")
    uid = os.getuid()
    if uid == 0:
        value = os.environ.get("SUDO_UID", "")
        if not value.isdecimal() or int(value) <= 0:
            raise UninstallError("Purge requires sudo from an identifiable non-root user.")
        uid = int(value)
    try:
        entry = pwd.getpwuid(uid)
    except (KeyError, OverflowError) as exc:
        raise UninstallError("Invoking user is not present in passwd.") from exc
    if os.geteuid() == 0 and os.environ.get("SUDO_USER") != entry.pw_name:
        raise UninstallError("SUDO_UID and SUDO_USER do not identify the same user.")
    home = Path(entry.pw_dir)
    if not home.is_absolute() or home == Path("/"):
        raise UninstallError("Invoking user has an unsafe home directory.")
    return UserIdentity(uid, entry.pw_name, home)


def _absolute(path: Path) -> Path:
    if not path.is_absolute() or ".." in path.parts or path == Path("/"):
        raise UninstallError(f"Unsafe path: {path}")
    return path


@contextmanager
def _directory_fd(path: Path, *, user_uid: int | None = None) -> Iterator[int | None]:
    """Walk from / without following links; retain an anchor for rmtree."""
    _absolute(path)
    fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in path.parts[1:]:
            try:
                new_fd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            except FileNotFoundError:
                yield None
                return
            os.close(fd)
            fd = new_fd
            info = os.fstat(fd)
            allowed_owners = (0,) if user_uid is None else (0, user_uid)
            if info.st_uid not in allowed_owners:
                raise UninstallError(f"Unexpected directory owner in {path}")
            if user_uid is None and info.st_mode & 0o022:
                raise UninstallError(f"Writable system directory in {path}")
            if user_uid is not None and info.st_mode & 0o002:
                raise UninstallError(f"World-writable directory in {path}")
        yield fd
    except OSError as exc:
        raise UninstallError(f"Cannot safely access {path}: {exc}") from exc
    finally:
        os.close(fd)


def _validate_target(path: Path, *, directory: bool, user_uid: int | None = None) -> None:
    _absolute(path)
    with _directory_fd(path.parent, user_uid=user_uid) as parent_fd:
        if parent_fd is None:
            return
        try:
            info = os.stat(path.name, dir_fd=parent_fd, follow_symlinks=False)
        except FileNotFoundError:
            return
        if stat.S_ISLNK(info.st_mode):
            raise UninstallError(f"Refusing symlink target: {path}")
        expected = stat.S_ISDIR if directory else stat.S_ISREG
        if not expected(info.st_mode):
            raise UninstallError(f"Unexpected file type: {path}")
        if info.st_uid != (user_uid if user_uid is not None else 0):
            raise UninstallError(f"Unexpected target owner: {path}")
        if user_uid is None and info.st_mode & 0o022:
            raise UninstallError(f"Writable system target: {path}")


def build_plan(*, purge: bool = False, data_dirs: tuple[Path, ...] = ()) -> UninstallPlan:
    """Validate every target before requesting privileges or mutating anything."""
    if not shutil.rmtree.avoids_symlink_attacks:
        raise UninstallError("This platform lacks safe directory removal support.")
    if data_dirs and not purge:
        raise UninstallError("--data-dir requires --purge.")
    if purge and not data_dirs:
        raise UninstallError("--purge requires explicit --data-dir paths; data locations are not yet defined.")
    configured = os.environ.get("CEREBRO_HOME", str(INSTALL_DIR))
    if configured != str(INSTALL_DIR):
        raise UninstallError("Custom installation removal requires a verified installation manifest; it is not supported yet.")
    _validate_target(INSTALL_DIR, directory=True)
    _validate_target(UNIT_PATH, directory=False)
    _validate_target(WRAPPER_PATH, directory=False)
    if INSTALL_DIR.exists():
        for required in (INSTALL_DIR / "core/main_router.py", INSTALL_DIR / "core/service_manager.py"):
            _validate_target(required, directory=False)
            if not required.is_file():
                raise UninstallError(f"Installation layout is incomplete: {required}")
        _validate_target(INSTALL_DIR / "lib", directory=True)
        if not (INSTALL_DIR / "lib").is_dir():
            raise UninstallError("Installation is missing its local lib directory.")
    if WRAPPER_PATH.exists():
        try:
            content = WRAPPER_PATH.read_text()
        except (OSError, UnicodeError) as exc:
            raise UninstallError(f"Cannot verify wrapper: {exc}") from exc
        legacy = 'CEREBRO_HOME="/opt/cerebro"' in content and "/opt/cerebro/core/main_router.py" in content
        managed = all(fragment in content for fragment in (
            "# Cerebro managed wrapper v1",
            "export CEREBRO_HOME=/opt/cerebro\n",
            "exec /usr/bin/python3.14 -I -S -c",
            'runpy.run_path(str(root / "core" / "main_router.py"), run_name="__main__")',
        ))
        if not (legacy or managed):
            raise UninstallError("Refusing to remove an unrecognized cerebro wrapper.")
    user = invoking_user() if purge else None
    selected: list[Path] = []
    for path in data_dirs:
        _absolute(path)
        assert user is not None
        if path == user.home or not path.is_relative_to(user.home) or path.name != "cerebro":
            raise UninstallError(f"Data directory must be named cerebro beneath {user.home}: {path}")
        _validate_target(user.home, directory=True, user_uid=user.uid)
        _validate_target(path, directory=True, user_uid=user.uid)
        if any(path == other or path.is_relative_to(other) or other.is_relative_to(path) for other in selected):
            raise UninstallError("Duplicate or nested data directories are not allowed.")
        selected.append(path)
    return UninstallPlan(INSTALL_DIR, UNIT_PATH, WRAPPER_PATH, user, tuple(selected))


def _remove(path: Path, *, directory: bool, user_uid: int | None = None) -> None:
    _validate_target(path, directory=directory, user_uid=user_uid)
    with _directory_fd(path.parent, user_uid=user_uid) as parent_fd:
        if parent_fd is None:
            return
        try:
            if directory:
                if not shutil.rmtree.avoids_symlink_attacks:
                    raise UninstallError("This platform lacks safe directory removal support.")
                shutil.rmtree(path.name, dir_fd=parent_fd)
            else:
                os.unlink(path.name, dir_fd=parent_fd)
        except FileNotFoundError:
            return
        except OSError as exc:
            raise UninstallError(f"Failed to remove {path}: {exc}") from exc


def purge_user_data(path: Path, user: UserIdentity) -> None:
    """Permanently drop root in an isolated child before touching personal data."""
    try:
        entry = pwd.getpwuid(user.uid)
        if entry.pw_name != user.name or Path(entry.pw_dir) != user.home:
            raise UninstallError("The invoking user's passwd entry changed.")
        read_fd, write_fd = os.pipe()
    except (OSError, KeyError) as exc:
        raise UninstallError(f"Cannot prepare unprivileged data cleanup: {exc}") from exc
    try:
        child = os.fork()
    except OSError as exc:
        os.close(read_fd)
        os.close(write_fd)
        raise UninstallError(f"Cannot create unprivileged cleanup process: {exc}") from exc
    if child == 0:
        os.close(read_fd)
        exit_code = 1
        try:
            os.setgroups([])
            os.setgid(entry.pw_gid)
            os.setuid(user.uid)
            _remove(path, directory=True, user_uid=user.uid)
            exit_code = 0
        except BaseException as exc:
            try:
                os.write(write_fd, str(exc).encode("utf-8", errors="replace")[:4096])
            except OSError:
                pass
        finally:
            os.close(write_fd)
            os._exit(exit_code)
    os.close(write_fd)
    try:
        message = os.read(read_fd, 4096).decode("utf-8", errors="replace")
    finally:
        os.close(read_fd)
    _, status = os.waitpid(child, 0)
    if not os.WIFEXITED(status) or os.WEXITSTATUS(status) != 0:
        raise UninstallError(f"User data cleanup failed for {path}: {message or 'child process failed'}")


def execute_plan(plan: UninstallPlan, manager: ServiceManager) -> None:
    """Stop at the first failure; recursive removal cannot be rolled back."""
    if os.geteuid() != 0:
        raise UninstallError("System removal requires root. Review --dry-run, then run sudo cerebro service uninstall with the same options.")
    # Revalidate immediately before changing system state.
    current = build_plan(purge=bool(plan.data_dirs), data_dirs=plan.data_dirs)
    if current != plan:
        raise UninstallError("The removal plan changed; run the command again.")
    result = manager.stop_for_removal()
    if result["status"] != "success":
        raise UninstallError(f"Service stop/disable failed: {result['message']}")
    _remove(plan.unit, directory=False)
    result = manager.reload()
    if result["status"] != "success":
        raise UninstallError(f"Unit removed, but daemon-reload failed: {result['message']}")
    for path in plan.data_dirs:
        assert plan.user is not None
        purge_user_data(path, plan.user)
    try:
        _remove(plan.installation, directory=True)
    except UninstallError as exc:
        raise UninstallError(
            "Service unit and selected data cleanup completed, but installation "
            "cleanup failed. The wrapper was retained; CLI files may already "
            f"be partially removed. {exc}"
        ) from exc
    _remove(plan.wrapper, directory=False)
