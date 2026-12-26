# Bills B4A providers and payment metadata

Engine 0.4.9, Bills 1.3.0 and SQLite schema 4 extend the workspace-local
[Bills B3 payment contract](B3.md). The existing bill and recurring template
commands also support providers.

## Providers

All commands follow `cerebro bills [-d PATH]`. The `cerebro modules bills`
alias also supports these commands.

| Command | Behavior |
| --- | --- |
| `providers create NAME [--description TEXT] [--notes TEXT]` | Create a provider and return its UUID. |
| `providers get UUID` | Read the provider, including one in Trash. |
| `providers list [--status active\|soft_deleted\|all]` | List providers by normalized name and UUID. Defaults to active. |
| `providers update UUID [--name NAME] [--description TEXT] [--notes TEXT]` | Update only supplied fields. Use `--clear description` or `--clear notes` to remove optional text. |
| `providers delete UUID [--yes\|-y]` | Move a provider to Trash directly at the local terminal. |
| `providers restore UUID` | Restore the same provider UUID and associations. |

The operation values are `create_provider`, `get_provider`, `list_providers`,
`update_provider`, `delete_provider` and `restore_provider`. List returns
`data.items`. Other operations return the record in `data`, with `id`, `name`,
`description`, `notes`, `created_at`, `updated_at` and `deleted_at`.
Names are trimmed of surrounding Unicode whitespace. The trimmed display name
is preserved. The uniqueness key applies Unicode NFC normalization, case
folding and NFC again. Accents, punctuation and internal whitespace remain
significant. A name stays reserved in Trash. Duplicate names return
`provider_name_conflict`. Names are limited to 200 characters, and optional
description and notes to 10,000 characters each.

Use `--provider UUID` on bill and recurring template creation or update.
Use `--clear provider` on update to remove the link. Bill and recurring list
commands support `--provider UUID`, including when the provider is in Trash.
New assignments require an existing, active provider in the same workspace.
Errors include `invalid_uuid`, `provider_not_found` and `provider_deleted`.
Bills and templates expose `provider_id`, which is null without an assignment.

Deleting a provider keeps existing associations, bills and payments. Generation
copies the current template's provider UUID into each newly created bill.
A template edit affects future generation, including backfilled occurrences.
Existing occurrences keep their bill's provider. Missing occurrences on templates
with a provider in Trash are skipped with `reason: provider_deleted`. Restore,
replace or clear the provider to resume generation for those dates. An explicit
edit to a bill can change its provider. Payments continue to reference their
bill UUID, so a join to Bills uses that bill's current assignment.

## Payment metadata

```bash
cerebro bills -d PATH payments add BILL_UUID --amount 8450.00 --date 2026-11-21 \
  --method bank_transfer --channel mobile_banking --reference TX-123 \
  --note "Paid using my phone."
```

- Methods are `cash`, `bank_transfer`, `card` and `other`.
- Channels are `mobile_banking`, `web_banking`, `bank_branch`, `atm`,
  `point_of_sale` and `other`. Use the existing `--note` to describe an
  unlisted channel.
- `--reference` accepts up to 500 characters after trimming surrounding
  whitespace. The reference, like the note, records the user's evidence.
  Payment metadata does not establish bank confirmation.

All fields are optional. Payment JSON retains the existing `note` and adds
`method`, `channel` and `reference`. Omitted and pre-migration metadata is
null. Metadata is immutable after creation and remains visible in Trash.
Existing amount, balance, currency, delete and restore rules still apply.

B3's duplicate key remains bill, currency, amount, payment date and note.
For records and requests without method, channel or reference, distinct
notes still distinguish separate B3 payments. If either side has one of
the new fields, a retry with the same bill, currency, amount and date is
rejected even if its note differs. This includes payments in Trash. The
duplicate error identifies an exact B3-key match when available, otherwise
the earliest matching record by creation timestamp and UUID. References
are descriptive and do not act as unique payment identifiers.

This conservative rule can also reject genuinely separate same-day
payments with equal amounts when either record includes the new metadata.
There is no metadata edit or override command. Trash preserves the original,
and restoring keeps the same details. The duplicate rules also apply to
replacements, so a metadata-only correction is unavailable.

## Migration

Run `cerebro modules install bills -d PATH` to upgrade an installed workspace.
Ordinary data commands require the upgrade before accessing a schema 3
database. Version 4 adds the provider table and indexes, optional provider
foreign keys and nullable payment metadata in one transaction. Existing
records, migration history and integer monetary values are preserved.
A fresh installation creates schema 4 in its initial transaction. Bills
provider identities and relations are private to Bills SQLite.
