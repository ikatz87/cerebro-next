"""Kontakti, SQLite migracije vezane za profil i PKM upiti."""

from collections import Counter
from contextlib import contextmanager
from difflib import SequenceMatcher
from heapq import nsmallest
import json
import os
from pathlib import Path
import re
import sqlite3
import unicodedata
from uuid import UUID, uuid4

from cerebro.mutation import before_change, protect
from cerebro.core import operation_requests as request_ledger
from cerebro.core.profiles import ProfileError, RecoveryAnnotatedGraphError, contacts_database
from cerebro.modules import contacts_relations as roles, contacts_relations_schema as role_schema
from cerebro.modules.text_search import exact_text, tolerant_text


SCHEMA_VERSION = 10
LEGACY_SCHEMA = {
    "profile": "CREATE TABLE profile (singleton INTEGER PRIMARY KEY CHECK (singleton = 1), "
               "root TEXT NOT NULL, uid INTEGER NOT NULL, profile_id TEXT NOT NULL, "
               "schema_version INTEGER NOT NULL, module TEXT NOT NULL)",
    "contacts": "CREATE TABLE contacts (id INTEGER PRIMARY KEY, name TEXT NOT NULL, "
                "surname TEXT NOT NULL, phone TEXT NOT NULL, UNIQUE (name, surname, phone))",
}
LEGACY_TEXT_FIELDS = (
    "nickname", "dob", "gender", "photo_path", "fixed_phone", "additional_phone",
    "business_phone", "personal_email", "business_email", "other_email", "street",
    "city", "country", "category", "notes", "tags", "company", "position",
    "middle_name", "name_day", "anniversary", "website", "social_profiles",
    "preferred_contact_method", "language", "timezone", "meeting_details",
)
SCHEMA_V2 = {
    "profile": LEGACY_SCHEMA["profile"],
    "contacts": "CREATE TABLE contacts (id INTEGER PRIMARY KEY, name TEXT NOT NULL, "
                "surname TEXT NOT NULL, mobile_phone TEXT NOT NULL, "
                + ", ".join(f"{field} TEXT" for field in LEGACY_TEXT_FIELDS)
                + ", is_favorite BOOLEAN NOT NULL DEFAULT 0 CHECK (is_favorite IN (0, 1)), "
                "UNIQUE (name, surname, mobile_phone))",
}
TEXT_FIELDS = tuple(field for field in LEGACY_TEXT_FIELDS if field not in {"personal_email", "tags"})
PHONE_FIELDS = ("phone", "fixed_phone", "additional_phone", "business_phone")
JSON_FIELDS = ("groups", "tags", "relations")
EDITABLE_FIELDS = {"name", "surname", "phone", "email", "is_favorite", *TEXT_FIELDS, *JSON_FIELDS}
ALIASES = {"mobile_phone": "phone", "personal_email": "email"}
TIMESTAMP = "strftime('%Y-%m-%d %H:%M:%f', 'now')"
SCHEMA_V3 = {
    "profile": LEGACY_SCHEMA["profile"],
    "contacts": "CREATE TABLE contacts (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, "
                "surname TEXT, phone TEXT, email TEXT, "
                + ", ".join(f"{field} TEXT" for field in TEXT_FIELDS)
                + ", " + ", ".join(
                    f"\"{field}\" JSON NOT NULL DEFAULT '[]' CHECK (json_valid(\"{field}\") "
                    f"AND json_type(\"{field}\") = 'array')" for field in JSON_FIELDS
                )
                + ", is_favorite BOOLEAN NOT NULL DEFAULT 0 CHECK (is_favorite IN (0, 1)), "
                f"created_at DATETIME NOT NULL DEFAULT ({TIMESTAMP}), "
                f"updated_at DATETIME NOT NULL DEFAULT ({TIMESTAMP}), "
                "UNIQUE (name, surname, phone))",
    "contacts_updated_at": "CREATE TRIGGER contacts_updated_at AFTER UPDATE ON contacts "
                           "WHEN NEW.updated_at = OLD.updated_at BEGIN UPDATE contacts SET updated_at = "
                           f"CASE WHEN {TIMESTAMP} <= OLD.updated_at THEN "
                           "strftime('%Y-%m-%d %H:%M:%f', OLD.updated_at, '+0.001 seconds') "
                           f"ELSE {TIMESTAMP} END WHERE id = NEW.id; END",
}


SCHEMA_V4 = {**SCHEMA_V3,
          "contacts": SCHEMA_V3["contacts"].replace(
              "UNIQUE (name, surname, phone))", "deleted_at TEXT, UNIQUE (name, surname, phone))"),
          "audit_log": "CREATE TABLE audit_log (id INTEGER PRIMARY KEY AUTOINCREMENT, "
                       "timestamp TEXT NOT NULL, module TEXT NOT NULL CHECK (module = 'contacts'), "
                       "operation TEXT NOT NULL CHECK (operation IN ('DELETE', 'RESTORE')), "
                       "record_id INTEGER NOT NULL REFERENCES contacts(id), record_snapshot TEXT NOT NULL)",
          "audit_no_update": "CREATE TRIGGER audit_no_update BEFORE UPDATE ON audit_log "
                             "BEGIN SELECT RAISE(ABORT, 'Audit history is immutable'); END",
          "audit_no_delete": "CREATE TRIGGER audit_no_delete BEFORE DELETE ON audit_log "
                             "BEGIN SELECT RAISE(ABORT, 'Audit history is immutable'); END"}


_RELATIONS_COLUMN = (", \"relations\" JSON NOT NULL DEFAULT '[]' CHECK "
                     "(json_valid(\"relations\") AND json_type(\"relations\") = 'array')")
