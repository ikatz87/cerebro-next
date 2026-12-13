"""Private, path-bound storage for bundled modules on Linux.

These checks prevent accidental cross-profile access and unsafe filesystem
layouts. They do not isolate mutually hostile processes sharing a Unix uid.
"""

from contextlib import contextmanager, ExitStack
from contextvars import ContextVar
import fcntl
import json
import os
from pathlib import Path
import sqlite3
import stat
import sys
import time
from typing import Iterator
from uuid import UUID, uuid4

from cerebro.mutation_sqlite import connect as protected_connect


PROFILE_VERSION = 1
REGISTRATION_REQUIRED = "Current directory is not a registered Cerebro workspace."


class ProfileError(Exception):
    """A profile cannot safely serve the requested operation."""

    def __init__(self, message: str, code: str = "profile_error", *, details: dict | None = None,
                 path: Path | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.details = details
        self.path = path


class RecoveryAnnotatedGraphError(ProfileError):
    """Pending Graph delivery whose response includes recovery generation details."""


def _check_directory(info: os.stat_result, *, private: bool, path=None,
                     context="Workspace directory", recovery=None) -> None:
    forbidden = 0o077 if private else 0o022
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & forbidden:
        requirement = ("Cerebro storage must be owned by the workspace user and private (mode 0700 for directories)."
                       if private else "Workspace directory must be owned by the current user and writable only by that user.")
        if path is not None:
            requirement = (f"{context}: {path} (uid {info.st_uid}, expected uid {os.getuid()}, "
                           f"mode {stat.S_IMODE(info.st_mode):04o}). {requirement} "
                           + (recovery or "Inspect ownership and permissions; request an owner-authorized targeted correction."))
        raise ProfileError(requirement, "unsafe_permissions", path=path)


def _check_file(info: os.stat_result) -> None:
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or info.st_nlink != 1 or info.st_mode & 0o077):
        raise ProfileError("Module database files must be private, owned regular files without hard links.", "unsafe_database")


def _check_sidecars(directory_fd: int) -> None:
    for suffix in ("-journal", "-wal", "-shm"):
        try:
            info = os.stat("contacts.sqlite3" + suffix, dir_fd=directory_fd, follow_symlinks=False)
        except FileNotFoundError:
            continue
        _check_file(info)


_WORKSPACE_LOCK_TIMEOUT = 5.0
_WORKSPACE_LOCK_POLL_INTERVAL = 0.05
_ACTIVE_FILE_LOCKS = ContextVar("cerebro_file_locks", default=())
_ACTIVE_WORKSPACE_LOCKS = ContextVar("cerebro_workspace_locks", default=())


@contextmanager
def _workspace_lock(descriptor, *, domain=True):
    """Serialize cooperating workspace operations, including nested database calls."""
    info = os.fstat(descriptor)
    identity = (info.st_dev, info.st_ino)
    active = _ACTIVE_FILE_LOCKS.get()
    if identity in active:
        yield
        return
    deadline = time.monotonic() + _WORKSPACE_LOCK_TIMEOUT
    while True:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except BlockingIOError as exc:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ProfileError("Workspace is busy. Wait for the other operation to finish and retry.",
                                   "workspace_busy") from exc
            time.sleep(min(remaining, _WORKSPACE_LOCK_POLL_INTERVAL))
    file_token = _ACTIVE_FILE_LOCKS.set((*active, identity))
    token = _ACTIVE_WORKSPACE_LOCKS.set((*_ACTIVE_WORKSPACE_LOCKS.get(), identity)) if domain else None
    try:
        yield
    finally:
        if token is not None:
            _ACTIVE_WORKSPACE_LOCKS.reset(token)
        _ACTIVE_FILE_LOCKS.reset(file_token)
        fcntl.flock(descriptor, fcntl.LOCK_UN)


