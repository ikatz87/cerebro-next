"""Expose Assets identities and lifecycle through Graph Protocol v1."""

from contextlib import contextmanager
import os
import sqlite3
from uuid import UUID, uuid4

from cerebro.mutation import before_change
from cerebro.module_sdk import Entity, ModuleError, ResolvedEntity

from .storage import SCHEMA_VERSION, database

_ENTITY_FIELDS = "id, created_at, updated_at, deleted_at"
_ENTITY_TABLES = {"asset": "assets", "group": "asset_groups"}
_GROUP_DELIVERY_PREFIX = "group:"


def _entity_uid(value, kind):
    try:
        identifier = UUID(value)
        if str(identifier) == value and (kind == "asset" or identifier.version == 4):
            return value
    except (AttributeError, TypeError, ValueError):
        pass
    expected = "Asset UUID" if kind == "asset" else "Asset Group UUIDv4"
    raise ValueError(f"Expected a canonical {expected}.")


def _entity(kind, row):
    return Entity(kind, _entity_uid(row["id"], kind), row["created_at"], row["updated_at"], row["deleted_at"])


class AssetsSession:
    def __init__(self, db):
        self.db = db

    def entities(self):
        for kind, table in _ENTITY_TABLES.items():
            for row in self.db.execute(f"SELECT {_ENTITY_FIELDS} FROM {table} ORDER BY id"):
                yield _entity(kind, row)

    def pending(self):
        return dict(self.db.execute(
            "SELECT entity_uid, revision FROM graph_outbox "
            "UNION ALL SELECT ? || entity_uid, revision FROM group_graph_outbox",
            (_GROUP_DELIVERY_PREFIX,),
        ))

    def acknowledge(self, revisions):
        assets, groups = [], []
        for key, revision in revisions.items():
            if key.startswith(_GROUP_DELIVERY_PREFIX):
                groups.append((key.removeprefix(_GROUP_DELIVERY_PREFIX), revision))
            else:
                assets.append((key, revision))
        self.db.executemany("DELETE FROM graph_outbox WHERE entity_uid=? AND revision=?", assets)
        self.db.executemany("DELETE FROM group_graph_outbox WHERE entity_uid=? AND revision=?", groups)

    def backup(self, directory_fd):
        """Provide Graph repair a verified source snapshot before acknowledgement."""
        filename = f"assets-before-repair-{uuid4()}.sqlite3"
        before_change()
        fd = os.open(filename, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW,
                     0o600, dir_fd=directory_fd)
        try:
            target = sqlite3.connect(f"file:/proc/self/fd/{directory_fd}/{filename}?mode=rw", uri=True)
            try:
                self.db.backup(target)
                if (target.execute("PRAGMA integrity_check").fetchone()[0] != "ok"
                        or target.execute("PRAGMA foreign_key_check").fetchone() is not None):
                    raise ModuleError("Assets repair backup failed validation.", "graph_backup_failed")
            finally:
                target.close()
            os.fsync(fd)
            os.fsync(directory_fd)
        finally:
            os.close(fd)
        return filename


class AssetsAdapter:
    module_key = "assets"
    entity_types = tuple(_ENTITY_TABLES)
    schema_version = SCHEMA_VERSION

    def delivery_key(self, entity):
        if entity.entity_type == "group":
            return _GROUP_DELIVERY_PREFIX + entity.entity_uid
        return entity.entity_uid

    @contextmanager
    def session(self, root):
        with database(root, write=True, graph_delivery=True) as db:
            db.execute("BEGIN IMMEDIATE")
            yield AssetsSession(db)

    @contextmanager
    def read_session(self, root):
        with database(root) as db:
            db.execute("BEGIN")
            yield AssetsSession(db)

    def resolve_local(self, root, entity_type, local_id):
        table = _ENTITY_TABLES.get(entity_type)
        if table is None:
            raise ModuleError("Assets supports asset and group entities.", "graph_entity_type_unsupported")
        try:
            identifier = _entity_uid(local_id, entity_type)
        except ValueError as exc:
            raise ModuleError(str(exc), "invalid_entity_reference") from exc
        with database(root) as db:
            row = db.execute(f"SELECT {_ENTITY_FIELDS} FROM {table} WHERE id=?", (identifier,)).fetchone()
            return None if row is None else ResolvedEntity(_entity(entity_type, row), identifier)

    # Both entity kinds use their UUID as local ID and entity UID.
    resolve_uid = resolve_local
