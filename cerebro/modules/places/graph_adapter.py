"""Publish Place identity and lifecycle through Graph Protocol v1."""

from contextlib import contextmanager
import os
import sqlite3
from uuid import UUID, uuid4

from cerebro.mutation import before_change
from cerebro.module_sdk import Entity, ModuleError, ResolvedEntity

from .storage import SCHEMA_VERSION, _validate, transaction

_ENTITY_FIELDS = "id, created_at, updated_at, deleted_at"


def _place_uid(value):
    try:
        if str(UUID(value)) == value:
            return value
    except (AttributeError, TypeError, ValueError):
        pass
    raise ValueError("Expected a canonical Place UUID.")


def _entity(row):
    return Entity("place", _place_uid(row["id"]), row["created_at"], row["updated_at"], row["deleted_at"])


class PlacesSession:
    def __init__(self, db):
        self.db = db

    def entities(self):
        for row in self.db.execute(f"SELECT {_ENTITY_FIELDS} FROM places ORDER BY id"):
            yield _entity(row)

    def pending(self):
        return dict(self.db.execute("SELECT entity_uid, revision FROM graph_outbox"))

    def acknowledge(self, revisions):
        self.db.executemany("DELETE FROM graph_outbox WHERE entity_uid=? AND revision=?", revisions.items())

    def backup(self, directory_fd):
        """Provide Graph repair a verified source snapshot before acknowledgement."""
        filename = f"places-before-repair-{uuid4()}.sqlite3"
        before_change()
        fd = os.open(filename, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600, dir_fd=directory_fd)
        try:
            target = sqlite3.connect(f"file:/proc/self/fd/{directory_fd}/{filename}?mode=rw", uri=True)
            try:
                self.db.backup(target)
                if ([row[0] for row in target.execute("PRAGMA integrity_check")] != ["ok"]
                        or target.execute("PRAGMA foreign_key_check").fetchone() is not None):
                    raise ModuleError("Places repair backup failed validation.", "graph_backup_failed")
            finally:
                target.close()
            os.fsync(fd)
            os.fsync(directory_fd)
        finally:
            os.close(fd)
        return filename


class PlacesAdapter:
    module_key = "places"
    entity_types = ("place",)
    schema_version = SCHEMA_VERSION
    recovery_session = staticmethod(PlacesSession)

    @staticmethod
    def validate_recovery_database(db, canonical, profile):
        _validate(db, (profile["profile_id"], str(canonical), os.getuid()))

    @contextmanager
    def session(self, root):
        with transaction(root, write=True, graph_delivery=True) as db:
            yield PlacesSession(db)

    @contextmanager
    def read_session(self, root):
        with transaction(root) as db:
            yield PlacesSession(db)

    def resolve_local(self, root, entity_type, local_id):
        if entity_type != "place":
            raise ModuleError("Places supports the place entity type.", "graph_entity_type_unsupported")
        try:
            identifier = _place_uid(local_id)
        except ValueError as exc:
            raise ModuleError(str(exc), "invalid_entity_reference") from exc
        with transaction(root) as db:
            row = db.execute(f"SELECT {_ENTITY_FIELDS} FROM places WHERE id=?", (identifier,)).fetchone()
            return None if row is None else ResolvedEntity(_entity(row), identifier)

    # The Place UUID serves as both local ID and entity UID.
    resolve_uid = resolve_local
