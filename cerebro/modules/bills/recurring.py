"""Recurring template lifecycle and bounded, transactional bill generation."""

from datetime import date
from itertools import islice
from uuid import uuid4

from cerebro.mutation import protect
from cerebro.module_sdk import ModuleError

from . import service, validation as validate
from .recurrence import MONTH_STEPS, occurrences


_TABLE = "bill_templates"
_SCHEDULE_FIELDS = ("frequency", "start_date", "end_date")
_COPY_FIELDS = ("name", "amount", "currency", "amount_kind", "category_id", "notes", "provider_id")
_TEMPLATE_FIELDS = (*_COPY_FIELDS, *_SCHEDULE_FIELDS)
_TEMPLATE_LIMIT = 1000
_OCCURRENCE_LIMIT = 1000


def _required_date(value):
    if value is None:
        raise ModuleError("Provide a calendar date in YYYY-MM-DD format.", "invalid_date")
    return validate.iso_date(value)


def _template_values(db, previous, changes):
    if changes.keys() - set(_TEMPLATE_FIELDS):
        raise ModuleError("Unsupported template fields.", "invalid_arguments")
    schedule = {field: changes.get(field, previous[field]) for field in _SCHEDULE_FIELDS}
    if schedule["frequency"] not in tuple(MONTH_STEPS):
        raise ModuleError("Frequency must be monthly, quarterly, or yearly.", "invalid_frequency")
    start = schedule["start_date"] = _required_date(schedule["start_date"])
    end = schedule["end_date"] = validate.iso_date(schedule["end_date"])
    if end is not None and end < start:
        raise ModuleError("Template end must be on or after its start.", "invalid_recurrence_range")
    if changes.get("amount_kind", previous["amount_kind"]) not in ("estimated", "unknown"):
        raise ModuleError("Template amount kind must be estimated or unknown.", "invalid_amount_kind")
    bill_defaults = dict.fromkeys(service.BILL_FIELDS) | previous
    bill_changes = {field: changes[field] for field in _COPY_FIELDS if field in changes}
    values = service._bill_values(db, bill_defaults, bill_changes)
    return {field: values[field] for field in _COPY_FIELDS} | schedule


def _format_money(row):
    if row["amount"] is not None:
        row["amount"] = validate.format_amount(row["amount"], row["currency"])
    return row


def _pauses(db, template_id):
    return [dict(row) for row in db.execute(
        "SELECT start_date, resume_date FROM bill_template_pauses WHERE template_id=? ORDER BY start_date",
        (template_id,),
    )]


def _get(db, template_id):
    row = _format_money(service._row(db, _TABLE, template_id))
    return {**row, "pauses": _pauses(db, template_id)}


@protect
def create_template(root, name, *, frequency, start_date, **fields):
    previous = dict.fromkeys(_TEMPLATE_FIELDS)
    previous["amount_kind"] = "unknown"
    with service._records(root, write=True) as db:
        values = _template_values(db, previous, dict(fields, name=name, frequency=frequency, start_date=start_date))
        template_id, now = str(uuid4()), validate.utc_now()
        db.execute(
            "INSERT INTO bill_templates (id, name, amount, currency, amount_kind, category_id, notes, provider_id, "
            "frequency, start_date, end_date, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (template_id, *values.values(), now, now),
        )
        return _get(db, template_id)


@protect
def get_template(root, template_id, *, include_deleted=False):
    with service._records(root) as db:
        row = _get(db, validate.identifier(template_id))
        if not include_deleted:
            service._require_active(row, "template")
        return row


@protect
def list_templates(root, *, status="active", provider_id=None):
    filters = service._lifecycle_filter(status)
    with service._records(root) as db:
        params = ()
        if provider_id is not None:
            provider_id = validate.identifier(provider_id)
            service._row(db, "providers", provider_id)
            filters.append("provider_id=?")
            params = (provider_id,)
        where = " WHERE " + " AND ".join(filters) if filters else ""
        rows = db.execute("SELECT * FROM bill_templates" + where + " ORDER BY name COLLATE NOCASE, id", params)
        return {"items": [_format_money(dict(row)) for row in rows]}


@protect
def update_template(root, template_id, **changes):
    if not changes:
        raise ModuleError("Provide at least one field to update.", "invalid_arguments")
    template_id = validate.identifier(template_id)
    with service._records(root, write=True) as db:
        previous = service._row(db, _TABLE, template_id)
        service._require_active(previous, "template")
        values = _template_values(db, previous, changes)
        changed = {field for field, value in values.items() if previous[field] != value}
        if changed.intersection(_SCHEDULE_FIELDS) and db.execute(
            "SELECT 1 FROM bill_template_occurrences WHERE template_id=? LIMIT 1", (template_id,)
        ).fetchone():
            raise ModuleError("The schedule is locked after the first bill is generated.", "template_schedule_locked")
        if changed:
            db.execute(
                "UPDATE bill_templates SET name=?, amount=?, currency=?, amount_kind=?, category_id=?, notes=?, provider_id=?, "
                "frequency=?, start_date=?, end_date=?, updated_at=? WHERE id=?",
                (*values.values(), validate.utc_now(), template_id),
            )
        return _get(db, template_id)


@protect
def change_template_lifecycle(root, template_id, *, deleted, expected_updated_at=None):
    template_id = validate.identifier(template_id)
    with service._records(root, write=True) as db:
        row = service._set_lifecycle(db, _TABLE, template_id, deleted, expected_updated_at)
        return {**_format_money(row), "pauses": _pauses(db, template_id)}


