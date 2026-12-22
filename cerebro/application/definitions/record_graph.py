"""Declarative source projection and REC-3 Graph image publication."""

from contextlib import ExitStack, closing, contextmanager
from dataclasses import dataclass, replace
from hashlib import sha256
import json
from itertools import zip_longest
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from uuid import uuid4

from cerebro.application.definitions.record_inventory import _read_private_file
from cerebro.application.definitions.record_publication import (
    PublicationResult, _Transition, _active, _archive_name, _digest, _inspect, _validate_image,
)
from cerebro.application.definitions.record_storage import reject
from cerebro.application.definitions.record_validation import require
from cerebro.application.references import canonical_entity_reference
from cerebro.core import modules, profiles
from cerebro.core.access import graph_module_allowed, record_graph_scope
from cerebro.core.graph import registry
from cerebro.core.graph.migrations import migrate, utc_now
from cerebro.core.graph.protocol import entity_delivery_keys, validate_entities
from cerebro.core.graph.storage import FILENAME
from cerebro.module_sdk import Entity, ResolvedEntity
from cerebro.workspace_recovery import _check_locked_path, _mount_id, _open_dir, _rename_new


def module_key(module_id):
    # A reserved namespace disjoint from built-in module keys. The original ID
    # stays in the source binding and the protected transition.
    return "record_" + sha256(module_id.encode("ascii")).hexdigest()[:56]


def record_references(response):
    def annotate(record):
        ref = record["ref"]
        return {**record, "entity_ref": canonical_entity_reference(module_key(ref["module_id"]), "record",
                                                                   ref["record_id"])}

    if "record" in response:
        return {**response, "record": annotate(response["record"])}
    if "items" in response:
        return {**response, "items": [annotate(record) for record in response["items"]]}
    return response


@dataclass(frozen=True)
class RecordGraphAdapter:
    """One SDK projection of a validated declarative source image."""

    module_id: str
    workspace: Path
    rows: tuple
    revisions: dict
    entity_types = ("record",)
    schema_version = 1

    @property
    def module_key(self):
        return module_key(self.module_id)

    def entities(self):
        for uid, created, updated, state in self.rows:
            yield Entity("record", uid, created, updated, updated if state == "trash" else None)

    def pending(self):
        return {record_id: str(sequence) for record_id, sequence in self.revisions.items()}

    def resolve_local(self, root, entity_type, local_id):
        if root != self.workspace or not graph_module_allowed(root, self.module_key):
            reject("operation_unavailable")
        if entity_type != "record":
            reject("graph_entity_type_unsupported")
        if local_id in self.revisions:
            return None
        for entity in self.entities():
            if entity.entity_uid == local_id and entity.deleted_at is None:
                return ResolvedEntity(entity, local_id)
        return None

    def resolve_uid(self, root, entity_type, entity_uid):
        return self.resolve_local(root, entity_type, entity_uid)


def _source(inventory, entry):
    with _active(inventory) as (files, pinned, _, directory, mount, _):
        image = _read_private_file(files, directory, entry.filename, mount, pinned)
    with ExitStack() as stack:
        pilot = _validate_image(stack, image, entry, inventory.profile_id)
        db = pilot._storage.connection
        rows = tuple(db.execute("SELECT id, created_at, updated_at, state FROM records"))
        acknowledged = dict(inventory.delivered).get(entry.module_id, 0)
        revisions = dict(db.execute(
            "SELECT record_id, max(sequence) FROM outbox WHERE sequence > ? GROUP BY record_id", (acknowledged,),
        ))
        maximum, = db.execute("SELECT coalesce(max(sequence), 0) FROM outbox").fetchone()
        require(acknowledged <= maximum)
    return RecordGraphAdapter(entry.module_id, inventory.workspace, rows, revisions), maximum


def read_graph_image(root):
    path = root / ".cerebro"
    with ExitStack() as stack:
        private = stack.enter_context(_open_dir(path, noatime=True))
        profiles._check_directory(os.fstat(private), private=True)
        require(not any(FILENAME + suffix in os.listdir(private) for suffix in ("-wal", "-shm", "-journal")))
        try:
            image = _read_private_file(stack, private, FILENAME, _mount_id(private), [])
        except FileNotFoundError:
            image = None
        _check_locked_path(path, private)
        return image


