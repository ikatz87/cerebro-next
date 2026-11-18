"""Disposable SQLite adapter demonstrating a future module with opaque local IDs."""

from contextlib import contextmanager
import sqlite3

from cerebro.core.graph.protocol import Entity, ResolvedEntity
from cerebro.core.graph.registry import synchronize
from cerebro.core.profiles import ProfileError


class FixtureSession:
    """A future module with real SQLite storage and an opaque primary key."""

    def __init__(self, db):
        self.db = db

    def entities(self):
        return [Entity("item", row["uid"], "2026-11-18", "2026-11-18")
                for row in self.db.execute("SELECT * FROM items")]

    def pending(self):
        return {}

    def acknowledge(self, revisions):
        pass


class FixtureAdapter:
    module_key = "fixture"
    schema_version = 1
    entity_types = ("item",)

    @contextmanager
    def session(self, root):
        with sqlite3.connect(root / ".cerebro/fixture.sqlite3") as db:
            db.row_factory = sqlite3.Row
            yield FixtureSession(db)

    def _resolve(self, root, entity_type, predicate, value):
        if entity_type != "item":
            raise ProfileError("Unsupported fixture entity type", "graph_entity_type_unsupported")
        with sqlite3.connect(f"file:{root}/.cerebro/fixture.sqlite3?mode=ro", uri=True) as db:
            row = db.execute("SELECT local_id, uid FROM items WHERE " + predicate, (value,)).fetchone()
            return None if row is None else ResolvedEntity(Entity("item", row[1], "2026-11-18", "2026-11-18"), row[0])

    def resolve_local(self, root, entity_type, local_id):
        return self._resolve(root, entity_type, "local_id=?", local_id)

    def resolve_uid(self, root, entity_type, entity_uid):
        return self._resolve(root, entity_type, "uid=?", entity_uid)


def install_fixture(root):
    path = root / ".cerebro/fixture.sqlite3"
    path.touch(mode=0o600)
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE items(local_id TEXT PRIMARY KEY, uid TEXT UNIQUE NOT NULL)")
        db.execute("INSERT INTO items VALUES ('opaque/key:α', 'fixture-stable-uid')")
    synchronize(root, FixtureAdapter())
    return FixtureAdapter()