SCHEMA_V5 = {
    **SCHEMA_V4,
    "contacts": SCHEMA_V4["contacts"].replace(_RELATIONS_COLUMN, ""),
    "relations": "CREATE TABLE relations (id INTEGER PRIMARY KEY AUTOINCREMENT, "
                 "contact_id INTEGER NOT NULL REFERENCES contacts(id), "
                 "target_id INTEGER NOT NULL REFERENCES contacts(id), "
                 "type TEXT NOT NULL CHECK (typeof(type) = 'text' AND length(type) BETWEEN 1 AND 100), "
                 "CHECK (contact_id < target_id), UNIQUE (contact_id, target_id, type))",
    "relations_target": "CREATE INDEX relations_target ON relations (target_id)",
    "relations_inserted": "CREATE TRIGGER relations_inserted AFTER INSERT ON relations BEGIN "
                          "UPDATE contacts SET updated_at = updated_at "
                          "WHERE id IN (NEW.contact_id, NEW.target_id); END",
    "relations_deleted": "CREATE TRIGGER relations_deleted AFTER DELETE ON relations BEGIN "
                         "UPDATE contacts SET updated_at = updated_at "
                         "WHERE id IN (OLD.contact_id, OLD.target_id); END",
}


SCHEMA_V6 = {
    **SCHEMA_V5,
    "contact_groups": "CREATE TABLE contact_groups (key TEXT PRIMARY KEY, name TEXT NOT NULL, "
                      "token TEXT NOT NULL UNIQUE)",
}


SCHEMA_V7 = {
    **SCHEMA_V6,
    "contacts": SCHEMA_V6["contacts"].replace("UNIQUE (name, surname, phone))", "entity_uid TEXT, UNIQUE (name, surname, phone))"),
    "contacts_entity_uid": "CREATE UNIQUE INDEX contacts_entity_uid ON contacts(entity_uid)",
    "contacts_uid_created": "CREATE TRIGGER contacts_uid_created AFTER INSERT ON contacts "
                            "WHEN NEW.entity_uid IS NULL BEGIN UPDATE contacts SET "
                            "entity_uid = lower(hex(randomblob(16))) WHERE id = NEW.id; END",
    "contacts_uid_immutable": "CREATE TRIGGER contacts_uid_immutable BEFORE UPDATE OF entity_uid ON contacts "
                              "WHEN OLD.entity_uid IS NOT NULL AND NEW.entity_uid IS NOT OLD.entity_uid "
                              "BEGIN SELECT RAISE(ABORT, 'Entity UID is immutable'); END",
}


# Coalesced durable delivery: the authoritative row supplies the current state.
OUTBOX_SQL = (
    "CREATE TABLE graph_outbox (entity_uid TEXT PRIMARY KEY NOT NULL, revision TEXT NOT NULL)"
)
SCHEMA = {**SCHEMA_V7, "graph_outbox": OUTBOX_SQL}
for _operation, _reference in (("INSERT", "NEW"), ("UPDATE", "NEW"), ("DELETE", "OLD")):
    _name = f"contacts_graph_{_operation.lower()}"
    SCHEMA[_name] = (
        f"CREATE TRIGGER {_name} AFTER {_operation} ON contacts "
        f"WHEN {_reference}.entity_uid IS NOT NULL BEGIN "
        f"INSERT INTO graph_outbox VALUES ({_reference}.entity_uid, lower(hex(randomblob(16)))) "
        "ON CONFLICT(entity_uid) DO UPDATE SET revision=excluded.revision; END"
    )


SCHEMA_V8 = dict(SCHEMA)

SCHEMA["operation_requests"] = request_ledger.TABLE
SCHEMA_V9 = dict(SCHEMA)
# Earlier databases retain their original free-text table. Only new storage
# gets typed intervals. Never reinterpret sorted legacy IDs as direction.
SCHEMA = {key: sql for key, sql in SCHEMA_V9.items() if not key.startswith("relations")}
SCHEMA.update(role_schema.SCHEMA)


def _backup_before_migration(connection, target_version=7):
    """Čuva proverljiv SQLite snapshot pre nadogradnje šeme."""
    source = Path(connection.execute("PRAGMA database_list").fetchone()[2])
    destination = source.parent / f"contacts-before-v{target_version}-{uuid4()}.sqlite3"
    before_change()
    fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        target = sqlite3.connect(destination)
        try:
            connection.backup(target)
            if target.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ProfileError("Contacts migration backup failed validation.", "database_error")
        finally:
            target.close()
        os.fsync(fd)
    finally:
        os.close(fd)


def _validate_profile(connection, root, schema, version):
    """Proverava tačne objekte šeme i izvornu vezu sa vlasnikom i profilom."""
    if connection.execute("PRAGMA journal_mode").fetchone()[0] != "delete":
        raise ProfileError("Contacts requires its original DELETE journal mode.", "invalid_profile")
    objects = connection.execute(
        "SELECT type, name, sql FROM sqlite_master WHERE name NOT GLOB 'sqlite_*'"
    ).fetchall()
    if len(objects) != len(schema) or any(
        row["type"] != ("trigger" if schema.get(row["name"], "").startswith("CREATE TRIGGER")
                            else "index" if schema.get(row["name"], "").startswith(("CREATE INDEX", "CREATE UNIQUE INDEX")) else "table")
        or schema.get(row["name"]) != row["sql"] for row in objects
    ):
        raise ProfileError("Contacts schema is missing or incompatible; no repair was attempted.", "invalid_profile")
    if (connection.execute("PRAGMA quick_check").fetchone()[0] != "ok"
            or connection.execute("PRAGMA foreign_key_check").fetchone() is not None):
        raise ProfileError("Contacts database failed its integrity check.", "database_error")
    rows = connection.execute("SELECT * FROM profile").fetchall()
    if len(rows) != 1:
        raise ProfileError("Contacts profile metadata is invalid.", "invalid_profile")
    profile = dict(rows[0])
    if (profile["singleton"] != 1 or profile["root"] != str(root) or profile["uid"] != os.getuid()
            or profile["schema_version"] != version or profile["module"] != "contacts"):
        raise ProfileError("Contacts belongs to a different workspace, owner, or schema version.", "profile_mismatch")
    try:
        UUID(profile["profile_id"])
    except (ValueError, TypeError, AttributeError) as exc:
        raise ProfileError("Contacts profile identifier is invalid.", "invalid_profile") from exc
    if version == SCHEMA_VERSION:
        role_schema.validate(connection)
    return profile


def _surrogates(value):
    return any("\ud800" <= char <= "\udfff" for char in value)


