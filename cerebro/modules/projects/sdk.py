"""Expose Project identity and lifecycle through Graph Protocol v1."""

from contextlib import contextmanager
import os
import sqlite3
from uuid import uuid4

from cerebro.mutation import before_change
from cerebro.module_sdk import Entity, ModuleError, ResolvedEntity

from .service import _identifier
from .storage import SCHEMA_VERSION, transaction


_FIELDS = "id, created_at, updated_at, deleted_at"


def _entity(row):
    return Entity("project", row["id"], row["created_at"], row["updated_at"], row["deleted_at"])


class ProjectsSession:
    def __init__(self, db):
        self.db = db

    def entities(self):
        for row in self.db.execute(f"SELECT {_FIELDS} FROM projects ORDER BY id"):
            yield _entity(row)

    def pending(self):
        return dict(self.db.execute("SELECT entity_uid, revision FROM graph_outbox"))

    def acknowledge(self, revisions):
        self.db.executemany("DELETE FROM graph_outbox WHERE entity_uid=? AND revision=?", revisions.items())

    def backup(self, directory_fd):
        """Provide a verified source snapshot before repair acknowledges revisions."""
        filename = f"projects-before-repair-{uuid4()}.sqlite3"
        before_change()
        fd = os.open(filename, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW,
                     0o600, dir_fd=directory_fd)
        try:
            target = sqlite3.connect(f"file:/proc/self/fd/{directory_fd}/{filename}?mode=rw", uri=True)
            try:
                self.db.backup(target)
                if (target.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
                        or target.execute("PRAGMA foreign_key_check").fetchone() is not None):
                    raise ModuleError("Projects repair backup failed validation.", "graph_backup_failed")
            finally:
                target.close()
            os.fsync(fd)
            os.fsync(directory_fd)
        finally:
            os.close(fd)
        return filename


class ProjectsAdapter:
    module_key = "projects"
    schema_version = SCHEMA_VERSION
    entity_types = ("project",)

    @contextmanager
    def session(self, root):
        with transaction(root, graph_delivery=True) as db:
            yield ProjectsSession(db)

    @contextmanager
    def read_session(self, root):
        with transaction(root) as db:
            if db.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION:
                raise ModuleError(
                    "Projects requires Graph backfill. Run cerebro graph sync, or install Projects if Graph is missing.",
                    "projects_schema_upgrade_required",
                )
            yield ProjectsSession(db)

    def resolve_local(self, root, entity_type, local_id):
        if entity_type not in self.entity_types:
            raise ModuleError("Projects supports the project entity type.", "graph_entity_type_unsupported")
        try:
            identifier = _identifier(local_id)
        except ModuleError as exc:
            raise ModuleError(str(exc), "invalid_entity_reference") from exc
        with transaction(root) as db:
            row = db.execute(f"SELECT {_FIELDS} FROM projects WHERE id=?", (identifier,)).fetchone()
            return None if row is None else ResolvedEntity(_entity(row), row["id"])

    resolve_uid = resolve_local