@contextmanager
def _scratch(content, root, registration):
    # SQLite works only on an isolated image. The durable workspace write
    # happens later, under the exact existing publication guard.
    with TemporaryDirectory(prefix="record-graph-") as directory:
        path = Path(directory) / FILENAME
        if content is not None:
            require(content.startswith(b"SQLite format 3\x00") and content[18:20] == b"\x01\x01")
            path.write_bytes(content)
        with closing(sqlite3.connect(path)) as db:
            db.row_factory = sqlite3.Row
            db.create_function("authorized_module", 1, lambda key: graph_module_allowed(root, key))
            db.create_function("visible_declarative_module", 1, lambda key: graph_module_allowed(root, key))
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA foreign_keys=ON")
            if content is None:
                def initialize(connection):
                    connection.execute("INSERT INTO graph_meta VALUES (1, ?, ?, ?, ?, ?)",
                                       (str(uuid4()), registration["profile_id"], str(root), os.getuid(), utc_now()))
                migrate(db, initialize=initialize)
            registry.validate(db, root, registration)
            yield db, path
            registry.validate(db, root, registration)


def _ack_name(head):
    return f"{head.generation_id}.graph-ack"


def _ack_bytes(head):
    # The transition pins the whole source inventory, Graph image, delivered
    # high-water marks and parent checkpoint. REC-3 separately binds its parent.
    return (head.intent().transition_digest + "\n").encode("ascii")


def _journal_image(directory, mount, head, role, digest):
    filename = _archive_name(head, role)
    with ExitStack() as stack:
        try:
            image = _read_private_file(stack, directory, filename, mount, [])
        except FileNotFoundError:
            require(digest is None)
            return None
        require(digest is not None and _digest(image) == digest)
        return image


def verify_graph_parent(directory, mount, head, staged):
    """Bind the first Graph transition to its sealed built-in predecessor."""
    old = _journal_image(directory, mount, head, "old", head.graph_parent)
    parent = read_graph_image(staged.resolve(strict=True))
    if old == parent:
        return
    require(old is not None and parent is not None)
    # Older generations use SQLite backup, which changes file header counters.
    # Compare complete SQL content, including identities and retained edges.
    with closing(sqlite3.connect(":memory:")) as live, closing(sqlite3.connect(":memory:")) as saved:
        live.deserialize(old)
        saved.deserialize(parent)
        for connection in (live, saved):
            connection.execute("PRAGMA trusted_schema=OFF")
            connection.execute("PRAGMA query_only=ON")
        require(all(left == right for left, right in zip_longest(live.iterdump(), saved.iterdump())))


def verify_workspace_graph(previous, current):
    """An ordinary Graph edit cannot change record nodes or their incident links."""
    def projection(image):
        with closing(sqlite3.connect(":memory:")) as db:
            db.deserialize(image)
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA query_only=ON")
            return (
                db.execute("SELECT * FROM graph_meta").fetchall(),
                db.execute("SELECT * FROM graph_modules WHERE module_name GLOB 'record_*' "
                           "ORDER BY module_name").fetchall(),
                db.execute("SELECT * FROM graph_nodes WHERE owner_module GLOB 'record_*' ORDER BY node_id").fetchall(),
                db.execute("SELECT r.* FROM graph_relationships r "
                           "JOIN graph_nodes s ON s.node_id=r.source_node_uid "
                           "JOIN graph_nodes t ON t.node_id=r.target_node_uid "
                           "WHERE s.owner_module GLOB 'record_*' OR t.owner_module GLOB 'record_*' "
                           "ORDER BY r.relationship_uid").fetchall(),
            )

    require(projection(previous) == projection(current))


def journal_graph_image(directory, mount, head):
    _journal_image(directory, mount, head, "old", head.graph_parent)
    result = _journal_image(directory, mount, head, "new", head.after.graph_digest)
    with ExitStack() as stack:
        try:
            acknowledgement = _read_private_file(stack, directory, _ack_name(head), mount, [], max_size=65)
        except FileNotFoundError:
            reject("invalid_declarative_inventory")
        require(acknowledgement == _ack_bytes(head))
    return result


def verify_unpublished_graph(directory, mount, head):
    old = _journal_image(directory, mount, head, "old", head.graph_parent)
    _journal_image(directory, mount, head, "new", head.after.graph_digest)
    require(_ack_name(head) not in os.listdir(directory) and read_graph_image(head.after.workspace) == old)


def _commit_graph(publication, directory, mount, head, image):
    workspace = head.after.workspace
    path = workspace / ".cerebro"
    current = read_graph_image(workspace)
    digest = None if current is None else _digest(current)
    require(digest in (head.graph_parent, head.after.graph_digest))
    with _open_dir(path, noatime=True) as target:
        require(_mount_id(target) == mount)
        if digest != head.after.graph_digest:
            temporary = f"{head.generation_id}.{uuid4()}.publish"
            modules._write_file(directory, temporary, image)
            _check_locked_path(publication.journal, directory)
            _check_locked_path(path, target)
            require(read_graph_image(workspace) == current)
            if current is None:
                _rename_new(Path(f"/proc/self/fd/{directory}/{temporary}"), Path(f"/proc/self/fd/{target}/{FILENAME}"))
            else:
                os.replace(temporary, FILENAME, src_dir_fd=directory, dst_dir_fd=target)
        os.fsync(target)
        os.fsync(directory)
    require(read_graph_image(workspace) == image)


