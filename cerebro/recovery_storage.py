"""REC-1 storage contracts; no mutation hooks, snapshots or restore execution."""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass
import fcntl
import json
import os
from pathlib import Path
import re
import stat
import time
from types import MappingProxyType
from uuid import UUID

from cerebro.core import modules, profiles
from cerebro.core.modules import _publish_file, _read_file
from cerebro.core.workspaces import user_resource


FORMAT_VERSION = 1
_LOCK_TIMEOUT = 5.0
_LOCK_POLL_INTERVAL = 0.05
_DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_ACTIVE = ContextVar("recovery_locks", default=())
_RECORD_CHECKPOINT = "record-checkpoint.json"
_RECORD_JOURNAL = "record-journal"
_RECORD_GENERATION = "record-generation.json"
_RECORD_PUBLICATION = "record_publication"
_RECORD_EVIDENCE_PREFIXES = (
    "record-parent-", "record-completed-", "record-open-", "record-generation-", "record-restore-",
)


def _has_record_evidence(fd):
    return any(name in {_RECORD_CHECKPOINT, _RECORD_JOURNAL, _RECORD_GENERATION}
               or name.startswith(_RECORD_EVIDENCE_PREFIXES) for name in os.listdir(fd))


class RecoveryStorageError(profiles.ProfileError, ValueError):
    """Unsafe storage, incompatible metadata or invalid lock ordering."""

    def __init__(self, message, code="recovery_initialization_failed", *, domain_changes_may_be_committed=False):
        super().__init__(message, code, details={"domain_changes_may_be_committed": domain_changes_may_be_committed})


class UnsafeStorageAncestor(RecoveryStorageError):
    def __init__(self, path, mode, directory):
        super().__init__(f"Unsafe storage ancestor: {path} (mode {stat.S_IMODE(mode):04o}).")
        self.path = path
        self.directory = directory


def _uuid(value):
    if not isinstance(value, str) or str(UUID(value)) != value:
        raise RecoveryStorageError("Use a canonical lowercase UUID.")
    return value


def _path(value, *, inspect_source=True):
    path = Path(value)
    if (not path.is_absolute() or any(c in str(value) for c in "\0\r\n")
            or ".." in path.parts or (inspect_source and path.resolve() != path)):
        raise RecoveryStorageError("Use an absolute canonical path without symbolic links.")
    return path


def _separate(workspace, storage):
    if workspace.is_relative_to(storage) or storage.is_relative_to(workspace):
        raise RecoveryStorageError("Workspace and recovery storage must not overlap.")


@dataclass(frozen=True)
class RetentionSettings:
    """Effective workspace policy, including defaults for older catalogs."""

    automatic_backup: bool = True
    automatic_cleanup: bool = False
    keep_last: int = 20
    daily_days: int = 7
    weekly_weeks: int = 4
    monthly_months: int = 12
    protected_generation_ids: tuple[str, ...] = ()

    def __post_init__(self):
        if any(type(value) is not bool for value in (self.automatic_backup, self.automatic_cleanup)):
            raise RecoveryStorageError("Automatic backup and cleanup settings must be boolean.")
        for value in (self.keep_last, self.daily_days, self.weekly_weeks, self.monthly_months):
            if type(value) is not int or value < 0:
                raise RecoveryStorageError("Retention limits must be non-negative integers.")
        if type(self.protected_generation_ids) is not tuple:
            raise RecoveryStorageError("Invalid protected generation list.")
        for identity in self.protected_generation_ids:
            _uuid(identity)
        if len(set(self.protected_generation_ids)) != len(self.protected_generation_ids):
            raise RecoveryStorageError("Duplicate protected generation IDs.")


