"""Synchronous, nestable application mutation protection.

Recovery publication is part of acknowledgment, never an asynchronous follow-up.
Persistent writers call ``before_change`` before their first possible write.
"""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from functools import wraps
from hashlib import file_digest, sha256
import inspect
import os
from pathlib import Path
import stat
from uuid import UUID, uuid4


_ACTIVE = ContextVar("cerebro_mutation_scope", default=None)
_INTERNAL = ContextVar("cerebro_recovery_internal", default=False)


@contextmanager
def recovery_internal():
    """Prevent recovery's own reads and publications from becoming mutations."""
    token = _INTERNAL.set(True)
    try:
        yield
    finally:
        _INTERNAL.reset(token)


def is_internal():
    return _INTERNAL.get()


def _fingerprint(root):
    """Hash durable contents and modes, excluding access/change timestamps.

    Use pinned no-follow descriptors and REC-2 archive safety checks. This first
    full-generation implementation deliberately pays full content scan cost.
    """
    from cerebro import workspace_recovery as backup

    digest = sha256()

    def visit(fd, name, mount):
        info = os.fstat(fd)
        if (info.st_uid != os.getuid() or backup._mount_id(fd) != mount
                or info.st_mode & 0o7000
                or not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode) and info.st_nlink == 1)):
            raise backup.RecoveryError(f"Unsupported workspace entry: {name}")
        digest.update(name.encode("utf-8", errors="surrogateescape") + b"\0")
        digest.update(str(stat.S_IMODE(info.st_mode)).encode() + b"\0")
        if stat.S_ISDIR(info.st_mode):
            for child in sorted(os.listdir(fd)):
                child_fd = os.open(child, backup.CAPTURE_FLAGS, dir_fd=fd)
                try:
                    visit(child_fd, f"{name}/{child}", mount)
                finally:
                    os.close(child_fd)
        else:
            with os.fdopen(os.dup(fd), "rb") as stream:
                digest.update(file_digest(stream, "sha256").digest())
        after = os.fstat(fd)
        if (info.st_size, info.st_mtime_ns, info.st_ctime_ns) != (after.st_size, after.st_mtime_ns, after.st_ctime_ns):
            raise backup.RecoveryError(f"Workspace changed while checking mutation state: {name}")

    with backup._open_dir(root, noatime=True) as fd:
        visit(fd, "workspace", backup._mount_id(fd))
        backup._check_locked_path(root, fd)
    return digest.hexdigest()


def _pending_update(scope, phase):
    from dataclasses import asdict, replace
    from cerebro.core import modules
    from cerebro.recovery_storage import _json

    if scope.catalog.pending() != scope.pending:
        from cerebro.recovery_storage import RecoveryStorageError
        raise RecoveryStorageError("Recovery intent changed. Preserve the workspace and catalog for inspection.")
    pending = replace(scope.pending, phase=phase)
    modules._publish_file(scope.catalog._fd, "pending.json", _json(asdict(pending)), replace=True)
    scope.pending = pending


def _clear_pending(scope):
    scope.catalog.complete(scope.pending)


def _has_baseline(scope):
    from cerebro.core import modules, profiles
    from cerebro.recovery_snapshots import _verify_generation
    from cerebro.recovery_storage import _uuid

    with modules._child(scope.catalog._fd, "generations", missing=True) as parent:
        if parent is None:
            return False
        for generation in sorted(os.listdir(parent), reverse=True):
            try:
                _uuid(generation)
                with modules._child(parent, generation) as fd:
                    record = _verify_generation(fd, scope.identity, generation)
                if record["manifest"]["workspace_path"] == str(scope.root):
                    return True
            except (OSError, ValueError, TypeError, profiles.ProfileError):
                continue
    return False


@dataclass
class _Scope:
    root: Path
    storage: object
    catalog: object
    identity: str
    initial: str | None
    new: bool = False
    automatic_backup: bool = True
    inspection_error: Exception | None = None
    pending: object = None
    generation: object = None
    shared: bool = False


