"""Validate the persisted invariants of a closed D1 record database."""

from collections import Counter
from datetime import UTC, datetime
from hashlib import sha256
import json
import re

from cerebro.application.definitions.record_pilot import (
    _REQUEST_ID, _check_compatible, _check_storage_values, _snapshot_type,
)
from cerebro.application.definitions.record_storage import _RECORD_COLUMNS, _SCHEMA, encode, reject


_DIGEST = re.compile(r"[0-9a-f]{64}")
_RECORD_ID = re.compile(r"[0-9a-f]{32}")
_INVALID = "invalid_declarative_inventory"


def require(condition):
    if not condition:
        reject(_INVALID)


def _decode(raw):
    require(type(raw) is str)
    decoded = json.loads(raw)
    require(encode(decoded) == raw)
    _check_storage_values(decoded)
    return decoded


def _fingerprint(operation, revision, arguments):
    return sha256(encode([operation, revision, arguments]).encode("ascii")).hexdigest()


def _validate_definitions(pilot, db, digests):
    revision_count = len(digests)
    require(db.execute("SELECT singleton, revision FROM active").fetchall() == [(1, revision_count)])
    documents = {}
    for expected, (revision, payload) in enumerate(
        db.execute("SELECT revision, payload FROM definitions ORDER BY revision"), 1,
    ):
        require(expected == revision and expected <= revision_count and type(payload) is bytes)
        require(sha256(payload).hexdigest() == digests[expected - 1])
        document = pilot._document(payload)
        require(document["revision"] == revision)
        _check_compatible(documents.get(revision - 1), document)
        documents[revision] = document
    require(len(documents) == revision_count)
    return documents


def _valid_timestamp(value):
    parsed = datetime.fromisoformat(value)
    return parsed.tzinfo == UTC and parsed.isoformat() == value


def _event_receipt(operation, snapshot, previous):
    revision = snapshot["definition_revision"]
    fields = snapshot["fields"]
    if operation == "record.create":
        require(snapshot["created_at"] == snapshot["updated_at"])
        return encode({"record": snapshot}), _fingerprint(operation, revision, {"fields": fields})
    require(snapshot["created_at"] == previous["created_at"] and previous["fields"].keys() <= fields.keys())
    if operation == "record.delete":
        require(encode(previous["fields"]) == encode(fields))
        return encode({"deleted": True}), _fingerprint(
            operation, revision, {"ref": snapshot["ref"], "version": previous["version"]},
        )
    # D1 stores the resulting snapshot but omits the submitted patch. Several
    # patches (including redundant fields) can yield the same snapshot.
    return encode({"record": snapshot}), None


def _validate_events(pilot, db, documents):
    snapshot_types = {revision: _snapshot_type(document) for revision, document in documents.items()}
    operations = {revision: {pin["id"] for pin in document["operations"]}
                  for revision, document in documents.items()}
    latest = {}
    receipts = Counter()
    previous_revision = 0
    events = db.execute("""
        SELECT o.sequence, o.operation, o.record_id, o.version, o.definition_revision, h.snapshot
        FROM outbox AS o LEFT JOIN history AS h USING (record_id, version)
        ORDER BY o.sequence
    """)
    for expected, (sequence, operation, record_id, version, revision, raw) in enumerate(events, 1):
        require(sequence == expected and type(record_id) is str and _RECORD_ID.fullmatch(record_id))
        require(type(revision) is int and revision >= previous_revision
                and operation in operations.get(revision, ()))
        previous_revision = revision
        previous = latest.get(record_id)
        if previous is None:
            require(version == 1 and operation == "record.create")
        else:
            require(previous["state"] == "active" and version == previous["version"] + 1
                    and operation in {"record.update", "record.delete"})
        require(type(version) is int)
        snapshot = _decode(raw)
        require(snapshot_types[revision].accepts(snapshot))
        require(snapshot["ref"] == {"module_id": pilot.module_id, "record_id": record_id}
                and snapshot["version"] == version and snapshot["definition_revision"] == revision
                and snapshot["state"] == ("trash" if operation == "record.delete" else "active")
                and _valid_timestamp(snapshot["created_at"]) and _valid_timestamp(snapshot["updated_at"]))
        receipts[_event_receipt(operation, snapshot, previous)] += 1
        latest[record_id] = snapshot

    require(db.execute("SELECT count(*) FROM history").fetchone()[0] == receipts.total())
    for row in db.execute(f"SELECT {_RECORD_COLUMNS} FROM records"):
        require(type(row[1]) is int and type(row[2]) is int)
        _decode(row[-1])
        require(encode(pilot._storage.snapshot(row)) == encode(latest.pop(row[0], None)))
    require(not latest)
    return receipts


def _validate_receipts(db, receipts):
    for request, fingerprint, response in db.execute("SELECT request_id, fingerprint, response FROM requests"):
        require(type(request) is str and _REQUEST_ID.fullmatch(request)
                and type(fingerprint) is str and _DIGEST.fullmatch(fingerprint) and type(response) is str)
        exact = response, fingerprint
        key = exact if receipts.get(exact) else (response, None)
        require(receipts.get(key, 0) > 0)
        receipts[key] -= 1
    require(receipts.total() == 0)


def validate_record_storage(pilot, digests):
    """Check the exact D1 schema and relations against host-pinned revision bytes."""
    with pilot._storage.transaction():
        db = pilot._storage.connection
        expected = {(name, "table", name, sql) for name, sql in _SCHEMA.items()}
        expected.update((f"sqlite_autoindex_{name}_1", "index", name, None)
                        for name in ("records", "history", "requests"))
        actual = db.execute("SELECT name, type, tbl_name, sql FROM main.sqlite_schema").fetchall()
        require(len(actual) == len(expected) and set(actual) == expected)
        require(db.execute("PRAGMA main.application_id").fetchone() == (0,))
        require(db.execute("PRAGMA main.integrity_check").fetchall() == [("ok",)])
        documents = _validate_definitions(pilot, db, digests)
        _validate_receipts(db, _validate_events(pilot, db, documents))
