"""Versioned Bills schema, applied atomically before initial publication."""

import hashlib

from cerebro.module_sdk import ModuleError

from .currencies import CURRENCY_PRECISION_V1
from .validation import utc_now


def _currency_values(codes):
    return ", ".join(f"'{code}'" for code in sorted(codes))


_CURRENCIES = _currency_values(CURRENCY_PRECISION_V1)
_CURRENCY_STEP = " ".join(
    f"WHEN currency IN ({_currency_values(code for code, digits in CURRENCY_PRECISION_V1.items() if digits == precision)})"
    f" THEN {10 ** (4 - precision)}"
    for precision in sorted(set(CURRENCY_PRECISION_V1.values()))
)
_SQLITE_INTEGER_MAX = 9223372036854775807  # Fixed in the published v1 and v3 DDL.
_DATE_PATTERN = "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]"
_TRIMMED_NAME = "trim(name, char(9,10,11,12,13,32))"
_AMOUNT_CHECK = f"amount IS NULL OR (typeof(amount) = 'integer' AND amount BETWEEN 0 AND {_SQLITE_INTEGER_MAX})"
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

ADDITIONS_V2 = {
    "bill_templates": f"""CREATE TABLE bill_templates (
        id TEXT PRIMARY KEY {_identity_check('id')},
        name TEXT NOT NULL
            CHECK (name = {_TRIMMED_NAME} AND length(name) BETWEEN 1 AND 200 AND instr(name, char(0)) = 0),
        amount ANY CHECK ({_AMOUNT_CHECK}),
        currency TEXT CHECK ({_CURRENCY_CHECK}),
        amount_kind TEXT NOT NULL CHECK (amount_kind IN ('estimated', 'unknown')),
        category_id TEXT REFERENCES categories(id) ON DELETE RESTRICT,
        notes TEXT CHECK (length(notes) <= 10000 AND instr(notes, char(0)) = 0),
        frequency TEXT NOT NULL CHECK (frequency IN ('monthly', 'quarterly', 'yearly')),
        start_date TEXT NOT NULL CHECK ({_date_check('start_date')}),
        end_date TEXT CHECK ({_date_check('end_date')} AND end_date >= start_date),
        due_day INTEGER GENERATED ALWAYS AS (CAST(substr(start_date, 9, 2) AS INTEGER)) VIRTUAL,
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT,
        CHECK ({_AMOUNT_STATE_CHECK}),
        CHECK ({_PRECISION_CHECK})
    ) STRICT""",
    "bill_template_occurrences": f"""CREATE TABLE bill_template_occurrences (
        template_id TEXT NOT NULL REFERENCES bill_templates(id) ON DELETE RESTRICT,
        occurrence_date TEXT NOT NULL CHECK ({_date_check('occurrence_date')}),
        bill_id TEXT NOT NULL UNIQUE REFERENCES bills(id) ON DELETE RESTRICT,
        PRIMARY KEY (template_id, occurrence_date)
    ) STRICT""",
    "bill_template_pauses": f"""CREATE TABLE bill_template_pauses (
        template_id TEXT NOT NULL REFERENCES bill_templates(id) ON DELETE RESTRICT,
        start_date TEXT NOT NULL CHECK ({_date_check('start_date')}),
        resume_date TEXT CHECK ({_date_check('resume_date')} AND resume_date > start_date),
        PRIMARY KEY (template_id, start_date)
    ) STRICT""",
    "bill_template_open_pause": """CREATE UNIQUE INDEX bill_template_open_pause
    ON bill_template_pauses(template_id) WHERE resume_date IS NULL""",
    "bill_templates_immutable_schedule": """CREATE TRIGGER bill_templates_immutable_schedule
    BEFORE UPDATE OF frequency, start_date, end_date ON bill_templates
    WHEN (NEW.frequency IS NOT OLD.frequency OR NEW.start_date IS NOT OLD.start_date OR NEW.end_date IS NOT OLD.end_date)
        AND EXISTS (SELECT 1 FROM bill_template_occurrences WHERE template_id = OLD.id)
    BEGIN SELECT RAISE(ABORT, 'Generated template schedule is immutable'); END""",
    "bill_templates_immutable_identity": """CREATE TRIGGER bill_templates_immutable_identity
    BEFORE UPDATE OF id, created_at ON bill_templates
    WHEN NEW.id IS NOT OLD.id OR NEW.created_at IS NOT OLD.created_at
    BEGIN SELECT RAISE(ABORT, 'Record identity is immutable'); END""",
    "bill_templates_no_delete": """CREATE TRIGGER bill_templates_no_delete
    BEFORE DELETE ON bill_templates
    BEGIN SELECT RAISE(ABORT, 'Use soft deletion'); END""",
    "bill_template_occurrences_no_update": """CREATE TRIGGER bill_template_occurrences_no_update
    BEFORE UPDATE ON bill_template_occurrences
    BEGIN SELECT RAISE(ABORT, 'Occurrence identity is immutable'); END""",
    "bill_template_occurrences_no_delete": """CREATE TRIGGER bill_template_occurrences_no_delete
    BEFORE DELETE ON bill_template_occurrences
    BEGIN SELECT RAISE(ABORT, 'Occurrence identity is immutable'); END""",
}
_PAYMENT_AMOUNT_CHECK = f"typeof(amount) = 'integer' AND amount BETWEEN 1 AND {_SQLITE_INTEGER_MAX}"
_PAYMENT_DATE_CHECK = _date_check('payment_date')
ADDITIONS_V3 = {
    "payments": f"""CREATE TABLE payments (
        id TEXT PRIMARY KEY {_identity_check('id')},
        bill_id TEXT NOT NULL REFERENCES bills(id) ON DELETE RESTRICT,
        amount ANY NOT NULL CHECK ({_PAYMENT_AMOUNT_CHECK}),
        currency TEXT NOT NULL CHECK ({_CURRENCY_CHECK}),
        payment_date TEXT NOT NULL CHECK ({_PAYMENT_DATE_CHECK}),
        note TEXT CHECK (length(note) <= 10000 AND instr(note, char(0)) = 0),
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT,
        CHECK ({_PRECISION_CHECK})
    ) STRICT""",
    "payments_by_bill_date": "CREATE INDEX payments_by_bill_date ON payments(bill_id, payment_date, created_at, id)",
    "payments_unique_details": """CREATE UNIQUE INDEX payments_unique_details
    ON payments(bill_id, currency, amount, payment_date, coalesce(note, ''))""",
    "payments_immutable_details": """CREATE TRIGGER payments_immutable_details
    BEFORE UPDATE OF id, bill_id, amount, currency, payment_date, note, created_at ON payments
    BEGIN SELECT RAISE(ABORT, 'Payment details are immutable'); END""",
    "payments_no_delete": """CREATE TRIGGER payments_no_delete
    BEFORE DELETE ON payments
    BEGIN SELECT RAISE(ABORT, 'Use soft deletion'); END""",
}
SCHEMA_V2 = {**SCHEMA_V1, **ADDITIONS_V2}
SCHEMA_V3 = {**SCHEMA_V2, **ADDITIONS_V3}