def _legacy_tags(value):
    """Čuva dvosmislen stari tekst tagova kao jedan element bez razdvajanja."""
    if value is None:
        return []
    try:
        parsed = json.loads(value)
    except (ValueError, TypeError, RecursionError):
        return [value]
    return parsed if isinstance(parsed, list) and all(
        isinstance(item, str) and not _surrogates(item) for item in parsed
    ) else [value]


def _profile(connection, root):
    """Atomski migrira samo poznate stare šeme i čuva sve zapise."""
    version = connection.execute("SELECT schema_version FROM profile").fetchone()
    if version and version[0] == SCHEMA_VERSION:
        return _current_profile(connection, root)
    previous = {1: LEGACY_SCHEMA, 2: SCHEMA_V2, 3: SCHEMA_V3, 4: SCHEMA_V4, 5: SCHEMA_V5, 6: SCHEMA_V6, 7: SCHEMA_V7, 8: SCHEMA_V8}
    if version and version[0] in previous:
        _validate_profile(connection, root, previous[version[0]], version[0])
        _backup_before_migration(connection, 9 if version[0] == 8 else 8 if version[0] == 7 else 7)
    with connection:
        connection.execute("BEGIN IMMEDIATE")
        definition = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'contacts'"
        ).fetchone()
        legacy = next(((schema, version) for schema, version in ((LEGACY_SCHEMA, 1), (SCHEMA_V2, 2))
                       if definition and definition[0] == schema["contacts"]), None)
        if legacy is not None:
            schema, version = legacy
            _validate_profile(connection, root, schema, version)
            rows = [dict(row) for row in connection.execute("SELECT * FROM contacts ORDER BY id")]
            connection.execute("ALTER TABLE contacts RENAME TO contacts_legacy")
            connection.execute(SCHEMA_V4["contacts"])
            for record in rows:
                if version == 2:
                    record["phone"] = record.pop("mobile_phone")
                    record["email"] = record.pop("personal_email")
                    record["tags"] = json.dumps(_legacy_tags(record["tags"]), ensure_ascii=False)
                connection.execute(
                    f"INSERT INTO contacts ({', '.join(_column(field) for field in record)}) "
                    f"VALUES ({', '.join('?' for _ in record)})", tuple(record.values()),
                )
            connection.execute("DROP TABLE contacts_legacy")
            connection.execute(SCHEMA_V4["contacts_updated_at"])
            for key in ("audit_log", "audit_no_update", "audit_no_delete"):
                connection.execute(SCHEMA_V4[key])
            connection.execute("UPDATE profile SET schema_version = ?", (4,))
        elif definition and definition[0] == SCHEMA_V3["contacts"]:
            _validate_profile(connection, root, SCHEMA_V3, 3)
            connection.execute("ALTER TABLE contacts ADD COLUMN deleted_at TEXT")
            for key in ("audit_log", "audit_no_update", "audit_no_delete"):
                connection.execute(SCHEMA_V4[key])
            connection.execute("UPDATE profile SET schema_version = ?", (4,))
        current = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'contacts'"
        ).fetchone()
        if current and current[0] == SCHEMA_V4["contacts"]:
            _validate_profile(connection, root, SCHEMA_V4, 4)
            _migrate_relations(connection)
        version = connection.execute("SELECT schema_version FROM profile").fetchone()
        if version and version[0] == 5:
            _validate_profile(connection, root, SCHEMA_V5, 5)
            _migrate_groups(connection)
        version = connection.execute("SELECT schema_version FROM profile").fetchone()
        if version and version[0] == 6:
            _validate_profile(connection, root, SCHEMA_V6, 6)
            connection.execute("ALTER TABLE contacts ADD COLUMN entity_uid TEXT")
            connection.execute("DROP TRIGGER contacts_updated_at")
            for row in connection.execute("SELECT id FROM contacts ORDER BY id").fetchall():
                connection.execute("UPDATE contacts SET entity_uid = ? WHERE id = ?", (uuid4().hex, row["id"]))
            connection.execute(SCHEMA["contacts_updated_at"])
            for key in ("contacts_entity_uid", "contacts_uid_created", "contacts_uid_immutable"):
                connection.execute(SCHEMA[key])
            connection.execute("UPDATE profile SET schema_version = ?", (7,))
        version = connection.execute("SELECT schema_version FROM profile").fetchone()
        if version and version[0] == 7:
            _validate_profile(connection, root, SCHEMA_V7, 7)
            for key in ("graph_outbox", "contacts_graph_insert", "contacts_graph_update", "contacts_graph_delete"):
                connection.execute(SCHEMA[key])
            connection.execute("INSERT INTO graph_outbox SELECT entity_uid, lower(hex(randomblob(16))) FROM contacts")
            connection.execute("UPDATE profile SET schema_version = ?", (8,))
        version = connection.execute("SELECT schema_version FROM profile").fetchone()
        if version and version[0] == 8:
            _validate_profile(connection, root, SCHEMA_V8, 8)
            connection.execute(SCHEMA["operation_requests"])
            connection.execute("UPDATE profile SET schema_version = ?", (9,))
        profile = _validate_profile(connection, root, SCHEMA_V9, 9)
        _validate_entity_ids(connection)
        return profile


def _current_profile(connection, root):
    version = connection.execute("SELECT schema_version FROM profile").fetchone()
    if version and version[0] in range(1, SCHEMA_VERSION):
        if version[0] == 9:
            raise ProfileError("No upgrade was attempted. No replacement workspace is needed. "
                               "To migrate Contacts from schema 9 to 10, the local owner should start "
                               "in the same workspace with cerebro workspace migrate --module contacts --preview",
                               "contacts_preparation_required")
        raise ProfileError("Typed relationships require a new Contacts workspace. "
                           "This older schema requires separate preparation. No upgrade was attempted.",
                           "contacts_preparation_required")
    profile = _validate_profile(connection, root, SCHEMA, SCHEMA_VERSION)
    _validate_entity_ids(connection)
    return profile


def _validate_entity_ids(connection):
    if connection.execute("SELECT 1 FROM contacts WHERE entity_uid IS NULL OR length(entity_uid) != 32 "
                          "OR entity_uid GLOB '*[^0-9a-f]*' LIMIT 1").fetchone():
        raise ProfileError("Contacts entity identity is invalid.", "database_error")


