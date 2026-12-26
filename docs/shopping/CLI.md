# Shopping S1 CLI

Shopping 1.0.0 uses SQLite schema 1 and Graph Protocol 1.0.0. Each workspace
stores authoritative records in `.cerebro/shopping/shopping.sqlite3`.
Select an exact registered directory with `cerebro -d WORKSPACE shopping …` or
`cerebro shopping -d WORKSPACE …`. With neither option, Cerebro uses the exact
current directory. Module help is available before installation.

## Commands

| Command after `cerebro shopping` | Options and result |
| --- | --- |
| `create -n NAME` | Also `--name`, `--type shopping\|wishlist` (default shopping), `--category`, `--description`. Returns one full list. |
| `list` | `--type`, `--category`, paging and views. Each short list row contains only `id` and `name`. |
| `get LIST` | `--category`, `--status pending\|purchased\|all`, paging and views. Returns the list and a page of its items. |
| `find` | `--query`, `--list LIST`, `--category`, `--type`, `--status`, paging and views. Provide at least one search condition. |
| `update LIST` | `--name`/`-n`, `--category`, `--description`, or repeatable `--clear category\|description`. Returns the full list plus `changed`. |
| `add --list LIST -n NAME` | Also `--name`, `--quantity`, `--unit`, `--category`, `--note`, `--brand`, `--target-price`, `--currency`, `--url`. Returns one full new item. |
| `edit ITEM_UUID` | Same mutable item fields as add, excluding list. Repeat `--clear unit\|category\|note\|brand\|target-price\|url` to clear optional fields. Returns the full item plus `changed`. |
| `buy --list LIST --item ITEM_UUID` | `--price`, `--currency`, `--purchased-at`. Records the entire requested quantity and returns the full item plus `changed`. |
| `history` | `--list LIST`, `--query`, `--category`, `--type`, inclusive UTC `--from` and `--to`, paging and views. |
| `remove ITEM_UUID` | Soft-delete a pending item. Runs directly at the local terminal. |
| `delete LIST_UUID` | Type `yes` when the list hides items or purchase history. An empty list runs directly. |
| `restore UUID` | Restore a list. Use `restore UUID --item` to restore an independently removed item. |
| `trash list` | Page through deleted lists. Use `--items` for independently removed items, even under deleted lists. Default view is standard. |
| `skill` | Returns the editable workspace skill as `data.markdown`. |

Writes return the record in `data`. All result pages use the standard
`status`, `operation`, `data` envelope. Page data includes `items`,
`matching_count`, `returned_count`, `limit`, `offset`, `next_offset`, and
`filters`. Get also includes `data.list`. Read success JSON on stdout, and
structured errors with `status=error`, `message`, and `code` on stderr.
Errors exit 1. A negative Trash confirmation returns `status=cancelled`
with exit 0. Missing confirmation returns `confirmation_required`.
Review the question on the input terminal. For authorized non-interactive
Trash commands use `--yes` or `-y`. A pipe cannot supply a personal answer.

## Identity, search and duplicates

Lists and items have immutable UUIDv4 IDs and creation timestamps. A list
has a name, immutable type, optional category and description, last effective
modification time, and optional Trash timestamp. Each item belongs to one
list for its lifetime. It has a name, quantity, optional unit, category,
note, brand, prices, currency and URL, and purchase, creation, modification
and Trash timestamps.

Matching uses Unicode NFC normalization and full Unicode case folding,
with outer whitespace trimmed from single-line inputs. Display spelling
and capitalization remain as entered after trimming. Multiline note and
description content retain their whitespace and line breaks. Names are
unique across active lists of both types. A bare selector can match an
active list by hyphenated UUIDv4 or name. If both matches point to different
lists, `ambiguous_list` includes both identities. Use `id:UUID` or
`name:NAME` to disambiguate. Select any name that itself starts with
`id:` or `name:` via the `name:` prefix.

A pending item is unique within its list by normalized name, brand and unit
together. Missing brand or unit matches another missing value. Quantity,
category, note, URL and price do not participate. The check and write share
a transaction, with a partial SQLite unique index enforcing the rule.
`duplicate_item` returns `existing_item` with UUID, name, quantity, unit
and list identity. `duplicate_list` returns `existing_list` with UUID and
name. Purchased or independently removed items do not block new additions.
Edit replaces the supplied quantity. Edit and restore recheck uniqueness.
Rename and restore keep the UUID. When the name has been reused, list restore
returns `duplicate_list` and leaves the original in Trash. Resolve the
conflict by renaming the currently active list, then retry restore.