def before_change(*, deactivating_payment=None):
    """Durably prepare recovery before any possible persistent domain change.

    Database authorizers and shared filesystem writers invoke this hook. It is
    idempotent within the outer logical operation and performs no domain writes.
    """
    if _INTERNAL.get():
        return
    scope = _ACTIVE.get()
    if scope is None:
        from cerebro.core.profiles import ProfileError
        raise ProfileError("Persistent workspace changes require a mutation scope.", "mutation_scope_required")
    if scope.pending is not None:
        return
    from cerebro.core.profiles import ProfileError
    from cerebro.recovery_snapshots import _snapshot_locked
    from cerebro.recovery_storage import PendingOperation, RecoveryStorageError
    from cerebro.workspace_recovery import RecoveryError, _open_dir, _reject_unbound_record_storage
    from sqlite3 import Error as SQLiteError

    with recovery_internal():
        if scope.catalog._shared():
            from cerebro.application.definitions.record_recovery import _begin_workspace
            from cerebro.recovery_validation import GraphIdentityConflict

            if not scope.automatic_backup:
                raise RecoveryStorageError(
                    "Enable automatic backup before changing a workspace with shared Recovery.")
            if scope.inspection_error is not None:
                raise RecoveryStorageError("Workspace cannot be safely captured.") from scope.inspection_error
            try:
                if not _has_baseline(scope):
                    _snapshot_locked(scope.root, storage=scope.storage, catalog=scope.catalog, include_pending=False)
                scope.pending = _begin_workspace(scope.storage, scope.catalog, kind="mutation",
                                                 initial=scope.initial,
                                                 deactivating_payment=deactivating_payment)
            except GraphIdentityConflict as exc:
                raise ProfileError(str(exc), "graph_entity_identity_conflict") from exc
            except (OSError, RecoveryError, SQLiteError) as exc:
                raise RecoveryStorageError(f"Workspace is incompatible with recovery: {exc}") from exc
            scope.shared = True
            return
        if scope.catalog._ordinary_pending() is not None:
            raise ProfileError("Recovery protection is pending. Re-establish protection before further mutations; do not repeat the original operation.",
                               "recovery_pending", details={"domain_changes_may_be_committed": True})
        if not scope.new:
            try:
                with _open_dir(scope.root / ".cerebro") as private_fd:
                    _reject_unbound_record_storage(private_fd)
            except (OSError, RecoveryError) as exc:
                raise RecoveryStorageError(f"Workspace is incompatible with recovery: {exc}") from exc
        if not scope.automatic_backup:
            return
        if scope.inspection_error is not None:
            raise RecoveryStorageError("Workspace cannot be safely captured.") from scope.inspection_error
        if not scope.new:
            from cerebro.recovery_validation import GraphIdentityConflict, validate_snapshot
            try:
                if not _has_baseline(scope):
                    _snapshot_locked(scope.root, storage=scope.storage, catalog=scope.catalog, include_pending=False)
                else:
                    # A historical generation does not validate the live inputs.
                    validate_snapshot(scope.root, scope.root, deactivating_payment=deactivating_payment)
            except GraphIdentityConflict as exc:
                raise ProfileError(str(exc), "graph_entity_identity_conflict") from exc
            except (OSError, RecoveryError, SQLiteError) as exc:
                raise RecoveryStorageError(f"Workspace is incompatible with recovery: {exc}") from exc
        pending = PendingOperation(scope.identity, str(uuid4()), str(uuid4()), "mutation")
        scope.catalog.begin(pending)
        scope.pending = pending


def _publication_error(exc):
    from cerebro.core.profiles import ProfileError
    return ProfileError(
        "Recovery publication failed. Domain changes may already be committed. "
        "Do not repeat the original operation; re-establish recovery protection before further mutations.",
        "recovery_publication_failed", details={"domain_changes_may_be_committed": True,
                                               "recovery_error": str(exc)})


