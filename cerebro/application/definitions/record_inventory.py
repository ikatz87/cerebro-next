"""Host-only inspection and scoped read access to D1 workspace databases."""

from contextlib import ExitStack, closing, contextmanager
from dataclasses import asdict, dataclass
from hashlib import sha256
import os
from pathlib import Path
import sqlite3

from cerebro.application.definitions.record_pilot import RecordPilot, _READ
from cerebro.application.definitions.record_storage import reject
from cerebro.application.definitions.record_validation import _DIGEST, _INVALID, require, validate_record_storage
from cerebro.application.definitions.types import QUALIFIED_ID
from cerebro.application.operations import Effect
from cerebro.core import profiles
from cerebro.module_sdk import ModuleError
from cerebro.workspace_recovery import RecoveryError, _absolute, _check_locked_path, _mount_id, _open_dir


_PRIVATE = ".cerebro"
_DATABASES = "declarative-records"


@dataclass(frozen=True)
class ExpectedRecordDatabase:
    """A host-pinned database image and approved revisions starting at one."""

    module_id: str
    revision_digests: tuple[str, ...]
    database_digest: str
    storage_version: int = 1
    enabled: bool = True

    @property
    def filename(self):
        return sha256(self.module_id.encode("ascii")).hexdigest() + ".sqlite3"


@dataclass(frozen=True)
class RecordInventory:
    """Trusted workspace binding and exhaustive list of expected databases."""

    workspace: Path
    profile_id: str
    databases: tuple[ExpectedRecordDatabase, ...]
    graph_digest: str | None = None
    delivered: tuple[tuple[str, int], ...] = ()


def _database_pins(inventory):
    pins = []
    for entry in inventory.databases:
        item = asdict(entry)
        if entry.enabled:
            del item["enabled"]
        pins.append(item)
    return pins


def _expected(inventory):
    require(isinstance(inventory.workspace, Path) and inventory.workspace.is_absolute()
            and type(inventory.profile_id) is str and inventory.profile_id
            and type(inventory.databases) is tuple)
    expected = {}
    for entry in inventory.databases:
        require(isinstance(entry, ExpectedRecordDatabase) and type(entry.module_id) is str
                and QUALIFIED_ID.fullmatch(entry.module_id) and entry.module_id.startswith(("demo.", "user."))
                and type(entry.storage_version) is int and entry.storage_version == 1
                and type(entry.enabled) is bool
                and type(entry.database_digest) is str and _DIGEST.fullmatch(entry.database_digest)
                and type(entry.revision_digests) is tuple and 0 < len(entry.revision_digests) < 2**31
                and all(type(digest) is str and _DIGEST.fullmatch(digest) for digest in entry.revision_digests))
        filename = entry.filename
        require(filename not in expected)
        expected[filename] = entry
    require(inventory.graph_digest is None or (
        type(inventory.graph_digest) is str and _DIGEST.fullmatch(inventory.graph_digest)))
    require(type(inventory.delivered) is tuple and (inventory.graph_digest is not None or not inventory.delivered))
    module_ids = {entry.module_id for entry in expected.values()}
    require(all(type(item) is tuple and len(item) == 2 and type(item[0]) is str
                and item[0] in module_ids and type(item[1]) is int and item[1] > 0 for item in inventory.delivered))
    require(tuple(sorted(dict(inventory.delivered).items())) == inventory.delivered)
    return expected


