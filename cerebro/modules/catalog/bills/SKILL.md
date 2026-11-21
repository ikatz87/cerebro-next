---
name: cerebro-bills
description: Manage workspace-local financial obligations and categories.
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
the certainty of the amount. Payment evidence and payment status are outside B1.