@contextmanager
def _workspace_directory(root: Path, *, register: bool = False, write: bool = False) -> Iterator[tuple[Path, int]]:
    """Pin this workspace's private storage; only registration may create it."""
    if os.getuid() == 0 or os.getuid() != os.geteuid():
        raise ProfileError("Profile and module commands require an ordinary user without sudo.", "unsupported_identity")
    from cerebro.mutation import is_internal, mutation_scope
    if write and not is_internal():
        with mutation_scope(root), _workspace_directory(root, register=register) as opened:
            yield opened
        return
    descriptors: list[int] = []
    locks = ExitStack()
    try:
        absolute = root.absolute()
        canonical = absolute.resolve(strict=True)
        if absolute != canonical:
            raise ProfileError("Use the canonical workspace directory without symbolic links.", "unsafe_path")
        root_fd = os.open(canonical, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        descriptors.append(root_fd)
        _check_directory(os.fstat(root_fd), private=False, path=canonical)
        locks.enter_context(_workspace_lock(root_fd))
        if register:
            try:
                os.mkdir(".cerebro", mode=0o700, dir_fd=root_fd)
            except FileExistsError:
                pass
        try:
            directory_fd = os.open(".cerebro", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=root_fd)
        except FileNotFoundError as exc:
            raise ProfileError(REGISTRATION_REQUIRED, "workspace_not_registered") from exc
        except OSError as exc:
            raise ProfileError(f"Cannot safely open workspace metadata: {canonical / '.cerebro'}.", "unsafe_path") from exc
        descriptors.append(directory_fd)
        _check_directory(os.fstat(directory_fd), private=True, path=canonical / ".cerebro")
        yield canonical, directory_fd
    except OSError as exc:
        raise ProfileError("Cannot safely access this workspace's Cerebro profile.", "unsafe_path") from exc
    finally:
        locks.close()
        for descriptor in reversed(descriptors):
            os.close(descriptor)


def _read_registration(directory_fd: int, root: Path, *, noatime: bool = False) -> dict:
    """Read registration through its pinned directory without following links."""
    try:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | (os.O_NOATIME if noatime else 0)
        descriptor = os.open("profile.json", flags, dir_fd=directory_fd)
    except FileNotFoundError as exc:
        raise ProfileError(REGISTRATION_REQUIRED, "workspace_not_registered") from exc
    with os.fdopen(descriptor, encoding="utf-8") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_nlink != 1 or info.st_mode & 0o077 or info.st_size > 16384):
            raise ProfileError("Registration must be a private, owned regular file without links.", "invalid_profile")
        try:
            profile = json.loads(stream.read(16385))
        except (ValueError, UnicodeError, RecursionError) as exc:
            raise ProfileError("Workspace registration is invalid; no repair was attempted.", "invalid_profile") from exc
    if (not isinstance(profile, dict) or not {"uid", "profile_id", "schema_version"}.issubset(profile)
            or not {"root", "workspace_root"}.intersection(profile)
            or type(profile["uid"]) is not int or type(profile["schema_version"]) is not int
            or any(profile[key] != str(root) for key in ("root", "workspace_root") if key in profile)
            or profile["uid"] != os.getuid()
            or profile["schema_version"] != PROFILE_VERSION):
        raise ProfileError("Registration belongs to a different workspace, owner, or schema version.", "profile_mismatch")
    try:
        UUID(profile["profile_id"])
    except (ValueError, TypeError, AttributeError) as exc:
        raise ProfileError("Workspace registration identifier is invalid.", "invalid_profile") from exc
    return profile


def require_registration(root: Path) -> dict:
    """Require explicit registration without creating directories or files."""
    from cerebro.mutation import recovery_internal
    with recovery_internal(), _workspace_directory(root) as (canonical, directory_fd):
        return _read_registration(directory_fd, canonical)


def _installation_root() -> Path | None:
    engine = Path(sys.prefix).resolve()
    if not (engine / "cerebro-install.json").is_file():
        return None
    if (engine.parent.name == "releases"
            and (engine.parent.parent / ".cerebro-engine/installation.json").is_file()):
        return engine.parent.parent
    return engine


def resolve_workspace(root: Path | None = None) -> Path:
    """Resolve and validate the exact selected directory, without ancestor discovery."""
    try:
        if os.getuid() == 0 or os.getuid() != os.geteuid():
            raise ProfileError("Profile and module commands require an ordinary user without sudo.", "unsupported_identity")
        selected = Path.cwd() if root is None else Path(root)
        if any(char in str(selected) for char in "\x00\n\r"):
            raise ProfileError("Workspace directory contains an invalid character.", "unsafe_path")
        current = selected.resolve(strict=True)
        if selected.absolute() != current:
            raise ProfileError("Use the canonical workspace directory without symbolic links.", "unsafe_path")
        _check_directory(current.stat(), private=False, path=current)
        engine = _installation_root()
        if engine is not None and current.is_relative_to(engine):
            raise ProfileError("Select a workspace outside the Cerebro Engine installation.", "unsafe_path")
        return current
    except (OSError, ValueError, RuntimeError) as exc:
        raise ProfileError(f"Cannot safely resolve the selected workspace directory: {exc}", "unsafe_path") from exc


