"""Internal D2b1 publication, under a trusted host's exclusive access."""

from contextlib import ExitStack, closing, contextmanager
from dataclasses import dataclass, replace
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
from uuid import UUID, uuid4, uuid5

from cerebro.application.definitions.record_inventory import (
    _DATABASES, _PRIVATE, ExpectedRecordDatabase, RecordInventory, RecordReadView,
    _database_pins, _expected, _open_image, _open_private, _read_private_file, _stamp, _unchanged,
)
from cerebro.application.definitions.record_pilot import ModuleAvailabilityConfirmation, RecordPilot, _WRITES
from cerebro.application.definitions.record_storage import encode, reject
from cerebro.application.definitions.record_validation import _DIGEST, require, validate_record_storage
from cerebro.application.operations import OperationRegistry
from cerebro.core import modules, profiles
from cerebro.workspace_recovery import (
    _absolute, _check_locked_path, _mount_id, _open_dir, _rename_new,
)


_HEAD = "transition.json"
# Disjoint from every user/demo module ID. A workspace transition carries the
# same inventory and delivery cuts through an ordinary REC-3 generation.
_WORKSPACE = "workspace"


def _digest(content):
    return sha256(content).hexdigest()


def _workflow_operation(workspace_id, request_id):
    """Bind an ordinary REC-3 operation UUID to the full reviewed D1 key."""
    return str(uuid5(UUID(workspace_id), request_id))


def _uuid(value):
    require(type(value) is str and str(UUID(value)) == value)
    return value


@dataclass(frozen=True)
class RecordCheckpoint:
    """Inventory and trusted transition pin carried forward by the host."""

    inventory: RecordInventory
    transition_digest: str | None = None


@dataclass(frozen=True)
class PublicationIntent:
    """Exact identity and byte pin for the host's REC-3 integration hook."""

    workspace_id: str
    operation_id: str
    generation_id: str
    transition_digest: str


@dataclass(frozen=True)
class PublicationResult:
    checkpoint: RecordCheckpoint
    response: object


@dataclass(frozen=True)
class _Transition:
    workspace_id: str
    operation_id: str
    generation_id: str
    before: RecordCheckpoint
    after: RecordInventory
    module_id: str
    graph_parent: str | None = None
    graph_effect: str | None = None
    graph_modules: tuple[str, ...] = ()

    def payload(self):
        def inventory(value):
            result = {"workspace": str(value.workspace), "profile_id": value.profile_id,
                      "databases": _database_pins(value)}
            if value.graph_digest is not None:
                result.update(graph_digest=value.graph_digest, delivered=value.delivered)
            return result

        has_disabled = any(not entry.enabled for inventory in (self.before.inventory, self.after)
                           for entry in inventory.databases)
        return encode({
            "format": 3 if self.after.graph_digest is not None else 2 if has_disabled else 1,
            "workspace_id": self.workspace_id,
            "operation_id": self.operation_id, "generation_id": self.generation_id,
            "before": inventory(self.before.inventory), "parent": self.before.transition_digest,
            "after": inventory(self.after), "module_id": self.module_id,
            **({"graph_parent": self.graph_parent, "graph_effect": self.graph_effect,
                "graph_modules": self.graph_modules} if self.changes_graph() else {}),
        }).encode("ascii")

    def intent(self):
        return PublicationIntent(self.workspace_id, self.operation_id, self.generation_id, _digest(self.payload()))

    def checkpoint(self):
        return RecordCheckpoint(self.after, self.intent().transition_digest)

    def entries(self):
        previous = _expected(self.before.inventory)
        current = _expected(self.after)
        if self.module_id == _WORKSPACE:
            before = self.before.inventory
            require(self.after == replace(before, graph_digest=self.after.graph_digest)
                    and not self.graph_modules)
            if self.changes_graph():
                require(before.graph_digest is not None and self.after.graph_digest is not None
                        and self.graph_parent == before.graph_digest and self.graph_effect == "graph.sync")
            else:
                require(self.graph_parent is None and self.graph_effect is None)
            return None, None
        changed = [key for key in current if current[key].module_id == self.module_id]
        require(len(changed) == 1)
        filename = changed[0]
        if self.changes_graph():
            require(previous == current and self.after.databases == self.before.inventory.databases
                    and current[filename].enabled and self.after.graph_digest is not None)
            require(self.graph_parent is None or (
                type(self.graph_parent) is str and _DIGEST.fullmatch(self.graph_parent)))
            require(self.before.inventory.graph_digest in (None, self.graph_parent))
            modules_by_id = {entry.module_id: entry for entry in current.values()}
            require(self.graph_effect in ("graph.sync", "graph.link") and self.module_id in self.graph_modules
                    and tuple(sorted(set(self.graph_modules))) == self.graph_modules
                    and all(module in modules_by_id and modules_by_id[module].enabled for module in self.graph_modules))
            old_delivery = dict(self.before.inventory.delivered)
            new_delivery = dict(self.after.delivered)
            require({k: v for k, v in old_delivery.items() if k != self.module_id}
                    == {k: v for k, v in new_delivery.items() if k != self.module_id}
                    and new_delivery.get(self.module_id, 0) >= old_delivery.get(self.module_id, 0))
            if self.graph_effect == "graph.sync":
                require(self.graph_modules == (self.module_id,))
            else:
                require(self.before.inventory.delivered == self.after.delivered and len(self.graph_modules) <= 2)
            return current[filename], current[filename]
        require(self.graph_parent is None and self.graph_effect is None and not self.graph_modules)
        new = current.pop(filename)
        old = previous.pop(filename, None)
        require(previous == current and new != old)
        if old is not None and new.enabled != old.enabled:
            require(new == replace(old, enabled=new.enabled)
                    and self.after.databases == tuple(new if item == old else item
                                                      for item in self.before.inventory.databases))
            return old, new
        require(new.enabled)
        revisions = old.revision_digests if old else ()
        require(new.revision_digests[:len(revisions)] == revisions
                and len(revisions) <= len(new.revision_digests) <= len(revisions) + 1)
        require(old is None or old.database_digest != new.database_digest)
        return old, new

    def changes_availability(self):
        old, new = self.entries()
        return old is not None and new.enabled != old.enabled

    def changes_graph(self):
        return (self.before.inventory.graph_digest, self.before.inventory.delivered) != (
            self.after.graph_digest, self.after.delivered)


