"""Public Bills CLI with structured responses and exact workspace selection."""

from enum import StrEnum
import json
from pathlib import Path
from typing import Annotated

from click.core import ParameterSource
import typer

from cerebro.core.cli_common import JsonCommand, JsonGroup, module_error, resolve_workspace, select_name, select_query
from cerebro.module_sdk import ModuleError

from . import comparison, payments, providers, recurring, service, statistics
from .migrations import PAYMENT_CHANNELS_V4, PAYMENT_METHODS_V4


app = typer.Typer(cls=JsonGroup, help="Manage bills, providers, recurring templates, payments and statistics.")
categories = typer.Typer(cls=JsonGroup, help="Manage flat categories for bills.")
app.add_typer(categories, name="categories")
templates = typer.Typer(cls=JsonGroup, help="Manage recurring templates and generate bills explicitly.")
app.add_typer(templates, name="recurring")
payment_commands = typer.Typer(cls=JsonGroup, help="Record payments and inspect payment history.")
app.add_typer(payment_commands, name="payments")
provider_commands = typer.Typer(cls=JsonGroup, help="Manage workspace-local bill providers.")
app.add_typer(provider_commands, name="providers")
statistics_commands = typer.Typer(cls=JsonGroup, help="Read payment or obligation statistics, or compare two intervals.")
app.add_typer(statistics_commands, name="statistics")

ActiveProvider = Annotated[str | None, typer.Option("--provider", help="Active provider UUID.")]
ProviderFilter = Annotated[str | None, typer.Option("--provider", help="Provider UUID, including retained providers.")]


class ClearField(StrEnum):
    AMOUNT = "amount"
    CURRENCY = "currency"
    DUE_DATE = "due-date"
    PERIOD_START = "period-start"
    PERIOD_END = "period-end"
    CATEGORY = "category"
    NOTES = "notes"
    PROVIDER = "provider"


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
    PROVIDER = "provider"


class ProviderClearField(StrEnum):
    DESCRIPTION = "description"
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
        details = getattr(exc, "details", None)
        if operation == "status" and details is None:
            details = {"integrity": "incomplete", "verification_complete": False, "issues": []}
        module_error(str(exc), getattr(exc, "code", "operation_failed"), details=details)
    if data is None:
        payload = {"status": "cancelled", "operation": operation}
    else:
        payload = {"status": "success", "operation": operation, "data": data}
    typer.echo(json.dumps(payload, ensure_ascii=False))


@app.command("status", cls=JsonCommand)
def bills_status():
    """Verify Bills schema, SQLite structure and financial invariants without writes."""
    _result("status", service.status)


@statistics_commands.callback(invoke_without_command=True)
def bills_statistics(
    context: typer.Context,
    year: Annotated[str | None, typer.Option(help="One calendar year (YYYY).")] = None,
    month: Annotated[str | None, typer.Option(help="One calendar month (YYYY-MM).")] = None,
    start: Annotated[str | None, typer.Option("--from", help="Inclusive start date; pair with --to.")] = None,
    end: Annotated[str | None, typer.Option("--to", help="Inclusive end date; pair with --from.")] = None,
    basis: Annotated[statistics.Basis, typer.Option(help="Select recorded payments or active bills due.")] = (
        statistics.Basis.PAYMENT_DATE
    ),
    provider: Annotated[str | None, typer.Option(help="Provider UUID or exact normalized name, including Trash.")] = None,
    category: Annotated[str | None, typer.Option(help="Category UUID, including Trash.")] = None,
    currency: Annotated[str | None, typer.Option(help="Restrict to one ISO 4217 currency.")] = None,
    group_by: Annotated[statistics.GroupBy | None, typer.Option(help="Group recorded rows by date or month.")] = None,
    average: Annotated[bool, typer.Option(help="Include payment averages; monthly averages require whole months.")] = False,
):
    """Read exact, currency-separated payment or obligation statistics for one interval."""
    if context.invoked_subcommand is not None:
        if any(context.get_parameter_source(name) == ParameterSource.COMMANDLINE for name in context.params):
            module_error("Place comparison options after the compare command.", "invalid_arguments")
        return
    _result("statistics", statistics.query, year=year, month=month, start=start, end=end, basis=basis,
            provider=provider, category=category, currency=currency, group_by=group_by, average=average)


