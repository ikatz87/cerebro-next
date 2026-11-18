"""Composition of installed module adapters; Graph Core never imports domain code."""

from contextlib import contextmanager

from cerebro.core.graph.protocol import Entity
from cerebro.core.graph.registry import synchronize
from cerebro.core.graph.storage import ensure_graph, mark_unavailable, read_status, upgrade_graph
from cerebro.core.modules import available_module_keys
from cerebro.core.profiles import _workspace_directory, contacts_database


class ContactsSession:
    def __init__(self, connection):
        self.connection = connection

    def entities(self):
        return [Entity("contact", row["entity_uid"], row["created_at"], row["updated_at"], row["deleted_at"])
                for row in self.connection.execute("SELECT * FROM contacts ORDER BY id")]

    def pending(self):
        return dict(self.connection.execute("SELECT entity_uid, revision FROM graph_outbox"))

    def acknowledge(self, revisions):
        self.connection.executemany("DELETE FROM graph_outbox WHERE entity_uid=? AND revision=?", revisions.items())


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


def available_modules(root):
    """Fail closed for disabled/incomplete receipts, including interrupted lifecycle operations."""
    return available_module_keys(root)


def sync_contacts(root):
    from cerebro.core.modules import ensure_module_enabled
    ensure_module_enabled(root, "contacts")
    return synchronize(root, ContactsAdapter())


def sync_workspace(root):
    with _workspace_directory(root) as (canonical, _):
        available = available_modules(canonical)
        upgrade_graph(canonical)
        for module in read_status(canonical)["modules"]:
            if module["module_name"] not in available:
                mark_unavailable(canonical, module["module_name"])
        result = []
        if "contacts" in available:
            result.append(sync_contacts(canonical))
        # Learning currently has only infrastructure, no domain entities.
        if "learning" in available:
            from cerebro.modules.learning.migrations import SCHEMA_VERSION
            from cerebro.modules.learning.storage import read_status as learning_status
            learning_status(canonical)
            ensure_graph(canonical, "learning", SCHEMA_VERSION)
        return {"modules": result, "graph": read_status(canonical)}