def _inventory(raw):
    return RecordInventory(Path(raw["workspace"]), raw["profile_id"], tuple(
        ExpectedRecordDatabase(item["module_id"], tuple(item["revision_digests"]),
                               item["database_digest"], item["storage_version"], item.get("enabled", True))
        for item in raw["databases"]
    ), raw.get("graph_digest"), tuple(tuple(item) for item in raw.get("delivered", ())))


def _parse(content):
    try:
        raw = json.loads(content)
        transition = _Transition(
            _uuid(raw["workspace_id"]), _uuid(raw["operation_id"]), _uuid(raw["generation_id"]),
            RecordCheckpoint(_inventory(raw["before"]), raw["parent"]), _inventory(raw["after"]), raw["module_id"],
            raw.get("graph_parent"), raw.get("graph_effect"), tuple(raw.get("graph_modules", ())),
        )
        require(content == transition.payload())
    except (KeyError, ValueError, TypeError, AttributeError, RecursionError):
        reject("invalid_declarative_inventory")
    return transition


def _archive_name(transition, role):
    return f"{transition.generation_id}.{role}.sqlite3"


def _manifest_name(transition):
    return f"{transition.generation_id}.transition.json"


@contextmanager
def _active(inventory):
    """Pin and verify the exact D2a inventory; retain only the selected image."""
    with ExitStack() as files:
        pinned = []
        expected = _expected(inventory)
        workspace = _absolute(inventory.workspace)
        root, directory, mount = _open_private(files, workspace, expected, pinned)
        yield files, pinned, root, directory, mount, expected
        _check_locked_path(workspace, root)
        _unchanged(pinned)


def _validate_image(stack, image, entry, profile_id, *, writable=False, registry=None):
    db = _open_image(stack, image, entry, writable=writable)
    pilot = RecordPilot(OperationRegistry() if registry is None else registry, db,
                        profile_id=profile_id, module_id=entry.module_id)
    validate_record_storage(pilot, entry.revision_digests)
    return pilot


def _inspect(inventory, selected=None):
    image = None
    with _active(inventory) as (files, pinned, _, directory, mount, expected):
        for entry in expected.values():
            content = _read_private_file(files, directory, entry.filename, mount, pinned)
            with ExitStack() as database:
                _validate_image(database, content, entry, inventory.profile_id)
            if entry.module_id == selected:
                image = content
    if inventory.graph_digest is not None:
        from .record_graph import read_graph_image
        graph = read_graph_image(inventory.workspace)
        require(graph is not None and _digest(graph) == inventory.graph_digest)
    return image