def _ack_graph(directory, mount, head):
    name = _ack_name(head)
    with ExitStack() as stack:
        try:
            existing = _read_private_file(stack, directory, name, mount, [], max_size=65)
        except FileNotFoundError:
            modules._publish_file(directory, name, _ack_bytes(head))
        else:
            require(existing == _ack_bytes(head))
            os.fsync(directory)


def finish_graph(publication, directory, mount, head):
    """Complete the exact bound image, then acknowledge its exact source cut."""
    _journal_image(directory, mount, head, "old", head.graph_parent)
    image = _journal_image(directory, mount, head, "new", head.after.graph_digest)
    require(publication._head(directory, mount) == head)
    os.fsync(directory)
    if publication.guard(head.intent()) is not True:
        reject("declarative_publication_pending")
    if _ack_name(head) in os.listdir(directory):
        require(read_graph_image(head.after.workspace) == image)
    _commit_graph(publication, directory, mount, head, image)
    _inspect(head.after)
    validate_graph_cut(head.after.workspace, head.after)
    _ack_graph(directory, mount, head)
    return head.checkpoint()


def publish_graph(publication, module_id, registration, *, visibility, link=None, linked_modules=()):
    """Publish one module's complete projection, or one validated Graph edge."""
    inventory = publication.checkpoint.inventory
    root = inventory.workspace
    with publication._journal() as (directory, mount):
        head = publication._settled_head(directory, mount)
        entry = next((item for item in inventory.databases if item.module_id == module_id and item.enabled), None)
        if entry is None:
            reject("operation_unavailable")
        source, maximum = _source(inventory, entry)
        before = read_graph_image(root)
        previous = None if before is None else _digest(before)
        require(inventory.graph_digest is None or previous == inventory.graph_digest)
        delivered = dict(inventory.delivered)
        with _scratch(before, root, registration) as (db, path), record_graph_scope(root, visibility):
            with db:
                if link is None:
                    entities = list(validate_entities(source, source.entities()))
                    pending = source.pending()
                    require(pending.keys() <= entity_delivery_keys(source, entities))
                    now = utc_now()
                    db.execute("INSERT INTO graph_modules VALUES (?, ?, 'installed', ?, ?) "
                               "ON CONFLICT(module_name) DO NOTHING",
                               (source.module_key, source.schema_version, now, now))
                    registry.apply_entities(db, source, entities)
                    if maximum:
                        delivered[module_id] = maximum
                    response = {"module_key": source.module_key, "acknowledged": len(pending)}
                else:
                    response = link(db)
            if not db.total_changes and before is not None and delivered == dict(inventory.delivered):
                return PublicationResult(publication.checkpoint, response)
            image = path.read_bytes()
        after = replace(inventory, graph_digest=_digest(image), delivered=tuple(sorted(delivered.items())))
        if image == before and after == inventory:
            return PublicationResult(publication.checkpoint, response)
        transition = _Transition(publication.workspace_id, str(uuid4()), str(uuid4()), publication.checkpoint,
                                 after, module_id, previous, "graph.sync" if link is None else "graph.link",
                                 (module_id,) if link is None else linked_modules)
        checkpoint = publication._publish(directory, mount, head, transition, before=before, image=image)
        return PublicationResult(checkpoint, response)


def validate_graph_cut(path, inventory):
    """Validate the staged Graph against authoritative history at each acknowledged cut."""
    from cerebro.application.definitions.record_inventory import _DATABASES
    from cerebro.recovery_validation import _connect

    graph = read_graph_image(path)
    require(graph is not None and _digest(graph) == inventory.graph_digest)
    entries = {module_key(entry.module_id): entry for entry in inventory.databases}
    require(len(entries) == len(inventory.databases))
    acknowledged = dict(inventory.delivered)
    progress = {}
    with closing(_connect(path / ".cerebro" / FILENAME)) as db:
        for key, entry in entries.items():
            cut = acknowledged.get(entry.module_id, 0)
            nodes = dict((row[0], tuple(row[1:])) for row in db.execute(
                "SELECT entity_uid, entity_type, created_at, updated_at, deleted_at, status "
                "FROM graph_nodes WHERE owner_module=?", (key,),
            ))
            registered = db.execute(
                "SELECT module_schema_version, status FROM graph_modules WHERE module_name=?", (key,),
            ).fetchone()
            require(registered is None or tuple(registered) == (RecordGraphAdapter.schema_version, "installed"))
            with closing(_connect(path / ".cerebro" / _DATABASES / entry.filename)) as source:
                remaining, = source.execute("SELECT count(*) FROM outbox WHERE sequence > ?", (cut,)).fetchone()
                progress[key] = {"delivered_through": cut, "pending_events": remaining}
                if cut == 0:
                    require(not nodes)
                    continue
                require(registered is not None)
                require(source.execute("SELECT 1 FROM outbox WHERE sequence=?", (cut,)).fetchone() is not None)
                rows = source.execute("""
                    SELECT o.record_id, h.snapshot FROM outbox o
                    JOIN (SELECT max(sequence) AS sequence FROM outbox WHERE sequence <= ? GROUP BY record_id) cut
                      ON cut.sequence=o.sequence
                    JOIN history h ON h.record_id=o.record_id AND h.version=o.version
                """, (cut,))
                for record_id, raw in rows:
                    snapshot = json.loads(raw)
                    deleted = snapshot["updated_at"] if snapshot["state"] == "trash" else None
                    require(nodes.pop(record_id, None) == (
                        "record", snapshot["created_at"], snapshot["updated_at"], deleted,
                        "active" if deleted is None else "soft_deleted",
                    ))
            require(not nodes)
    return progress


