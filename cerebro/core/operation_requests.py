"""Small source-owned request ledger; callers supply an authorized transaction.

The ledger belongs in the domain database. It never claims atomicity with Graph.
"""

import hashlib
import json
import re

from cerebro.module_sdk import ModuleError

TABLE = ("CREATE TABLE operation_requests (request_id TEXT PRIMARY KEY NOT NULL, "
         "fingerprint TEXT NOT NULL, result TEXT)")


def fingerprint(arguments):
    return hashlib.sha256(json.dumps(arguments, sort_keys=True, ensure_ascii=True,
                                     separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def validate_request_id(request_id):
    if not isinstance(request_id, str) or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}", request_id) is None:
        raise ModuleError("request_id must contain 1..128 ASCII letters, digits, _, ., : or -.", "invalid_arguments")


def lookup(connection, request_id, digest):
    validate_request_id(request_id)
    row = connection.execute("SELECT fingerprint, result FROM operation_requests WHERE request_id = ?",
                             (request_id,)).fetchone()
    if row is None:
        return None
    if row[0] != digest:
        raise ModuleError("Request identifier is already bound to different arguments.", "request_conflict")
    return json.loads(row[1]) if row[1] is not None else None


def reserve(connection, request_id, digest):
    lookup(connection, request_id, digest)
    connection.execute("INSERT OR IGNORE INTO operation_requests VALUES (?, ?, NULL)", (request_id, digest))


def finish(connection, request_id, result):
    connection.execute("UPDATE operation_requests SET result = ? WHERE request_id = ? AND result IS NULL",
                       (json.dumps(result, ensure_ascii=True, sort_keys=True), request_id))
