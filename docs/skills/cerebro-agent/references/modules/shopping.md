# Shopping

Own planned purchases, lists, pending items and purchase history. Owned physical
inventory belongs to Assets; purchase does not automatically create an Asset.
`cerebro_shopping_search` requires `kind: "list"` or `"item"`; omit query to
browse. For purchases use item `mode: "history"`; optional `first`/`last_date`
filter purchase dates. `list_id` restricts items to the owning list.

Exact get takes `kind`, `record_id`; list and item UUIDs are distinct. Create
requires `kind`, `name`; item additionally needs `list_id`. List-only fields
include `list_type`/description; item fields include quantity/unit/note/price.
Money and quantity use exact decimal strings; prices require known currency.

`cerebro_shopping_buy` takes owning `list_id`, pending `item_id`, optional actual
price/currency/time and records the purchase atomically. Target price is not
actual price. After an uncertain response inspect item/history before recovery;
do not repeat blindly. Update applies only to pending items. Purchased items
cannot be individually trashed; lifecycle preserves purchase history.

Read only this module's live MCP schemas as needed. For deeper domain semantics,
maintainers can consult the existing [packaged module skill](../../../../../cerebro/modules/catalog/shopping/SKILL.md); its CLI commands do not grant MCP authorization.