class RecordGraphView:
    """Use the standard Graph queries inside one locked, policy-filtered call."""

    _read = frozenset({"definition.read", "definition.use", "record.read", "effect.read"})

    def __init__(self, inventory, grants):
        from cerebro.modules.graph_adapters import available_modules

        self._inventory = inventory
        self._root = inventory.workspace
        self._grants = grants
        self._entries = {module_key(entry.module_id): entry for entry in inventory.databases}
        require(len(self._entries) == len(inventory.databases))
        self._available = available_modules(self._root)
        self._available.update(key for key in self._entries if self.allows(key))

    def visible_module(self, module_id):
        return self.allows(module_key(module_id))

    def allows(self, key):
        entry = self._entries.get(key)
        return (entry is not None and entry.enabled
                and self._read <= set(self._grants.get(entry.module_id, {}).get("rights", ())))

    def _resolvers(self):
        from cerebro.modules.graph_adapters import entity_resolvers

        return entity_resolvers(workspace_adapters=(
            _source(self._inventory, entry)[0] for key, entry in self._entries.items() if self.allows(key)
        ))

    def resolve(self, reference):
        from cerebro.core.graph.resolver import resolve_endpoint

        with record_graph_scope(self._root, self.allows):
            result = resolve_endpoint(self._root, reference, adapters=self._resolvers(), available_modules=self._available)
            return {**result, "entity_ref": canonical_entity_reference(
                result["module_key"], result["entity_type"], result["local_id"],
            )}

    def entities(self, *, entity_type):
        from cerebro.core.graph.resolver import source_entities

        adapters = self._resolvers()
        lookup = source_entities(self._root, adapters=adapters, available_modules=self._available)
        result = []
        with record_graph_scope(self._root, self.allows):
            for node in registry.list_entities(self._root, entity_type=entity_type, available_modules=self._available):
                source = lookup(node)
                if source is not None and source.entity.deleted_at is None:
                    result.append({**node, "local_id": source.local_id, "entity_ref": canonical_entity_reference(
                        node["module_key"], node["entity_type"], source.local_id,
                    )})
        return result

    def traverse(self, node_uid, *, depth):
        from cerebro.core.graph.resolver import source_lifecycle
        from cerebro.core.graph.traversal import traverse

        lifecycle = source_lifecycle(self._root, adapters=self._resolvers(), available_modules=self._available)
        with record_graph_scope(self._root, self.allows):
            return traverse(self._root, node_uid, depth=depth, available_modules=self._available, node_status=lifecycle)

    def link(self, module_id, source, target, relation_type):
        from cerebro.core.graph.relationships import _create_relationship_in_transaction
        from cerebro.core.graph.resolver import resolve_endpoint

        # Validate both authoritative endpoints under the same locks used for
        # publication. The scratch transaction uses the shared Graph edge rules.
        with record_graph_scope(self._root, self.allows):
            adapters = self._resolvers()
            left, right = (resolve_endpoint(self._root, ref, adapters=adapters, available_modules=self._available)
                           for ref in (source, target))
        keys = {left["module_key"], right["module_key"]}
        if module_key(module_id) not in keys:
            reject("operation_unavailable")
        modules = tuple(sorted(self._entries[key].module_id for key in keys & self._entries.keys()))
        for module in modules:
            grant = self._grants[module]["rights"]
            if not {"effect.write", "graph.link"} <= set(grant):
                reject("operation_unavailable")

        def apply(db):
            return _create_relationship_in_transaction(
                db, self._available, left["node_uid"], right["node_uid"], relation_type,
            )

        return apply, modules