@dataclass(frozen=True)
class GenerationManifest:
    """Immutable v1 metadata for a future verified offline backup payload.

    Publication will require fsync of payload, manifest, generation directory,
    non-overwriting rename and parent fsync before acknowledging a mutation.
    Merely constructing or storing metadata is never publication.
    """

    workspace_id: str
    generation_id: str
    workspace_path: str
    archive_sha256: str
    archive_size: int
    parent_generation: str | None = None
    format_version: int = FORMAT_VERSION
    archive: str = "workspace.tar"

    def __post_init__(self):
        _uuid(self.workspace_id)
        _uuid(self.generation_id)
        _path(self.workspace_path)
        if self.parent_generation is not None:
            _uuid(self.parent_generation)
        if (type(self.format_version) is not int or self.format_version != FORMAT_VERSION
                or self.archive != "workspace.tar"
                or not isinstance(self.archive_sha256, str)
                or not re.fullmatch(r"[0-9a-f]{64}", self.archive_sha256)
                or type(self.archive_size) is not int or self.archive_size < 0
                or self.parent_generation == self.generation_id):
            raise RecoveryStorageError("Invalid or unsupported generation manifest.")


@dataclass(frozen=True)
class PendingOperation:
    """Central intent, never proof of a successful mutation or generation."""

    _KINDS = ("mutation", "snapshot", "restore")

    workspace_id: str
    operation_id: str
    generation_id: str
    kind: str
    phase: str = "prepared"
    format_version: int = FORMAT_VERSION

    def __post_init__(self):
        for value in (self.workspace_id, self.operation_id, self.generation_id):
            _uuid(value)
        if (type(self.format_version) is not int or self.format_version != FORMAT_VERSION
                or self.kind not in self._KINDS
                or self.phase not in ("prepared", "source_committed", "generation_published")):
            raise RecoveryStorageError("Invalid or unsupported pending operation.")


@dataclass(frozen=True, kw_only=True)
class _RecordPendingOperation(PendingOperation):
    _KINDS = (_RECORD_PUBLICATION,)

    checkpoint_digest: str
    transition_digest: str

    def __post_init__(self):
        super().__post_init__()
        pins = (self.checkpoint_digest, self.transition_digest)
        if self.phase != "prepared" or any(
            type(pin) is not str or not re.fullmatch(r"[0-9a-f]{64}", pin) for pin in pins
        ):
            raise RecoveryStorageError("Invalid declarative publication binding.")


@contextmanager
def _directory(path, *, create=False, private=True):
    """Walk from / through pinned, non-symlink ancestors; never chmod existing data."""
    fd = os.open("/", _DIRECTORY)
    system_uid = os.fstat(fd).st_uid
    component = Path("/")
    try:
        for index, part in enumerate(path.parts[1:]):
            component /= part
            if create:
                try:
                    os.mkdir(part, mode=0o700, dir_fd=fd)
                except FileExistsError:
                    pass
                # Also sync existing entries: a prior failed fsync may have left
                # a visible directory whose creation was never durably recorded.
                os.fsync(fd)
            child = os.open(part, _DIRECTORY, dir_fd=fd)
            os.close(fd)
            fd = child
            info = os.fstat(fd)
            # Shared sticky /tmp is allowed for disposable tests. Other writable
            # ancestors and ancestors belonging to another ordinary uid fail.
            if (info.st_uid not in (system_uid, os.getuid())
                    or info.st_mode & 0o022 and not (info.st_uid == system_uid and info.st_mode & stat.S_ISVTX)):
                raise UnsafeStorageAncestor(component, info.st_mode, path)
            if component == Path.home() / ".cerebro" or index == len(path.parts) - 2:
                profiles._check_directory(info, private=private or component == Path.home() / ".cerebro", path=component)
        yield fd
    finally:
        os.close(fd)


@contextmanager
def _lock(fd, identity):
    active = _ACTIVE.get()
    if profiles._ACTIVE_WORKSPACE_LOCKS.get() or identity in active:
        raise RecoveryStorageError("Lock order: catalog, UUID, workspace; recovery locks are not reentrant.")
    if active and (identity == "catalog" or active != ("catalog",)):
        raise RecoveryStorageError("Acquire at most one UUID lock after the catalog lock.")
    deadline = time.monotonic() + _LOCK_TIMEOUT
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except BlockingIOError as exc:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RecoveryStorageError("Recovery storage is busy; retry after the active operation.",
                                           "recovery_busy") from exc
            time.sleep(min(remaining, _LOCK_POLL_INTERVAL))
    token = _ACTIVE.set((*active, identity))
    try:
        yield
    finally:
        _ACTIVE.reset(token)
        fcntl.flock(fd, fcntl.LOCK_UN)


