"""Read-only Bills verification on the status command's SQLite snapshot."""

from collections import defaultdict

from . import migrations, validation as validate
from .currencies import CURRENCY_PRECISION_V1
from .payment_identity import stored_request, valid_key


def _valid_amount(value, currency, *, minimum=0):
    precision = CURRENCY_PRECISION_V1.get(currency)
    return (precision is not None and type(value) is int and minimum <= value <= validate.MAX_AMOUNT
            and value % 10**(4 - precision) == 0)


def inspect_finances(db, *, deactivating_payment=None):
    issues = []

    def report(code, entity_id, message):
        issues.append({"code": code, "entity_id": entity_id, "message": message, "severity": "error"})

    for row in db.execute("PRAGMA integrity_check"):
        if row[0] != "ok":
            report("SQLITE_INTEGRITY", None, row[0])

    # The FK pragma identifies child rows by rowid. Occurrences have a bill UUID
    # instead of an id of their own; retained parents are valid references.
    for table, rowid, parent, _ in db.execute("PRAGMA foreign_key_check"):
        column = {"bill_template_occurrences": "bill_id", "bill_template_pauses": "template_id"}.get(table, "id")
        record = db.execute(f'SELECT {column} FROM "{table}" WHERE rowid=?', (rowid,)).fetchone()
        code = {"payments": "FIN-001", "bills": "FIN-009", "bill_templates": "FIN-009"}.get(table, "FIN-010")
        report(code, record[0] if record else None, f"{table} references a missing record in {parent}.")

    bill_amounts = {}
    for table in ("bills", "bill_templates"):
        kinds = validate.AMOUNT_KINDS if table == "bills" else ("estimated", "unknown")
        for record_id, amount, currency, kind in db.execute(f"SELECT id, amount, currency, amount_kind FROM {table}"):
            valid = (kind in kinds and (currency is None or currency in CURRENCY_PRECISION_V1)
                     and (amount is None if kind == "unknown" else _valid_amount(amount, currency)))
            if not valid:
                report("FIN-002", record_id, f"Invalid monetary amount, kind or currency in {table}.")
            if table == "bills":
                bill_amounts[record_id] = (currency, amount, kind, valid)

    totals = defaultdict(int)
    keys = {}
    for payment in db.execute("SELECT * FROM payments NOT INDEXED ORDER BY id"):
        payment_id, bill_id, amount, currency = (payment[field] for field in ("id", "bill_id", "amount", "currency"))
        key, source = payment["idempotency_key"], payment["idempotency_request"]
        if key is not None:
            if key in keys:
                report("FIN-007", payment_id, f"Idempotency key also belongs to payment {keys[key]}.")
            else:
                keys[key] = payment_id
            if not valid_key(key) or stored_request(payment) is None:
                report("FIN-008", payment_id, "Invalid or missing original payment request identity.")
        elif source is not None:
            report("FIN-008", payment_id, "Original payment request identity has no key.")

        valid = _valid_amount(amount, currency, minimum=1)
        if not valid:
            report("FIN-002", payment_id, "Invalid payment amount or currency.")
        if payment["deleted_at"] is None and bill_id in bill_amounts:
            if currency != bill_amounts[bill_id][0]:
                report("FIN-003", payment_id, "Active payment currency differs from its bill currency.")
            elif valid and payment_id != deactivating_payment:
                totals[bill_id] += amount

    for bill_id, total in totals.items():
        _, amount, kind, valid = bill_amounts[bill_id]
        if valid and kind == "confirmed" and total > amount:
            report("FIN-004", bill_id, "Active payments exceed the confirmed bill amount.")

    for key in ("template_id, occurrence_date", "bill_id"):
        duplicates = f"SELECT min(bill_id) FROM bill_template_occurrences NOT INDEXED GROUP BY {key} HAVING count(*) > 1"
        for bill_id, in db.execute(duplicates):
            report("FIN-010", bill_id, "Recurring bill occurrence identity is duplicated.")

    for template_id, in db.execute(
        "SELECT template_id FROM bill_template_pauses NOT INDEXED "
        "WHERE resume_date IS NULL GROUP BY template_id HAVING count(*) > 1"
    ):
        report("FIN-010", template_id, "Recurring template has multiple open pauses.")

    for table, rules in migrations.row_checks(migrations.SCHEMA_VERSION).items():
        predicate = " OR ".join(f"NOT ({rule})" for rule in rules)
        column = {"bill_template_occurrences": "bill_id", "bill_template_pauses": "template_id"}.get(table, "id")
        for record_id, in db.execute(f"SELECT {column} FROM {table} WHERE {predicate}"):
            report("SQLITE_ROW_CONSTRAINT", record_id, f"Stored values violate row constraints in {table}.")
    return issues
