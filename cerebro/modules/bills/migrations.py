"""Versioned Bills schema, applied atomically before initial publication."""

import hashlib

from cerebro.module_sdk import ModuleError

from .currencies import CURRENCY_PRECISION_V1
from .validation import MAX_AMOUNT, utc_now


def _currency_values(codes):
    return ", ".join(f"'{code}'" for code in sorted(codes))


_CURRENCIES = _currency_values(CURRENCY_PRECISION_V1)
_CURRENCY_STEP = " ".join(
    f"WHEN currency IN ({_currency_values(code for code, digits in CURRENCY_PRECISION_V1.items() if digits == precision)})"
    f" THEN {10 ** (4 - precision)}"
    for precision in sorted(set(CURRENCY_PRECISION_V1.values()))
)
_DATE_PATTERN = "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]"
_TRIMMED_NAME = "trim(name, char(9,10,11,12,13,32))"
_AMOUNT_CHECK = f"amount IS NULL OR (typeof(amount) = 'integer' AND amount BETWEEN 0 AND {MAX_AMOUNT})"
_CURRENCY_CHECK = f"currency IS NULL OR currency IN ({_CURRENCIES})"
_KIND_CHECK = "amount_kind IN ('confirmed', 'estimated', 'unknown')"
_AMOUNT_STATE_CHECK = (
    "(amount_kind = 'unknown' AND amount IS NULL) "
    "OR (amount_kind <> 'unknown' AND amount IS NOT NULL AND currency IS NOT NULL)"
)
_PRECISION_CHECK = f"amount IS NULL OR amount % (CASE {_CURRENCY_STEP} ELSE 1 END) = 0"
_PERIOD_CHECK = "period_start <= period_end"


def _date_check(column):
    return (f"{column} IS NULL OR ({column} GLOB '{_DATE_PATTERN}' "
            f"AND substr({column}, 1, 4) <> '0000' AND date({column}, '+0 days') IS {column})")


_DATE_CHECKS = {field: _date_check(field) for field in ("due_date", "period_start", "period_end")}


def _identity_check(column):
    return (f"CHECK (length({column}) = 36 AND {column} GLOB '????????-????-4???-[89ab]???-????????????' "
            f"AND length(replace({column}, '-', '')) = 32 "
            f"AND replace({column}, '-', '') NOT GLOB '*[^0-9a-f]*')")


SCHEMA_V1 = {
    "schema_migrations": """CREATE TABLE schema_migrations (
        version INTEGER PRIMARY KEY, checksum TEXT NOT NULL, applied_at TEXT NOT NULL
    ) STRICT""",
    "bills_metadata": f"""CREATE TABLE bills_metadata (
        singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
        database_id TEXT NOT NULL {_identity_check('database_id')},
        profile_id TEXT NOT NULL, workspace_root TEXT NOT NULL, owner_uid INTEGER NOT NULL
    ) STRICT""",
    "categories": f"""CREATE TABLE categories (
        id TEXT PRIMARY KEY {_identity_check('id')},
        name TEXT NOT NULL COLLATE NOCASE UNIQUE
            CHECK (name = {_TRIMMED_NAME} COLLATE BINARY AND length(name) BETWEEN 1 AND 120 AND instr(name, char(0)) = 0),
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT
    ) STRICT""",
    "bills": f"""CREATE TABLE bills (
        id TEXT PRIMARY KEY {_identity_check('id')},
        name TEXT NOT NULL
            CHECK (name = {_TRIMMED_NAME} AND length(name) BETWEEN 1 AND 200 AND instr(name, char(0)) = 0),
        amount ANY CHECK ({_AMOUNT_CHECK}),
        currency TEXT CHECK ({_CURRENCY_CHECK}),
        amount_kind TEXT NOT NULL CHECK ({_KIND_CHECK}),
        due_date TEXT CHECK ({_DATE_CHECKS['due_date']}),
        period_start TEXT CHECK ({_DATE_CHECKS['period_start']}),
        period_end TEXT CHECK ({_DATE_CHECKS['period_end']}),
        category_id TEXT REFERENCES categories(id) ON DELETE RESTRICT,
        notes TEXT CHECK (length(notes) <= 10000 AND instr(notes, char(0)) = 0),
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT,
        CHECK ({_AMOUNT_STATE_CHECK}),
        CHECK ({_PRECISION_CHECK}),
        CHECK ({_PERIOD_CHECK})
    ) STRICT""",
    "bills_by_due_date": "CREATE INDEX bills_by_due_date ON bills(due_date, id)",
    "bills_by_category": "CREATE INDEX bills_by_category ON bills(category_id, due_date, id)",
    "bills_active_category_on_insert": """CREATE TRIGGER bills_active_category_on_insert
    BEFORE INSERT ON bills
    WHEN EXISTS (SELECT 1 FROM categories WHERE id = NEW.category_id AND deleted_at IS NOT NULL)
    BEGIN SELECT RAISE(ABORT, 'Category must be active for assignment'); END""",
    "bills_active_category_on_update": """CREATE TRIGGER bills_active_category_on_update
    BEFORE UPDATE OF category_id ON bills
    WHEN NEW.category_id IS NOT OLD.category_id
        AND EXISTS (SELECT 1 FROM categories WHERE id = NEW.category_id AND deleted_at IS NOT NULL)
    BEGIN SELECT RAISE(ABORT, 'Category must be active for assignment'); END""",
}
for table in ("bills", "categories"):
    SCHEMA_V1[f"{table}_immutable_identity"] = f"""CREATE TRIGGER {table}_immutable_identity
    BEFORE UPDATE OF id, created_at ON {table}
    WHEN NEW.id IS NOT OLD.id OR NEW.created_at IS NOT OLD.created_at
    BEGIN SELECT RAISE(ABORT, 'Record identity is immutable'); END"""
    SCHEMA_V1[f"{table}_no_delete"] = f"""CREATE TRIGGER {table}_no_delete
    BEFORE DELETE ON {table}
    BEGIN SELECT RAISE(ABORT, 'Use soft deletion'); END"""

