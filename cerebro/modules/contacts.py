"""Kontakti, SQLite migracije vezane za profil i PKM upiti."""

from collections import Counter
from contextlib import contextmanager
from difflib import SequenceMatcher
import json
import os
from pathlib import Path
import re
import sqlite3
import unicodedata
from uuid import UUID, uuid4

from cerebro.core.profiles import ProfileError, contacts_database


SCHEMA_VERSION = 4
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


SCHEMA = {**SCHEMA_V3,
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


def _validate_profile(connection, root, schema, version):
    """Proverava tačne objekte šeme i izvornu vezu sa vlasnikom i profilom."""
    if connection.execute("PRAGMA journal_mode").fetchone()[0] != "delete":
        raise ProfileError("Contacts requires its original DELETE journal mode.", "invalid_profile")
    objects = connection.execute(
        "SELECT type, name, sql FROM sqlite_master WHERE name NOT GLOB 'sqlite_*'"
    ).fetchall()
    if len(objects) != len(schema) or any(
        row["type"] != ("trigger" if schema.get(row["name"], "").startswith("CREATE TRIGGER") else "table")
        or schema.get(row["name"]) != row["sql"] for row in objects
    ):
        raise ProfileError("Contacts schema is missing or incompatible; no repair was attempted.", "invalid_profile")
    if connection.execute("PRAGMA quick_check").fetchone()[0] != "ok":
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
            connection.execute(SCHEMA["contacts"])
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
            connection.execute(SCHEMA["contacts_updated_at"])
            for key in ("audit_log", "audit_no_update", "audit_no_delete"):
                connection.execute(SCHEMA[key])
            connection.execute("UPDATE profile SET schema_version = ?", (SCHEMA_VERSION,))
        elif definition and definition[0] == SCHEMA_V3["contacts"]:
            _validate_profile(connection, root, SCHEMA_V3, 3)
            connection.execute("ALTER TABLE contacts ADD COLUMN deleted_at TEXT")
            for key in ("audit_log", "audit_no_update", "audit_no_delete"):
                connection.execute(SCHEMA[key])
            connection.execute("UPDATE profile SET schema_version = ?", (SCHEMA_VERSION,))
        return _validate_profile(connection, root, SCHEMA, SCHEMA_VERSION)


def install_contacts(root: Path) -> dict:
    """Instalira ili migrira Contacts u registrovanom prostoru bez gubitka podataka."""
    with contacts_database(root, install=True) as (connection, canonical, created):
        if created:
            with connection:
                connection.execute("BEGIN IMMEDIATE")
                for statement in SCHEMA.values():
                    connection.execute(statement)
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


def _array(value, field):
    value = [] if value is None else _json(value, field)
    if not isinstance(value, list) or len(value) > 1000:
        raise ProfileError(f"{field} must be a JSON array with at most 1000 items.", "invalid_contact")
    result = []
    for item in value:
        if field == "relations":
            if not isinstance(item, dict) or set(item) != {"type", "target_id"}:
                raise ProfileError("Each relation must contain only type and target_id.", "invalid_contact")
            item = {"type": _text(item["type"], "Relation type", 100),
                    "target_id": _identifier(item["target_id"], "Relation target_id")}
        else:
            item = _text(item, field, 100)
        if item not in result:
            result.append(item)
    encoded = json.dumps(result, ensure_ascii=False)
    if len(encoded) > 10000:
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


def _contact(row):
    """Dekodira kolekcije i izvodi kompatibilne aliase bez dupliranja podataka u bazi."""
    contact = dict(row)
    for field in JSON_FIELDS:
        contact[field] = _stored_array(contact[field], field)
    contact["is_favorite"] = bool(contact["is_favorite"])
    contact["mobile_phone"] = contact["phone"]
    contact["personal_email"] = contact["email"]
    return contact


@contextmanager
def _database(root):
    from cerebro.core.modules import ensure_module_enabled

    ensure_module_enabled(root, "contacts")
    with contacts_database(root) as (connection, canonical, _):
        _profile(connection, canonical)
        yield connection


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


def _duplicate(connection, values, contact_id=None):
    if values.get("phone") is not None:
        row = connection.execute(
            "SELECT id FROM contacts WHERE name = ? AND surname IS ? AND phone = ? AND id IS NOT ?",
            (values["name"], values.get("surname"), values["phone"], contact_id),
        ).fetchone()
        if row is not None:
            raise ProfileError("This exact contact already exists.", "duplicate_contact")


def create_contact(root, name, surname=None, phone=None, **fields):
    """Kreira kontakt sa opcionim podacima i referencama na kontakte istog profila."""
    if phone is not None:
        fields["phone"] = phone
    values = _values({"name": name, "surname": surname, **fields})
    with _database(root) as connection:
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            _check_relations(connection, values.get("relations", "[]"))
            _duplicate(connection, values)
            try:
                cursor = connection.execute(
                    f"INSERT INTO contacts ({', '.join(_column(field) for field in values)}) "
                    f"VALUES ({', '.join('?' for _ in values)})", tuple(values.values()),
                )
            except sqlite3.IntegrityError as exc:
                raise ProfileError("This exact contact already exists.", "duplicate_contact") from exc
            return _contact(_row(connection, cursor.lastrowid))


def list_contacts(root):
    """Vraća potpune kontakte ovog profila po redosledu upisa."""
    with _database(root) as connection:
        return [_contact(row) for row in connection.execute("SELECT * FROM contacts WHERE deleted_at IS NULL ORDER BY id")]


def get_contact(root, contact_id):
    """Razrešava relacije prema tekućim imenima kontakata bez čuvanja dupliranih imena."""
    _identifier(contact_id)
    with _database(root) as connection:
        with connection:
            connection.execute("BEGIN")
            contact = _contact(_row(connection, contact_id))
            resolved = []
            for relation in contact["relations"]:
                target = connection.execute(
                    "SELECT * FROM contacts WHERE id = ? AND deleted_at IS NULL", (relation["target_id"],)
                ).fetchone()
                if target is None:
                    continue
                target_name = " ".join(part for part in (target["name"], target["surname"]) if part)
                resolved.append({**relation, "target_name": target_name,
                                 "display": f"{relation['type']}: {target_name} (ID: {target['id']})"})
            return {**contact, "resolved_relations": resolved}


def update_contact(root, contact_id, **fields):
    """Atomski primenjuje proverene delimične izmene i čuva nepromenljiva polja."""
    _identifier(contact_id)
    if not fields:
        raise ProfileError("Supply at least one field to update.", "invalid_contact")
    values = _values(fields)
    with _database(root) as connection:
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            original = dict(_row(connection, contact_id))
            if "relations" in values:
                _check_relations(connection, values["relations"], contact_id)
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
            return _contact(_row(connection, contact_id))


def find_contacts(root, query=None, limit=50, *, name=None, city=None, tag=None,
                  first_name=None, surname=None, email=None, phone=None, company=None,
                  group=None, country=None, category=None, favorite=None):
    """Čuva približnu pretragu ili spaja doslovne filtere bez razlikovanja veličine slova."""
    filtered = any(value is not None for value in (
        name, city, tag, first_name, surname, email, phone, company, group, country, category, favorite,
    ))
    if query is None and not filtered:
        raise ProfileError("Provide a query or at least one search filter.", "invalid_contact")
    query = _text(query, "Query", 200).casefold() if query is not None else None
    name_filters = [_text(name, "Name", 200).casefold()] if name is not None else []
    if filtered and query is not None:
        name_filters.append(query)
    city = _text(city, "City", 200).casefold() if city is not None else None
    tag = _text(tag, "Tag", 200).casefold() if tag is not None else None
    text_filters = {
        field: _text(value, label, 200).casefold()
        for field, label, value in (
            ("name", "First name", first_name), ("surname", "Surname", surname),
            ("email", "Email", email), ("company", "Company", company), ("country", "Country", country),
        ) if value is not None
    }
    group = _text(group, "Group", 200).casefold() if group is not None else None
    category = _text(category, "Category", 200).casefold() if category is not None else None
    if favorite is not None and not isinstance(favorite, bool):
        raise ProfileError("Favorite must be a boolean.", "invalid_contact")
    if phone is not None:
        phone = _text(phone, "Phone", 200)
        if not re.fullmatch(r"\+?[0-9 ()-]+", phone) or not any(char.isdigit() for char in phone):
            raise ProfileError("Phone must contain digits and optional leading +, spaces, parentheses, or hyphens.",
                               "invalid_contact")
        phone = re.sub(r"[^0-9]", "", phone)
    _limit(limit)
    with _database(root) as connection:
        matches = []
        for row in connection.execute("SELECT * FROM contacts WHERE deleted_at IS NULL ORDER BY id"):
            contact = _contact(row)
            full_name = " ".join(part for part in (contact["name"], contact["surname"]) if part)
            if filtered:
                if not all(value in (contact[field] or "").casefold() for field, value in text_filters.items()):
                    continue
                if group is not None and not any(group == value.casefold() for value in contact["groups"]):
                    continue
                if category is not None and category != (contact["category"] or "").casefold():
                    continue
                if favorite is not None and contact["is_favorite"] != favorite:
                    continue
                if phone is not None and phone not in re.sub(r"[^0-9]", "", contact["phone"] or ""):
                    continue
                names = [contact["name"].casefold(), (contact["surname"] or "").casefold()]
                if not all(any(value in part for part in names) for value in name_filters):
                    continue
                if city is not None and city not in (contact["city"] or "").casefold():
                    continue
                if tag is not None and not any(tag in value.casefold() for value in contact["tags"]):
                    continue
                matches.append((2.0, contact["id"], contact))
                continue
            texts = [full_name.casefold(), (contact["email"] or "").casefold(),
                     *(tag.casefold() for tag in contact["tags"])]
            score = 2.0 if any(query in value for value in texts) else 0.0
            if not score and len(query) >= 3:
                candidates = [candidate for value in texts for candidate in (value, *value.split())]
                similarity = max((SequenceMatcher(None, query, value).ratio() for value in candidates), default=0)
                score = similarity if similarity >= 0.7 else 0
            if score:
                matches.append((score, contact["id"], contact))
        matches.sort(key=lambda item: (-item[0], item[1]))
        return [item[2] for item in matches[:limit]]


def contacts_stats(root):
    """Broji kontakte i članstva u kolekcijama uz deterministički redosled učestalosti."""
    with _database(root) as connection:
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
    with _database(root) as connection:
        return [_contact(row) for row in connection.execute(
            "SELECT * FROM contacts WHERE deleted_at IS NULL ORDER BY updated_at DESC, id DESC LIMIT ?", (limit,),
        )]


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
        return _contact(_row(connection, contact_id, include_deleted=True))


def deletion_preview(root, contact_id):
    """Vraća tačan sirovi zapis za potvrdu i kasniju proveru promene."""
    _identifier(contact_id)
    with _database(root) as connection:
        row = _row(connection, contact_id, include_deleted=True)
        if row["deleted_at"] is not None:
            raise ProfileError("Contact is already in Trash.", "already_deleted")
        return dict(row)


def trash_contacts(root):
    """Vraća samo minimalne podatke obrisanih kontakata bez isteka roka."""
    with _database(root) as connection:
        return [dict(row) for row in connection.execute(
            "SELECT id, name, surname, deleted_at FROM contacts WHERE deleted_at IS NOT NULL ORDER BY id")]


def contacts_audit(root):
    """Čita istoriju bez menjanja ili otkrivanja nepotrebnih ličnih polja."""
    with _database(root) as connection:
        return [{**dict(row), "record_snapshot": json.loads(row["record_snapshot"])}
                for row in connection.execute("SELECT * FROM audit_log ORDER BY id")]
