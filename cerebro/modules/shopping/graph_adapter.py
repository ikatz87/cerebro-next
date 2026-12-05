"""Represent authoritative Shopping lifecycle through Graph Protocol v1."""

from contextlib import contextmanager
import os
import sqlite3
from uuid import uuid4

from cerebro.mutation import before_change
from cerebro.module_sdk import Entity, ModuleError, ResolvedEntity

from .storage import SCHEMA_VERSION, database
from .validation import uuid_value

_SNAPSHOTS = {
    "list": "SELECT id, created_at, updated_at, deleted_at FROM lists",
    "item": """SELECT i.id, i.created_at,
                      CASE WHEN i.deleted_at IS NULL THEN max(i.updated_at, coalesce(l.lifecycle_at, i.updated_at))
                           ELSE i.updated_at END AS updated_at,
                      coalesce(i.deleted_at, l.deleted_at) AS deleted_at
               FROM items i JOIN lists l ON l.id=i.list_id""",
}


def _entity(kind, row):
    if uuid_value(row["id"]) != row["id"]:
        raise ModuleError("Shopping contains an invalid entity identity.", "invalid_shopping_schema")
    return Entity(kind, row["id"], row["created_at"], row["updated_at"], row["deleted_at"])


class ShoppingSession:
    def __init__(self, db):
        self.db = db

    def entities(self):
        for kind, statement in _SNAPSHOTS.items():
            for row in self.db.execute(f"{statement} ORDER BY 1"):
                yield _entity(kind, row)

    def pending(self):
        return dict(self.db.execute("SELECT entity_type || ':' || entity_uid, revision FROM graph_outbox"))

    def acknowledge(self, revisions):
        tokens = ((*key.split(":", 1), revision) for key, revision in revisions.items())
        self.db.executemany(
            "DELETE FROM graph_outbox WHERE entity_type=? AND entity_uid=? AND revision=?", tokens,
        )

    def backup(self, directory_fd):
        """Provide a private verified snapshot before Graph repair acknowledges revisions."""
        filename = f"shopping-before-repair-{uuid4()}.sqlite3"
        before_change()
        fd = os.open(filename, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW,
                     0o600, dir_fd=directory_fd)
        try:
            target = sqlite3.connect(f"file:/proc/self/fd/{directory_fd}/{filename}?mode=rw", uri=True)
            try:
                self.db.backup(target)
                if (target.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
                        or target.execute("PRAGMA foreign_key_check").fetchone() is not None):
                    raise ModuleError("Shopping repair backup failed validation.", "graph_backup_failed")
            finally:
                target.close()
            os.fsync(fd)
            os.fsync(directory_fd)
        finally:
            os.close(fd)
        return filename


class ShoppingAdapter:
    module_key = "shopping"
    entity_types = tuple(_SNAPSHOTS)
    schema_version = SCHEMA_VERSION

    def delivery_key(self, entity):
        return f"{entity.entity_type}:{entity.entity_uid}"

    @contextmanager
    def session(self, root):
        with database(root, write=True, graph_delivery=True) as db:
            yield ShoppingSession(db)

    @contextmanager
    def read_session(self, root):
        with database(root) as db:
            yield ShoppingSession(db)

    def resolve_local(self, root, entity_type, local_id):
        if entity_type not in _SNAPSHOTS:
            raise ModuleError("Shopping supports list and item entities.", "graph_entity_type_unsupported")
        if uuid_value(local_id) != local_id or local_id is None:
            raise ModuleError("Expected a canonical Shopping UUIDv4.", "invalid_entity_reference")
        with database(root) as db:
            row = db.execute(f"SELECT * FROM ({_SNAPSHOTS[entity_type]}) WHERE id=?", (local_id,)).fetchone()
            return None if row is None else ResolvedEntity(_entity(entity_type, row), local_id)

    resolve_uid = resolve_local
