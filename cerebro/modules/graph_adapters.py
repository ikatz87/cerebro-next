"""Composition of installed module adapters; Graph Core never imports domain code."""

from contextlib import contextmanager
import re
import os
import sqlite3
from uuid import uuid4

from cerebro.mutation import before_change, protect
from cerebro.core.graph.protocol import Entity, ResolvedEntity
from cerebro.core.graph.registry import synchronize
from cerebro.core.graph.storage import mark_unavailable, read_status, upgrade_graph
from cerebro.core.modules import available_module_keys
from cerebro.core.profiles import ProfileError, _workspace_directory, contacts_database


class ContactsSession:
    def __init__(self, connection):
        self.connection = connection

    def entities(self):
        return [Entity("contact", row["entity_uid"], row["created_at"], row["updated_at"], row["deleted_at"])
                for row in self.connection.execute(
                    "SELECT entity_uid, created_at, updated_at, deleted_at FROM contacts ORDER BY id")]

    def pending(self):
        return dict(self.connection.execute("SELECT entity_uid, revision FROM graph_outbox"))

    def acknowledge(self, revisions):
        self.connection.executemany("DELETE FROM graph_outbox WHERE entity_uid=? AND revision=?", revisions.items())


    def backup(self, directory_fd):
        """Snapshot the authoritative database before acknowledging durable events."""
        filename = f"contacts-before-repair-{uuid4()}.sqlite3"
        before_change()
        fd = os.open(filename, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW,
                     0o600, dir_fd=directory_fd)
        try:
            target = sqlite3.connect(f"file:/proc/self/fd/{directory_fd}/{filename}?mode=rw", uri=True)
            try:
                self.connection.backup(target)
                if (target.execute("PRAGMA integrity_check").fetchone()[0] != "ok"
                        or target.execute("PRAGMA foreign_key_check").fetchone() is not None):
                    raise ProfileError("Module repair backup failed validation.", "graph_backup_failed")
            finally:
                target.close()
            os.fsync(fd)
            os.fsync(directory_fd)
        finally:
            os.close(fd)
        return filename


class ContactsAdapter:
    module_key = "contacts"
    entity_types = ("contact",)

    @property
    def schema_version(self):
        from cerebro.modules.contacts import SCHEMA_VERSION
        return SCHEMA_VERSION

    @contextmanager
    def session(self, root):
        from cerebro.modules.contacts import _profile
        with contacts_database(root) as (db, canonical, _):
            _profile(db, canonical)
            with db:
                db.execute("BEGIN IMMEDIATE")
                yield ContactsSession(db)

    @contextmanager
    def read_session(self, root):
        from cerebro.modules.contacts import SCHEMA, SCHEMA_VERSION, _validate_profile
        with contacts_database(root, readonly=True) as (db, canonical, _):
            db.execute("BEGIN")
            _validate_profile(db, canonical, SCHEMA, SCHEMA_VERSION)
            yield ContactsSession(db)

    def _resolve(self, root, entity_type, predicate, value):
        from cerebro.modules.contacts import SCHEMA, SCHEMA_VERSION, _validate_profile
        if entity_type not in ("contact", "person"):
            raise ProfileError("Contacts supports entity types contact and person (alias).",
                               "graph_entity_type_unsupported")
        with contacts_database(root, readonly=True) as (db, canonical, _):
            db.execute("BEGIN")
            _validate_profile(db, canonical, SCHEMA, SCHEMA_VERSION)
            row = db.execute(
                "SELECT id, entity_uid, created_at, updated_at, deleted_at FROM contacts WHERE " + predicate,
                (value,),
            ).fetchone()
            if row is None:
                return None
            if not isinstance(row["entity_uid"], str) or not re.fullmatch("[0-9a-f]{32}", row["entity_uid"]):
                raise ProfileError("Contacts entity identity is invalid.", "database_error")
            return ResolvedEntity(Entity("contact", row["entity_uid"], row["created_at"],
                                         row["updated_at"], row["deleted_at"]), row["id"])

    def resolve_local(self, root, entity_type, local_id):
        if not re.fullmatch(r"[1-9][0-9]{0,18}", local_id) or int(local_id) > 9223372036854775807:
            raise ProfileError("Contacts local ID must be a positive SQLite integer.", "invalid_entity_reference")
        return self._resolve(root, entity_type, "id=?", int(local_id))

    def resolve_uid(self, root, entity_type, entity_uid):
        return self._resolve(root, entity_type, "entity_uid=?", entity_uid)


def available_modules(root):
    """Fail closed for disabled/incomplete receipts, including interrupted lifecycle operations."""
    return available_module_keys(root)


@protect
def sync_contacts(root):
    from cerebro.core.modules import ensure_module_enabled
    ensure_module_enabled(root, "contacts")
    return synchronize(root, ContactsAdapter())


@protect
def sync_workspace(root):
    from cerebro.core.modules import module_is_disabled
    with _workspace_directory(root) as (canonical, _):
        available = available_modules(canonical)
        upgrade_graph(canonical)
        for module in read_status(canonical)["modules"]:
            if module["module_name"] not in available and not module_is_disabled(canonical, module["module_name"]):
                mark_unavailable(canonical, module["module_name"])
        result = []
        from cerebro.modules.registration import get_module_registrations
        for key, registration in get_module_registrations().items():
            if key in available:
                delivery = synchronize(canonical, registration.adapter)
                if registration.declaration.entity_types:
                    result.append(delivery)
        return {"modules": result, "graph": read_status(canonical)}


def entity_resolvers(*, workspace_adapters=()):
    """Compose declared entity resolvers without module-specific Graph branches."""
    from cerebro.modules.registration import get_module_registrations
    result = {key: registration.adapter for key, registration in get_module_registrations().items()
              if registration.declaration.entity_types}
    for adapter in workspace_adapters:
        if adapter.module_key in result:
            raise ProfileError("Duplicate Graph module identity.", "invalid_graph_module")
        result[adapter.module_key] = adapter
    return result


def module_adapters():
    """Compose maintenance adapters, including modules without domain entities."""
    from cerebro.modules.registration import get_module_registrations
    return {key: registration.adapter for key, registration in get_module_registrations().items()}


def relationship_constraints(name):
    """Compose directed endpoint contracts from built-in domain declarations."""
    from .directory_types import DIRECTORY_TYPES
    return DIRECTORY_TYPES.get(name)


def relationship_owner_reader(name):
    """Return the owner verifier for edges with jointly committed domain details."""
    if name == "HAS_BRANCH_AT":
        from .companies.directory import branch_owner_state
        return branch_owner_state
    return None