def _migrate_relations(connection):
    """Prenosi istorijske veze u jednu atomsku migraciju bez promene kontakata."""
    for key in ("relations", "relations_target"):
        connection.execute(SCHEMA_V5[key])
    for row in connection.execute("SELECT id, relations FROM contacts ORDER BY id"):
        for relation in _stored_array(row["relations"], "relations"):
            try:
                _insert_legacy_relation(connection, row["id"], relation)
            except (sqlite3.IntegrityError, ProfileError) as exc:
                raise ProfileError("Stored relation cannot be migrated safely.", "database_error") from exc
    connection.execute("ALTER TABLE contacts DROP COLUMN relations")
    for key in ("relations_inserted", "relations_deleted"):
        connection.execute(SCHEMA_V5[key])
    connection.execute("UPDATE profile SET schema_version = ?", (5,))


def group_name(value):
    """Proverava prikazni naziv; poređenje koristi Unicode NFC i casefold."""
    try:
        return _text(value, "Group name", 100)
    except ProfileError as exc:
        raise ProfileError(str(exc), "invalid_group") from exc


def _group_key(value):
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", value).casefold())


def _registered_groups(connection, encoded):
    """Registruje nazive i vraća kanonske prikazne nazive bez duplikata."""
    result, seen = [], set()
    for value in _stored_array(encoded, "groups"):
        name = group_name(value)
        key = _group_key(name)
        if key in seen:
            continue
        connection.execute("INSERT OR IGNORE INTO contact_groups VALUES (?, ?, ?)", (key, name, str(uuid4())))
        result.append(connection.execute("SELECT name FROM contact_groups WHERE key = ?", (key,)).fetchone()[0])
        seen.add(key)
    return _array(result, "groups")


def _migrate_groups(connection):
    """Atomski registruje i usklađuje stare grupe, uz očuvanje vremena kontakata."""
    connection.execute(SCHEMA["contact_groups"])
    connection.execute("DROP TRIGGER contacts_updated_at")
    for row in connection.execute('SELECT id, "groups" FROM contacts ORDER BY id').fetchall():
        encoded = _registered_groups(connection, row["groups"])
        if encoded != row["groups"]:
            connection.execute('UPDATE contacts SET "groups" = ? WHERE id = ?', (encoded, row["id"]))
    connection.execute(SCHEMA["contacts_updated_at"])
    connection.execute("UPDATE profile SET schema_version = ?", (6,))


@protect
def install_contacts(root: Path) -> dict:
    """Instalira ili migrira Contacts u registrovanom prostoru bez gubitka podataka."""
    with contacts_database(root, install=True) as (connection, canonical, created):
        if created:
            with connection:
                connection.execute("BEGIN IMMEDIATE")
                for statement in SCHEMA.values():
                    connection.execute(statement)
                role_schema.seed(connection)
                connection.execute(
                    "INSERT INTO profile VALUES (1, ?, ?, ?, ?, 'contacts')",
                    (str(canonical), os.getuid(), str(uuid4()), SCHEMA_VERSION),
                )
        profile = _profile(connection, canonical)
        return {"status": "installed" if created else "already_installed",
                "profile_id": profile["profile_id"], "root": str(canonical), "module": "contacts",
                "database": str(canonical / ".cerebro/contacts/contacts.sqlite3")}


def _text(value, field, maximum, *, multiline=False):
    if not isinstance(value, str) or any(
        unicodedata.category(char).startswith("C") and not (multiline and char in "\n\r\t") for char in value
    ):
        raise ProfileError(f"{field} must be text without unsupported control characters.", "invalid_contact")
    value = value if multiline else value.strip()
    if (not value and not multiline) or len(value) > maximum:
        raise ProfileError(f"{field} must contain {'0' if multiline else '1'} to {maximum} characters.", "invalid_contact")
    return value


def _reject_constant(value):
    raise ValueError(f"Invalid JSON constant: {value}")


def _json(value, field):
    if isinstance(value, str):
        if len(value) > 10000:
            raise ProfileError(f"{field} JSON must not exceed 10000 characters.", "invalid_contact")
        try:
            value = json.loads(value, parse_constant=_reject_constant)
        except (ValueError, RecursionError) as exc:
            raise ProfileError(f"{field} must be valid JSON.", "invalid_contact") from exc
    return value


def _identifier(value, field="Contact ID"):
    if type(value) is not int or not 0 < value <= 9223372036854775807:
        raise ProfileError(f"{field} must be a positive SQLite integer.", "invalid_contact")
    return value


def _limit(value):
    if type(value) is not int or not 1 <= value <= 1000:
        raise ProfileError("Limit must be an integer from 1 to 1000.", "invalid_contact")
    return value


def _array(value, field, *, max_items=1000, max_length=10000):
    value = [] if value is None else _json(value, field)
    if not isinstance(value, list) or (max_items is not None and len(value) > max_items):
        raise ProfileError(f"{field} must be a JSON array with at most 1000 items.", "invalid_contact")
    result = []
    seen = set()
    for item in value:
        if field == "relations":
            if not isinstance(item, dict) or set(item) != {"type", "target_id"}:
                raise ProfileError("Each relation must contain only type and target_id.", "invalid_contact")
            item = {"type": _text(item["type"], "Relation type", 100),
                    "target_id": _identifier(item["target_id"], "Relation target_id")}
        else:
            item = group_name(item) if field == "groups" else _text(item, field, 100)
        key = ((item["type"], item["target_id"]) if field == "relations"
               else _group_key(item) if field == "groups" else item)
        if key not in seen:
            result.append(item)
            seen.add(key)
    encoded = json.dumps(result, ensure_ascii=False)
    if max_length is not None and len(encoded) > max_length:
        raise ProfileError(f"{field} JSON must not exceed 10000 characters.", "invalid_contact")
    return encoded


