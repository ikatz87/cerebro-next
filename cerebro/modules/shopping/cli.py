"""Public Shopping commands and exact workspace selection."""

from enum import StrEnum
from functools import partial
from pathlib import Path
from typing import Annotated

import typer

from cerebro.core.cli_decisions import FLAG_HELP
from cerebro.core.cli_common import JsonCommand, JsonGroup, confirmed_trash, module_result
from cerebro.module_sdk import ModuleError

from . import queries, service, storage

app = typer.Typer(cls=JsonGroup, help="Manage shopping lists, wishlists, and purchase history.")
trash = typer.Typer(cls=JsonGroup, help="Inspect recoverable Shopping records.")
app.add_typer(trash, name="trash")
lists_app = typer.Typer(cls=JsonGroup, help="Read exact Shopping list records.")
items_app = typer.Typer(cls=JsonGroup, help="Read exact Shopping item records.")
app.add_typer(lists_app, name="lists")
app.add_typer(items_app, name="items")


class View(StrEnum):
    SHORT = "short"
    STANDARD = "standard"
    FULL = "full"


class ListType(StrEnum):
    SHOPPING = "shopping"
    WISHLIST = "wishlist"


class Status(StrEnum):
    PENDING = "pending"
    PURCHASED = "purchased"
    ALL = "all"


class ListClear(StrEnum):
    CATEGORY = "category"
    DESCRIPTION = "description"


class ItemClear(StrEnum):
    UNIT = "unit"
    CATEGORY = "category"
    NOTE = "note"
    BRAND = "brand"
    TARGET_PRICE = "target-price"
    URL = "url"


Limit = Annotated[int | None, typer.Option(min=1, max=queries.MAX_LIMIT, help="Maximum records (default 20).")]
Offset = Annotated[int | None, typer.Option(min=0, max=queries.MAX_OFFSET, help="Matching records to skip.")]
Last = Annotated[int | None, typer.Option(min=1, max=queries.MAX_LIMIT, help="Latest N instead of a page.")]
ViewOption = Annotated[View, typer.Option(help="Record detail to return.")]
Selector = Annotated[str, typer.Argument(help="Active list UUID or name. Use id:UUID or name:NAME to disambiguate.")]
ItemID = Annotated[str, typer.Argument(help="Exact Shopping item UUID.")]
Category = Annotated[str | None, typer.Option(help="User-defined category.")]
Query = Annotated[str | None, typer.Option(help="Literal Unicode substring in product names, brands or notes.")]
ListFilter = Annotated[str | None, typer.Option("--list", help="Restrict to an active list UUID or name.")]
TypeFilter = Annotated[ListType | None, typer.Option("--type", help="Restrict to shopping lists or wishlists.")]
Yes = Annotated[bool, typer.Option("--yes", "-y", help=FLAG_HELP)]


def _update(root, action, identifier, clear, fields):
    changes = {key: value for key, value in fields.items() if value is not None}
    for field in clear or ():
        key = field.value.replace("-", "_")
        if key in changes and changes[key] is not None:
            raise ModuleError(f"Cannot set and clear {field.value} in one update.", "invalid_arguments")
        changes[key] = None
    return action(root, identifier, **changes)


@app.callback()
def options(
    directory: Annotated[Path | None, typer.Option("--directory", "-d", help="Exact workspace; defaults to CWD.")] = None,
):
    """Select a workspace for Shopping."""


@app.command("create", cls=JsonCommand)
def create(
    name: Annotated[str, typer.Option("--name", "-n")],
    list_type: Annotated[ListType, typer.Option("--type")] = ListType.SHOPPING,
    category: Category = None,
    description: Annotated[str | None, typer.Option()] = None,
):
    """Create one shopping list or wishlist."""
    module_result("create", service.create_list, name=name, list_type=list_type, category=category,
                  description=description)


@app.command("list", cls=JsonCommand)
def list_command(category: Category = None, list_type: TypeFilter = None, limit: Limit = None,
                 offset: Offset = None, last: Last = None, view: ViewOption = View.SHORT):
    """Discover active lists in most recently updated order."""
    module_result("list", queries.lists, category=category, list_type=list_type, limit=limit, offset=offset,
                  last=last, view=view)


@app.command("get", cls=JsonCommand)
def get(selector: Selector, category: Category = None, status: Status = Status.PENDING,
        limit: Limit = None, offset: Offset = None, view: ViewOption = View.SHORT):
    """Read a bounded page of products from one active list."""
    module_result("get", queries.items, mode="get", selector=selector, category=category, status=status,
                  limit=limit, offset=offset, view=view)


@app.command("search", cls=JsonCommand, help="Search records using the same filters as find.")
@app.command("find", cls=JsonCommand)
def find(query: Query = None, selector: ListFilter = None, category: Category = None, list_type: TypeFilter = None,
         status: Status | None = None, limit: Limit = None, offset: Offset = None, view: ViewOption = View.SHORT):
    """Find products by literal text, filters, or both (default status: pending)."""
    module_result("find", queries.items, mode="find", query=query, selector=selector, category=category,
                  list_type=list_type, status=status, limit=limit, offset=offset, view=view)


@app.command("update", cls=JsonCommand)
def update(selector: Selector, name: Annotated[str | None, typer.Option("--name", "-n")] = None,
           category: Category = None, description: Annotated[str | None, typer.Option()] = None,
           clear: Annotated[list[ListClear] | None, typer.Option(help="Clear an optional field. Repeat as needed.")] = None):
    """Change supplied list metadata while preserving its type and identity."""
    fields = {"name": name, "category": category, "description": description}
    module_result("update", _update, service.update_list, selector, clear, fields)