@statistics_commands.command("compare", cls=JsonCommand)
def compare_statistics(
    year: Annotated[str | None, typer.Option(help="Baseline calendar year (YYYY).")] = None,
    month: Annotated[str | None, typer.Option(help="Baseline calendar month (YYYY-MM).")] = None,
    start: Annotated[str | None, typer.Option("--from", help="Inclusive baseline start date.")] = None,
    end: Annotated[str | None, typer.Option("--to", help="Inclusive baseline end date.")] = None,
    with_year: Annotated[str | None, typer.Option(help="Comparison calendar year (YYYY).")] = None,
    with_month: Annotated[str | None, typer.Option(help="Comparison calendar month (YYYY-MM).")] = None,
    with_start: Annotated[str | None, typer.Option("--with-from", help="Inclusive comparison start date.")] = None,
    with_end: Annotated[str | None, typer.Option("--with-to", help="Inclusive comparison end date.")] = None,
    basis: Annotated[statistics.Basis, typer.Option(help="Date basis for both intervals.")] = statistics.Basis.PAYMENT_DATE,
    provider: Annotated[str | None, typer.Option(help="Provider UUID or exact normalized name, including Trash.")] = None,
    category: Annotated[str | None, typer.Option(help="Category UUID, including Trash.")] = None,
    currency: Annotated[str | None, typer.Option(help="Restrict both intervals to one ISO 4217 currency.")] = None,
):
    """Compare records from a baseline interval to a second interval."""
    _result("statistics_compare", comparison.query, year=year, month=month, start=start, end=end,
            with_year=with_year, with_month=with_month, with_start=with_start, with_end=with_end,
            basis=basis, provider=provider, category=category, currency=currency)


@app.command("skill", cls=JsonCommand)
def bills_skill():
    """Return the selected workspace's editable Bills instructions."""
    _result("skill", lambda root: {"markdown": service.skill(root)})


@app.command("create", cls=JsonCommand)
def bills_create(
    name: Annotated[str | None, typer.Argument(help="Legacy positional name.")] = None,
    amount: Annotated[str | None, typer.Option(help="Decimal amount. Omit for unknown amounts.")] = None,
    currency: Annotated[str | None, typer.Option(help="ISO 4217 currency code, such as RSD or EUR.")] = None,
    amount_kind: Annotated[str, typer.Option(help="confirmed or estimated requires amount and currency. unknown omits amount.")] = "unknown",
    due_date: Annotated[str | None, typer.Option(help="Due date (YYYY-MM-DD).")] = None,
    period_start: str | None = None,
    period_end: str | None = None,
    category: Annotated[str | None, typer.Option("--category", help="Active category UUID.")] = None,
    notes: str | None = None,
    provider: ActiveProvider = None,
    named: Annotated[str | None, typer.Option("--name", help="Display name.")] = None,
):
    """Record one obligation and return its UUID."""
    name = select_name(name, named)
    _result("create", service.create_bill, name, amount=amount, currency=currency, amount_kind=amount_kind,
            due_date=due_date, period_start=period_start, period_end=period_end, category_id=category, notes=notes,
            provider_id=provider)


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
    provider: ActiveProvider = None,
    clear: Annotated[list[ClearField] | None, typer.Option("--clear", help="Clear a named optional field; repeat as needed.")] = None,
):
    """Change only the supplied fields."""
    changes = {"name": name, "amount": amount, "currency": currency, "amount_kind": amount_kind,
               "due_date": due_date, "period_start": period_start, "period_end": period_end,
               "category_id": category, "notes": notes, "provider_id": provider}
    _result("update", service.update_bill, bill_id, **_update_fields(changes, clear))


def _update_fields(changes, clear):
    changes = {field: value for field, value in changes.items() if value is not None}
    for option in dict.fromkeys(clear or ()):
        field = option.value.replace("-", "_")
        if field in ("category", "provider"):
            field += "_id"
        if field in changes:
            module_error(f"Cannot set and clear {option.value} in the same update.", "invalid_arguments")
        changes[field] = None
    return changes