def _values(fields):
    """Usklađuje aliase i proverava samo izričito navedena promenljiva polja."""
    fields = dict(fields)
    for alias, canonical in ALIASES.items():
        if alias in fields:
            value = fields.pop(alias)
            if canonical in fields and fields[canonical] != value:
                raise ProfileError(f"{canonical} aliases must have the same value.", "invalid_contact")
            fields[canonical] = value
    unknown = fields.keys() - EDITABLE_FIELDS
    if unknown:
        raise ProfileError(f"Unknown contact fields: {', '.join(sorted(unknown))}.", "invalid_contact")
    result = {}
    for field, value in fields.items():
        if field in JSON_FIELDS:
            result[field] = _array(value, field)
        elif field == "is_favorite":
            if not isinstance(value, bool):
                raise ProfileError("is_favorite must be a boolean.", "invalid_contact")
            result[field] = value
        elif value is None and field != "name":
            result[field] = None
        else:
            maximum = 100 if field in {"name", "surname"} else 64 if field in PHONE_FIELDS else 10000
            result[field] = _text(value, field, maximum, multiline=field in {"notes", "meeting_details"})
            if field in PHONE_FIELDS and (
                not re.fullmatch(r"\+?[0-9 ()-]+", result[field]) or not any(char.isdigit() for char in result[field])
            ):
                raise ProfileError(f"{field} must contain digits and optional leading +, spaces, parentheses, or hyphens.", "invalid_contact")
            if field == "social_profiles":
                if not isinstance(_json(result[field], field), (dict, list)):
                    raise ProfileError("social_profiles must be a JSON object or array.", "invalid_contact")
    return result


def _column(field):
    return f'"{field}"'


def _stored_array(value, field):
    """Odbija neispravnu strukturu sačuvanih kolekcija bez prećutne popravke zapisa."""
    try:
        items = json.loads(value)
    except (ValueError, TypeError, RecursionError) as exc:
        raise ProfileError("Contact collection data is invalid.", "database_error") from exc
    if not isinstance(items, list):
        raise ProfileError("Contact collection data must be an array.", "database_error")
    if field == "relations":
        valid = all(isinstance(item, dict) and set(item) == {"type", "target_id"}
                    and isinstance(item["type"], str) and not _surrogates(item["type"])
                    and type(item["target_id"]) is int
                    and 0 < item["target_id"] <= 9223372036854775807 for item in items)
    else:
        valid = all(isinstance(item, str) and not _surrogates(item) for item in items)
    if not valid:
        raise ProfileError("Contact collection entries are invalid.", "database_error")
    return items


def _contact(row, connection):
    """Dekodira kolekcije i izvodi kompatibilne aliase bez dupliranja podataka u bazi."""
    contact = dict(row)
    contact.pop("entity_uid", None)
    for field in ("groups", "tags"):
        contact[field] = _stored_array(contact[field], field)
    contact["relations"] = _relations(connection, contact["id"])
    contact["is_favorite"] = bool(contact["is_favorite"])
    contact["mobile_phone"] = contact["phone"]
    contact["personal_email"] = contact["email"]
    return contact


@contextmanager
def _database(root, *, sync_graph=True, migrate=True):
    from cerebro.core.access import require_module, require_write
    from cerebro.core.modules import ensure_module_enabled

    require_module("contacts")
    require_write()
    ensure_module_enabled(root, "contacts")
    with contacts_database(root) as (connection, canonical, _):
        if migrate:
            _profile(connection, canonical)
        else:
            _current_profile(connection, canonical)
        before = connection.total_changes
        yield connection
        if sync_graph and connection.total_changes != before:
            from cerebro.modules.graph_adapters import sync_contacts

            try:
                sync_contacts(canonical)
            except (ProfileError, OSError) as exc:
                raise RecoveryAnnotatedGraphError(
                    "Contacts write committed; Graph synchronization is pending. Run cerebro graph sync. " + str(exc),
                    "graph_sync_pending",
                ) from exc


def _row(connection, contact_id, *, include_deleted=False):
    row = connection.execute("SELECT * FROM contacts WHERE id = ?", (contact_id,)).fetchone()
    if row is None or (not include_deleted and row["deleted_at"] is not None):
        raise ProfileError(f"Contact {contact_id} was not found.", "contact_not_found")
    return row


def _check_relations(connection, encoded, contact_id=None):
    for relation in _stored_array(encoded, "relations"):
        target = relation["target_id"]
        if target == contact_id:
            raise ProfileError("A contact cannot relate to itself.", "invalid_relation")
        if connection.execute("SELECT 1 FROM contacts WHERE id = ? AND deleted_at IS NULL", (target,)).fetchone() is None:
            raise ProfileError(f"Relation target {target} does not exist in this profile.", "invalid_relation")


def _relations(connection, contact_id):
    if _has_vocabulary(connection):
        return roles.current(connection, contact_id)
    # Compatibility projection of a validated pre-v10 table, never a write path.
    result = []
    for row in connection.execute(
        "SELECT contact_id, target_id, type FROM relations "
        "WHERE contact_id = ? OR target_id = ? ORDER BY id", (contact_id, contact_id),
    ):
        try:
            if _text(row["type"], "Relation type", 100) != row["type"]:
                raise ProfileError("Stored relation type is not canonical.", "database_error")
        except ProfileError as exc:
            raise ProfileError("Stored relation data is invalid.", "database_error") from exc
        result.append({"type": row["type"], "target_id": (
            row["target_id"] if row["contact_id"] == contact_id else row["contact_id"]
        )})
    return result


def _has_vocabulary(connection):
    return connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='relation_types'").fetchone()


def _insert_legacy_relation(connection, contact_id, relation):
    target_id = relation["target_id"]
    if target_id == contact_id:
        raise ProfileError("A contact cannot relate to itself.", "invalid_relation")
    first, second = sorted((contact_id, target_id))
    connection.execute(
        "INSERT INTO relations (contact_id, target_id, type) VALUES (?, ?, ?) "
        "ON CONFLICT (contact_id, target_id, type) DO NOTHING",
        (first, second, _text(relation["type"], "Relation type", 100)),
    )


def _replace_relations(connection, contact_id, encoded):
    _check_relations(connection, encoded, contact_id)
    roles.set_relations(connection, contact_id, _stored_array(encoded, "relations"))


@protect
def remove_relation(root, contact_id, target_id):
    """Atomski uklanja sve tipove veze između dva kontakta bez vlasništva strane."""
    _identifier(contact_id)
    _identifier(target_id)
    if contact_id == target_id:
        raise ProfileError("A contact cannot relate to itself.", "invalid_relation")
    with _database(root, migrate=False) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        return {"operation": "remove-relation", "contact_id": contact_id,
                "target_id": target_id, "removed": roles.end_pair(connection, contact_id, target_id)}


