"""MCP Bills coverage with exact money and existing service-level transactions."""

from cerebro.module_sdk import ModuleError
from cerebro.modules.bills import payments, providers, recurring, service, statistics
from cerebro.modules.bills.migrations import PAYMENT_CHANNELS_V4, PAYMENT_METHODS_V4, PAYMENT_REFERENCE_LIMIT
from .operations import ArgumentError, Effect, Operation, Parameter


def text(description, limit=256, nullable=False):
    return Parameter("string", description, max_length=limit, nullable=nullable)


def choice(description, *values):
    return Parameter("string", description, choices=values)


KINDS = ("bill", "category", "provider", "template", "payment")
KIND = choice("Bills-owned record kind; these records are not Graph nodes.", *KINDS)
STATUS = choice("Lifecycle filter; defaults active.", "active", "soft_deleted", "all")
ID = text("Full record UUID from get/search/create.")
NAME = Parameter("string", "Record name.", min_length=1, max_length=200)
DAY = text("Calendar date YYYY-MM-DD.", 10)
FIELDS = {"name": NAME, "amount": text("Exact nonnegative decimal money string; never a floating point value. Null clears it.", 32, True),
          "currency": text("ISO currency code; required with amount.", 3, True),
          "amount_kind": choice("Amount semantics: unknown requires no amount; confirmed/estimated require amount and currency.", "unknown", "estimated", "confirmed"),
          "due_date": text("Due date YYYY-MM-DD; null clears it.", 10, True),
          "period_start": text("Billing period start YYYY-MM-DD; null clears it.", 10, True),
          "period_end": text("Billing period end YYYY-MM-DD; null clears it.", 10, True),
          "category_id": text("Category UUID; null clears it.", nullable=True),
          "provider_id": text("Provider UUID; null clears it.", nullable=True),
          "notes": text("Notes; null clears them.", 10000, True)}
TEMPLATE_FIELDS = {key: value for key, value in FIELDS.items() if key not in ("due_date", "period_start", "period_end")}
TEMPLATE_FIELDS.update({"frequency": choice("Recurrence frequency; required for template create.", "monthly", "quarterly", "yearly"),
                        "start_date": DAY, "end_date": text("Optional final date YYYY-MM-DD; null clears it.", 10, True)})
PAGE = {"limit": Parameter("integer", "Maximum records; defaults 50.", minimum=1, maximum=200),
        "offset": Parameter("integer", "Page offset; defaults 0.", minimum=0, maximum=100000)}


def _invalid(field, message):
    raise ArgumentError(field, message)


def _required(fields, *names):
    for name in names:
        if fields.get(name) is None:
            _invalid(name, "Required for the selected operation.")


def _allowed(fields, names):
    if extras := fields.keys() - set(names):
        _invalid(min(extras), "Forbidden for the selected operation; omit it.")


def _page(result, limit, offset):
    rows = result["items"]
    items = rows[offset:offset + limit]
    return {**result, "items": items, "matching_count": len(rows), "returned_count": len(items),
            "limit": limit, "offset": offset, "next_offset": offset + len(items) if offset + len(items) < len(rows) else None}


def get(root, kind, record_id, include_deleted=False):
    handler = {"bill": service.get_bill, "category": service.get_category, "provider": providers.get_provider,
               "template": recurring.get_template, "payment": payments.get_payment}[kind]
    if kind in ("bill", "template"):
        return handler(root, record_id, include_deleted=include_deleted)
    result = handler(root, record_id)
    if not include_deleted and result["deleted_at"] is not None:
        raise ModuleError("Restore this record before using it.", f"{kind}_deleted")
    return result


