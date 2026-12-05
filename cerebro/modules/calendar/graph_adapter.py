"""Expose Calendar identity and lifecycle through Graph Protocol v1."""

from contextlib import contextmanager
import os
from pathlib import Path
import sqlite3
from uuid import UUID, uuid4

from cerebro.mutation import before_change, current_scope
from cerebro.module_sdk import Entity, ModuleError, ResolvedEntity

from .storage import SCHEMA_VERSION, database


_ENTITY_FIELDS = "id, created_at, updated_at, deleted_at"


def event_uid(value):
    try:
        uid = UUID(value)
        if uid.version == 4 and str(uid) == value:
            return value
    except (AttributeError, TypeError, ValueError):
        pass
    raise ValueError("Expected a canonical Calendar event UUIDv4.")


def _entity(row):
    return Entity("event", event_uid(row["id"]), row["created_at"], row["updated_at"], row["deleted_at"])


class CalendarSession:
    def __init__(self, db):
        self.db = db

    def entities(self):
        for row in self.db.execute(f"SELECT {_ENTITY_FIELDS} FROM events ORDER BY id"):
            yield _entity(row)

    def pending(self):
        return dict(self.db.execute("SELECT entity_uid, revision FROM graph_outbox"))

    def acknowledge(self, revisions):
        self.db.executemany("DELETE FROM graph_outbox WHERE entity_uid=? AND revision=?", revisions.items())

    def backup(self, directory_fd):
        """Provide a verified source snapshot before repair acknowledges revisions."""
        filename = f"calendar-before-repair-{uuid4()}.sqlite3"
        if current_scope() is not None:
            before_change()
        else:
            root = self.db.execute("SELECT workspace_root FROM calendar_metadata").fetchone()[0]
            destination = Path(os.readlink(f"/proc/self/fd/{directory_fd}"))
            if destination.is_relative_to(root):
                before_change()
        fd = os.open(filename, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW,
                     0o600, dir_fd=directory_fd)
        try:
            target = sqlite3.connect(f"file:/proc/self/fd/{directory_fd}/{filename}?mode=rw", uri=True)
            try:
                self.db.backup(target)
                if (target.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
                        or target.execute("PRAGMA foreign_key_check").fetchone() is not None):
                    raise ModuleError("Calendar repair backup failed validation.", "graph_backup_failed")
            finally:
                target.close()
            os.fsync(fd)
            os.fsync(directory_fd)
        finally:
            os.close(fd)
        return filename


class CalendarAdapter:
    module_key = "calendar"
    entity_types = ("event",)
    schema_version = SCHEMA_VERSION

    @contextmanager
    def session(self, root):
        with database(root, write=True, graph_delivery=True) as db:
            yield CalendarSession(db)

    @contextmanager
    def read_session(self, root):
        with database(root) as db:
            yield CalendarSession(db)

    def resolve_local(self, root, entity_type, local_id):
        if entity_type != "event":
            raise ModuleError("Calendar supports the event entity type.", "graph_entity_type_unsupported")
        try:
            identifier = event_uid(local_id)
        except ValueError as exc:
            raise ModuleError(str(exc), "invalid_entity_reference") from exc
        with database(root) as db:
            row = db.execute(f"SELECT {_ENTITY_FIELDS} FROM events WHERE id=?", (identifier,)).fetchone()
            return None if row is None else ResolvedEntity(_entity(row), identifier)

    # The Calendar event UUID serves as both local ID and entity UID.
    resolve_uid = resolve_local