Find searches literal, case-folded substrings in name, brand and note.
Categories and list types match exactly after applicable normalization.
Get and find default to pending and accept `--status purchased` or
`--status all`. The status is derived from `purchased_at`. List, get, find
and Trash sort by descending record modification time, then ascending UUID.
List modification time tracks list metadata and lifecycle. Item changes have
their own timestamps. History sorts by descending purchase time, then
ascending UUID. History date bounds are inclusive UTC calendar days.

## Views and field limits

All retrieval pages have a default limit of 20, an allowed limit of 1–100,
and an offset of 0–1,000,000. Follow `next_offset` until it is null.
List and history also support `--last N` for the first N in their designated
order. `--last` conflicts with an explicitly supplied limit or offset.

Short list discovery includes only ID and name. Standard adds type,
category, modification time and pending/purchased counts. Full adds every
list field. Get never embeds products in a list record. Its separate
`items` array is paginated, with list identity in short/standard and all
list fields in full. Short item rows include ID, name, quantity and any
unit. Find adds owning-list identity and includes status for purchased or
mixed results. Short history also includes purchase time and any actual
price and its currency. Standard item views add purchasing requirements
and show purchase time and actual price when relevant. Full item views
return all authoritative fields and derived status. Optional nulls are
omitted from compact item views. Paging limits record count and does not
truncate field content.

Limits in Unicode characters are 200 for name and brand, 100 for category,
64 for unit, 16,384 for note or description, 2,048 for URL, and 256 for query.
Only HTTP and HTTPS URLs are accepted as passive text. Pass multiline
requirements as one quoted argument, or use an argument array in an agent
integration. See `shopping skill` for shell examples.

## Quantity, money and time

Quantity accepts positive plain decimal notation, up to 12 whole and six
fractional digits, default 1. SQLite stores millionths as integers. Whole
quantities serialize as JSON integers and fractions as exact decimal strings.

Prices are optional totals for the entire requested quantity. Bills' v1
currency validation and prices scaled by 10,000 are reused. Amounts are
nonnegative plain decimals, with at most 15 whole digits and the currency's
defined ISO 4217 minor-unit precision. The maximum scaled amount is the
SQLite signed 64-bit integer limit. JSON prices are strings with the currency's
fixed scale. Zero is a known price; unknown price remains null or omitted.
Supply `--currency` when first setting a price. Afterward an existing
currency can be reused. Target and actual price share one currency. Buy
rejects a different currency while a target price is stored. A pending
edit can replace the price and currency together, or clear the target price
before recording a purchase in a different currency. No conversion occurs.

Timestamps are UTC ISO 8601 with microseconds. Buy defaults to the current
time. Use `--purchased-at 2026-11-01T10:30:00+01:00` to record a past time,
including seconds and a UTC offset or Z. A future timestamp is rejected.
Capture time and record creation time are independent. Repeated buy returns
`already_purchased` with the original item, without recording a second purchase.
Ordinary item edit and remove require a pending item. History is derived
directly from purchased item records. Purchase corrections and partial
purchases are outside S1.

## Trash, Graph and installation

A deleted list hides all its items, including purchases, from active reads
and history. Trash preserves all records. Restore the parent to recover the
visible items and history. Independently removed items retain their original
Trash timestamp and require a separate `restore UUID --item` with an active
parent. Restore requests use exact UUIDs and explicit kind selection. No
purge command is available.

Use `shopping:list:UUID` and `shopping:item:UUID` with Graph. Deleting a list
makes each owned item effectively soft-deleted; an independent item tombstone
takes precedence. Purchased items in active lists remain active Graph
entities. Graph relationships are explicit and retained across Trash and
reinstall. List membership remains in Shopping SQLite.

A domain write and its outbox revision commit together. An error with
`code=graph_sync_pending` and `committed=true` includes the resulting UUID.
Verify the record, recover existing Graph storage if missing, and run
`cerebro graph -d WORKSPACE sync`. Repeating a committed create is unnecessary.

Install with `cerebro modules install shopping -d WORKSPACE --yes`.
Uninstall with `printf 'DELETE\n' | cerebro modules uninstall shopping -d WORKSPACE`.
Uninstallation preserves the database, editable skill, purchases, Trash, Graph
identities, relationships and any undelivered synchronization state.