@app.command("search", cls=JsonCommand, help="Search bills using name and other filters.")
@app.command("list", cls=JsonCommand)
def bills_list(
    category: Annotated[str | None, typer.Option("--category", help="Category UUID, including retained categories.")] = None,
    provider: ProviderFilter = None,
    due_date: Annotated[str | None, typer.Option(help="Exact due date (YYYY-MM-DD).")] = None,
    due_from: Annotated[str | None, typer.Option(help="Inclusive earliest due date.")] = None,
    due_to: Annotated[str | None, typer.Option(help="Inclusive latest due date.")] = None,
    amount_kind: str | None = None,
    status: Lifecycle = Lifecycle.ACTIVE,
    name: Annotated[str | None, typer.Option(help="Case-insensitive bill name substring.")] = None,
    query: Annotated[str | None, typer.Option(help="Search text for the record name.")] = None,
):
    """List bills with active payment totals and confirmed balances, with undated bills last."""
    name = select_query(query, name, "--name")
    _result("list", service.list_bills, category_id=category, provider_id=provider, due_date=due_date, due_from=due_from,
            due_to=due_to, amount_kind=amount_kind, status=status, name=name, include_balances=True)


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
    bill_id: Annotated[str, typer.Argument(help="Full UUID of the bill.")],
    amount: Annotated[str, typer.Option(help="Positive decimal amount in the bill's currency.")],
    date: Annotated[str, typer.Option(help="Payment date (YYYY-MM-DD).")],
    note: str | None = None,
    method: Annotated[str | None, typer.Option(help="Payment method: " + ", ".join(PAYMENT_METHODS_V4) + ".")] = None,
    channel: Annotated[str | None, typer.Option(help="Payment channel: " + ", ".join(PAYMENT_CHANNELS_V4) + ".")] = None,
    reference: Annotated[str | None, typer.Option(help="Optional transaction reference.")] = None,
    idempotency_key: Annotated[str | None, typer.Option(help="Reuse the same key and payment details when retrying. Use a new key for each new payment.")] = None,
):
    """Record a payment against an existing bill."""
    _result("add_payment", payments.add_payment, bill_id, amount=amount, payment_date=date, note=note,
            method=method, channel=channel, reference=reference, idempotency_key=idempotency_key)


@payment_commands.command("list", cls=JsonCommand)
def payments_list(bill_id: str, status: Lifecycle = Lifecycle.ACTIVE):
    """List payments by date, creation timestamp and UUID."""
    _result("list_payments", payments.list_payments, bill_id, status=status)


@payment_commands.command("summary", cls=JsonCommand)
def payments_summary(bill_id: str):
    """Summarize active payments. Estimated and unknown bills return null for remaining_amount."""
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


@provider_commands.command("create", cls=JsonCommand)
def providers_create(name: str, description: str | None = None, notes: str | None = None):
    """Create a provider with a workspace-unique name."""
    _result("create_provider", providers.create_provider, name, description=description, notes=notes)


@provider_commands.command("get", cls=JsonCommand)
def providers_get(provider_id: str):
    """Retrieve a provider, including one in Trash."""
    _result("get_provider", providers.get_provider, provider_id)


@provider_commands.command("list", cls=JsonCommand)
def providers_list(status: Lifecycle = Lifecycle.ACTIVE):
    """List providers by normalized name and UUID."""
    _result("list_providers", providers.list_providers, status=status)


@provider_commands.command("update", cls=JsonCommand)
def providers_update(
    provider_id: str, name: str | None = None, description: str | None = None, notes: str | None = None,
    clear: Annotated[list[ProviderClearField] | None, typer.Option(help="Clear an optional field; repeat as needed.")] = None,
):
    """Change only the supplied provider fields."""
    changes = _update_fields({"name": name, "description": description, "notes": notes}, clear)
    _result("update_provider", providers.update_provider, provider_id, **changes)


@provider_commands.command("delete", cls=JsonCommand)
def providers_delete(provider_id: str, yes: Annotated[bool, typer.Option("--yes", "-y")] = False):
    """Move a provider to Trash after confirmation and retain its associations."""
    _result("delete_provider", _delete, provider_id, yes, providers.get_provider, providers.change_provider_lifecycle)


@provider_commands.command("restore", cls=JsonCommand)
def providers_restore(provider_id: str):
    """Restore a provider with its original UUID."""
    _result("restore_provider", providers.change_provider_lifecycle, provider_id, deleted=False)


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
    provider: ActiveProvider = None,
):
    """Create a recurring bill template."""
    _result("create_template", recurring.create_template, name, frequency=frequency, start_date=start_date,
            end_date=end_date, amount=amount, currency=currency, amount_kind=amount_kind, category_id=category, notes=notes,
            provider_id=provider)


@templates.command("get", cls=JsonCommand)
def templates_get(template_id: str, include_deleted: bool = False):
    """Retrieve a template and its recorded pause intervals."""
    _result("get_template", recurring.get_template, template_id, include_deleted=include_deleted)


@templates.command("list", cls=JsonCommand)
def templates_list(status: Lifecycle = Lifecycle.ACTIVE, provider: ProviderFilter = None):
    """List templates by name and lifecycle status."""
    _result("list_templates", recurring.list_templates, status=status, provider_id=provider)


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
    provider: ActiveProvider = None,
    clear: Annotated[list[TemplateClearField] | None, typer.Option(help="Clear an optional field; repeat as needed.")] = None,
):
    """Update future generation values. Schedule changes require zero instances."""
    changes = {"name": name, "frequency": frequency, "start_date": start_date, "end_date": end_date,
               "amount": amount, "currency": currency, "amount_kind": amount_kind, "category_id": category, "notes": notes,
               "provider_id": provider}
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