MIGRATIONS = (tuple(SCHEMA_V1.values()),)
SCHEMA_VERSION = len(MIGRATIONS)


def checksum(statements):
    return hashlib.sha256("\n".join(statements).encode("utf-8")).hexdigest()


def check_integrity(connection):
    # SQLite can omit CHECK evaluation on a read-only database. Audit the
    # financial and date constraints on the same snapshot used for status.
    violated = " OR ".join(f"NOT ({rule})" for rule in (
        _AMOUNT_CHECK, _CURRENCY_CHECK, _KIND_CHECK, _AMOUNT_STATE_CHECK, _PRECISION_CHECK, _PERIOD_CHECK,
        *_DATE_CHECKS.values(),
    ))
    if ([row[0] for row in connection.execute("PRAGMA integrity_check")] != ["ok"]
            or connection.execute("PRAGMA foreign_key_check").fetchone() is not None
            or connection.execute(f"SELECT 1 FROM bills WHERE {violated} LIMIT 1").fetchone() is not None):
        raise ModuleError("Bills database integrity check failed.", "bills_integrity_error")


def validate_schema(connection):
    version = connection.execute("PRAGMA user_version").fetchone()[0]
    if version > SCHEMA_VERSION:
        raise ModuleError("Bills database requires a newer Engine.", "bills_schema_unsupported")
    actual = dict(connection.execute("SELECT name, sql FROM sqlite_schema WHERE name NOT GLOB 'sqlite_*'"))
    if version != SCHEMA_VERSION or actual != SCHEMA_V1:
        raise ModuleError("Bills database schema is invalid.", "invalid_bills_schema")
    applied = [tuple(row) for row in connection.execute(
        "SELECT version, checksum FROM schema_migrations ORDER BY version"
    )]
    if applied != [(version, checksum(step)) for version, step in enumerate(MIGRATIONS, 1)]:
        raise ModuleError("Bills migration history is invalid.", "invalid_bills_schema")
    return version


def initialize(connection, *, database_id, profile_id, root, owner_uid):
    """The caller holds an explicit transaction on a new, private database."""
    for version, statements in enumerate(MIGRATIONS, 1):
        for statement in statements:
            connection.execute(statement)
        connection.execute("INSERT INTO schema_migrations VALUES (?, ?, ?)", (version, checksum(statements), utc_now()))
        connection.execute(f"PRAGMA user_version={version}")
    connection.execute("INSERT INTO bills_metadata VALUES (1, ?, ?, ?, ?)",
                       (database_id, profile_id, str(root), owner_uid))