def _duplicate(connection, values, contact_id=None):
    if values.get("phone") is not None:
        row = connection.execute(
            "SELECT id FROM contacts WHERE name = ? AND surname IS ? AND phone = ? AND id IS NOT ?",
            (values["name"], values.get("surname"), values["phone"], contact_id),
        ).fetchone()
        if row is not None:
            raise ProfileError("This exact contact already exists.", "duplicate_contact")


def _reserve_contact(connection, request_id, digest, values):
    result = request_ledger.lookup(connection, request_id, digest)
    if result is None:
        if "relations" in values:
            _check_relations(connection, values["relations"])
            roles.check_new_contact(connection, _stored_array(values["relations"], "relations"))
        request_ledger.reserve(connection, request_id, digest)
    return result


def create_contact(root, name, surname=None, phone=None, *, request_id=None, request_scope=None, **fields):
    """Kreira kontakt sa opcionim podacima i referencama na kontakte istog profila."""
    if phone is not None:
        fields["phone"] = phone
    values = _values({"name": name, "surname": surname, **fields})
    digest = request_ledger.fingerprint({"operation": "contacts.create", "values": values, "scope": request_scope})
    if request_id is not None:
        request_ledger.validate_request_id(request_id)
    result = None
    try:
        with _database(root, migrate="relations" not in values) as connection:
            if request_id is not None:
                with connection:
                    connection.execute("BEGIN IMMEDIATE")
                    result = _reserve_contact(connection, request_id, digest, values)
                if result is not None:
                    return result
            with connection:
                connection.execute("BEGIN IMMEDIATE")
                result = _insert_contact(connection, values)
                if request_id is not None:
                    request_ledger.finish(connection, request_id, result)
                return result
    except ProfileError as exc:
        if exc.code == "graph_sync_pending" and result is not None:
            raise RecoveryAnnotatedGraphError(str(exc), exc.code, details={
                **(exc.details or {}),
                "id": result["id"], "committed": True,
                "entity_ref": f"contacts:contact:{result['id']}",
                "request_id": request_id,
            }) from exc
        raise


@protect
def prepare_contact_request(root, request_id, *, name, surname=None, phone=None, request_scope=None, **fields):
    """Trajno vezuje zahtev pre pretrage i čita samo potvrđeni rezultat."""
    if phone is not None:
        fields["phone"] = phone
    values = _values({"name": name, "surname": surname, **fields})
    digest = request_ledger.fingerprint({"operation": "contacts.create", "values": values, "scope": request_scope})
    with _database(root, sync_graph=False, migrate="relations" not in values) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        return _reserve_contact(connection, request_id, digest, values)


def _insert_contact(connection, values):
    if "groups" in values:
        values["groups"] = _registered_groups(connection, values["groups"])
    relations = values.pop("relations", "[]")
    _check_relations(connection, relations)
    _duplicate(connection, values)
    try:
        cursor = connection.execute(
            f"INSERT INTO contacts ({', '.join(_column(field) for field in values)}) "
            f"VALUES ({', '.join('?' for _ in values)})", tuple(values.values()),
        )
    except sqlite3.IntegrityError as exc:
        raise ProfileError("This exact contact already exists.", "duplicate_contact") from exc
    if relations != "[]":
        _replace_relations(connection, cursor.lastrowid, relations)
    return _contact(_row(connection, cursor.lastrowid), connection)


def require_user_contacts(root):
    """Limit private user context to the local owner and an enabled Contacts installation."""
    from cerebro.core.access import require_local_owner, require_module
    from cerebro.core.modules import ensure_module_enabled

    require_local_owner()
    require_module("contacts")
    ensure_module_enabled(root, "contacts", require_receipt=True)


@contextmanager
def user_contact_creation(root, name, surname):
    """Let Core enlist its settings before inserting through the normal Contacts writer."""
    from cerebro.core.access import require_write

    require_user_contacts(root)
    require_write()
    values = _values({"name": name, "surname": surname})
    with _database(root, migrate=False) as db:
        def insert():
            if not db.in_transaction:
                raise ProfileError("A binding transaction is required.", "invalid_user_binding")
            contact = _insert_contact(db, values)
            row = _row(db, contact["id"])
            return row["id"], row["entity_uid"]

        yield db, insert


def user_contact(root, contact_id, *, details=True):
    """Resolve an exact local ID and its immutable identity without reading private notes or relations."""
    require_user_contacts(root)
    _identifier(contact_id)
    with _read_database(root) as db:
        fields = ("name", "surname", "nickname", "city", "company") if details else ("name", "surname")
        row = db.execute(
            f"SELECT id, entity_uid, deleted_at, updated_at, {', '.join(fields)} FROM contacts WHERE id = ?",
            (contact_id,),
        ).fetchone()
        if row is None:
            raise ProfileError("Contact unavailable.", "contact_not_found")
        if row["deleted_at"] is not None:
            return {"id": row["id"], "entity_uid": row["entity_uid"], "deleted": True}
        for key in fields:
            if row[key] is not None and (not isinstance(row[key], str) or not row[key].isprintable()):
                raise ProfileError("Invalid contact display fields.", "invalid_contact")
        return {**dict(row), "deleted": False}


def list_contacts(root):
    """Vraća kontakte i veze iz zasebne tabele u istom snimku baze."""
    with _read_database(root, migrate=True) as connection:
        return [_contact(row, connection) for row in connection.execute(
            "SELECT * FROM contacts WHERE deleted_at IS NULL ORDER BY id")]


def page_contacts(root, *, limit=50, offset=0):
    """Read a bounded active-contact page in stable local-ID order."""
    _limit(limit)
    if type(offset) is not int or not 0 <= offset <= 1000000:
        raise ProfileError("Offset must be an integer from 0 to 1000000.", "invalid_pagination")
    with _read_database(root) as db:
        total = db.execute("SELECT count(*) FROM contacts WHERE deleted_at IS NULL").fetchone()[0]
        rows = db.execute("SELECT id, name, surname, phone, email, city, company, is_favorite, updated_at "
                          "FROM contacts WHERE deleted_at IS NULL ORDER BY id LIMIT ? OFFSET ?", (limit, offset))
        items = [dict(row) for row in rows]
    next_offset = offset + len(items)
    return {"items": items, "total": total, "limit": limit, "offset": offset,
            "next_offset": next_offset if next_offset < total else None, "has_more": next_offset < total}


