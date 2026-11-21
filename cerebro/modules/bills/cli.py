"""Public Bills CLI with structured responses and exact workspace selection."""

from enum import StrEnum
import json
from pathlib import Path
from typing import Annotated

import typer

from cerebro.core.cli_common import JsonCommand, JsonGroup, module_error, resolve_workspace
from cerebro.module_sdk import ModuleError

from . import payments, recurring, service


app = typer.Typer(cls=JsonGroup, help="Manage workspace-local bills, categories, recurring templates and payments.")
categories = typer.Typer(cls=JsonGroup, help="Manage flat categories for bills.")
app.add_typer(categories, name="categories")
templates = typer.Typer(cls=JsonGroup, help="Manage recurring templates and generate bills explicitly.")
app.add_typer(templates, name="recurring")
payment_commands = typer.Typer(cls=JsonGroup, help="Record payments and inspect payment history.")
app.add_typer(payment_commands, name="payments")


class ClearField(StrEnum):
    AMOUNT = "amount"
    CURRENCY = "currency"
    DUE_DATE = "due-date"
    PERIOD_START = "period-start"
    PERIOD_END = "period-end"
    CATEGORY = "category"
    NOTES = "notes"


class Lifecycle(StrEnum):
    ACTIVE = "active"
    DELETED = "soft_deleted"
    ALL = "all"


class TemplateClearField(StrEnum):
    AMOUNT = "amount"
    CURRENCY = "currency"
    END_DATE = "end-date"
    CATEGORY = "category"
    NOTES = "notes"


@app.callback()
def bills_options(
    directory: Annotated[Path | None, typer.Option("--directory", "-d", help="Exact workspace directory; defaults to CWD.")] = None,
):
    """Select a workspace for Bills without initializing it."""


def _result(operation, action, *args, **kwargs):
    try:
        data = action(resolve_workspace(), *args, **kwargs)
    except (ModuleError, OSError) as exc:
        module_error(str(exc), getattr(exc, "code", "operation_failed"), details=getattr(exc, "details", None))
    if data is None:
        payload = {"status": "cancelled", "operation": operation}
    else:
        payload = {"status": "success", "operation": operation, "data": data}
    typer.echo(json.dumps(payload, ensure_ascii=False))


@app.command("status", cls=JsonCommand)
def bills_status():
    """Check Bills installation, schema and SQLite integrity."""
    _result("status", service.status)


@app.command("skill", cls=JsonCommand)
def bills_skill():
    """Return the selected workspace's editable Bills instructions."""
    _result("skill", lambda root: {"markdown": service.skill(root)})


@app.command("create", cls=JsonCommand)
def bills_create(
    name: str,
    amount: str | None = None,
    currency: str | None = None,
    amount_kind: str = "unknown",
    due_date: str | None = None,
    period_start: str | None = None,
    period_end: str | None = None,
    category: Annotated[str | None, typer.Option("--category", help="Active category UUID.")] = None,
    notes: str | None = None,
):
    """Record one obligation and return its UUID."""
    _result("create", service.create_bill, name, amount=amount, currency=currency, amount_kind=amount_kind,
            due_date=due_date, period_start=period_start, period_end=period_end, category_id=category, notes=notes)


@app.command("get", cls=JsonCommand)
def bills_get(bill_id: str, include_deleted: bool = False):
    """Retrieve a bill by full UUID."""
    _result("get", service.get_bill, bill_id, include_deleted=include_deleted)


@app.command("update", cls=JsonCommand)
def bills_update(
    bill_id: str,
    name: str | None = None,
    amount: str | None = None,
    currency: str | None = None,
    amount_kind: str | None = None,
    due_date: str | None = None,
    period_start: str | None = None,
    period_end: str | None = None,
    category: Annotated[str | None, typer.Option("--category", help="Active category UUID.")] = None,
    notes: str | None = None,
    clear: Annotated[list[ClearField] | None, typer.Option("--clear", help="Clear a named optional field; repeat as needed.")] = None,
):
    """Change only the supplied fields."""
    changes = {"name": name, "amount": amount, "currency": currency, "amount_kind": amount_kind,
               "due_date": due_date, "period_start": period_start, "period_end": period_end,
               "category_id": category, "notes": notes}
    _result("update", service.update_bill, bill_id, **_update_fields(changes, clear))


def _update_fields(changes, clear):
    changes = {field: value for field, value in changes.items() if value is not None}
    for option in dict.fromkeys(clear or ()):
        field = "category_id" if option.value == "category" else option.value.replace("-", "_")
        if field in changes:
            module_error(f"Cannot set and clear {option.value} in the same update.", "invalid_arguments")
        changes[field] = None
    return changes