def _json(record):
    return (json.dumps(record, sort_keys=True, ensure_ascii=False) + "\n").encode()


def _read(fd, name):
    value = _read_file(fd, name, missing=True)
    if value is None:
        return None
    try:
        record = json.loads(value[0])
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise RecoveryStorageError("Invalid recovery metadata; no repair was attempted.") from exc
    if not isinstance(record, dict):
        raise RecoveryStorageError("Recovery metadata must be a JSON object; no repair was attempted.")
    return record


class RecoveryStorage:
    """Per-user central storage, independent of installation and workspace paths."""

    def __init__(self):
        self.root = _path(user_resource("recovery", "XDG_STATE_HOME", ".local/state"))

    def _format(self, directory_fd):
        try:
            return _read(directory_fd, "format.json")
        except (OSError, profiles.ProfileError) as exc:
            raise RecoveryStorageError(f"Cannot read Recovery format at {self.root / 'format.json'}: {exc}") from exc

    @contextmanager
    def _root(self, *, create=False):
        if os.getuid() == 0 or os.getuid() != os.geteuid():
            raise RecoveryStorageError("Recovery storage requires an ordinary user without sudo.")
        with _directory(self.root, create=create) as fd:
            version = self._format(fd)
            expected = {"format_version": FORMAT_VERSION, "uid": os.getuid()}
            if version is None and create:
                # Serialize initial format creation using the persistent root inode.
                with _lock(fd, "catalog"):
                    version = self._format(fd)
                    if version is None:
                        if os.listdir(fd):
                            raise RecoveryStorageError(f"Missing format.json in nonempty Recovery directory: {self.root}")
                        _publish_file(fd, "format.json", _json(expected))
                        version = expected
            if version != expected or any(type(version[k]) is not int for k in expected):
                raise RecoveryStorageError(f"Unsupported recovery format or owner: {self.root}")
            yield fd

    @contextmanager
    def workspace(self, workspace_id):
        """Open an existing catalog entry by UUID, even if its source is gone."""
        workspace_id = _uuid(workspace_id)
        with self._root(), _directory(self.root / workspace_id) as fd, _lock(fd, workspace_id):
            entry = _read(fd, "catalog.json")
            self._validate_entry(entry, workspace_id)
            workspace = WorkspaceRecovery(fd, entry)
            try:
                yield workspace
            finally:
                workspace._fd = None

    def _validate_entry(self, entry, workspace_id, *, inspect_source=True):
        if (not isinstance(entry, dict) or set(entry) != {"format_version", "workspace_id", "workspace_path", "uid"}
                or type(entry["format_version"]) is not int or entry["format_version"] != FORMAT_VERSION
                or type(entry["uid"]) is not int or entry["uid"] != os.getuid()
                or entry["workspace_id"] != workspace_id):
            raise RecoveryStorageError("Invalid recovery catalog entry.")
        _separate(_path(entry["workspace_path"], inspect_source=inspect_source), self.root)

    def catalog(self):
        """Discover recorded UUIDs without consulting source directories."""
        with self._root() as fd, _lock(fd, "catalog"):
            return list(self._catalog_entries(fd))

    def _catalog_entries(self, catalog_fd):
        # Catalog entries are immutable and published under the catalog lock.
        for name in sorted(os.listdir(catalog_fd)):
            if name == "format.json" or name.startswith(".module-"):
                continue
            try:
                identity = _uuid(name)
                with modules._child(catalog_fd, identity) as entry_fd:
                    entry = _read(entry_fd, "catalog.json")
                self._validate_entry(entry, identity, inspect_source=False)
            except (OSError, ValueError, TypeError, profiles.ProfileError) as exc:
                raise RecoveryStorageError(f"Cannot validate Recovery catalog entry {self.root / name}: {exc}") from exc
            yield entry

    def register(self, workspace):
        """Explicitly register an existing workspace; never modify its data."""
        workspace = _path(workspace)
        _separate(workspace, self.root)
        if profiles._ACTIVE_WORKSPACE_LOCKS.get() or _ACTIVE.get():
            raise RecoveryStorageError("Register recovery before acquiring workspace locks.")
        # Read identity without holding a workspace lock across central lock acquisition.
        from cerebro.mutation import recovery_internal
        with recovery_internal():
            identity = str(UUID(profiles.require_registration(workspace)["profile_id"]))
        _uuid(identity)
        self._check_physical_layout(workspace)
        with self._root(create=True) as root_fd, _lock(root_fd, "catalog"):
            if identity not in os.listdir(root_fd):
                # A changed registration must not silently start an ordinary
                # history at a path still bound to a shared checkpoint.
                for entry in self._catalog_entries(root_fd):
                    if entry["workspace_path"] == str(workspace):
                        with modules._child(root_fd, entry["workspace_id"]) as existing_fd:
                            if _has_record_evidence(existing_fd):
                                raise RecoveryStorageError(
                                    "Workspace identity conflicts with shared Recovery history. "
                                    "Preserve both bindings for inspection.", "profile_mismatch")
            with _directory(self.root / identity, create=True) as fd, _lock(fd, identity):
                # Revalidate under ordered locks before publishing the path binding.
                with recovery_internal():
                    current_identity = str(UUID(profiles.require_registration(workspace)["profile_id"]))
                if current_identity != identity:
                    raise RecoveryStorageError("Workspace identity changed during registration.")
                expected = {"format_version": FORMAT_VERSION, "workspace_id": identity,
                            "workspace_path": str(workspace), "uid": os.getuid()}
                existing = _read(fd, "catalog.json")
                if existing is None:
                    if _has_record_evidence(fd):
                        raise RecoveryStorageError(
                            "Shared Recovery registration is missing. Preserve the catalog for inspection.",
                            "profile_mismatch")
                    _publish_file(fd, "catalog.json", _json(expected))
                else:
                    self._validate_entry(existing, identity)
                    if existing != expected:
                        raise RecoveryStorageError("Recovery UUID already belongs to another workspace binding.", "profile_mismatch")
                os.fsync(fd)
        return identity

    def register_new(self, workspace, identity, *, require_unclaimed_path=False):
        """Reserve a bootstrap UUID before creating workspace registration."""
        workspace = _path(workspace)
        identity = _uuid(identity)
        _separate(workspace, self.root)
        self._check_physical_layout(workspace)
        with self._root(create=True) as root_fd, _lock(root_fd, "catalog"):
            if os.path.lexists(workspace / ".cerebro/profile.json"):
                raise RecoveryStorageError("Workspace is already registered.", "registration_race")
            if require_unclaimed_path:
                for entry in self._catalog_entries(root_fd):
                    if entry["workspace_path"] == str(workspace) and entry["workspace_id"] != identity:
                        raise RecoveryStorageError(
                            f"Recovery already records {workspace} with identity {entry['workspace_id']}. "
                            "Inspect its recovery history before initializing.", "recovery_identity_conflict")
            with _directory(self.root / identity, create=True) as fd, _lock(fd, identity):
                expected = {"format_version": FORMAT_VERSION, "workspace_id": identity,
                            "workspace_path": str(workspace), "uid": os.getuid()}
                existing = _read(fd, "catalog.json")
                if existing is None:
                    _publish_file(fd, "catalog.json", _json(expected))
                elif existing != expected:
                    raise RecoveryStorageError("Bootstrap recovery UUID already exists.")
                os.fsync(fd)
        return identity

    def _check_physical_layout(self, workspace):
        # Reuse backup's physical containment/mount checks. This scans directory
        # metadata only, before creating central state; no payload is captured.
        from cerebro.workspace_recovery import _check_external_destination, _mount_id

        ancestor = self.root
        while not ancestor.exists():
            ancestor = ancestor.parent
        with _directory(workspace, private=False) as source_fd:
            _check_external_destination(source_fd, ancestor.stat(), _mount_id(source_fd))
            if self.root.exists():
                with _directory(self.root) as storage_fd:
                    _check_external_destination(storage_fd, os.fstat(source_fd), _mount_id(storage_fd))