@contextmanager
def _read_database(root, *, migrate=False):
    from cerebro.core.access import require_module
    from cerebro.core.modules import ensure_module_enabled

    require_module("contacts")
    ensure_module_enabled(root, "contacts")
    with contacts_database(root, readonly=True) as (connection, canonical, _):
        with connection:
            connection.execute("BEGIN")
            version = connection.execute("SELECT schema_version FROM profile").fetchone()
            if migrate and version and version[0] == 9:
                _validate_profile(connection, canonical, SCHEMA_V9, 9)
                _validate_entity_ids(connection)
                yield connection
                return
            if not migrate or version is None or version[0] not in range(1, 9):
                _current_profile(connection, canonical)
                yield connection
                return

    # Release the passive workspace lock before taking catalog and UUID locks.
    with _database(root) as connection, connection:
        connection.execute("BEGIN")
        yield connection


def get_contact(root, contact_id, *, include_deleted=False, readonly=False):
    """Razrešava relacije prema tekućim imenima kontakata bez čuvanja dupliranih imena."""
    _identifier(contact_id)
    with _read_database(root, migrate=not readonly) as connection:
        contact = _contact(_row(connection, contact_id, include_deleted=include_deleted), connection)
        resolved = []
        relations = contact["relations"]
        if relations and _has_vocabulary(connection):
            relations = [roles._view(row, contact_id) for row in roles._rows(connection, contact_id)]
        for relation in relations:
            target = connection.execute(
                "SELECT * FROM contacts WHERE id = ? AND deleted_at IS NULL", (relation["target_id"],)
            ).fetchone()
            if target is None:
                continue
            target_name = " ".join(part for part in (target["name"], target["surname"]) if part)
            display = relation.get("display_name", relation["type"])
            resolved.append({**relation, "target_name": target_name,
                             "display": f"{display}: {target_name} (ID: {target['id']})"})
        return {**contact, "resolved_relations": resolved}


@protect
def update_contact(root, contact_id, **fields):
    """Atomski primenjuje proverene delimične izmene i čuva nepromenljiva polja."""
    _identifier(contact_id)
    if not fields:
        raise ProfileError("Supply at least one field to update.", "invalid_contact")
    values = _values(fields)
    with _database(root, migrate="relations" not in values) as connection:
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            original = dict(_row(connection, contact_id))
            if "groups" in values:
                values["groups"] = _registered_groups(connection, values["groups"])
            relations = values.pop("relations", None)
            if relations is not None:
                _replace_relations(connection, contact_id, relations)
            _duplicate(connection, {**original, **values}, contact_id)
            changed = {field: value for field, value in values.items() if original[field] != value}
            if changed:
                try:
                    connection.execute(
                        f"UPDATE contacts SET {', '.join(_column(field) + ' = ?' for field in changed)} WHERE id = ?",
                        (*changed.values(), contact_id),
                    )
                except sqlite3.IntegrityError as exc:
                    raise ProfileError("This exact contact already exists.", "duplicate_contact") from exc
            return _contact(_row(connection, contact_id), connection)


def _search_score(query, texts):
    if any(query in value for value in texts):
        return 2.0
    if len(query) < 3 or "%" in query or "_" in query:
        return 0.0
    candidates = [candidate for value in texts for candidate in (value, *value.split())]
    similarity = max((SequenceMatcher(None, query, value).ratio() for value in candidates), default=0)
    return similarity if similarity >= 0.7 else 0.0