def search(root, kind="bill", status="active", limit=50, offset=0, **filters):
    if kind == "bill":
        _allowed(filters, ("category_id", "provider_id", "due_date", "due_from", "due_to", "amount_kind", "name"))
        # Existing domain ordering is due-date then UUID. Fetch one lookahead only.
        result = service.list_bills(root, status=status, limit=offset + limit + 1, **filters)
        rows = result["items"]
        items = rows[offset:offset + limit]
        return {"items": items, "returned_count": len(items), "limit": limit, "offset": offset,
                "has_more": len(rows) > offset + limit,
                "next_offset": offset + len(items) if len(rows) > offset + limit else None}
    if kind == "payment":
        _allowed(filters, ("bill_id",))
        _required(filters, "bill_id")
        result = payments.list_payments(root, status=status, **filters)
    elif kind == "template":
        _allowed(filters, ("provider_id",))
        result = recurring.list_templates(root, status=status, **filters)
    else:
        _allowed(filters, ())
        result = (service.list_categories if kind == "category" else providers.list_providers)(root, status=status)
    return _page(result, limit, offset)


def lifecycle(root, kind, record_id, action, expected_updated_at=None):
    handler = {"bill": service.change_bill_lifecycle, "category": service.change_category_lifecycle,
               "provider": providers.change_provider_lifecycle, "template": recurring.change_template_lifecycle,
               "payment": payments.change_payment_lifecycle}[kind]
    return handler(root, record_id, deleted=action == "delete", expected_updated_at=expected_updated_at)


def metadata(root, kind, action, record_id=None, **fields):
    _allowed(fields, ("name",) if kind == "category" else ("name", "description", "notes"))
    if action == "create":
        if record_id is not None:
            _invalid("record_id", "Forbidden for creation; omit it.")
        _required(fields, "name")
        return (service.create_category if kind == "category" else providers.create_provider)(root, **fields)
    if record_id is None:
        _invalid("record_id", "Required for update.")
    if kind == "category":
        _required(fields, "name")
    return (service.update_category if kind == "category" else providers.update_provider)(root, record_id, **fields)


def recurrence(root, action, template_id=None, **fields):
    if action == "generate":
        _allowed(fields, ("through", "from_date"))
        _required(fields, "through")
        return recurring.schedule(root, template_id=template_id, generate=True, **fields)
    if action == "create":
        if template_id is not None:
            _invalid("template_id", "Forbidden for creation; omit it.")
        _allowed(fields, TEMPLATE_FIELDS)
        _required(fields, "name", "frequency", "start_date")
        return recurring.create_template(root, **fields)
    if template_id is None:
        _invalid("template_id", "Required for update, pause or resume.")
    if action in ("pause", "resume"):
        _allowed(fields, ("effective_date",))
        _required(fields, "effective_date")
        return recurring.change_pause(root, template_id, fields["effective_date"], resume=action == "resume")
    _allowed(fields, TEMPLATE_FIELDS)
    return recurring.update_template(root, template_id, **fields)


def overview(root, detail, limit=50, offset=0, **fields):
    if detail == "upcoming":
        _allowed(fields, ("through", "from_date", "template_id"))
        _required(fields, "through")
        return _page(recurring.schedule(root, generate=False, **fields), limit, offset)
    if detail == "payments":
        _allowed(fields, ("bill_id",))
        _required(fields, "bill_id")
        return payments.payment_summary(root, **fields)
    _allowed(fields, ("year", "month", "start", "end", "basis", "group_by", "provider", "category", "currency", "average"))
    return statistics.query(root, **fields)