# Freeze the values in this migration independently of future CLI choices.
PAYMENT_METHODS_V4 = ("cash", "bank_transfer", "card", "other")
PAYMENT_CHANNELS_V4 = ("mobile_banking", "web_banking", "bank_branch", "atm", "point_of_sale", "other")
PAYMENT_REFERENCE_LIMIT = 500
_PAYMENT_METADATA_CHECKS = {
    "method": f"method IN {PAYMENT_METHODS_V4}",
    "channel": f"channel IN {PAYMENT_CHANNELS_V4}",
    "reference": f"length(reference) BETWEEN 1 AND {PAYMENT_REFERENCE_LIMIT} AND instr(reference, char(0)) = 0",
}
PROVIDER_SCHEMA_V4 = f"""CREATE TABLE providers (
        id TEXT PRIMARY KEY {_identity_check('id')},
        name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 200 AND instr(name, char(0)) = 0),
        name_key TEXT NOT NULL UNIQUE CHECK (length(name_key) > 0 AND instr(name_key, char(0)) = 0),
        description TEXT CHECK (length(description) <= 10000 AND instr(description, char(0)) = 0),
        notes TEXT CHECK (length(notes) <= 10000 AND instr(notes, char(0)) = 0),
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT
    ) STRICT"""
_PROVIDER_COLUMN = "provider_id TEXT REFERENCES providers(id) ON DELETE RESTRICT"
COLUMNS_V4 = {
    "bills": (_PROVIDER_COLUMN,),
    "bill_templates": (_PROVIDER_COLUMN,),
    "payments": tuple(f"{field} TEXT CHECK ({rule})" for field, rule in _PAYMENT_METADATA_CHECKS.items()),
}
INDEXES_AND_TRIGGERS_V4 = {
    "bills_by_provider": "CREATE INDEX bills_by_provider ON bills(provider_id, due_date, id)",
    "bill_templates_by_provider": "CREATE INDEX bill_templates_by_provider ON bill_templates(provider_id)",
    "providers_immutable_identity": """CREATE TRIGGER providers_immutable_identity
    BEFORE UPDATE OF id, created_at ON providers
    WHEN NEW.id IS NOT OLD.id OR NEW.created_at IS NOT OLD.created_at
    BEGIN SELECT RAISE(ABORT, 'Record identity is immutable'); END""",
    "providers_no_delete": """CREATE TRIGGER providers_no_delete
    BEFORE DELETE ON providers
    BEGIN SELECT RAISE(ABORT, 'Use soft deletion'); END""",
    "payments_immutable_metadata": """CREATE TRIGGER payments_immutable_metadata
    BEFORE UPDATE OF method, channel, reference ON payments
    BEGIN SELECT RAISE(ABORT, 'Payment metadata is immutable'); END""",
}
for table in ("bills", "bill_templates"):
    for event, operation, changed in (
        ("insert", "INSERT", ""),
        ("update", "UPDATE OF provider_id", "NEW.provider_id IS NOT OLD.provider_id AND "),
    ):
        name = f"{table}_active_provider_on_{event}"
        INDEXES_AND_TRIGGERS_V4[name] = f"""CREATE TRIGGER {name}
    BEFORE {operation} ON {table}
    WHEN {changed}EXISTS (SELECT 1 FROM providers WHERE id = NEW.provider_id AND deleted_at IS NOT NULL)
    BEGIN SELECT RAISE(ABORT, 'Provider must be active for assignment'); END"""

