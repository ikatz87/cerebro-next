"""Minimal Contacts domain operations with profile-local SQLite persistence."""

import os
from pathlib import Path
import re
import sqlite3
import unicodedata
from uuid import UUID, uuid4

from cerebro.core.profiles import ProfileError, contacts_database


SCHEMA_VERSION = 1
SCHEMA = {
    "profile": "CREATE TABLE profile (singleton INTEGER PRIMARY KEY CHECK (singleton = 1), "
               "root TEXT NOT NULL, uid INTEGER NOT NULL, profile_id TEXT NOT NULL, "
               "schema_version INTEGER NOT NULL, module TEXT NOT NULL)",
    "contacts": "CREATE TABLE contacts (id INTEGER PRIMARY KEY, name TEXT NOT NULL, "
                "surname TEXT NOT NULL, phone TEXT NOT NULL, UNIQUE (name, surname, phone))",
}


def _profile(connection: sqlite3.Connection, root: Path) -> dict:
    if connection.execute("PRAGMA journal_mode").fetchone()[0] != "delete":
        raise ProfileError("Contacts requires its original DELETE journal mode.", "invalid_profile")
    objects = connection.execute(
        "SELECT type, name, sql FROM sqlite_master WHERE name NOT GLOB 'sqlite_*'"
    ).fetchall()
    if len(objects) != len(SCHEMA) or any(
        row["type"] != "table" or SCHEMA.get(row["name"]) != row["sql"] for row in objects
    ):
        raise ProfileError("Contacts schema is missing or incompatible; no repair was attempted.", "invalid_profile")
    if connection.execute("PRAGMA quick_check").fetchone()[0] != "ok":
        raise ProfileError("Contacts database failed its integrity check.", "database_error")
    rows = connection.execute("SELECT * FROM profile").fetchall()
    if len(rows) != 1:
        raise ProfileError("Contacts profile metadata is invalid.", "invalid_profile")
    profile = dict(rows[0])
    if (profile["singleton"] != 1 or profile["root"] != str(root) or profile["uid"] != os.getuid()
            or profile["schema_version"] != SCHEMA_VERSION or profile["module"] != "contacts"):
        raise ProfileError("Contacts belongs to a different workspace, owner, or schema version.", "profile_mismatch")
    try:
        UUID(profile["profile_id"])
    except (ValueError, TypeError, AttributeError) as exc:
        raise ProfileError("Contacts profile identifier is invalid.", "invalid_profile") from exc
    return profile


def install_contacts(root: Path) -> dict:
    """Install Contacts in a registered workspace; preserve existing records."""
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
                "database": str(canonical / ".cerebro/contacts.sqlite3")}


def _text(value: str, field: str, maximum: int) -> str:
    if not isinstance(value, str) or any(unicodedata.category(char).startswith("C") for char in value):
        raise ProfileError(f"{field} must be text without control characters.", "invalid_contact")
    value = value.strip()
    if not value or len(value) > maximum:
        raise ProfileError(f"{field} must contain 1 to {maximum} characters.", "invalid_contact")
    return value


def create_contact(root: Path, name: str, surname: str, phone: str) -> dict:
    """Validate and persist a contact without interpreting names or phone numbers."""
    name = _text(name, "Name", 100)
    surname = _text(surname, "Surname", 100)
    phone = _text(phone, "Phone", 64)
    if not re.fullmatch(r"\+?[0-9 ()-]+", phone) or not any(char.isdigit() for char in phone):
        raise ProfileError("Phone must contain digits and optional leading +, spaces, parentheses, or hyphens.", "invalid_contact")
    with contacts_database(root) as (connection, canonical, _):
        _profile(connection, canonical)
        try:
            with connection:
                cursor = connection.execute(
                    "INSERT INTO contacts (name, surname, phone) VALUES (?, ?, ?)", (name, surname, phone),
                )
        except sqlite3.IntegrityError as exc:
            raise ProfileError("This exact contact already exists.", "duplicate_contact") from exc
        return {"id": cursor.lastrowid, "name": name, "surname": surname, "phone": phone}


def list_contacts(root: Path) -> list[dict]:
    """Read back only this installed workspace's records in insertion order."""
    with contacts_database(root) as (connection, canonical, _):
        _profile(connection, canonical)
        return [dict(row) for row in connection.execute("SELECT id, name, surname, phone FROM contacts ORDER BY id")]