class RecordPublication:
    """Host-only coordinator for one workspace and a private sibling journal.

    The host exclusively controls both trees throughout each call, including
    callbacks. It supplies a trusted checkpoint and a publication guard. The
    guard must return True only once the exact intent is durably authorized.
    The optional prepare callback runs after D1 authorization and image
    validation. Registered workflows retain the full draft before central intent.
    Restart returns inventory evidence, never a cached business response.
    """

    def __init__(self, journal: Path, workspace_id: str, checkpoint: RecordCheckpoint, *, guard, prepare=None,
                 request_fence=None, locked_host=None):
        self.journal = journal
        self.workspace_id = _uuid(workspace_id)
        self.checkpoint = checkpoint
        self.guard = guard
        self.prepare = prepare
        self.request_fence = request_fence
        self._locked_host = locked_host

    @contextmanager
    def _journal(self):
        _expected(self.checkpoint.inventory)
        require(isinstance(self.journal, Path) and self.journal.is_absolute())
        workspace = _absolute(self.checkpoint.inventory.workspace)
        location = _absolute(self.journal)
        require(location != workspace and not location.is_relative_to(workspace)
                and not workspace.is_relative_to(location))
        pin = self.checkpoint.transition_digest
        require(pin is None or type(pin) is str and _DIGEST.fullmatch(pin))
        with _open_dir(location, noatime=True) as directory, _open_dir(workspace, noatime=True) as root:
            info = os.fstat(directory)
            profiles._check_directory(info, private=True)
            profiles._check_directory(os.fstat(root), private=False)
            _check_locked_path(location, directory)
            _check_locked_path(workspace, root)
            mount = _mount_id(directory)
            require(mount == _mount_id(root) and not info.st_mode & 0o7000)
            try:
                yield directory, mount
            finally:
                _check_locked_path(location, directory)
                _check_locked_path(workspace, root)

    def _head(self, directory, mount):
        with ExitStack() as files:
            try:
                content = _read_private_file(files, directory, _HEAD, mount, [])
            except FileNotFoundError:
                require(self.checkpoint.transition_digest is None)
                return None
        head = _parse(content)
        inventory = self.checkpoint.inventory
        require(head.workspace_id == self.workspace_id and all(
            item.workspace == inventory.workspace and item.profile_id == inventory.profile_id
            for item in (head.before.inventory, head.after)
        ))
        head.entries()
        require(self.checkpoint in (head.before, head.checkpoint()))
        with ExitStack() as files:
            try:
                manifest = _read_private_file(files, directory, _manifest_name(head), mount, [])
            except FileNotFoundError:
                reject("invalid_declarative_inventory")
            require(manifest == content)
        return head

    def verify_predecessor(self, generation_id):
        """Verify retained evidence for the checkpoint preceding the live head."""
        with self._journal() as (directory, mount), ExitStack() as files:
            try:
                content = _read_private_file(files, directory, f"{_uuid(generation_id)}.transition.json", mount, [])
            except FileNotFoundError:
                reject("invalid_declarative_inventory")
            head = _parse(content)
            require(head.workspace_id == self.workspace_id and head.generation_id == generation_id
                    and head.checkpoint() == self.checkpoint)
            head.entries()
            self._images(directory, mount, head)

    @staticmethod
    def _images(directory, mount, head):
        if head.changes_graph():
            from .record_graph import journal_graph_image
            return journal_graph_image(directory, mount, head)
        if head.module_id == _WORKSPACE or head.changes_availability():
            require(all(_archive_name(head, role) not in os.listdir(directory) for role in ("old", "new")))
            return None
        old, new = head.entries()
        with ExitStack() as files:
            pinned = []
            def read(role, entry):
                try:
                    content = _read_private_file(files, directory, _archive_name(head, role), mount, pinned)
                except FileNotFoundError:
                    reject("invalid_declarative_inventory")
                with ExitStack() as database:
                    _validate_image(database, content, entry, head.after.profile_id)
                return content

            if old is not None:
                read("old", old)
            return read("new", new)

    def _published(self, head, mount):
        """Distinguish old and new by the exact changed image and complete inventory."""
        old, new = head.entries()
        workspace = head.after.workspace
        with ExitStack() as files:
            pinned = []
            # Compare only the member set first. Updates share the same set.
            expected = _expected(head.after)
            if old is None:
                expected.pop(new.filename)
            root, directory, actual_mount = _open_private(
                files, workspace, expected, pinned, allow_extra=(new.filename,) if old is None else (),
            )
            require(actual_mount == mount)
            try:
                image = None if directory is None else _read_private_file(
                    files, directory, new.filename, mount, pinned,
                )
            except FileNotFoundError:
                require(old is None and new.filename not in os.listdir(directory))
                image = None
            _check_locked_path(workspace, root)
            _unchanged(pinned)

        if image is not None and _digest(image) == new.database_digest:
            _inspect(head.after)
            return True
        require(self.checkpoint == head.before)
        _inspect(head.before.inventory)
        return False

    def _publication_directory(self, workspace, mount):
        """Create only absent D2a parents after intent and durably link each."""
        with ExitStack() as files:
            root = parent = files.enter_context(_open_dir(workspace, noatime=True))
            profiles._check_directory(os.fstat(root), private=False)
            _check_locked_path(workspace, root)
            require(_mount_id(root) == mount)
            for name in (_PRIVATE, _DATABASES):
                try:
                    os.mkdir(name, 0o700, dir_fd=parent)
                except FileExistsError:
                    pass
                child = files.enter_context(_open_dir(name, noatime=True, dir_fd=parent))
                info = os.fstat(child)
                profiles._check_directory(info, private=True)
                require(_mount_id(child) == mount and not info.st_mode & 0o7000)
                os.fsync(parent)
                parent = child

    def _finish(self, directory, mount, head):
        if head.module_id == _WORKSPACE:
            # The domain transaction owns its own commit. Recovery can attest
            # its resulting images but must never install or replay them.
            self._images(directory, mount, head)
            _inspect(head.after)
            os.fsync(directory)
            require(self._head(directory, mount) == head and self.guard(head.intent()) is True)
            return head.checkpoint()
        if head.changes_graph():
            from .record_graph import finish_graph
            return finish_graph(self, directory, mount, head)
        image = self._images(directory, mount, head)
        # Availability is published by the bound head; the image stays intact.
        published = head.changes_availability() or self._published(head, mount)
        # A previous head rename may have been visible despite a failed sync.
        os.fsync(directory)
        require(self._head(directory, mount) == head)
        if self.guard(head.intent()) is not True:
            reject("declarative_publication_pending")
        if not published:
            new = head.entries()[1]
            workspace = head.after.workspace
            self._publication_directory(workspace, mount)
            temporary = f"{head.generation_id}.{uuid4()}.publish"
            modules._write_file(directory, temporary, image)
            with _active(head.before.inventory) as (files, pinned, root, target, actual_mount, expected):
                require(actual_mount == mount and target is not None)
                entry = expected.get(new.filename)
                if entry is not None:
                    previous = _read_private_file(files, target, new.filename, mount, pinned)
                    require(_digest(previous) == entry.database_digest)
                candidate = _read_private_file(files, directory, temporary, mount, pinned)
                require(candidate == image)
                _check_locked_path(self.journal, directory)
                _check_locked_path(workspace, root)
                _unchanged(pinned)
                if entry is None:
                    _rename_new(Path(f"/proc/self/fd/{directory}/{temporary}"),
                                Path(f"/proc/self/fd/{target}/{new.filename}"))
                else:
                    os.replace(temporary, new.filename, src_dir_fd=directory, dst_dir_fd=target)
                os.fsync(target)
                os.fsync(directory)
                # Our rename invalidated the old directory and file stamps.
                del pinned[3:]
                parent, name, fd, _ = pinned[2]
                pinned[2] = (parent, name, fd, _stamp(os.fstat(fd)))
        with _active(head.after) as (_, _, _, target, _, _):
            os.fsync(target)
        os.fsync(directory)
        _inspect(head.after)
        return head.checkpoint()

    def recover(self):
        """Resolve an interrupted publication without replaying a D1 request."""
        with self._journal() as (directory, mount):
            head = self._head(directory, mount)
            if head is None:
                _inspect(self.checkpoint.inventory)
                return self.checkpoint
            if self.checkpoint == head.checkpoint():
                self._images(directory, mount, head)
                _inspect(head.after)
                return self.checkpoint
            return self._finish(directory, mount, head)

    def authorize_response(self, checkpoint, module_id, operation, revision, authority):
        """Apply current D1 rights to a protected record response."""
        with self._journal() as (directory, mount):
            head = self._head(directory, mount)
            if head is None or head.checkpoint() != checkpoint:
                reject("operation_unavailable")
        entry = next((item for item in checkpoint.inventory.databases if item.module_id == module_id), None)
        if entry is None or not entry.enabled:
            reject("operation_unavailable")
        image = _inspect(checkpoint.inventory, module_id)
        with ExitStack() as database:
            pilot = _validate_image(database, image, entry, checkpoint.inventory.profile_id)
            pilot._authorize_operation(operation, revision, authority)

    def activate(self, module_id, payload, *, expected, authority):
        require(type(payload) is bytes)
        return self._apply(module_id, authority, activation=(payload, expected))

    @contextmanager
    def _workflow_records(self, registry, source, destination, authority):
        """Read the exact two active definitions and source from a settled synthetic checkpoint."""
        with self._journal() as (directory, mount):
            self._settled_head(directory, mount)
        with self._workflow_images(registry, source, destination, authority, registered=False) as pair:
            yield pair

    @contextmanager
    def _workflow_images(self, registry, source, destination, authority, *, registered):
        """The registered caller already holds both locks and has verified the Recovery checkpoint."""
        require(registered is (self._locked_host is not None))
        inventory = self.checkpoint.inventory
        with ExitStack() as databases:
            pilots = {}
            with _active(inventory) as (files, pinned, _, directory, mount, expected):
                require(directory is not None and ("profile.json" in os.listdir(pinned[1][2])) == registered)
                for entry in expected.values():
                    if entry.module_id not in (source, destination):
                        continue
                    require(entry.enabled)
                    image = _read_private_file(files, directory, entry.filename, mount, pinned)
                    pilots[entry.module_id] = _validate_image(
                        databases, image, entry, inventory.profile_id, registry=registry,
                    )
            require(pilots.keys() == {source, destination})
            view = RecordReadView(pilots)
            yield view, {name: view.export(name, authority=authority) for name in pilots}

    def call(self, module_id, operation, inputs, *, revision, request_id, authority,
             _workflow_registry=None, _before_effect=None):
        if type(operation) is not str or operation not in _WRITES:
            reject("operation_unavailable")
        if _workflow_registry is not None or _before_effect is not None:
            require(operation == "record.create" and type(_workflow_registry) is OperationRegistry
                    and callable(_before_effect))
        elif self._locked_host is not None and type(request_id) is str and request_id.startswith("wf1_"):
            # An ordinary D1 retry has no authority to replay a workflow receipt.
            from .workflow_history import _fence_replay
            _fence_replay(self._locked_host, self, module_id, request_id)
        return self._apply(module_id, authority, call=(operation, inputs, revision, request_id),
                           registry=_workflow_registry, before_effect=_before_effect)

    def _availability_entry(self, module_id, authority):
        inventory = self.checkpoint.inventory
        if (authority.profile_id != inventory.profile_id or authority.access.channel != "internal"
                or type(module_id) is not str
                or not all(authority.access.allows(scope, right) is True
                           for scope in (module_id, "declarative")
                           for right in ("module.lifecycle", "effect.write"))):
            reject("operation_unavailable")
        entry = next((item for item in inventory.databases if item.module_id == module_id), None)
        if entry is None:
            reject("operation_unavailable")
        return entry

    def availability(self, module_id, *, authority):
        """Return only administrative identity and state for an enrolled module."""
        entry = self._availability_entry(module_id, authority)
        with self._journal() as (directory, mount):
            self._settled_head(directory, mount)
        return {"module_id": module_id, "enabled": entry.enabled}

    def set_availability(self, module_id, *, revision, expected_enabled, enabled, authority):
        if self.prepare is None or self.workspace_id != self.checkpoint.inventory.profile_id:
            reject("operation_unavailable")
        entry = self._availability_entry(module_id, authority)
        if type(revision) is not int or type(expected_enabled) is not bool or type(enabled) is not bool:
            reject("invalid_arguments")
        with self._journal() as (directory, mount):
            head = self._settled_head(directory, mount)
            if revision != len(entry.revision_digests) or expected_enabled != entry.enabled:
                reject("module_availability_conflict")
            parent = self.checkpoint.transition_digest
            require(parent is not None)
            approval = ModuleAvailabilityConfirmation(
                self.workspace_id, module_id, revision, expected_enabled, enabled, parent,
            )
            if authority.confirms(approval) is not True:
                reject("confirmation_required")
            response = {"module_id": module_id, "enabled": enabled}
            if enabled == expected_enabled:
                return PublicationResult(self.checkpoint, response)
            _inspect(self.checkpoint.inventory)
            after = replace(self.checkpoint.inventory, databases=tuple(
                replace(item, enabled=enabled) if item == entry else item
                for item in self.checkpoint.inventory.databases
            ))
            transition = _Transition(self.workspace_id, str(uuid4()), str(uuid4()), self.checkpoint, after, module_id)
            checkpoint = self._publish(directory, mount, head, transition)
            return PublicationResult(checkpoint, response)

    def _settled_head(self, directory, mount):
        head = self._head(directory, mount)
        if head is not None:
            if self.checkpoint != head.checkpoint():
                reject("declarative_publication_pending")
            self._images(directory, mount, head)
        return head

    def _publish(self, directory, mount, head, transition, *, before=None, image=None, before_effect=None):
        transition.entries()
        graph = transition.changes_graph()
        workflow = before_effect is not None and self._locked_host is not None
        if not graph and not workflow and self.prepare is not None and self.prepare(transition.intent()) is not True:
            reject("declarative_publication_pending")
        if before is not None:
            modules._write_file(directory, _archive_name(transition, "old"), before)
        if image is not None:
            modules._write_file(directory, _archive_name(transition, "new"), image)
        payload = transition.payload()
        modules._write_file(directory, _manifest_name(transition), payload)
        os.fsync(directory)
        _check_locked_path(self.journal, directory)
        require(self._head(directory, mount) == head)
        # Graph has a complete replay image before central intent publication.
        # A restart can verify that draft if central intent precedes HEAD.
        if graph and (self.prepare is None or self.prepare(transition.intent()) is not True):
            reject("declarative_publication_pending")
        if before_effect is not None:
            require(before_effect() is True)
            _inspect(transition.before.inventory)
            require(self._head(directory, mount) == head)
            # A registered workflow must have both complete images and current
            # confirmation before even the central intent becomes recoverable.
            if workflow:
                require(self.prepare is not None and self.prepare(transition.intent()) is True)
                require(before_effect() is True)
                _inspect(transition.before.inventory)
                require(self._head(directory, mount) == head)
        modules._publish_file(directory, _HEAD, payload, replace=head is not None)
        if workflow:
            require(before_effect() is True)
        return self._finish(directory, mount, transition)

    def _apply(self, module_id, authority, *, activation=None, call=None, registry=None, before_effect=None):
        inventory = self.checkpoint.inventory
        with self._journal() as (directory, mount):
            head = self._settled_head(directory, mount)
            old = next((entry for entry in inventory.databases if entry.module_id == module_id), None)
            if old is not None and not old.enabled:
                reject("operation_unavailable")
            before = _inspect(inventory, module_id)
            with ExitStack() as databases:
                if old is None:
                    if activation is None:
                        reject("operation_unavailable")
                    db = databases.enter_context(closing(sqlite3.connect(":memory:", isolation_level=None)))
                    db.execute("PRAGMA temp_store=MEMORY")
                    db.execute("PRAGMA trusted_schema=OFF")
                    pilot = RecordPilot(OperationRegistry(), db, profile_id=inventory.profile_id,
                                        module_id=module_id, initialize=True)
                    revisions = ()
                else:
                    pilot = _validate_image(databases, before, old, inventory.profile_id,
                                            writable=True, registry=registry)
                    db = pilot._storage.connection
                    revisions = old.revision_digests

                changes = db.total_changes
                if activation is not None:
                    payload, expected = activation
                    response = pilot.activate(payload, expected=expected, authority=authority)
                    if response > len(revisions):
                        revisions += (_digest(payload),)
                else:
                    operation, inputs, revision, request_id = call
                    response = pilot.call(operation, inputs, revision=revision, request_id=request_id,
                                          authority=authority, request_fence=self.request_fence)
                if db.total_changes == changes:
                    return PublicationResult(self.checkpoint, response)
                require(not db.in_transaction)
                image = db.serialize()
            new = ExpectedRecordDatabase(module_id, revisions, _digest(image))
            with ExitStack() as database:
                _validate_image(database, image, new, inventory.profile_id)
            entries = tuple(entry for entry in inventory.databases if entry.module_id != module_id) + (new,)
            after = replace(inventory, databases=entries)
            operation_id = (_workflow_operation(self.workspace_id, request_id)
                            if before_effect is not None and self._locked_host is not None else str(uuid4()))
            transition = _Transition(self.workspace_id, operation_id, str(uuid4()), self.checkpoint, after, module_id)
            checkpoint = self._publish(directory, mount, head, transition, before=before, image=image,
                                       before_effect=before_effect)
            return PublicationResult(checkpoint, response)