@app.command("list", cls=JsonCommand)
def bills_list(
    category: Annotated[str | None, typer.Option("--category", help="Category UUID, including retained categories.")] = None,
    due_date: Annotated[str | None, typer.Option(help="Exact due date (YYYY-MM-DD).")] = None,
    due_from: Annotated[str | None, typer.Option(help="Inclusive earliest due date.")] = None,
    due_to: Annotated[str | None, typer.Option(help="Inclusive latest due date.")] = None,
    amount_kind: str | None = None,
    status: Lifecycle = Lifecycle.ACTIVE,
):
    """List bills by due date, with undated bills last."""
    _result("list", service.list_bills, category_id=category, due_date=due_date, due_from=due_from,
            due_to=due_to, amount_kind=amount_kind, status=status)


def _delete(root, record_id, yes, get_record, change_lifecycle, *, record_fields=("id", "name")):
    from cerebro.core.main_router import confirm_operation

    if yes:
        return change_lifecycle(root, record_id, deleted=True)
    record = get_record(root, record_id)
    if record["deleted_at"] is not None:
        return record
    if confirm_operation("Move this record to recoverable Trash? [y/N]", {"y", "Y", "yes", "YES"},
                         require_input=True, nonblocking=True,
                         record={field: record[field] for field in record_fields}):
        return change_lifecycle(root, record_id, deleted=True, expected_updated_at=record["updated_at"])
    return None


@app.command("delete", cls=JsonCommand)
def bills_delete(bill_id: str, yes: Annotated[bool, typer.Option("--yes", "-y")] = False):
    """Move a bill to recoverable Trash after confirmation."""
    def get_bill(root, record_id):
        return service.get_bill(root, record_id, include_deleted=True)

    _result("delete", _delete, bill_id, yes, get_bill, service.change_bill_lifecycle)


@app.command("restore", cls=JsonCommand)
def bills_restore(bill_id: str):
    """Restore a bill with its original UUID."""
    _result("restore", service.change_bill_lifecycle, bill_id, deleted=False)


@payment_commands.command("add", cls=JsonCommand)
def payments_add(
    bill_id: str,
    amount: Annotated[str, typer.Option(help="Positive decimal amount in the bill's currency.")],
    date: Annotated[str, typer.Option(help="Payment date (YYYY-MM-DD).")],
    note: str | None = None,
):
    """Record a payment against an existing bill."""
    _result("add_payment", payments.add_payment, bill_id, amount=amount, payment_date=date, note=note)


@payment_commands.command("list", cls=JsonCommand)
def payments_list(bill_id: str, status: Lifecycle = Lifecycle.ACTIVE):
    """List payments by date, creation timestamp and UUID."""
    _result("list_payments", payments.list_payments, bill_id, status=status)


@payment_commands.command("summary", cls=JsonCommand)
def payments_summary(bill_id: str):
    """Summarize active payments and any confirmed balance."""
    _result("payment_summary", payments.payment_summary, bill_id)


@payment_commands.command("delete", cls=JsonCommand)
def payments_delete(payment_id: str, yes: Annotated[bool, typer.Option("--yes", "-y")] = False):
    """Move a payment to recoverable Trash after confirmation."""
    _result("delete_payment", _delete, payment_id, yes, payments.get_payment, payments.change_payment_lifecycle,
            record_fields=("id", "bill_id", "amount", "currency", "payment_date"))


@payment_commands.command("restore", cls=JsonCommand)
def payments_restore(payment_id: str):
    """Restore a payment with its original UUID."""
    _result("restore_payment", payments.change_payment_lifecycle, payment_id, deleted=False)


@categories.command("create", cls=JsonCommand)
def categories_create(name: str):
    """Create a category with a reserved name."""
    _result("create_category", service.create_category, name)


@categories.command("list", cls=JsonCommand)
def categories_list(status: Lifecycle = Lifecycle.ACTIVE):
    """List categories by name."""
    _result("list_categories", service.list_categories, status=status)


@categories.command("update", cls=JsonCommand)
def categories_update(category_id: str, name: Annotated[str, typer.Option("--name")]):
    """Rename an active category."""
    _result("update_category", service.update_category, category_id, name)


@categories.command("delete", cls=JsonCommand)
def categories_delete(category_id: str, yes: Annotated[bool, typer.Option("--yes", "-y")] = False):
    """Move a category to Trash while retaining bill assignments."""
    _result("delete_category", _delete, category_id, yes, service.get_category, service.change_category_lifecycle)


@categories.command("restore", cls=JsonCommand)
def categories_restore(category_id: str):
    """Restore a category and make it available for assignment."""
    _result("restore_category", service.change_category_lifecycle, category_id, deleted=False)


