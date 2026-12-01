"""Expose authoritative Learning concept identities through the public SDK."""

from contextlib import contextmanager

from cerebro.module_sdk import Entity, ModuleError, ResolvedEntity

from .migrations import SCHEMA_VERSION
from .storage import backup_database, transaction


ENTITY_FIELDS = "entity_uid, created_at, updated_at, deleted_at"


def _entity(row):
    return Entity("concept", row["entity_uid"], row["created_at"], row["updated_at"], row["deleted_at"])


class ConceptSession:
    def __init__(self, connection):
        self.connection = connection

    def entities(self):
        for row in self.connection.execute(f"SELECT {ENTITY_FIELDS} FROM concepts"):
            yield _entity(row)

    def pending(self):
        return dict(self.connection.execute("SELECT entity_uid, revision FROM graph_outbox"))

    def acknowledge(self, revisions):
        self.connection.executemany("DELETE FROM graph_outbox WHERE entity_uid=? AND revision=?", revisions.items())

    def backup(self, directory_fd):
        return backup_database(self.connection, directory_fd, "repair")


class LearningAdapter:
    module_key = "learning"
    entity_types = ("concept",)
    schema_version = SCHEMA_VERSION

    @contextmanager
    def session(self, root):
        with transaction(root, write=True, graph_delivery=True) as (connection, _):
            yield ConceptSession(connection)

    @contextmanager
    def read_session(self, root):
        with transaction(root) as (connection, _):
            yield ConceptSession(connection)

    def _resolve(self, root, entity_type, predicate, value):
        if entity_type not in self.entity_types:
            raise ModuleError("Learning supports the concept entity type.", "graph_entity_type_unsupported")
        with transaction(root) as (connection, _):
            row = connection.execute(f"SELECT id, {ENTITY_FIELDS} FROM concepts WHERE {predicate}", (value,)).fetchone()
            return None if row is None else ResolvedEntity(_entity(row), row["id"])

    def resolve_local(self, root, entity_type, local_id):
        return self._resolve(root, entity_type, "id=?", local_id)

    def resolve_uid(self, root, entity_type, entity_uid):
        return self._resolve(root, entity_type, "entity_uid=?", entity_uid)