def register_bills(registry):
    def add(name, description, effect, handler, parameters, required=(), minimum=0):
        registry.register(Operation(f"cerebro_bills_{name}", description, "bills", effect,
                                    handler, parameters, required, minimum))
    add("create", "Create a bill using exact decimal money and explicit amount_kind. Unknown amount is the default. No Graph identity is created.",
        Effect.WRITE, service.create_bill, FIELDS, ("name",))
    add("update", "Update supplied bill fields, preserving omitted values and existing payment precision/capacity rules.", Effect.WRITE,
        service.update_bill, {"record_id": ID, **FIELDS}, ("record_id",), 2)
    add("get", "Retrieve an exact bill/category/provider/template/payment UUID; optionally inspect Trash. Bills records do not participate in Graph.",
        Effect.READ, get, {"kind": KIND, "record_id": ID, "include_deleted": Parameter("boolean", "Include soft-deleted records; defaults false.")}, ("kind", "record_id"))
    add("search", "Bounded unfiltered listing or bill name/date search. Defaults kind=bill. Payment listing requires bill_id; templates allow provider_id; category/provider listing uses status only.",
        Effect.READ, search, {"kind": KIND, "status": STATUS, **PAGE,
        **{key: FIELDS[key] for key in ("category_id", "provider_id", "amount_kind", "name")},
        "due_date": DAY, "due_from": DAY, "due_to": DAY, "bill_id": text("Required bill UUID for payment listing.")})
    add("lifecycle", "Soft-delete or restore a bill, category, provider, template or payment. Existing payment balance and currency rules remain enforced.",
        Effect.WRITE, lifecycle, {"kind": KIND, "record_id": ID, "action": choice("Lifecycle action.", "delete", "restore"),
        "expected_updated_at": text("Exact updated_at from get; optional concurrency guard.")}, ("kind", "record_id", "action"))
    add("metadata", "Create/update a category or provider. Create requires name and forbids record_id; update requires record_id. Category supports name only; provider also description/notes.",
        Effect.WRITE, metadata, {"kind": choice("Metadata kind.", "category", "provider"), "action": choice("Mutation.", "create", "update"),
        "record_id": ID, "name": NAME, "description": text("Provider description; null clears it.", 10000, True),
        "notes": FIELDS["notes"]}, ("kind", "action"))
    add("payment", "Record payment evidence with exact decimal amount and calendar date. Supply stable idempotency_key for replay recovery; inspect payment state before retrying an uncertain write.",
        Effect.WRITE, payments.add_payment, {"bill_id": ID, "amount": text("Positive exact decimal amount string.", 32),
        "payment_date": DAY, "note": text("Optional payment note.", 10000),
        "method": choice("Payment method.", *PAYMENT_METHODS_V4), "channel": choice("Payment channel.", *PAYMENT_CHANNELS_V4),
        "reference": text("Payment evidence reference.", PAYMENT_REFERENCE_LIMIT), "idempotency_key": text("Stable 1–128 ASCII letters/digits/periods/underscores/colons/hyphens.", 128)},
        ("bill_id", "amount", "payment_date"))
    add("recurring", "Manage recurring templates. Create requires name/frequency/start_date, forbids template_id, and permits estimated/unknown amounts. Update requires template_id. Pause/resume require template_id/effective_date only. Generate requires through, optionally from_date/template_id; creates missing bills transactionally.",
        Effect.WRITE, recurrence, {"action": choice("Template mutation.", "create", "update", "pause", "resume", "generate"),
        "template_id": ID, **TEMPLATE_FIELDS, "effective_date": DAY, "through": DAY, "from_date": DAY}, ("action",))
    add("overview", "Read upcoming recurring obligations (through required), payment summary (bill_id required), or financial statistics (year, month, or start/end). Never generates bills. Search lists existing due obligations.",
        Effect.READ, overview, {"detail": choice("Read-only view.", "upcoming", "payments", "statistics"), **PAGE,
        "through": DAY, "from_date": DAY, "template_id": ID, "bill_id": ID,
        "year": text("Statistics calendar year YYYY; exclusive with month/start/end.", 4),
        "month": text("Statistics calendar month YYYY-MM; exclusive with year/start/end.", 7),
        "start": DAY, "end": DAY, "basis": choice("Statistics basis; defaults payment-date.", "payment-date", "due-date"),
        "group_by": choice("Statistics grouping.", "day", "month"), "provider": text("Provider UUID or unique name."),
        "category": text("Category UUID or name."), "currency": text("ISO currency.", 3),
        "average": Parameter("boolean", "Include payment-date averages.")}, ("detail",))
