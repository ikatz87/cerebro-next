"""Link validation, search, and lifecycle operations."""

from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
import json
import re
import unicodedata
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from cerebro.module_sdk import Graph, ModuleError, workspace

from .storage import transaction

_LINKS = """
    SELECT links.*, (
        SELECT json_group_array(tag)
        FROM (SELECT tag FROM link_tags WHERE link_id = links.id ORDER BY tag)
    ) AS tags
    FROM links
"""
_HOST = re.compile(r"[a-zA-Z0-9_](?:[a-zA-Z0-9_-]*[a-zA-Z0-9_])?", re.ASCII)
_BAD_ESCAPE = re.compile(r"%(?![0-9a-fA-F]{2})")


def _url(value):
    try:
        if (not value or any(char.isspace() or unicodedata.category(char) in {"Cc", "Cs"}
                             or char in '<>"{}|\\^\x60' for char in value)
                or _BAD_ESCAPE.search(value)):
            raise ValueError
        parsed = urlsplit(value)
        authority = parsed.netloc.rsplit("@", 1)[-1]
        host = parsed.hostname
        if (parsed.scheme not in {"http", "https"} or not host or parsed.netloc.count("@") > 1
                or (parsed.port is None and authority.endswith(":"))):
            raise ValueError
        if authority.startswith("["):
            if not re.fullmatch(r"\[[^\[\]]+\](?::[0-9]+)?", authority):
                raise ValueError
        else:
            labels = host.removesuffix(".").split(".")
            if any(not _HOST.fullmatch(label.encode("idna").decode("ascii")) for label in labels):
                raise ValueError
    except ValueError as exc:
        raise ModuleError("Use a valid HTTP or HTTPS URL with a host, such as https://example.org/docs.",
                          "invalid_url") from exc
    return value


def _text(value, label, *, optional=False):
    if value is None and optional:
        return None
    if not isinstance(value, str) or "\x00" in value or any(0xD800 <= ord(char) <= 0xDFFF for char in value):
        raise ModuleError(f"{label} must be valid text.", "invalid_arguments")
    text = unicodedata.normalize("NFC", value.strip())
    if not text:
        if optional:
            return None
        raise ModuleError(f"{label} must not be empty.", "invalid_arguments")
    return text


def _fold(value):
    return unicodedata.normalize("NFC", value.casefold())


def _tags(values):
    return sorted({_fold(_text(tag, "Tag")) for tag in values or ()})


def _timestamp(previous=None):
    now = datetime.now(UTC)
    if previous is not None:
        now = max(now, datetime.fromisoformat(previous) + timedelta(microseconds=1))
    return _format_timestamp(now)


def _format_timestamp(value):
    return value.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _record(row):
    record = dict(row)
    record["tags"] = json.loads(record["tags"])
    return record


def _uuid(value, label):
    try:
        return str(UUID(value))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ModuleError(f"A valid {label} UUID is required.", "invalid_uuid") from exc


def _get(db, link_id, *, include_deleted=False):
    link_id = _uuid(link_id, "Link")
    row = db.execute(_LINKS + " WHERE id = ?", (link_id,)).fetchone()
    if row is None:
        raise ModuleError("Link was not found in this workspace.", "link_not_found")
    if row["deleted_at"] is not None and not include_deleted:
        raise ModuleError("Link is in Trash. Use --include-deleted or restore it.", "link_deleted")
    return _record(row)


def _available_url(db, url, link_id, *, active_only=False):
    row = db.execute(
        "SELECT id, deleted_at FROM links WHERE url = ? AND id <> ? "
        "AND (? = 0 OR deleted_at IS NULL) ORDER BY deleted_at, id LIMIT 1",
        (url, link_id, active_only),
    ).fetchone()
    if row is None:
        return
    details = {"existing_link_id": row["id"]}
    if row["deleted_at"] is not None:
        raise ModuleError(f"URL belongs to a Link in Trash. Restore it with 'cerebro links restore {row['id']}'.",
                          "duplicate_deleted_url", details=details)
    raise ModuleError("URL is already saved in an active Link. Use its UUID to read or update it.",
                      "duplicate_url", details=details)


def _save_tags(db, link_id, tags):
    db.executemany("INSERT INTO link_tags (link_id, tag) VALUES (?, ?)",
                   ((link_id, tag) for tag in tags))


