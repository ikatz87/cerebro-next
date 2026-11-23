"""Publish Link identity and lifecycle through Graph Protocol v1."""

from contextlib import contextmanager
from uuid import UUID

from cerebro.module_sdk import Entity, ModuleError, ResolvedEntity

from .storage import SCHEMA_VERSION, transaction

_ENTITY_FIELDS = "id, created_at, updated_at, deleted_at"


def _link_uid(value):
    try:
        if str(UUID(value)) == value:
            return value
    except (AttributeError, TypeError, ValueError):
        pass
    raise ValueError("Expected a canonical Link UUID.")


def _entity(row):
    return Entity("link", _link_uid(row["id"]), row["created_at"], row["updated_at"], row["deleted_at"])


class LinksSession:
    def __init__(self, db):
        self.db = db

    def entities(self):
        for row in self.db.execute(f"SELECT {_ENTITY_FIELDS} FROM links ORDER BY id"):
            yield _entity(row)

    def pending(self):
        return dict(self.db.execute("SELECT entity_uid, revision FROM graph_outbox"))

    def acknowledge(self, revisions):
        self.db.executemany("DELETE FROM graph_outbox WHERE entity_uid=? AND revision=?", revisions.items())


class LinksAdapter:
    module_key = "links"
    entity_types = ("link",)
    schema_version = SCHEMA_VERSION

    @contextmanager
    def session(self, root):
        with transaction(root, write=True, graph_delivery=True) as db:
            yield LinksSession(db)

    @contextmanager
    def read_session(self, root):
        with transaction(root) as db:
            yield LinksSession(db)

    def resolve_local(self, root, entity_type, local_id):
        if entity_type != "link":
            raise ModuleError("Links supports the link entity type.", "graph_entity_type_unsupported")
        try:
            identifier = _link_uid(local_id)
        except ValueError as exc:
            raise ModuleError(str(exc), "invalid_entity_reference") from exc
        with transaction(root) as db:
            row = db.execute(f"SELECT {_ENTITY_FIELDS} FROM links WHERE id=?", (identifier,)).fetchone()
            return None if row is None else ResolvedEntity(_entity(row), identifier)

    resolve_uid = resolve_local