class WorkspaceRecovery:
    """Methods require the enclosing RecoveryStorage.workspace context."""

    def __init__(self, fd, entry):
        self._fd = fd
        self.entry = MappingProxyType(entry)

    def retention(self):
        if self._fd is None:
            raise RecoveryStorageError("Recovery access requires an active UUID lock context.")
        record = _read(self._fd, "retention.json")
        if record is None:
            return RetentionSettings()
        if (type(record.get("format_version")) is not int or record["format_version"] != 1
                or record.get("workspace_id") != self.entry["workspace_id"]
                or set(record) != {"format_version", "workspace_id", *RetentionSettings.__dataclass_fields__}
                or type(record["protected_generation_ids"]) is not list):
            raise RecoveryStorageError("Invalid or unsupported workspace retention metadata.")
        del record["format_version"], record["workspace_id"]
        record["protected_generation_ids"] = tuple(record["protected_generation_ids"])
        return RetentionSettings(**record)

    def _save_retention(self, settings):
        if self._fd is None:
            raise RecoveryStorageError("Recovery access requires an active UUID lock context.")
        content = _json({
            "format_version": 1, "workspace_id": self.entry["workspace_id"], **asdict(settings),
        })
        if len(content) > modules.MAX_FILE_SIZE:
            raise RecoveryStorageError("Workspace retention metadata exceeds the supported size.")
        _publish_file(self._fd, "retention.json", content, replace=True)

    def pending(self):
        return self._unresolved(*self._operation_records())

    def _unresolved(self, pending, resolved):
        if pending is not None and resolved == pending:
            # A previous completion rename may have returned an fsync error.
            os.fsync(self._fd)
            return None
        return pending

    def _operation_records(self):
        if self._fd is None:
            raise RecoveryStorageError("Recovery access requires an active UUID lock context.")
        record = _read(self._fd, "pending.json")
        completed = _read(self._fd, "completion.json")

        def parse(value, label):
            if value is None:
                return None
            try:
                intent_type = _RecordPendingOperation if value.get("kind") == _RECORD_PUBLICATION else PendingOperation
                operation = intent_type(**value)
            except (TypeError, ValueError) as exc:
                raise RecoveryStorageError(f"Invalid Recovery {label} metadata.") from exc
            if operation.workspace_id != self.entry["workspace_id"]:
                raise RecoveryStorageError(f"Recovery {label} belongs to another workspace.")
            return operation

        pending = parse(record, "pending operation")
        resolved = parse(completed, "completion")
        if pending is None and resolved is not None:
            raise RecoveryStorageError("Recovery completion has no corresponding intent.")
        if _has_record_evidence(self._fd):
            for name, operation in (("pending.json", pending), ("completion.json", resolved)):
                if operation is not None and _read_file(self._fd, name)[0] != _json(asdict(operation)):
                    raise RecoveryStorageError("Noncanonical shared Recovery intent. Preserve the catalog for inspection.")
        return pending, resolved

    def _shared(self):
        if self._fd is None:
            raise RecoveryStorageError("Recovery access requires an active UUID lock context.")
        return _has_record_evidence(self._fd) or any(
            isinstance(item, _RecordPendingOperation) for item in self._operation_records()
        )

    def _ordinary_pending(self):
        # Only for callers that cannot validate or advance the record journal
        # (including first enrollment, ordinary completion and history deletion).
        if self._shared():
            raise RecoveryStorageError("Declarative publication requires a verified Recovery generation. "
                                       "Preserve the catalog and workspace. Do not replay a possible write.",
                                       "declarative_publication_pending", domain_changes_may_be_committed=True)
        return self.pending()

    def begin(self, pending):
        if not isinstance(pending, PendingOperation) or pending.phase != "prepared":
            raise RecoveryStorageError("Begin requires a prepared pending operation.")
        if pending.workspace_id != self.entry["workspace_id"]:
            raise RecoveryStorageError("Pending operation belongs to another workspace.")
        current = self.pending() if pending.kind == _RECORD_PUBLICATION else self._ordinary_pending()
        if current is not None:
            raise RecoveryStorageError("A pending operation already exists; preserve it for reconciliation.")
        _publish_file(self._fd, "pending.json", _json(asdict(pending)), replace=True)

    def complete(self, pending):
        # Keep the intent durable until its matching completion is published.
        current = self._ordinary_pending()
        if pending is None or current != pending:
            raise RecoveryStorageError("Recovery pending intent changed before completion.")
        modules._publish_file(self._fd, "completion.json", _json(asdict(pending)), replace=True)
