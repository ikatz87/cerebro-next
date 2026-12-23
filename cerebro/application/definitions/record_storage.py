"""Private SQLite storage for the synthetic declarative record pilot."""

from contextlib import contextmanager
from datetime import UTC, datetime
import json
from uuid import uuid4

from cerebro.module_sdk import ModuleError


_SCHEMA = {
    "identity": "CREATE TABLE identity (profile TEXT NOT NULL, module TEXT NOT NULL)",
    "definitions": """CREATE TABLE definitions (
        revision INTEGER PRIMARY KEY, payload BLOB NOT NULL
    )""",
    "active": "CREATE TABLE active (singleton INTEGER PRIMARY KEY CHECK (singleton = 1), revision INTEGER NOT NULL)",
    "records": """CREATE TABLE records (
        id TEXT PRIMARY KEY NOT NULL, version INTEGER NOT NULL, definition_revision INTEGER NOT NULL,
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL, state TEXT NOT NULL, fields TEXT NOT NULL
    )""",
    "history": """CREATE TABLE history (
        record_id TEXT NOT NULL, version INTEGER NOT NULL, snapshot TEXT NOT NULL,
        PRIMARY KEY (record_id, version)
    )""",
    "outbox": """CREATE TABLE outbox (
        sequence INTEGER PRIMARY KEY, operation TEXT NOT NULL, record_id TEXT NOT NULL,
        version INTEGER NOT NULL, definition_revision INTEGER NOT NULL
    )""",
    "requests": """CREATE TABLE requests (
        request_id TEXT PRIMARY KEY NOT NULL, fingerprint TEXT NOT NULL, response TEXT NOT NULL
    )""",
}

_RECORD_COLUMNS = "id, version, definition_revision, created_at, updated_at, state, fields"
_COMPARISONS = {"eq": "=", "lt": "<", "lte": "<=", "gt": ">", "gte": ">="}


def reject(code):
    raise ModuleError("Declarative pilot request rejected.", code)


def encode(value):
    try:
        return json.dumps(value, sort_keys=True, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    except (ValueError, TypeError, RecursionError):
        reject("invalid_arguments")


class RecordStorage:
    """Use a dedicated host connection under explicit transaction boundaries."""

    def __init__(self, connection, profile_id, module_id, *, initialize=False):
        self.connection = connection
        self.identity = (profile_id, module_id)
        with self.transaction(write=initialize, check_identity=False):
            schema = dict(connection.execute(
                "SELECT name, sql FROM main.sqlite_schema WHERE name NOT GLOB 'sqlite_*'"
            ))
            if initialize:
                if schema or connection.execute("PRAGMA main.user_version").fetchone() != (0,):
                    reject("invalid_pilot_storage")
                for statement in _SCHEMA.values():
                    connection.execute(statement)
                connection.execute("INSERT INTO identity VALUES (?, ?)", self.identity)
                connection.execute("PRAGMA main.user_version = 1")
            elif schema != _SCHEMA or connection.execute("PRAGMA main.user_version").fetchone() != (1,):
                reject("invalid_pilot_storage")
            self.check_identity()

    def check_identity(self):
        if self.connection.execute("SELECT profile, module FROM identity").fetchall() != [self.identity]:
            reject("invalid_pilot_storage")

    @contextmanager
    def transaction(self, *, write=False, check_identity=True):
        connection = self.connection
        if connection.in_transaction or connection.row_factory is not None:
            reject("invalid_pilot_connection")
        if any(name != "main" for _, name, _ in connection.execute("PRAGMA database_list")):
            reject("invalid_pilot_connection")
        connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        try:
            if check_identity:
                self.check_identity()
            yield
            connection.execute("COMMIT")
        except BaseException:
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            raise

    def active_revision(self):
        row = self.connection.execute("SELECT revision FROM active WHERE singleton = 1").fetchone()
        return row[0] if row else None

    def definition(self, revision):
        row = self.connection.execute("SELECT payload FROM definitions WHERE revision = ?", (revision,)).fetchone()
        return row[0] if row else None

    def record(self, record_id):
        row = self.connection.execute(
            f"SELECT {_RECORD_COLUMNS} FROM records WHERE id = ? AND state = 'active'", (record_id,)
        ).fetchone()
        if row is None:
            reject("record_not_found")
        return self.snapshot(row)

    def create_receipt(self, request_id):
        """Read the immutable create response from a validated D1 image, never the latest fields."""
        row = self.connection.execute(
            "SELECT response FROM requests WHERE request_id = ?", (request_id,)
        ).fetchone()
        if row is None:
            return None
        record = json.loads(row[0]).get("record")
        if not record or record["version"] != 1:
            reject("request_conflict")
        snapshot = self.connection.execute(
            "SELECT snapshot FROM history WHERE record_id = ? AND version = 1",
            (record["ref"]["record_id"],),
        ).fetchone()
        if snapshot != (encode(record),):
            reject("invalid_pilot_storage")
        return record

    def snapshot(self, row):
        record_id, version, revision, created, updated, state, fields = row
        return {
            "ref": {"module_id": self.identity[1], "record_id": record_id},
            "version": version, "definition_revision": revision, "created_at": created,
            "updated_at": updated, "state": state, "fields": json.loads(fields),
        }

    def page(self, *, limit, offset, query, predicate):
        clauses = ["state = 'active'"]
        arguments = []
        if query is not None:
            # SQLite instr treats metacharacters as literal text.
            clauses.append(
                "EXISTS (SELECT 1 FROM json_each(records.fields) "
                "WHERE type = 'text' AND instr(value, ?) > 0)"
            )
            arguments.append(query)
        if predicate is not None:
            name, operator, value = predicate
            path = f"$.{name}"
            if value is None:
                clauses.append("json_type(fields, ?) = 'null'")
                arguments.append(path)
            else:
                clauses.append(f"json_extract(fields, ?) {_COMPARISONS[operator]} ?")
                arguments.extend((path, value))
        where = " AND ".join(clauses)
        rows = self.connection.execute(
            f"SELECT {_RECORD_COLUMNS} FROM records WHERE {where} ORDER BY id LIMIT ? OFFSET ?",
            (*arguments, limit + 1, offset),
        ).fetchall()
        return {
            "items": [self.snapshot(row) for row in rows[:limit]],
            "next_offset": offset + limit if len(rows) > limit else None,
        }

    def change(self, operation, revision, *, fields=None, previous=None):
        now = datetime.now(UTC).isoformat()
        if previous is None:
            record_id, version, created = uuid4().hex, 1, now
        else:
            record_id = previous["ref"]["record_id"]
            version, created = previous["version"] + 1, previous["created_at"]
        state = "trash" if operation == "record.delete" else "active"
        values = (record_id, version, revision, created, now, state, encode(fields))
        if previous is None:
            self.connection.execute("INSERT INTO records VALUES (?, ?, ?, ?, ?, ?, ?)", values)
        else:
            self.connection.execute(
                """UPDATE records SET version = ?, definition_revision = ?, created_at = ?,
                updated_at = ?, state = ?, fields = ? WHERE id = ?""",
                (*values[1:], record_id),
            )
        snapshot = self.snapshot(values)
        self.connection.execute("INSERT INTO history VALUES (?, ?, ?)", (record_id, version, encode(snapshot)))
        self.connection.execute(
            "INSERT INTO outbox (operation, record_id, version, definition_revision) VALUES (?, ?, ?, ?)",
            (operation, record_id, version, revision),
        )
        return snapshot
