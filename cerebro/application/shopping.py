"""MCP Shopping operations using the existing transactional domain services."""

from cerebro.modules.shopping import queries, service
from .operations import ArgumentError, Effect, Operation, Parameter
from .references import entity_references


def text(description, limit=256, nullable=False):
    return Parameter("string", description, max_length=limit, nullable=nullable)


KIND = Parameter("string", "Record identity kind; lists and items have separate UUIDs.", choices=("list", "item"))
IDENTITY = {"kind": KIND, "record_id": text("Full Shopping UUIDv4, never a name or Graph reference.")}
NAME = Parameter("string", "Record name.", min_length=1, max_length=200)
COMMON = {"name": NAME, "category": text("Category; null clears it.", 100, True)}
LIST_FIELDS = {**COMMON, "description": text("List description; null clears it.", 16384, True)}
ITEM_FIELDS = {**COMMON, "quantity": text("Positive exact decimal string, up to 6 fractional digits; defaults 1.", 20),
               "unit": text("Unit; null clears it.", 64, True), "note": text("Item note; null clears it.", 16384, True),
               "brand": text("Brand; null clears it.", 200, True),
               "target_price": text("Exact decimal string; requires currency. Null clears it.", 32, True),
               "currency": text("ISO currency; required with a price.", 3, True),
               "url": text("Stored URL only; never fetched. Null clears it.", 2048, True)}
PAGE = {"limit": Parameter("integer", "Page size; defaults 50.", minimum=1, maximum=queries.MAX_LIMIT),
        "offset": Parameter("integer", "Page offset; defaults 0.", minimum=0, maximum=queries.MAX_OFFSET),
        "view": Parameter("string", "Projection; defaults short.", choices=("short", "standard", "full"))}


def _invalid(field, instruction):
    raise ArgumentError(field, instruction)


def _fields(fields, allowed):
    if extra := fields.keys() - allowed.keys():
        _invalid(min(extra), "This field is not supported for the selected kind.")


def _reference(result, kind):
    return entity_references(lambda: result, "shopping", kind)()


def get(root, kind, record_id, include_deleted=False):
    handler = queries.get_list if kind == "list" else queries.get_item
    return _reference(handler(root, record_id, include_deleted=include_deleted), kind)


def search(root, kind, mode="active", list_id=None, **fields):
    if kind == "list":
        _fields(fields, {key: None for key in ("query", "category", "list_type", *PAGE)})
        if list_id is not None or mode == "history":
            _invalid("mode", "List search supports active or trash; list_id is an item filter.")
        result = queries.lists(root, trash=mode == "trash", **fields)
    else:
        if mode == "history" and fields.get("status", "purchased") != "purchased":
            _invalid("status", "Purchase history requires purchased; omit status or set purchased.")
        if mode != "history" and ("first" in fields or "last_date" in fields):
            _invalid("mode", "Date bounds require history mode.")
        # Explicit all-status supports a genuinely unfiltered item listing.
        fields.setdefault("status", "all" if mode == "active" else "purchased" if mode == "history" else "pending")
        result = queries.items(root, mode={"active": "find", "history": "history", "trash": "trash"}[mode],
                               selector=f"id:{list_id}" if list_id is not None else None, **fields)
    return _reference(result, kind)


def create(root, kind, list_id=None, list_type=None, **fields):
    if "name" not in fields:
        _invalid("name", "Required for list and item creation.")
    if kind == "list":
        _fields(fields, LIST_FIELDS)
        if list_id is not None:
            _invalid("list_id", "Forbidden for list creation; omit it.")
        result = service.create_list(root, list_type=list_type or "shopping", **fields)
    else:
        _fields(fields, ITEM_FIELDS)
        if list_id is None:
            _invalid("list_id", "Owning list UUIDv4 is required for item creation.")
        if list_type is not None:
            _invalid("list_type", "Forbidden for item creation; omit it.")
        result = service.add_item(root, f"id:{list_id}", **fields)
    return _reference(result, kind)


def update(root, kind, record_id, **fields):
    _fields(fields, LIST_FIELDS if kind == "list" else ITEM_FIELDS)
    if not fields:
        _invalid("name", "Provide at least one supported field to update.")
    result = (service.update_list(root, f"id:{record_id}", **fields) if kind == "list"
              else service.edit_item(root, record_id, **fields))
    return _reference(result, kind)


def buy(root, list_id, item_id, **fields):
    return _reference(service.buy_item(root, f"id:{list_id}", item_id, **fields), "item")


def lifecycle(root, kind, record_id, action, expected_updated_at=None):
    return _reference(service.change_trash(root, record_id, kind=kind, delete=action == "delete",
                                          expected_updated_at=expected_updated_at), kind)


def register_shopping(registry):
    def add(name, description, effect, handler, parameters, required=()):
        registry.register(Operation(f"cerebro_shopping_{name}", description, "shopping", effect,
                                    handler, parameters, required))
    add("get", "Retrieve a Shopping list or item by its separate UUID; optionally inspect Trash.", Effect.READ,
        get, {**IDENTITY, "include_deleted": Parameter("boolean", "Include Trash; defaults false.")}, ("kind", "record_id"))
    add("search", "Unfiltered bounded listing or literal search. Item history lists purchases; list_id restricts items to one list.",
        Effect.READ, search, {"kind": KIND, "mode": Parameter("string", "Defaults active; history is item-only.", choices=("active", "history", "trash")),
        "list_id": text("Owning list UUIDv4, item-only."), "query": text("Case-insensitive literal name, brand or note text."),
        "category": COMMON["category"], "list_type": Parameter("string", "Owning list type.", choices=("shopping", "wishlist")),
        "status": Parameter("string", "Item status; defaults all for active, purchased for history.", choices=("pending", "purchased", "all")),
        "first": text("Inclusive purchase start date YYYY-MM-DD; history only."),
        "last_date": text("Inclusive purchase end date YYYY-MM-DD; history only."), **PAGE}, ("kind",))
    add("create", "Create a list or add an item. Both require name; item requires list_id. List-only: list_type, description. Item-only: quantity, unit, note, brand, target_price, currency, url.",
        Effect.WRITE, create, {"kind": KIND, "list_id": text("Required owning list UUIDv4 for item; forbidden for list."),
        "list_type": Parameter("string", "List-only immutable type; defaults shopping.", choices=("shopping", "wishlist")),
        **LIST_FIELDS, **ITEM_FIELDS}, ("kind", "name"))
    add("update", "Update a list or pending item. List fields: name/category/description. Item fields: name/category/quantity/unit/note/brand/target_price/currency/url. Omitted fields remain unchanged.",
        Effect.WRITE, update, {**IDENTITY, **LIST_FIELDS, **ITEM_FIELDS}, ("kind", "record_id"))
    add("buy", "Record one pending item's purchase atomically; item must belong to list_id. Inspect history before retrying an uncertain write.",
        Effect.WRITE, buy, {"list_id": text("Owning list UUIDv4."), "item_id": text("Pending item UUIDv4."),
        "price": text("Actual exact decimal price; requires stored or supplied currency.", 32),
        "currency": text("ISO currency; only with price.", 3), "purchased_at": text("ISO timestamp with offset/Z; defaults now.")}, ("list_id", "item_id"))
    add("lifecycle", "Soft-delete or restore a list or pending item, preserving identity and purchase history. Purchased items cannot be trashed independently.",
        Effect.WRITE, lifecycle, {**IDENTITY, "action": Parameter("string", "Lifecycle action.", choices=("delete", "restore")),
        "expected_updated_at": text("Exact updated_at from get; optional concurrency guard.")}, ("kind", "record_id", "action"))
