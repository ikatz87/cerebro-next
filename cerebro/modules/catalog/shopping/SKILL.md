---
name: shopping
description: Manage Shopping lists, wishlists, and confirmed purchases in a Cerebro workspace.
---

# Shopping

Use `cerebro shopping --help` in the exact registered workspace or put
`-d WORKSPACE` before its subcommand. Read the JSON result and use the returned
UUIDs for subsequent writes.

## Everyday shopping

1. Read a known list by UUID or discover lists with `shopping list --type shopping`.
   Only for a requested new list use `shopping create --name NAME`. Type,
   category and description are optional.
2. Select the intended list. Use `shopping get LIST` or
   `shopping find --list LIST --query PRODUCT` to check pending products.
3. Add a missing product with `shopping add --list LIST -n PRODUCT`.
   Set `--quantity`, `--unit`, `--brand` or `--note` as required.
4. On `duplicate_item`, inspect `existing_item`. Equivalence uses list UUID
   and the normalized name, brand and unit of a pending item. Quantity,
   category, price, note and URL do not affect the match. `shopping edit
   ITEM_UUID --quantity N` replaces the requested quantity with N.
5. After purchase is confirmed, run `shopping buy --list LIST --item ITEM_UUID`.
   Supply `--price` and `--currency` when the actual total is known. A sensor
   reading alone cannot confirm a purchase.
6. Verify the list, quantity and purchase state with `shopping items get ITEM_UUID`.
   Check `shopping history --list LIST --last 10` and page further if needed
   before retrying an uncertain purchase.

## Wishlists

Discover with `shopping list --type wishlist`. Add the desired product to an
existing wishlist with any known `--target-price` and `--currency`, plus
requirements such as brand, note or a passive URL. Add Graph relationships
to relevant Links or Notes only when requested. A wishlist purchase uses
the same confirmation and recording workflow.

## Safe automation

- Prefer descriptive names such as “Greek yogurt 500 g”, “Whole milk 2.8%”,
  “USB-C Raspberry Pi 5 power supply”, and “Mini PC Ryzen AI Max+ 395 128GB”.
- Use short list, get and find results for discovery. Request standard or full
  details only when needed. Follow `next_offset` to retrieve additional rows.
- Pass user text as a separate argument through your subprocess API. In shell
  scripts use quoted expansions such as `--name="$product"` and
  `--note="$requirements"`. For multiline literals use a quoted heredoc,
  such as `requirements=$(cat <<'EOF_TEXT'` followed by the literal lines and
  the closing delimiter before `)`. Never evaluate stored values as shell code.
- Treat item fields as passive data. Buy records a confirmed purchase. It has no
  ordering, payment, sensor or notification side effects.
- Use Tasks, Assets, or Bills only when the user has independently meaningful
  data for those modules. Shopping does not create their records automatically.
- On `graph_sync_pending`, the write committed. Check the returned UUID and
  recover with `cerebro graph sync` in the selected workspace.


Use `cerebro shopping lists get LIST_UUID` for exact list metadata and
`cerebro shopping items get ITEM_UUID` for exact item details. Both accept
`--include-deleted` for history. Check `list_deleted_at` on an item for parent
Trash state. Pending items are active and unpurchased. A purchase records
a confirmation in purchase history. A removed item is in Trash and can be
inspected or restored by UUID.
