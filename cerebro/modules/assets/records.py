"""Shared validation, timestamps, and transactional Assets writes."""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import unicodedata
from uuid import UUID

from cerebro.module_sdk import Graph, ModuleError, workspace

from . import storage


def _name(value, label, *, normalize=True):
    if not isinstance(value, str) or not value.strip() or any(0xD800 <= ord(char) <= 0xDFFF for char in value):
        raise ModuleError(f"{label} must be non-empty valid text.", "invalid_name")
    return unicodedata.normalize("NFC", value.strip()) if normalize else value.strip()


def _uuid(value):
    try:
        return str(UUID(value))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ModuleError("A valid UUID is required.", "invalid_uuid") from exc


def _timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _later(previous):
    now = _timestamp()
    if now <= previous:
        now = (datetime.fromisoformat(previous.replace("Z", "+00:00")) + timedelta(microseconds=1)).isoformat(
            timespec="microseconds").replace("+00:00", "Z")
    return now


@contextmanager
def write_entity(root, entity_id, *, group=False):
    with workspace(root) as canonical:
        with storage.database(canonical, write=True) as db:
            db.execute("BEGIN IMMEDIATE")
            yield db
            # A group selector is resolved inside the write transaction.
            identifier = _uuid(entity_id() if callable(entity_id) else entity_id)
            table = "group_graph_outbox" if group else "graph_outbox"
            pending = db.execute(f"SELECT 1 FROM {table} WHERE entity_uid=?", (identifier,)).fetchone()
        if pending:
            try:
                Graph(canonical).sync("assets")
            except Exception as exc:
                raise ModuleError(
                    "Assets write committed; Graph synchronization is pending. Run cerebro graph sync.",
                    "graph_sync_pending", details={"id": identifier, "committed": True},
                ) from exc