def _stamp(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_nlink,
            info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _unchanged(entries):
    for parent, name, fd, initial in entries:
        require(_stamp(os.fstat(fd)) == initial)
        if parent is not None:
            require(_stamp(os.stat(name, dir_fd=parent, follow_symlinks=False)) == initial)


def _open_private(stack, workspace, expected, pinned, *, allow_extra=()):
    root = stack.enter_context(_open_dir(workspace, noatime=True))
    profiles._check_directory(os.fstat(root), private=False)
    _check_locked_path(workspace, root)
    mount = _mount_id(root)
    pinned.append((None, None, root, _stamp(os.fstat(root))))
    parent = root
    for name in (_PRIVATE, _DATABASES):
        try:
            fd = stack.enter_context(_open_dir(name, noatime=True, dir_fd=parent))
        except FileNotFoundError:
            require(not expected)
            return root, None, mount
        info = os.fstat(fd)
        profiles._check_directory(info, private=True)
        require(_mount_id(fd) == mount and not info.st_mode & 0o7000)
        pinned.append((parent, name, fd, _stamp(info)))
        parent = fd
    members = set(os.listdir(parent))
    require(expected.keys() <= members <= expected.keys() | set(allow_extra))
    return root, parent, mount


def _read_private_file(stack, directory, filename, mount, pinned, *, max_size=None):
    fd = os.open(filename, os.O_PATH | os.O_NOFOLLOW, dir_fd=directory)
    stack.callback(os.close, fd)
    info = os.fstat(fd)
    profiles._check_file(info)
    require(_mount_id(fd) == mount and not info.st_mode & 0o7000
            and (max_size is None or info.st_size <= max_size))
    pinned.append((directory, filename, fd, _stamp(info)))
    # Open only the already inspected inode, even if its directory entry moved.
    reader = os.open(f"/proc/self/fd/{fd}", os.O_RDONLY | os.O_NOATIME)
    with os.fdopen(reader, "rb") as stream:
        require(_stamp(os.fstat(reader)) == _stamp(info))
        content = stream.read(info.st_size + 1)
    require(len(content) == info.st_size)
    _unchanged(pinned)
    return content


def _open_image(stack, content, entry, *, writable=False):
    require(len(content) >= 100
            and content.startswith(b"SQLite format 3\x00") and content[18:20] == b"\x01\x01")
    require(sha256(content).hexdigest() == entry.database_digest)
    page_size = int.from_bytes(content[16:18], "big")
    if page_size == 1:
        page_size = 65_536
    require(512 <= page_size <= 65_536 and page_size & (page_size - 1) == 0
            and len(content) % page_size == 0)
    db = stack.enter_context(closing(sqlite3.connect(":memory:", isolation_level=None)))
    db.execute("PRAGMA temp_store=MEMORY")
    db.deserialize(content)
    db.execute("PRAGMA trusted_schema=OFF")
    if not writable:
        db.execute("PRAGMA query_only=ON")
    require(db.execute("PRAGMA main.page_count").fetchone() == (len(content) // page_size,))
    return db


def _read_database(stack, directory, entry, mount, pinned):
    content = _read_private_file(stack, directory, entry.filename, mount, pinned)
    return _open_image(stack, content, entry)


def _deny_write(*args):
    reject("operation_unavailable")


class _ReadPilot(RecordPilot):
    def _bindings(self, document):
        for contract, handler in super()._bindings(document):
            yield contract, handler if contract.effect is Effect.READ else _deny_write


class RecordReadView:
    """Scoped D1 reads by exact identity, with current caller authorization."""

    def __init__(self, modules):
        self._modules = modules

    def _module(self, module_id, authority, *, use=True):
        pilot = self._modules.get(module_id) if type(module_id) is str else None
        if pilot is None:
            reject("operation_unavailable")
        if use:
            pilot._authorize(authority, "definition.read", "definition.use")
        return pilot

    def export(self, module_id, *, authority, revision=None):
        return self._module(module_id, authority, use=False).export(authority, revision=revision)

    def revisions(self, module_id, *, authority):
        return self._module(module_id, authority, use=False).revisions(authority)

    def active_revision(self, module_id, *, authority):
        pilot = self._module(module_id, authority)
        pilot._authorize(authority, "effect.read")
        with pilot._storage.transaction():
            return pilot._storage.active_revision()

    def call(self, module_id, operation, inputs, *, revision, authority):
        if type(operation) is not str or operation not in _READ:
            reject("operation_unavailable")
        return self._module(module_id, authority).call(operation, inputs, revision=revision, authority=authority)

    def history(self, module_id, reference, *, revision, authority):
        return self._module(module_id, authority).history(reference, revision=revision, authority=authority)


def open_record_inventory(inventory: RecordInventory, registry):
    """Inspect a quiescent synthetic inventory outside registered workspaces."""
    return _open_record_inventory(inventory, registry, trusted_registered=False)


@contextmanager
def _open_record_inventory(inventory: RecordInventory, registry, *, trusted_registered):
    """Inspect pins supplied by a locked Recovery host or its staged validator."""
    with ExitStack() as databases:
        modules = {}
        try:
            expected = _expected(inventory)
            workspace = _absolute(inventory.workspace)
            with ExitStack() as files:
                pinned = []
                root, directory, mount = _open_private(files, workspace, expected, pinned)
                if not trusted_registered and len(pinned) > 1:
                    require("profile.json" not in os.listdir(pinned[1][2]))
                for entry in expected.values():
                    db = _read_database(databases, directory, entry, mount, pinned)
                    pilot = _ReadPilot(registry, db, profile_id=inventory.profile_id, module_id=entry.module_id)
                    validate_record_storage(pilot, entry.revision_digests)
                    if entry.enabled:
                        modules[entry.module_id] = pilot
                _check_locked_path(workspace, root)
                _unchanged(pinned)
        except (OSError, ValueError, TypeError, AttributeError, OverflowError, RecursionError, sqlite3.Error,
                ModuleError, RecoveryError, profiles.ProfileError):
            raise ModuleError("Declarative database inventory rejected.", _INVALID) from None
        enrolled = {entry.module_id for entry in inventory.databases}
        if trusted_registered:
            registry.discard_module_contracts(inventory.profile_id, enrolled)
        try:
            yield RecordReadView(modules)
        finally:
            registry.discard_module_contracts(inventory.profile_id, enrolled)
            modules.clear()
