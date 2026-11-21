---
name: cerebro-bills
description: Manage workspace-local obligations, categories and recurring templates.
---

# Cerebro Bills

Use the exact workspace directory with `cerebro bills -d PATH`. Run
`cerebro bills -d PATH status` to check the installation. In a new workspace,
use `cerebro modules install bills -d PATH --yes` only with explicit authorization.

- `create "Electricity" --amount 8500.00 --currency RSD --amount-kind confirmed --due-date 2026-11-25`
- `get UUID` or `get UUID --include-deleted`
- `update UUID --amount 9340.00` preserves omitted fields.
- `update UUID --amount-kind unknown --clear amount` explicitly clears the amount.
- `list --category UUID --due-from 2026-11-01 --due-to 2026-11-30 --amount-kind confirmed`
- `list --due-date 2026-11-25` selects an exact date.
- `list --status soft_deleted` lists Trash. Use `--status all` for both states.
- `delete UUID --yes` moves the bill to Trash. `restore UUID` restores it.
- `categories create "Utilities"`, `categories list`, and `categories update UUID --name "Household utilities"`
- `categories delete UUID --yes` retains associated bills. `categories restore UUID` reactivates the category.
- `update BILL_UUID --category CATEGORY_UUID` assigns a category. `update BILL_UUID --clear category` removes the assignment.

Use ISO 4217 currency codes and plain decimal input. JSON amounts are decimal
strings or null. A bill with an unknown amount can still have a known currency.
Dates use YYYY-MM-DD. These records describe obligations. Amount kind describes
the certainty of the amount. Payment evidence and payment status are outside Bills B2.

## Recurring templates

Use `cerebro bills -d PATH recurring --help` to discover commands. B1
workspaces need an explicit `cerebro modules install bills -d PATH` upgrade.

- `recurring create "Internet" --frequency monthly --start-date 2027-01-31 --amount 3500.00 --currency RSD --amount-kind estimated`
- `recurring list`, `recurring get UUID`, `recurring update UUID --amount 4000.00`
- `recurring pause UUID --effective-date 2027-04-01`
- `recurring resume UUID --effective-date 2027-06-01`
- `recurring upcoming --from 2027-01-01 --through 2027-12-31` previews without writes.
- `recurring generate --through 2027-12-31` fills missing eligible dates explicitly.
- `recurring delete UUID --yes` puts the template in Trash and retains its bills.
  `recurring restore UUID` restores its schedule and history.

Monthly, quarterly and yearly schedules use the original day or the last valid
day of the target month. Start, optional end and command range dates are
inclusive. Pause starts are inclusive. Resume dates are the first unpaused
day. Generation permanently skips missing occurrences within recorded pauses.
If a template retains a deleted category, restore or change the category to
generate eligible missing bills. Use `get` to inspect pause history.

Generation and preview accept `--from` and `--template UUID` to limit scope.
They consider at most 1,000 matching templates and 1,000 occurrences per call.
If `--from` is omitted, preview starts today and generation covers all history.
Repeated generation preserves existing bills, including those in Trash.
Generated bills have an immutable occurrence date and their own amount fields.
Templates accept estimated or unknown amounts. A user can confirm an individual
bill manually. Changes to template amounts and other copied fields apply to new
bills only. The schedule cannot change once a bill exists. No scheduler,
automatic notification, or background reminder service runs in Bills.