@contextmanager
def registration_scope(root, *, retained_database_code="profile_mismatch", require_unclaimed_path=False):
    """Reserve or retain an identity for one complete bootstrap operation."""
    from cerebro.mutation import mutation_scope, recovery_internal, current_scope
    root = resolve_workspace(root)
    if current_scope() is not None:
        with mutation_scope(root) as scope:
            yield scope
        return
    with recovery_internal():
        try:
            require_registration(root)
        except ProfileError as error:
            if error.code != "workspace_not_registered":
                raise
            if (Path(root) / ".cerebro").exists() and any((Path(root) / ".cerebro").rglob("*.sqlite3")):
                raise ProfileError("Retained databases require their original workspace identity; registration was not changed.",
                                   retained_database_code)
            identity = str(uuid4())
        else:
            identity = None
    with mutation_scope(root, new_identity=identity, require_unclaimed_path=require_unclaimed_path) as scope:
        yield scope


def register_profile(root: Path) -> dict:
    try:
        return _register_with_recovery(root)
    except ProfileError as exc:
        if exc.code != "registration_race":
            raise
    return _register_with_recovery(root)


def _register_with_recovery(root):
    from cerebro.mutation import is_internal, before_change, current_scope
    if is_internal():
        return _register_profile(root)
    root = resolve_workspace(root)
    if current_scope() is None:
        try:
            return {"status": "already_registered", **require_registration(root)}
        except ProfileError as exc:
            if exc.code != "workspace_not_registered":
                raise
    with registration_scope(root) as scope:
        if scope.new:
            before_change()
        return _register_profile(root, identity=scope.identity)


def _register_profile(root: Path, *, identity=None) -> dict:
    """Register this exact workspace once, preserving existing module data."""
    engine = _installation_root()
    if engine is not None and root.absolute().is_relative_to(engine):
        raise ProfileError("Register workspaces outside the Cerebro Engine installation.", "unsafe_path")
    with _workspace_directory(root, register=True) as (canonical, directory_fd):
        try:
            profile = _read_registration(directory_fd, canonical)
        except ProfileError as exc:
            if exc.code != "workspace_not_registered":
                raise
        else:
            return {"status": "already_registered", **profile}
        profile = {"root": str(canonical), "workspace_root": str(canonical),
                   "uid": os.getuid(), "profile_id": identity or str(uuid4()),
                   "schema_version": PROFILE_VERSION}
        # Publish a complete file atomically without replacing existing registration.
        temporary = f".profile-{uuid4()}.tmp"
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                             0o600, dir_fd=directory_fd)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                json.dump(profile, stream, ensure_ascii=False)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            try:
                os.link(temporary, "profile.json", src_dir_fd=directory_fd, dst_dir_fd=directory_fd,
                        follow_symlinks=False)
            except FileExistsError:
                # A concurrent explicit registration won; validate it after cleanup.
                created = False
            else:
                os.fsync(directory_fd)
                created = True
        finally:
            os.unlink(temporary, dir_fd=directory_fd)
        profile = _read_registration(directory_fd, canonical)
        return {"status": "registered" if created else "already_registered", **profile}