# SQLite appends each column before the existing table-level CHECK clauses.
SCHEMA_V4 = {
    **SCHEMA_V3,
    **{table: SCHEMA_V3[table].replace("deleted_at TEXT,", f"deleted_at TEXT, {', '.join(columns)},", 1)
       for table, columns in COLUMNS_V4.items()},
    "providers": PROVIDER_SCHEMA_V4,
    **INDEXES_AND_TRIGGERS_V4,
}
IDEMPOTENCY_KEY_LIMIT = 128
IDEMPOTENCY_KEY_PATTERN = r"[A-Za-z0-9._:-]"
_KEY_COLUMN = ("idempotency_key TEXT CHECK (length(idempotency_key) BETWEEN 1 AND "
               f"{IDEMPOTENCY_KEY_LIMIT} AND instr(idempotency_key, char(0)) = 0 "
               "AND idempotency_key NOT GLOB '*[^A-Za-z0-9._:-]*')")
_REQUEST_COLUMN = ("idempotency_request TEXT CHECK "
                   "((idempotency_key IS NULL AND idempotency_request IS NULL) OR "
                   "(idempotency_key IS NOT NULL AND length(coalesce(idempotency_request, '')) > 0))")
OBJECTS_V5 = {
    "payments_unique_details": SCHEMA_V4["payments_unique_details"] + " WHERE idempotency_key IS NULL",
    "payments_unique_idempotency_key": ("CREATE UNIQUE INDEX payments_unique_idempotency_key "
                                        "ON payments(idempotency_key) WHERE idempotency_key IS NOT NULL"),
    "payments_immutable_request": """CREATE TRIGGER payments_immutable_request
    BEFORE UPDATE OF idempotency_key, idempotency_request ON payments
    BEGIN SELECT RAISE(ABORT, 'Payment request identity is immutable'); END""",
}
SCHEMA_V5 = {
    **SCHEMA_V4,
    "payments": SCHEMA_V4["payments"].replace(
        f"{COLUMNS_V4['payments'][-1]},", f"{COLUMNS_V4['payments'][-1]}, {_KEY_COLUMN}, {_REQUEST_COLUMN},", 1),
    **OBJECTS_V5,
}
SCHEMAS = (SCHEMA_V1, SCHEMA_V2, SCHEMA_V3, SCHEMA_V4, SCHEMA_V5)
MIGRATIONS = (
    tuple(SCHEMA_V1.values()), tuple(ADDITIONS_V2.values()), tuple(ADDITIONS_V3.values()),
    (PROVIDER_SCHEMA_V4,
     *(f"ALTER TABLE {table} ADD COLUMN {column}" for table, columns in COLUMNS_V4.items() for column in columns),
     *INDEXES_AND_TRIGGERS_V4.values()),
    (f"ALTER TABLE payments ADD COLUMN {_KEY_COLUMN}", f"ALTER TABLE payments ADD COLUMN {_REQUEST_COLUMN}",
     "DROP INDEX payments_unique_details", *OBJECTS_V5.values()),
)
SCHEMA_VERSION = len(MIGRATIONS)


