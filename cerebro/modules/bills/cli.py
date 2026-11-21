"""Public Bills CLI with structured responses and exact workspace selection."""

from enum import StrEnum
import json
from pathlib import Path
from typing import Annotated

import typer

from cerebro.core.cli_common import JsonCommand, JsonGroup, module_error, resolve_workspace
from cerebro.module_sdk import ModuleError

from . import service


app = typer.Typer(cls=JsonGroup, help="Manage workspace-local bills and categories.")
categories = typer.Typer(cls=JsonGroup, help="Manage flat categories for bills.")
app.add_typer(categories, name="categories")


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
    changes = {field: value for field, value in changes.items() if value is not None}
    for option in dict.fromkeys(clear or ()):
        field = "category_id" if option == ClearField.CATEGORY else option.value.replace("-", "_")
        if field in changes:
            module_error(f"Cannot set and clear {option.value} in the same update.", "invalid_arguments")
        changes[field] = None
    _result("update", service.update_bill, bill_id, **changes)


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


def _delete(root, record_id, yes, get_record, change_lifecycle):
    from cerebro.core.main_router import confirm_operation

    if yes:
        return change_lifecycle(root, record_id, deleted=True)
    record = get_record(root, record_id)
    if record["deleted_at"] is not None:
        return record
    if confirm_operation("Move this record to recoverable Trash? [y/N]", {"y", "Y", "yes", "YES"},
                         require_input=True, nonblocking=True,
                         record={field: record[field] for field in ("id", "name")}):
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