@contextmanager
def contacts_database(root: Path, *, install: bool = False, readonly: bool = False) -> Iterator[tuple[sqlite3.Connection, Path, bool]]:
    """Open only this registered root's database; never use a fallback.

    Directory descriptors pin the selected directories while SQLite operates.
    Same-uid adversarial replacement races remain outside this local CLI's
    security boundary; use separate OS identities for that threat model.
    """
    if install and readonly:
        raise ProfileError("Read-only database access cannot install storage.", "invalid_database_mode")
    try:
        with _workspace_directory(root, write=not readonly) as (canonical, directory_fd):
            _read_registration(directory_fd, canonical)
            from .modules import _child

            legacy = _database_present(directory_fd)
            with _child(directory_fd, "contacts", create=install, missing=not install) as module_fd:
                current = module_fd is not None and _database_present(module_fd)
                if legacy and current:
                    raise ProfileError("Both legacy and current Contacts databases exist; resolve the conflict manually. Neither was changed.",
                                       "database_conflict")
                if legacy and install:
                    # Validate and close SQLite before moving its DELETE-mode storage.
                    from cerebro.modules.contacts import _profile

                    with _open_database_context(directory_fd, canonical) as (connection, _, _):
                        _profile(connection, canonical)
                    _check_sidecars(directory_fd)
                    for suffix in ("-journal", "-wal", "-shm"):
                        try:
                            os.stat("contacts.sqlite3" + suffix, dir_fd=directory_fd, follow_symlinks=False)
                        except FileNotFoundError:
                            continue
                        raise ProfileError("Legacy database sidecars remain; migration stopped without moving data.", "database_error")
                    # The workspace lock excludes cooperating writers. Pinned descriptors
                    # and atomic rename avoid a two-hardlink crash window. Hostile
                    # same-UID replacement races are outside the documented boundary.
                    if _database_present(module_fd):
                        raise ProfileError("Contacts migration destination appeared; nothing was overwritten.", "database_conflict")
                    from cerebro.mutation import before_change
                    before_change()
                    os.rename("contacts.sqlite3", "contacts.sqlite3", src_dir_fd=directory_fd,
                              dst_dir_fd=module_fd)
                    os.fsync(directory_fd)
                    os.fsync(module_fd)
                    legacy = False
                selected_fd = directory_fd if legacy else module_fd
                if selected_fd is None:
                    raise ProfileError("Contacts is not installed. Run cerebro init in the workspace.", "module_not_installed")
                yield from _open_contacts_database(selected_fd, canonical, install=install, readonly=readonly)
    except sqlite3.Error as exc:
        raise ProfileError("Contacts database is unavailable, corrupt, locked, or incompatible; existing data was not reset.", "database_error") from exc


def _database_present(directory_fd, *, filename="contacts.sqlite3"):
    try:
        info = os.stat(filename, dir_fd=directory_fd, follow_symlinks=False)
    except FileNotFoundError:
        return False
    _check_file(info)
    return True


@contextmanager
def _open_database_context(directory_fd, canonical):
    yield from _open_contacts_database(directory_fd, canonical, install=False)


def _open_contacts_database(directory_fd: int, canonical: Path, *, install: bool, readonly: bool = False) -> Iterator[tuple[sqlite3.Connection, Path, bool]]:
    """Keep the database connection inside the registered directory's lifetime."""
    connection = None
    created = False
    try:
        if install:
            from cerebro.mutation import before_change
            before_change()
            try:
                file_fd = os.open("contacts.sqlite3", os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                                  0o600, dir_fd=directory_fd)
            except FileExistsError:
                pass
            else:
                os.close(file_fd)
                created = True
        try:
            info = os.stat("contacts.sqlite3", dir_fd=directory_fd, follow_symlinks=False)
        except FileNotFoundError as exc:
            raise ProfileError("Contacts is not installed in this workspace.", "module_not_installed") from exc
        _check_file(info)
        _check_sidecars(directory_fd)
        if readonly:
            # Reject WAL before SQLite can create sidecars, even in read-only mode.
            descriptor = os.open("contacts.sqlite3", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                                 dir_fd=directory_fd)
            try:
                pinned = os.fstat(descriptor)
                _check_file(pinned)
                if (info.st_dev, info.st_ino) != (pinned.st_dev, pinned.st_ino):
                    raise ProfileError("Database changed while opening the profile.", "unsafe_database")
                header = os.read(descriptor, 100)
                if header.startswith(b"SQLite format 3\x00") and header[18:20] != b"\x01\x01":
                    raise ProfileError("Contacts requires DELETE journal format; no repair was attempted.",
                                       "invalid_profile")
            finally:
                os.close(descriptor)
        # SQLite resolves sidecars relative to the pinned private directory.
        mode = "ro" if readonly else "rw"
        connection = protected_connect(f"file:/proc/self/fd/{directory_fd}/contacts.sqlite3?mode={mode}",
                                     uri=True, timeout=5)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA trusted_schema=OFF")
        connection.execute("PRAGMA foreign_keys=ON")
        if readonly:
            connection.execute("PRAGMA query_only=ON")
        after = os.stat("contacts.sqlite3", dir_fd=directory_fd, follow_symlinks=False)
        if (info.st_dev, info.st_ino) != (after.st_dev, after.st_ino):
            raise ProfileError("Database changed while opening the profile.", "unsafe_database")
        yield connection, canonical, created
    except OSError as exc:
        raise ProfileError("Cannot safely access this workspace's Contacts storage.", "unsafe_path") from exc
    finally:
        if connection is not None:
            connection.close()