@contextmanager
def _new_workspace_directory(root):
    from cerebro import workspace_recovery as backup
    from cerebro.core import profiles

    canonical = root.resolve(strict=True)
    if canonical != root:
        raise profiles.ProfileError("Use a canonical workspace directory.", "unsafe_path")
    with backup._open_dir(canonical) as fd, profiles._workspace_lock(fd):
        profiles._check_directory(os.fstat(fd), private=False)
        if os.path.lexists(canonical / ".cerebro/profile.json"):
            raise profiles.ProfileError("Workspace registration appeared during initialization.", "registration_race")
        yield canonical, None


@contextmanager
def mutation_scope(root, *, storage=None, new_identity=None, require_unclaimed_path=False):
    """Hold ordered UUID/workspace locks through one durable logical mutation.

    Pure reads acquire locks but create no baseline, intent or generation.
    The initial baseline and intent are prepared lazily by ``before_change``.
    """
    if _INTERNAL.get():
        yield None
        return
    from cerebro.core import profiles
    from cerebro.recovery_storage import RecoveryStorage, RecoveryStorageError
    from cerebro.recovery_snapshots import _snapshot_locked
    from cerebro.workspace_recovery import RecoveryError

    root = Path(root).absolute()
    active = _ACTIVE.get()
    if active is not None:
        if active.root != root:
            raise profiles.ProfileError("Nested mutation scopes must use the same workspace.", "mutation_workspace_conflict")
        yield active
        return
    root = profiles.resolve_workspace(root)
    if new_identity is None:
        profiles.require_registration(root)
    else:
        with _new_workspace_directory(root):
            try:
                _fingerprint(root)
            except (OSError, RecoveryError) as exc:
                raise RecoveryStorageError(f"Workspace cannot be safely captured: {root}: {exc}") from exc
    storage = RecoveryStorage() if storage is None else storage
    with recovery_internal():
        if new_identity is None:
            identity = storage.register(root)
        else:
            identity = storage.register_new(root, new_identity, require_unclaimed_path=require_unclaimed_path)
    with storage.workspace(identity) as catalog:
        with recovery_internal():
            directory = (profiles._workspace_directory(root) if new_identity is None
                         else _new_workspace_directory(root))
            canonical, private_fd = directory.__enter__()
        try:
            if new_identity is None:
                registration = profiles._read_registration(private_fd, canonical)
                if str(UUID(registration["profile_id"])) != identity:
                    raise profiles.ProfileError("Workspace identity changed before mutation.", "profile_mismatch")
            automatic_backup = catalog.retention().automatic_backup
            try:
                initial = _fingerprint(canonical) if automatic_backup else None
            except (OSError, RecoveryError) as exc:
                # Let the domain validate its own paths before refusing writes.
                scope = _Scope(canonical, storage, catalog, identity, None, new_identity is not None,
                               inspection_error=exc)
            else:
                scope = _Scope(canonical, storage, catalog, identity, initial, new_identity is not None,
                               automatic_backup=automatic_backup)
            token = _ACTIVE.set(scope)
            domain_error = None
            changed = False
            try:
                try:
                    yield scope
                except BaseException as exc:
                    domain_error = exc
                    raise
                finally:
                    with recovery_internal():
                        try:
                            changed = scope.initial is not None and _fingerprint(canonical) != scope.initial
                            if changed and scope.pending is None:
                                # An unsupported writer bypassed the preparation gate.
                                # Freeze the workspace rather than acknowledge success.
                                from cerebro.recovery_storage import PendingOperation
                                scope.pending = PendingOperation(identity, str(uuid4()), str(uuid4()), "mutation")
                                catalog.begin(scope.pending)
                                raise ValueError("Persistent change bypassed recovery preparation.")
                            if scope.shared:
                                from cerebro.application.definitions.record_recovery import (
                                    _finish_unchanged, _protect_workspace,
                                )

                                if changed:
                                    _pending_update(scope, "source_committed")
                                    scope.generation = _protect_workspace(storage, catalog, pending=scope.pending)
                                else:
                                    _finish_unchanged(catalog, scope.pending)
                            elif scope.pending is not None:
                                if changed:
                                    _pending_update(scope, "source_committed")
                                    scope.generation = _snapshot_locked(
                                        canonical, storage=storage, catalog=catalog,
                                        generation_id=scope.pending.generation_id, include_pending=False)
                                    _pending_update(scope, "generation_published")
                                _clear_pending(scope)
                        except BaseException as exc:
                            # Fingerprint/validation may fail before a changed
                            # decision. Preserve an intent rather than unblock a
                            # possibly committed operation on the next request.
                            if scope.pending is None:
                                from cerebro.recovery_storage import PendingOperation
                                pending = PendingOperation(identity, str(uuid4()), str(uuid4()), "mutation")
                                try:
                                    if catalog.pending() is None:
                                        catalog.begin(pending)
                                        scope.pending = pending
                                except (OSError, ValueError, profiles.ProfileError):
                                    pass
                            raise _publication_error(exc) from exc
                    if changed and domain_error is not None and scope.generation is not None:
                        code = getattr(domain_error, "code", None)
                        if code == "graph_sync_pending":
                            # A pending delivery can follow either a commit or an
                            # idempotent retry. Keep the domain response stable.
                            if isinstance(domain_error, profiles.RecoveryAnnotatedGraphError):
                                domain_error.details = {
                                    **(domain_error.details or {}),
                                    "recovery_published": True,
                                    "generation_id": scope.generation["generation_id"],
                                    "original_code": code,
                                }
                        elif code not in {
                            "context_incomplete", "context_uncertain", "duplicate_contact",
                            "module_uninstall_failed", "module_changed",
                        }:
                            raise profiles.ProfileError(
                                "Operation failed after committed changes; current state is durably protected. "
                                "Do not repeat the original operation automatically. " + str(domain_error),
                                "mutation_partial_commit", details={
                                    **(getattr(domain_error, "details", None) or {}),
                                    "domain_changes_may_be_committed": True,
                                    "recovery_published": True,
                                    "generation_id": scope.generation["generation_id"],
                                    "original_error": str(domain_error),
                                    "original_code": code,
                                }) from domain_error
            finally:
                _ACTIVE.reset(token)
        finally:
            with recovery_internal():
                directory.__exit__(None, None, None)


