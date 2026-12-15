"""Local messages stored in the selected workspace's private metadata."""

from contextlib import contextmanager
from datetime import UTC, datetime
import json
import os
from uuid import UUID, uuid4

from .modules import MAX_FILE_SIZE, _child, _json, _publish_file, _read_file
from .profiles import ProfileError, _read_registration, _workspace_directory


def _message_id(value):
    try:
        return str(UUID(value))
    except ValueError:
        raise ProfileError("Supply an Inbox message UUID.", "invalid_uuid") from None


@contextmanager
def _storage(root, *, write=False, create=False):
    with _workspace_directory(root, write=write) as (canonical, fd):
        profile_id = _read_registration(fd, canonical)["profile_id"]
        with _child(fd, "inbox", create=create, missing=not create) as inbox_fd:
            yield inbox_fd, profile_id


def _read(fd, message_id, profile_id):
    record = _read_file(fd, f"{message_id}.json", missing=True) if fd is not None else None
    if record is None:
        raise ProfileError("Inbox message was not found in this workspace.", "inbox_message_not_found")
    try:
        message = json.loads(record[0])
        if (not isinstance(message, dict)
                or set(message) != {"id", "title", "body", "created_at", "status", "profile_id"}
                or not all(isinstance(value, str) for value in message.values())
                or message["id"] != message_id or message["profile_id"] != profile_id
                or message["status"] not in {"read", "unread"}
                or not message["title"].strip() or not message["body"].strip()):
            raise ValueError
    except (ValueError, RecursionError):
        raise ProfileError("Invalid Inbox message in this workspace.", "invalid_inbox_message") from None
    del message["profile_id"]
    return message


def _save(fd, profile_id, message, *, replace=False):
    content = _json({**message, "profile_id": profile_id})
    if len(content) > MAX_FILE_SIZE:
        raise ProfileError("Inbox message exceeds the private file size limit.", "invalid_arguments")
    _publish_file(fd, f"{message['id']}.json", content, replace=replace)


def add(root, title, body):
    if not title.strip() or not body.strip():
        raise ProfileError("Inbox title and body must each contain non-whitespace text.", "invalid_arguments")
    with _storage(root, write=True, create=True) as (fd, profile_id):
        message = {"id": str(uuid4()), "title": title, "body": body,
                   "created_at": datetime.now(UTC).isoformat(timespec="microseconds"), "status": "unread"}
        _save(fd, profile_id, message)
    return message


def list_messages(root, *, unread=False):
    with _storage(root) as (fd, profile_id):
        if fd is None:
            return []
        messages = [_read(fd, name[:-5], profile_id) for name in os.listdir(fd) if name.endswith(".json")]
    return sorted((message for message in messages if not unread or message["status"] == "unread"),
                  key=lambda message: (message["created_at"], message["id"]), reverse=True)


def get(root, message_id):
    message_id = _message_id(message_id)
    with _storage(root) as (fd, profile_id):
        return _read(fd, message_id, profile_id)


def mark_read(root, message_id):
    message_id = _message_id(message_id)
    with _storage(root) as (fd, profile_id):
        message = _read(fd, message_id, profile_id)
        if message["status"] == "read":
            return message
    with _storage(root, write=True) as (fd, profile_id):
        message = _read(fd, message_id, profile_id)
        if message["status"] == "unread":
            message["status"] = "read"
            _save(fd, profile_id, message, replace=True)
        return message