def find_contacts(root, query=None, limit=50, *, name=None, city=None, tag=None,
                  first_name=None, surname=None, email=None, phone=None, company=None,
                  group=None, country=None, category=None, favorite=None,
                  relation=None, relation_type=None, readonly=False):
    """Čuva približnu pretragu ili spaja doslovne filtere bez razlikovanja veličine slova."""
    filtered = any(value is not None for value in (
        name, city, tag, first_name, surname, email, phone, company, group, country, category, favorite,
        relation, relation_type,
    ))
    if query is None and not filtered:
        raise ProfileError("Provide a query or at least one search filter.", "invalid_contact")
    query = exact_text(_text(query, "Query", 200)) if query is not None else None
    tolerant_query = tolerant_text(query)
    name = _text(name, "Name", 200).casefold() if name is not None else None
    city = _text(city, "City", 200).casefold() if city is not None else None
    tag = _text(tag, "Tag", 200).casefold() if tag is not None else None
    text_filters = {
        field: _text(value, label, 200).casefold()
        for field, label, value in (
            ("name", "First name", first_name), ("surname", "Surname", surname),
            ("email", "Email", email), ("company", "Company", company), ("country", "Country", country),
        ) if value is not None
    }
    group = _group_key(_text(group, "Group", 100)) if group is not None else None
    category = _text(category, "Category", 200).casefold() if category is not None else None
    if relation is not None:
        _identifier(relation, "Relation contact ID")
    relation_type = _text(relation_type, "Relation type", 100) if relation_type is not None else None
    if favorite is not None and not isinstance(favorite, bool):
        raise ProfileError("Favorite must be a boolean.", "invalid_contact")
    if phone is not None:
        phone = _text(phone, "Phone", 200)
        if not re.fullmatch(r"\+?[0-9 ()-]+", phone) or not any(char.isdigit() for char in phone):
            raise ProfileError("Phone must contain digits and optional leading +, spaces, parentheses, or hyphens.",
                               "invalid_contact")
        phone = re.sub(r"[^0-9]", "", phone)
    _limit(limit)
    with _read_database(root, migrate=not readonly and relation is None and relation_type is None) as connection:
        selectors = roles.search_types(connection, relation_type) if relation_type is not None else None

        def matches():
            for row in connection.execute("SELECT * FROM contacts WHERE deleted_at IS NULL ORDER BY id"):
                contact = _contact(row, connection)
                full_name = " ".join(part for part in (contact["name"], contact["surname"]) if part)
                related = {}
                if not filtered or relation is not None or relation_type is not None:
                    for item in contact["relations"]:
                        target = connection.execute(
                            "SELECT name, surname FROM contacts WHERE id = ? AND deleted_at IS NULL",
                            (item["target_id"],),
                        ).fetchone()
                        if target is not None:
                            related[item["target_id"]] = " ".join(part for part in target if part)
                if filtered:
                    if (relation is not None or relation_type is not None) and not any(
                        (relation is None or item["target_id"] == relation)
                        and (selectors is None or item["type"] in selectors)
                        for item in contact["relations"] if item["target_id"] in related
                    ):
                        continue
                    if not all(value in (contact[field] or "").casefold() for field, value in text_filters.items()):
                        continue
                    if group is not None and not any(group == _group_key(value) for value in contact["groups"]):
                        continue
                    if category is not None and category != (contact["category"] or "").casefold():
                        continue
                    if favorite is not None and contact["is_favorite"] != favorite:
                        continue
                    if phone is not None and phone not in re.sub(r"[^0-9]", "", contact["phone"] or ""):
                        continue
                    names = [contact["name"].casefold(), (contact["surname"] or "").casefold(), full_name.casefold()]
                    if name is not None and not any(name in part for part in names):
                        continue
                    if city is not None and city not in (contact["city"] or "").casefold():
                        continue
                    if tag is not None and not any(tag in value.casefold() for value in contact["tags"]):
                        continue
                    score = 2.0
                    if query is not None:
                        texts = [full_name, contact["nickname"] or ""]
                        if any(query in exact_text(value) for value in texts):
                            score = 2.0
                        elif any(tolerant_query in tolerant_text(value) for value in texts):
                            score = 1.0
                        else:
                            continue
                    yield (-score, contact["id"], contact)
                    continue
                human_texts = [full_name, contact["nickname"] or "", *contact["tags"]]
                direct = _search_score(query, [exact_text(value) for value in human_texts]
                                       + [(contact["email"] or "").casefold()])
                if direct == 2.0:
                    score = 5.0
                elif any(tolerant_query in tolerant_text(value) for value in human_texts):
                    score = 4.0
                elif direct:
                    score = direct + 2.0
                else:
                    score = _search_score(query, [exact_text(value) for value in related.values()])
                    if score < 2.0 and any(tolerant_query in tolerant_text(value) for value in related.values()):
                        score = 1.5
                if score:
                    yield (-score, contact["id"], contact)

        return [item[2] for item in nsmallest(limit, matches(), key=lambda item: item[:2])]


def contacts_stats(root):
    """Broji kontakte i članstva u kolekcijama uz deterministički redosled učestalosti."""
    with _read_database(root, migrate=True) as connection:
        groups, tags = Counter(), Counter()
        total, last_updated = 0, None
        for row in connection.execute('SELECT "groups", tags, updated_at FROM contacts WHERE deleted_at IS NULL'):
            total += 1
            groups.update(set(_stored_array(row["groups"], "groups")))
            tags.update(set(_stored_array(row["tags"], "tags")))
            if last_updated is None or row["updated_at"] > last_updated:
                last_updated = row["updated_at"]
        def counts(counter):
            return [{"name": name, "count": count} for name, count in sorted(counter.items(), key=lambda item: (-item[1], item[0]))]
        return {"total_contacts": total, "groups": counts(groups), "tags": counts(tags), "last_updated": last_updated}


def recent_contacts(root, limit=10):
    """Vraća nedavno izmenjene kontakte, a jednaka vremena razrešava opadajućim ID-jem."""
    _limit(limit)
    with _read_database(root, migrate=True) as connection:
        return [_contact(row, connection) for row in connection.execute(
            "SELECT * FROM contacts WHERE deleted_at IS NULL ORDER BY updated_at DESC, id DESC LIMIT ?", (limit,),
        )]


@protect
def change_trash_state(root, contact_id, *, delete=False, expected=None):
    """Atomski menja Trash stanje i beleži minimalni audit snimak."""
    from datetime import datetime, timezone

    _identifier(contact_id)
    with _database(root) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        row = _row(connection, contact_id, include_deleted=True)
        if delete == (row["deleted_at"] is not None):
            raise ProfileError("Contact is already in Trash." if delete else "Contact is already active.",
                               "already_deleted" if delete else "already_active")
        if delete and (expected is None or dict(row) != expected):
            raise ProfileError("Contact changed after preview; inspect it and request approval again.", "contact_changed")
        timestamp = datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")
        connection.execute("UPDATE contacts SET deleted_at = ? WHERE id = ?",
                           (timestamp if delete else None, contact_id))
        snapshot = json.dumps({"id": contact_id, "name": row["name"], "surname": row["surname"]}, ensure_ascii=False)
        connection.execute(
            "INSERT INTO audit_log (timestamp, module, operation, record_id, record_snapshot) VALUES (?, 'contacts', ?, ?, ?)",
            (timestamp, "DELETE" if delete else "RESTORE", contact_id, snapshot),
        )
        return _contact(_row(connection, contact_id, include_deleted=True), connection)


def deletion_preview(root, contact_id):
    """Vraća tačan sirovi zapis za potvrdu i kasniju proveru promene."""
    _identifier(contact_id)
    with _read_database(root, migrate=True) as connection:
        row = _row(connection, contact_id, include_deleted=True)
        if row["deleted_at"] is not None:
            raise ProfileError("Contact is already in Trash.", "already_deleted")
        return dict(row)


def trash_contacts(root):
    """Vraća samo minimalne podatke obrisanih kontakata bez isteka roka."""
    with _read_database(root, migrate=True) as connection:
        return [dict(row) for row in connection.execute(
            "SELECT id, name, surname, deleted_at FROM contacts WHERE deleted_at IS NOT NULL ORDER BY id")]


def contacts_audit(root):
    """Čita istoriju bez menjanja ili otkrivanja nepotrebnih ličnih polja."""
    with _read_database(root, migrate=True) as connection:
        return [{**dict(row), "record_snapshot": json.loads(row["record_snapshot"])}
                for row in connection.execute("SELECT * FROM audit_log ORDER BY id")]
