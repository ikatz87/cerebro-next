"""Private, workspace-bound addressing preferences. Contacts owns the person's name."""

from contextlib import closing, contextmanager, ExitStack
import os
import re
import sqlite3
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from cerebro.modules import contacts
from cerebro.mutation import before_change
from cerebro.mutation_sqlite import connect

from .access import require_local_owner, require_write
from .profiles import ProfileError, RecoveryAnnotatedGraphError, _check_file, _read_registration, _workspace_directory


FILE = "user.sqlite3"
FIELDS = ("preferred_address", "relationship", "language", "style", "timezone")
_TABLE = (
    "user_settings (singleton INTEGER PRIMARY KEY CHECK (singleton = 1), "
    "profile_id TEXT NOT NULL, contact_id INTEGER NOT NULL, entity_uid TEXT NOT NULL, "
    "preferred_address TEXT, relationship TEXT, language TEXT, style TEXT, timezone TEXT)"
)


def validate_preferences(values):
    if set(values) != set(FIELDS):
        raise ProfileError("Invalid user preferences.", "invalid_preferences")
    for key, value in values.items():
        if value is not None and (
            not isinstance(value, str) or not value or value != value.strip()
            or len(value) > 200 or not value.isprintable()
        ):
            raise ProfileError(f"Use up to 200 printable characters for {key}.", "invalid_preferences")
    if zone := values["timezone"]:
        try:
            ZoneInfo(zone)
        except (ZoneInfoNotFoundError, ValueError, OSError):
            raise ProfileError("Use an IANA time zone such as Europe/Belgrade or UTC.", "invalid_preferences") from None


def _invalid():
    raise ProfileError("Private user settings are unavailable. No repair was attempted.", "invalid_user_settings")