@contextmanager
def _write_link(root, link_id):
    with workspace(root) as canonical:
        with transaction(canonical, write=True) as db:
            yield db
            identifier = _uuid(link_id, "Link")
            pending = db.execute("SELECT 1 FROM graph_outbox WHERE entity_uid=?", (identifier,)).fetchone()
        if pending:
            try:
                Graph(canonical).sync("links")
            except Exception as exc:
                raise ModuleError(
                    "Links write committed; Graph synchronization is pending. Run cerebro graph sync.",
                    "graph_sync_pending", details={"id": identifier, "committed": True},
                ) from exc


def create_link(root, *, url, title, description=None, category=None, tags=None):
    url = _url(url)
    title = _text(title, "Title")
    description = _text(description, "Description", optional=True)
    category = _text(category, "Category", optional=True)
    tags = _tags(tags)
    link_id = str(uuid4())
    with _write_link(root, link_id) as db:
        _available_url(db, url, link_id)
        stamp = _timestamp()
        db.execute(
            "INSERT INTO links (id, url, title, description, category, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (link_id, url, title, description, category, stamp, stamp),
        )
        _save_tags(db, link_id, tags)
        return _get(db, link_id)


def get_link(root, link_id, *, include_deleted=False):
    with transaction(root) as db:
        return _get(db, link_id, include_deleted=include_deleted)


def list_links(root, *, url=None, title=None, description=None, category=None, tags=None, status="active"):
    clauses = []
    parameters = []
    if status == "active":
        clauses.append("deleted_at IS NULL")
    elif status == "soft_deleted":
        clauses.append("deleted_at IS NOT NULL")
    elif status != "all":
        raise ModuleError("Status must be active, soft_deleted, or all.", "invalid_arguments")

    for column, value in (("url", url), ("title", title), ("description", description)):
        if value is not None:
            clauses.append(f"instr(fold({column}), ?) > 0")
            parameters.append(_fold(_text(value, column.capitalize())))
    if category is not None:
        clauses.append("fold(category) = ?")
        parameters.append(_fold(_text(category, "Category")))
    if normalized_tags := _tags(tags):
        clauses.append(
            "(SELECT count(*) FROM link_tags WHERE link_id = links.id "
            "AND tag IN (SELECT value FROM json_each(?))) = ?"
        )
        parameters.extend((json.dumps(normalized_tags), len(normalized_tags)))

    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    with transaction(root) as db:
        db.create_function("fold", 1, lambda text: _fold(text) if text is not None else None, deterministic=True)
        return [_record(row) for row in db.execute(
            _LINKS + where + " ORDER BY created_at DESC, id ASC", parameters,
        )]


def update_link(root, link_id, **changes):
    if "url" in changes:
        changes["url"] = _url(changes["url"])
    for field in ("title", "description", "category"):
        if field in changes:
            changes[field] = _text(changes[field], field.capitalize(), optional=field != "title")
    if "tags" in changes:
        changes["tags"] = _tags(changes["tags"])

    with _write_link(root, link_id) as db:
        current = _get(db, link_id)
        if not any(current[field] != value for field, value in changes.items()):
            return current
        updated = {**current, **changes, "updated_at": _timestamp(current["updated_at"])}
        if updated["url"] != current["url"]:
            _available_url(db, updated["url"], current["id"])
        db.execute("UPDATE links SET url=:url, title=:title, description=:description, category=:category, "
                   "updated_at=:updated_at WHERE id=:id", updated)
        if updated["tags"] != current["tags"]:
            db.execute("DELETE FROM link_tags WHERE link_id = ?", (current["id"],))
            _save_tags(db, current["id"], updated["tags"])
        return _get(db, current["id"])


def delete_link(root, link_id, *, expected_updated_at=None):
    with _write_link(root, link_id) as db:
        current = _get(db, link_id, include_deleted=True)
        if current["deleted_at"] is not None:
            return current
        if expected_updated_at is not None and current["updated_at"] != expected_updated_at:
            raise ModuleError("Link changed during confirmation. Review it and retry.", "link_changed")
        stamp = _timestamp(current["updated_at"])
        db.execute("UPDATE links SET deleted_at = ?, updated_at = ? WHERE id = ?", (stamp, stamp, current["id"]))
        return _get(db, current["id"], include_deleted=True)


def restore_link(root, link_id):
    with _write_link(root, link_id) as db:
        current = _get(db, link_id, include_deleted=True)
        if current["deleted_at"] is None:
            return current
        _available_url(db, current["url"], current["id"], active_only=True)
        db.execute("UPDATE links SET deleted_at = NULL, updated_at = ? WHERE id = ?",
                   (_timestamp(current["updated_at"]), current["id"]))
        return _get(db, current["id"])