@templates.command("create", cls=JsonCommand)
def templates_create(
    name: str,
    frequency: Annotated[str, typer.Option(help="Monthly, quarterly or yearly (lowercase).")],
    start_date: Annotated[str, typer.Option(help="First scheduled date (YYYY-MM-DD).")],
    end_date: Annotated[str | None, typer.Option(help="Inclusive final boundary (YYYY-MM-DD).")] = None,
    amount: str | None = None,
    currency: str | None = None,
    amount_kind: Annotated[str, typer.Option(help="Estimated or unknown (lowercase).")] = "unknown",
    category: Annotated[str | None, typer.Option(help="Active category UUID.")] = None,
    notes: str | None = None,
):
    """Create a recurring bill template."""
    _result("create_template", recurring.create_template, name, frequency=frequency, start_date=start_date,
            end_date=end_date, amount=amount, currency=currency, amount_kind=amount_kind, category_id=category, notes=notes)


@templates.command("get", cls=JsonCommand)
def templates_get(template_id: str, include_deleted: bool = False):
    """Retrieve a template and its recorded pause intervals."""
    _result("get_template", recurring.get_template, template_id, include_deleted=include_deleted)


@templates.command("list", cls=JsonCommand)
def templates_list(status: Lifecycle = Lifecycle.ACTIVE):
    """List templates by name and lifecycle status."""
    _result("list_templates", recurring.list_templates, status=status)


@templates.command("update", cls=JsonCommand)
def templates_update(
    template_id: str,
    name: str | None = None,
    frequency: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    amount: str | None = None,
    currency: str | None = None,
    amount_kind: str | None = None,
    category: Annotated[str | None, typer.Option(help="Active category UUID.")] = None,
    notes: str | None = None,
    clear: Annotated[list[TemplateClearField] | None, typer.Option(help="Clear an optional field; repeat as needed.")] = None,
):
    """Update future generation values. Schedule changes require zero instances."""
    changes = {"name": name, "frequency": frequency, "start_date": start_date, "end_date": end_date,
               "amount": amount, "currency": currency, "amount_kind": amount_kind, "category_id": category, "notes": notes}
    _result("update_template", recurring.update_template, template_id, **_update_fields(changes, clear))


@templates.command("pause", cls=JsonCommand)
def templates_pause(template_id: str, effective_date: Annotated[str, typer.Option(help="First paused date (YYYY-MM-DD).")]):
    """Open a pause interval starting on the effective date."""
    _result("pause_template", recurring.change_pause, template_id, effective_date)


@templates.command("resume", cls=JsonCommand)
def templates_resume(template_id: str, effective_date: Annotated[str, typer.Option(help="First unpaused date (YYYY-MM-DD).")]):
    """Close the open pause interval without filling its occurrences."""
    _result("resume_template", recurring.change_pause, template_id, effective_date, resume=True)


@templates.command("delete", cls=JsonCommand)
def templates_delete(template_id: str, yes: Annotated[bool, typer.Option("--yes", "-y")] = False):
    """Move a template to Trash after confirmation and retain its bills."""
    def get_template(root, record_id):
        return recurring.get_template(root, record_id, include_deleted=True)

    _result("delete_template", _delete, template_id, yes, get_template, recurring.change_template_lifecycle)


@templates.command("restore", cls=JsonCommand)
def templates_restore(template_id: str):
    """Restore a template with its original UUID and recurrence history."""
    _result("restore_template", recurring.change_template_lifecycle, template_id, deleted=False)


ThroughDate = Annotated[str, typer.Option(help="Inclusive final date (YYYY-MM-DD).")]
TemplateFilter = Annotated[str | None, typer.Option("--template", help="Restrict to one template UUID.")]


@templates.command("generate", cls=JsonCommand)
def templates_generate(
    through: ThroughDate,
    from_date: Annotated[str | None, typer.Option("--from", help="Inclusive first date; defaults to all template history.")] = None,
    template: TemplateFilter = None,
):
    """Generate missing occurrences, including backfill. Limit 1000 occurrences."""
    _result("generate_recurring", recurring.schedule, through=through, from_date=from_date,
            template_id=template, generate=True)


@templates.command("upcoming", cls=JsonCommand)
def templates_upcoming(
    through: ThroughDate,
    from_date: Annotated[str | None, typer.Option("--from", help="Inclusive first date; defaults to the local calendar date.")] = None,
    template: TemplateFilter = None,
):
    """Preview existing, missing and skipped occurrences without writes. Limit 1000 occurrences."""
    _result("upcoming_recurring", recurring.schedule, through=through, from_date=from_date, template_id=template)