def _storage(fd):
    """Reject links, hot journals and WAL before even a read-only SQLite open."""
    path = f"/proc/self/fd/{fd}/{FILE}"
    if any(os.path.lexists(path + suffix) for suffix in ("-journal", "-wal", "-shm")):
        _invalid()
    try:
        descriptor = os.open(FILE, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    except FileNotFoundError:
        return None
    with os.fdopen(descriptor, "rb") as stream:
        info = os.fstat(descriptor)
        _check_file(info)
        header = stream.read(20)
        if info.st_size > 1024 * 1024 or not header.startswith(b"SQLite format 3\x00") or header[18:] != b"\x01\x01":
            _invalid()
        return info


def _read(fd, profile_id):
    info = _storage(fd)
    if info is None:
        return None
    with closing(connect(f"file:/proc/self/fd/{fd}/{FILE}?mode=ro", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        if not os.path.samestat(info, os.stat(FILE, dir_fd=fd, follow_symlinks=False)):
            _invalid()
        if (db.execute("SELECT sql FROM sqlite_schema WHERE name NOT GLOB 'sqlite_*'").fetchall()
                != [("CREATE TABLE " + _TABLE,)] or db.execute("PRAGMA quick_check").fetchone() != ("ok",)):
            _invalid()
        db.row_factory = sqlite3.Row
        rows = db.execute("SELECT * FROM user_settings").fetchall()
    if len(rows) != 1:
        _invalid()
    row = dict(rows[0])
    if (row.pop("singleton") != 1 or row.pop("profile_id") != profile_id
            or type(row["contact_id"]) is not int or row["contact_id"] <= 0
            or not isinstance(row["entity_uid"], str) or not re.fullmatch("[0-9a-f]{32}", row["entity_uid"])):
        _invalid()
    validate_preferences({key: row[key] for key in FIELDS})
    return row


def binding(root, *, setup=False, details=False):
    """Read both halves under the same workspace lock. Never fall back to a name or reused ID."""
    require_local_owner()
    with _workspace_directory(root) as (canonical, fd):
        identity = _read_registration(fd, canonical)["profile_id"]
        try:
            saved = _read(fd, identity)
        except sqlite3.Error:
            _invalid()
        contact = None
        if saved:
            contact = contacts.user_contact(canonical, saved["contact_id"], details=setup or details)
            if contact["entity_uid"] != saved["entity_uid"]:
                _invalid()
        elif setup:
            contacts.require_user_contacts(canonical)
        return identity, saved, contact


def summary(root, *, details=False):
    try:
        _, saved, contact = binding(root, details=details)
    except (ProfileError, OSError):
        return {"state": "inaccessible"}
    if saved is None:
        return {"state": "unconfigured"}
    if contact["deleted"]:
        return {"state": "deleted"}
    result = {
        "state": "configured", "contact_id": contact["id"],
        "name": contact["name"], "surname": contact["surname"],
        **{key: saved[key] for key in FIELDS},
    }
    if details:
        result["entity_ref"] = f"contacts:contact:{contact['id']}"
        result["contact"] = {key: contact[key] for key in ("nickname", "city", "company")}
    return result


def _store(db, schema, identity, reference, preferences, *, first):
    if first:
        db.execute(f"CREATE TABLE {schema}.{_TABLE}")
    db.execute(
        f"INSERT OR REPLACE INTO {schema}.user_settings VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?)",
        (identity, *reference, *(preferences[key] for key in FIELDS)),
    )


@contextmanager
def _writable_file(fd):
    info = _storage(fd)
    first = info is None
    if first:
        before_change()
        descriptor = os.open(FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
        try:
            info = os.fstat(descriptor)
        finally:
            os.close(descriptor)
    try:
        yield info, first
    finally:
        # Only discard our own empty placeholder after an aborted first transaction.
        if first:
            after = os.stat(FILE, dir_fd=fd, follow_symlinks=False)
            if not after.st_size and os.path.samestat(info, after):
                os.unlink(FILE, dir_fd=fd)


def save(root, identity, preferences, *, contact=None, create=None):
    """Commit a new contact, its outbox row and the Core binding in one DELETE-journal transaction."""
    require_local_owner()
    require_write()
    validate_preferences(preferences)
    if (contact is None) == (create is None):
        raise ProfileError("Choose one contact.", "invalid_user_binding")
    with _workspace_directory(root, write=True) as (canonical, fd):
        if _read_registration(fd, canonical)["profile_id"] != identity:
            _invalid()
        if contact is not None:
            current = contacts.user_contact(canonical, contact["id"])
            if current != contact or current["deleted"]:
                _invalid()
        try:
            _read(fd, identity)
            uri = f"file:/proc/self/fd/{fd}/{FILE}?mode=rw"
            with ExitStack() as stack:
                if create is not None:
                    db, insert = stack.enter_context(contacts.user_contact_creation(canonical, **create))
                info, first = stack.enter_context(_writable_file(fd))
                if create is not None:
                    db.execute("ATTACH DATABASE ? AS core", (uri,))
                    schema = "core"
                else:
                    db = stack.enter_context(closing(connect(uri, uri=True)))
                    db.execute("PRAGMA trusted_schema=OFF")
                    schema = "main"
                if (not os.path.samestat(info, os.stat(FILE, dir_fd=fd, follow_symlinks=False))
                        or db.execute(f"PRAGMA {schema}.journal_mode").fetchone()[0] != "delete"):
                    _invalid()
                with db:
                    db.execute("BEGIN IMMEDIATE")
                    reference = insert() if create is not None else (contact["id"], contact["entity_uid"])
                    _store(db, schema, identity, reference, preferences, first=first)
                os.fsync(fd)
                return {"state": "configured", "contact_id": reference[0]}
        except RecoveryAnnotatedGraphError as exc:
            raise RecoveryAnnotatedGraphError(
                "Contact and user link committed. Do not repeat setup. Graph synchronization is pending.",
                exc.code, details={"committed": True},
            ) from exc
        except sqlite3.Error:
            _invalid()
