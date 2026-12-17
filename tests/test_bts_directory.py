"""Directory contracts on synthetic SQLite fixtures. No application or module installation."""

from contextlib import contextmanager
import json
import sqlite3
from uuid import uuid4

import pytest
from typer.testing import CliRunner

from cerebro.core import initialization as init
from cerebro.core.main_router import app
from cerebro.module_sdk import ModuleError
from cerebro.modules.companies import storage as companies

OLD = ("assets", "bills", "calendar", "companies", "contacts", "learning",
       "links", "notes", "projects", "shopping", "tasks")
BINDING = ("synthetic-workspace", "/synthetic", 1000)


def test_versioned_initialization_lists(tmp_path, monkeypatch):
    profile = {"profile_id": str(uuid4())}
    version_modules = {
        1: OLD,
        2: (*OLD, "timeline"),
        3: (*OLD, "timeline", "places"),
        4: (*OLD, "timeline", "places", "forge", "workflows"),
    }
    for version, names in version_modules.items():
        state = dict(version=version, modules=list(names), profile_id=profile["profile_id"],
                     root=str(tmp_path), state="ready")
        monkeypatch.setattr(init, "_read_file", lambda *a, **kw: (json.dumps(state), None))
        assert init._read(None, tmp_path, profile) == state
        state["modules"].reverse()
        with pytest.raises(ModuleError, match="initialization"):
            init._read(None, tmp_path, profile)
    assert init.CURRENT_VERSION == 4
    assert init.DEFAULT_MODULES == version_modules[4]


def test_public_organization_cli_aliases():
    runner = CliRunner()
    commands = runner.invoke(app, ["--help"])
    assert commands.exit_code == 0
    assert "organizations" in commands.output and "companies" not in commands.output
    for path in (["organizations"], ["companies"], ["modules", "companies"]):
        result = runner.invoke(app, [*path, "update", "--help"])
        assert result.exit_code == 0 and "--clear" in result.output


def test_companies_history_and_transactional_upgrade():
    db = sqlite3.connect(":memory:")
    for statement in companies.SCHEMA_V1.values():
        db.execute(statement)
    db.execute("PRAGMA user_version=1")
    db.execute("INSERT INTO companies_metadata VALUES(1,?,?,?)", BINDING)
    identity = str(uuid4())
    db.execute("INSERT INTO companies(id,name,address,working_hours,created_at,updated_at,deleted_at) "
               "VALUES(?,?,?,?,?,?,?)", (identity, "Same", "legacy", "unknown", "1", "2", "3"))
    db.execute("INSERT INTO company_values VALUES(?,?,?,?)", (identity, "phones", "123", "123"))
    db.commit()
    def snapshot():
        return [db.execute("SELECT * FROM " + table).fetchall()
                for table in ("companies", "company_values", "companies_metadata", "graph_outbox")]
    retained = snapshot()
    assert companies._validate(db, BINDING) == 1
    assert db.execute("PRAGMA user_version").fetchone() == (1,)
    db.execute("CREATE TABLE unexpected(value)")
    with db, pytest.raises(ModuleError):
        companies.migrate_schema(db, BINDING)
    assert snapshot() == retained and db.execute("PRAGMA user_version").fetchone() == (1,)
    db.execute("DROP TABLE unexpected")
    with db:
        db.execute("BEGIN")
        companies.migrate_schema(db, BINDING)
    assert companies._validate(db, BINDING) == 2 and snapshot() == retained
    with db:
        companies.migrate_schema(db, BINDING)
    assert snapshot() == retained


def test_places_records_and_outbox(monkeypatch):
    from cerebro.modules.places import service, storage
    from cerebro.modules.places.graph_adapter import PlacesSession
    db = sqlite3.connect(":memory:")
    storage._initialize(db, BINDING)
    db.row_factory = sqlite3.Row

    @contextmanager
    def transaction(*args, **kwargs):
        with db:
            yield db
    monkeypatch.setattr(service, "transaction", transaction)
    monkeypatch.setattr(service, "deliver", lambda *a: None)
    create = service.create_place.__wrapped__
    first = create(None, name="Store", address="Shared", city="Požarevac", latitude=45, longitude=20)
    second = create(None, name="Store", address="Shared", city="Požarevac")
    third = create(None, name="Trail")
    assert len({i["id"] for i in (first, second, third)}) == 3
    assert first["entity_ref"] == "places:place:" + first["id"]
    page = service.list_places(None, query="POŽAREVAC", limit=1, offset=1)
    assert page["total"] == 2 and len(page["items"]) == 1
    for coords in ({"latitude": 0}, {"longitude": 0}, {"latitude": -91, "longitude": 2},
                   {"latitude": 1, "longitude": float("nan")}, {"latitude": False, "longitude": 0}):
        with pytest.raises(ModuleError):
            create(None, name="Invalid", **coords)
    assert len(PlacesSession(db).pending()) == 3
    deleted = service.set_deleted.__wrapped__(None, first["id"], deleted=True)
    assert deleted["deleted_at"] and service.list_places(None, city="požar")["total"] == 1
    restored = service.set_deleted.__wrapped__(None, first["id"], deleted=False)
    assert restored["created_at"] == first["created_at"] and restored["entity_ref"] == first["entity_ref"]


def test_directory_types_and_denied_branch_lookup(monkeypatch):
    from cerebro.core.access import invocation_scope
    from cerebro.modules.companies import directory
    from cerebro.modules.directory_types import DIRECTORY_TYPES
    assert DIRECTORY_TYPES["EMPLOYS"][:2] == (("companies", "company"), ("contacts", "contact"))
    assert DIRECTORY_TYPES["HAS_BRANCH_AT"][:2] == (("companies", "company"), ("places", "place"))
    with invocation_scope({"companies"}, {"read", "write"}):
        for call in (lambda: directory.get_branch(None, "unknown", "unknown"),
                     lambda: directory.list_branches(None, "unknown", city="Požarevac")):
            with pytest.raises(ModuleError) as err:
                call()
            assert err.value.code == "module_not_authorized"


def test_complaint_requires_branch_selection_even_with_one_email():
    from cerebro.modules.companies.directory import complaint_recipient
    local = {"kind": "email", "purpose": "complaint", "value": "local@example.org"}
    central = {"kind": "email", "purpose": "complaint", "value": "central@example.org"}
    items = [{"relationship_uid": "one", "channels": [local]}, {"relationship_uid": "two", "channels": []}]
    assert complaint_recipient(items, [central])["outcome"] == "selection_required"
    assert complaint_recipient(items[1:], [central]) == {
        "outcome": "no_local_channel", "relationship_uid": "two", "local_channels": [], "central_channels": [central]}


def test_interrupted_schema_upgrade_rolls_back_every_ddl_statement():
    with sqlite3.connect(":memory:") as db:
        for sql in companies.SCHEMA_V1.values():
            db.execute(sql)
        db.execute("INSERT INTO companies_metadata VALUES(1,?,?,?)", BINDING)
        db.execute("PRAGMA user_version=1")
        db.commit()
        def interrupt(action, first, second, database, source):
            if action == sqlite3.SQLITE_CREATE_TABLE and first == "branch_channels":
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK
        db.set_authorizer(interrupt)
        with pytest.raises(sqlite3.DatabaseError), db:
            db.execute("BEGIN")
            companies.migrate_schema(db, BINDING)
        db.set_authorizer(None)
        assert companies._validate(db, BINDING) == 1
        assert not db.execute("SELECT name FROM sqlite_schema WHERE name='organization_branches'").fetchall()