@protect
def change_pause(root, template_id, effective_date, *, resume=False):
    template_id, boundary = validate.identifier(template_id), _required_date(effective_date)
    with service._records(root, write=True) as db:
        service._require_active(service._row(db, _TABLE, template_id), "template")
        latest = db.execute(
            "SELECT start_date, resume_date FROM bill_template_pauses "
            "WHERE template_id=? ORDER BY start_date DESC LIMIT 1", (template_id,),
        ).fetchone()
        if resume:
            if latest is not None and latest["resume_date"] == boundary:
                return _get(db, template_id)
            if latest is None or latest["resume_date"] is not None or boundary <= latest["start_date"]:
                raise ModuleError("Resume must be after the start of the open pause.", "invalid_pause_boundary")
            db.execute("UPDATE bill_template_pauses SET resume_date=? WHERE template_id=? AND start_date=?",
                       (boundary, template_id, latest["start_date"]))
        else:
            if latest is not None and latest["start_date"] == boundary:
                return _get(db, template_id)
            if latest is not None and (latest["resume_date"] is None or boundary < latest["resume_date"]):
                raise ModuleError("Pause must be on or after the previous resume date.", "invalid_pause_boundary")
            db.execute("INSERT INTO bill_template_pauses (template_id, start_date) VALUES (?, ?)",
                       (template_id, boundary))
        db.execute("UPDATE bill_templates SET updated_at=? WHERE id=?", (validate.utc_now(), template_id))
        return _get(db, template_id)


def _planned(db, lower, upper, template_id):
    filters = ""
    params = [upper.isoformat(), lower.isoformat()]
    if template_id is not None:
        service._row(db, _TABLE, template_id)
        filters = " AND bill_templates.id=?"
        params.append(template_id)
    templates = db.execute(
        "SELECT bill_templates.*, categories.deleted_at AS category_deleted_at, "
        "providers.deleted_at AS provider_deleted_at FROM bill_templates "
        "LEFT JOIN categories ON categories.id=bill_templates.category_id "
        "LEFT JOIN providers ON providers.id=bill_templates.provider_id "
        "WHERE bill_templates.deleted_at IS NULL AND start_date<=? AND (end_date IS NULL OR end_date>=?) "
        + filters + " ORDER BY bill_templates.id LIMIT ?", (*params, _TEMPLATE_LIMIT + 1),
    ).fetchall()
    if len(templates) > _TEMPLATE_LIMIT:
        raise ModuleError("Range matches too many templates; narrow the range or select a template.",
                          "recurrence_limit_exceeded")
    plan = []
    for template in templates:
        anchor = date.fromisoformat(template["start_date"])
        end = min(upper, date.fromisoformat(template["end_date"])) if template["end_date"] else upper
        dates = occurrences(anchor, template["frequency"], lower, end)
        room = _OCCURRENCE_LIMIT - len(plan)
        plan.extend((due.isoformat(), template["id"], template) for due in islice(dates, room + 1))
        if len(plan) > _OCCURRENCE_LIMIT:
            raise ModuleError("Range contains too many occurrences; choose a narrower date range.",
                              "recurrence_limit_exceeded")
    return sorted(plan, key=lambda entry: entry[:2])


def _occurrence_result(db, due, template_id, template):
    bill = db.execute(
        "SELECT id, due_date, amount, currency, amount_kind, deleted_at, provider_id FROM bill_template_occurrences "
        "JOIN bills ON bills.id=bill_id WHERE template_id=? AND occurrence_date=?", (template_id, due),
    ).fetchone()
    item = {
        "template_id": template_id, "occurrence_date": due, "name": template["name"],
        "expected_amount": _format_money(dict(template))["amount"],
        "expected_currency": template["currency"], "expected_amount_kind": template["amount_kind"],
        "status": "missing",
    }
    pause = db.execute(
        "SELECT start_date, resume_date FROM bill_template_pauses "
        "WHERE template_id=? AND start_date<=? ORDER BY start_date DESC LIMIT 1", (template_id, due),
    ).fetchone()
    if pause is not None and (pause["resume_date"] is None or due < pause["resume_date"]):
        item["pause"] = dict(pause)
    if bill is not None:
        item.update(status="existing", bill=_format_money(dict(bill)))
    elif "pause" in item:
        item.update(status="skipped", reason="paused")
    elif template["category_deleted_at"] is not None:
        item.update(status="skipped", reason="category_deleted")
    elif template["provider_deleted_at"] is not None:
        item.update(status="skipped", reason="provider_deleted")
    return item


@protect
def schedule(root, *, through, from_date=None, template_id=None, generate=False):
    upper = date.fromisoformat(_required_date(through))
    lower = date.fromisoformat(_required_date(from_date)) if from_date is not None else (
        date.min if generate else date.today()
    )
    if lower > upper:
        raise ModuleError("The range start must be on or before --through.", "invalid_recurrence_range")
    if template_id is not None:
        template_id = validate.identifier(template_id)
    counts = dict.fromkeys(("created", "existing", "skipped") if generate else ("missing", "existing", "skipped"), 0)
    items = []
    with service._records(root, write=generate) as db:
        plan = _planned(db, lower, upper, template_id)
        now = validate.utc_now() if generate else None
        for due, template_id, template in plan:
            item = _occurrence_result(db, due, template_id, template)
            if generate and item["status"] == "missing":
                values = {field: template[field] for field in _COPY_FIELDS}
                bill_id = service._insert_bill(db, dict(values, due_date=due, period_start=None, period_end=None), now)
                db.execute("INSERT INTO bill_template_occurrences VALUES (?, ?, ?)", (template_id, due, bill_id))
                item.update(status="created", bill_id=bill_id)
            counts[item["status"]] += 1
            items.append(item)
    return {"from": lower.isoformat(), "through": upper.isoformat(), **counts, "items": items}