@app.command("add", cls=JsonCommand)
def add(
    selector: Annotated[str, typer.Option("--list", help="Active list UUID or name.")],
    name: Annotated[str, typer.Option("--name", "-n")],
    quantity: str = "1",
    unit: str | None = None,
    category: Category = None,
    note: str | None = None,
    brand: str | None = None,
    target_price: str | None = None,
    currency: str | None = None,
    url: str | None = None,
):
    """Add one pending product. Duplicate matching uses the list and normalized name, brand and unit."""
    module_result("add", service.add_item, selector, name=name, quantity=quantity, unit=unit, category=category,
                  note=note, brand=brand, target_price=target_price, currency=currency, url=url)


@app.command("edit", cls=JsonCommand)
def edit(
    item_id: ItemID,
    name: Annotated[str | None, typer.Option("--name", "-n")] = None,
    quantity: str | None = None,
    unit: str | None = None,
    category: Category = None,
    note: str | None = None,
    brand: str | None = None,
    target_price: str | None = None,
    currency: str | None = None,
    url: str | None = None,
    clear: Annotated[list[ItemClear] | None, typer.Option(help="Clear an optional field. Repeat as needed.")] = None,
):
    """Replace supplied pending item fields, including the requested quantity."""
    fields = {"name": name, "quantity": quantity, "unit": unit, "category": category, "note": note, "brand": brand,
              "target_price": target_price, "currency": currency, "url": url}
    module_result("edit", _update, service.edit_item, item_id, clear, fields)


@app.command("buy", cls=JsonCommand)
def buy(
    selector: Annotated[str, typer.Option("--list", help="Owning list UUID or name.")],
    item_id: Annotated[str, typer.Option("--item", help="Exact item UUID.")],
    price: str | None = None,
    currency: str | None = None,
    purchased_at: Annotated[str | None, typer.Option(help="Historical ISO 8601 timestamp with timezone.")] = None,
):
    """Record a confirmed purchase of the full requested quantity."""
    module_result("buy", service.buy_item, selector, item_id, price=price, currency=currency, purchased_at=purchased_at)


@app.command("history", cls=JsonCommand)
def history(
    selector: ListFilter = None, query: Query = None, category: Category = None, list_type: TypeFilter = None,
    first: Annotated[str | None, typer.Option("--from", help="First UTC purchase day, inclusive (YYYY-MM-DD).")] = None,
    last_date: Annotated[str | None, typer.Option("--to", help="Last UTC purchase day, inclusive (YYYY-MM-DD).")] = None,
    limit: Limit = None, offset: Offset = None, last: Last = None, view: ViewOption = View.SHORT,
):
    """Page through recorded purchases of active lists in purchase-time order."""
    module_result("history", queries.items, mode="history", selector=selector, query=query, category=category,
                  list_type=list_type, first=first, last_date=last_date, limit=limit, offset=offset, last=last, view=view)


def _move_to_trash(operation, kind, identifier, yes):
    preview = partial(service.trash_preview, kind=kind)
    delete_record = partial(service.change_trash, kind=kind, delete=True)

    def dependents(root, record):
        page = queries.items(root, mode="find", selector="id:" + record["id"], status="all", limit=1)
        count = page["matching_count"]
        if count:
            return (f"Move Shopping list {record['id']} to Trash. Its {count} items, including purchases, "
                    "will be hidden from active lists and history until restore.")

    module_result(operation, confirmed_trash, identifier, yes, preview, delete_record,
                  dependents=dependents if kind == "list" else None)


@app.command("remove", cls=JsonCommand)
def remove(item_id: ItemID, yes: Yes = False):
    """Move a pending item to recoverable Trash."""
    _move_to_trash("remove", "item", item_id, yes)


@app.command("delete", cls=JsonCommand)
def delete(list_id: Annotated[str, typer.Argument(help="Exact Shopping list UUID.")], yes: Yes = False):
    """Move a list to recoverable Trash."""
    _move_to_trash("delete", "list", list_id, yes)


@app.command("restore", cls=JsonCommand)
def restore(
    identifier: Annotated[str, typer.Argument(help="Exact UUID of the record to restore.")],
    item: Annotated[bool, typer.Option("--item", help="Restore an independently removed item instead of a list.")] = False,
):
    """Restore a trashed list or an explicitly selected pending item."""
    module_result("restore", service.change_trash, identifier, kind="item" if item else "list", delete=False)


@trash.command("list", cls=JsonCommand)
def list_trash(
    items: Annotated[bool, typer.Option("--items", help="Show independently removed items instead of deleted lists.")] = False,
    limit: Limit = None, offset: Offset = None, view: ViewOption = View.STANDARD,
):
    """Page through deleted lists or independently removed items."""
    if items:
        module_result("list", queries.items, mode="trash", limit=limit, offset=offset, view=view)
    else:
        module_result("list", queries.lists, trash=True, limit=limit, offset=offset, view=view)


@app.command("skill", cls=JsonCommand)
def skill():
    """Read the Shopping skill for the selected workspace."""
    module_result("skill", lambda root: {"markdown": storage.read_skill(root)})


@lists_app.command("get", cls=JsonCommand)
def get_list(list_id: Annotated[str, typer.Argument(help="Exact Shopping list UUID.")], include_deleted: bool = False):
    """Read list metadata by UUID."""
    module_result("get", queries.get_list, list_id, include_deleted=include_deleted)


@items_app.command("get", cls=JsonCommand)
def get_item(item_id: ItemID, include_deleted: bool = False):
    """Read a pending, purchased or retained Shopping item by UUID."""
    module_result("get", queries.get_item, item_id, include_deleted=include_deleted)