def protect(function):
    """Wrap a root-taking service function in a nestable logical scope."""
    signature = inspect.signature(function)
    root_name = next(iter(signature.parameters))

    @wraps(function)
    def protected(*args, **kwargs):
        bound = signature.bind(*args, **kwargs)
        bound.apply_defaults()
        with mutation_scope(bound.arguments[root_name]):
            return function(*args, **kwargs)

    return protected


def reestablish_protection(root, *, storage=None):
    """Explicitly protect current committed state without replaying domain work."""
    from cerebro.core import profiles
    from cerebro.recovery_storage import RecoveryStorage
    from cerebro.recovery_snapshots import _snapshot_locked

    if _ACTIVE.get() is not None:
        raise profiles.ProfileError("Re-establish recovery outside a mutation scope.", "mutation_scope_active")
    storage = RecoveryStorage() if storage is None else storage
    with recovery_internal():
        identity = storage.register(Path(root))
        with storage.workspace(identity) as catalog, profiles._workspace_directory(Path(root)):
            if catalog._shared():
                from cerebro.application.definitions.record_recovery import _protect_workspace

                return _protect_workspace(storage, catalog, resolve=True)
            pending = catalog._ordinary_pending()
            result = _snapshot_locked(Path(root), storage=storage, catalog=catalog, include_pending=False)
            if pending is not None:
                scope = _Scope(Path(root), storage, catalog, identity, "", pending=pending)
                _clear_pending(scope)
            return result


def before_path_change(directory_fd):
    """Prepare writes in the active workspace, excluding central metadata."""
    if is_internal():
        return
    scope = _ACTIVE.get()
    if scope is not None:
        path = Path(os.readlink(f"/proc/self/fd/{directory_fd}"))
        if path.is_relative_to(scope.root):
            before_change()


def current_scope():
    """Return the active logical operation for bootstrap composition."""
    return _ACTIVE.get()