def checksum(statements):
    return hashlib.sha256("\n".join(statements).encode("utf-8")).hexdigest()


def row_checks(version):
    # SQLite can omit CHECK evaluation on a read-only database. Audit the
    # financial and date constraints on the same snapshot used for status.
    money = (_AMOUNT_CHECK, _CURRENCY_CHECK, _AMOUNT_STATE_CHECK, _PRECISION_CHECK)
    checks = {"bills": (*money, _KIND_CHECK, _PERIOD_CHECK, *_DATE_CHECKS.values())}
    if version >= 2:
        checks["bill_templates"] = (
            *money, "amount_kind IN ('estimated', 'unknown')", "frequency IN ('monthly', 'quarterly', 'yearly')",
            _date_check("start_date"), _date_check("end_date"), "end_date >= start_date",
        )
        checks["bill_template_occurrences"] = (_date_check("occurrence_date"),)
        checks["bill_template_pauses"] = (_date_check("start_date"), _date_check("resume_date"), "resume_date > start_date")
    if version >= 3:
        checks["payments"] = (_PAYMENT_AMOUNT_CHECK, _CURRENCY_CHECK, _PRECISION_CHECK, _PAYMENT_DATE_CHECK)
    if version >= 4:
        checks["payments"] += tuple(_PAYMENT_METADATA_CHECKS.values())
    return checks


def check_integrity(connection, version=SCHEMA_VERSION):
    if ([row[0] for row in connection.execute("PRAGMA integrity_check")] != ["ok"]
            or connection.execute("PRAGMA foreign_key_check").fetchone() is not None):
        raise ModuleError("Bills database integrity check failed.", "bills_integrity_error")
    for table, rules in row_checks(version).items():
        violated = " OR ".join(f"NOT ({rule})" for rule in rules)
        if connection.execute(f"SELECT 1 FROM {table} WHERE {violated} LIMIT 1").fetchone() is not None:
            raise ModuleError("Bills database integrity check failed.", "bills_integrity_error")


def validate_schema(connection):
    version = connection.execute("PRAGMA user_version").fetchone()[0]
    if version > SCHEMA_VERSION:
        raise ModuleError("Bills database requires a newer Engine.", "bills_schema_unsupported")
    actual = dict(connection.execute("SELECT name, sql FROM sqlite_schema WHERE name NOT GLOB 'sqlite_*'"))
    if version < 1 or actual != SCHEMAS[version - 1]:
        raise ModuleError("Bills database schema is invalid.", "invalid_bills_schema")
    applied = [tuple(row) for row in connection.execute(
        "SELECT version, checksum FROM schema_migrations ORDER BY version"
    )]
    if applied != [(number, checksum(step)) for number, step in enumerate(MIGRATIONS[:version], 1)]:
        raise ModuleError("Bills migration history is invalid.", "invalid_bills_schema")
    return version


def upgrade(connection, previous):
    """Apply remaining migrations inside the caller's write transaction."""
    for version, statements in enumerate(MIGRATIONS[previous:], previous + 1):
        for statement in statements:
            connection.execute(statement)
        connection.execute("INSERT INTO schema_migrations VALUES (?, ?, ?)", (version, checksum(statements), utc_now()))
        connection.execute(f"PRAGMA user_version={version}")


def initialize(connection, *, database_id, profile_id, root, owner_uid):
    """The caller holds an explicit transaction on a new, private database."""
    upgrade(connection, 0)
    connection.execute("INSERT INTO bills_metadata VALUES (1, ?, ?, ?, ?)",
                       (database_id, profile_id, str(root), owner_uid))
