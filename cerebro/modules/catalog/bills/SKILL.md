---
name: cerebro-bills
description: Manage workspace-local obligations, categories, providers, recurring templates and payments.
---

# Cerebro Bills

Use the exact workspace directory with `cerebro bills -d PATH`. In a new workspace,
run `cerebro init` in the intended directory only with explicit authorization. Record confirmed transactions through
`payments add` and verify with `payments summary`.

- Use `get UUID` or locate the obligation with `search --name TEXT`. Distinguish
  provider, period and due date. Creation needs a name. Supply both amount
  and currency for confirmed or estimated amounts. Verify the saved bill by UUID.
- `create --name "Electricity" --amount 8500.00 --currency RSD --amount-kind confirmed --due-date 2026-11-25`
- `get UUID` or `get UUID --include-deleted`
- `update UUID --amount 9340.00` preserves omitted fields.
- `update UUID --amount-kind unknown --clear amount` explicitly clears the amount.
- `list --category UUID --due-from 2026-11-01 --due-to 2026-11-30 --amount-kind confirmed`
- `list --due-date 2026-11-25` selects an exact date.
- `list` shows each bill's amount, active payment total (`total_paid`) and
  `remaining_amount` using the same rules as `payments summary`. The remaining
  amount is null for estimated and unknown bills.
- `list --status soft_deleted` lists Trash. Use `--status all` for both states.
- `delete UUID --yes` moves the bill to Trash. `restore UUID` restores it.
- `categories create "Utilities"`, `categories list`, and `categories update UUID --name "Household utilities"`
- `categories delete UUID --yes` retains associated bills. `categories restore UUID` reactivates the category.
- `update BILL_UUID --category CATEGORY_UUID` assigns a category. `update BILL_UUID --clear category` removes the assignment.

Use ISO 4217 currency codes and plain decimal input. JSON amounts are decimal
strings or null. A bill with an unknown amount can still have a known currency.
Dates use YYYY-MM-DD. These records describe obligations. Amount kind describes
the certainty of the bill amount. Payment status is derived from recorded payments.

## Recurring templates

Use `cerebro bills -d PATH recurring --help` to discover commands. Older Bills
workspaces with an incompatible schema require owner-authorized migration.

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

## Providers

- `providers create "EPS"`, `providers list`, `providers get UUID` and `providers update UUID --name "EPS Srbija"`
- Assign an active provider with `--provider UUID` when creating or updating bills or templates.
  Use `--clear provider` on update and `--provider UUID` on list to filter results.
- `providers delete UUID --yes` retains links. `providers restore UUID` reactivates the provider.

Generated bills copy the template's provider. Editing a template leaves
existing bills unchanged. Generation skips missing occurrences while the
template's provider is in Trash. Restore, replace or clear that provider to resume.

## Payments

- `payments add BILL_UUID --amount 2500.00 --date 2027-01-10 --method bank_transfer --channel mobile_banking --reference TX-123 --idempotency-key receipt:TX-123`
- `payments list BILL_UUID` lists active payments by date. Use `--status all` to include Trash.
- `payments summary BILL_UUID` shows active totals and the confirmed balance and status when available.
- `payments delete PAYMENT_UUID --yes` puts the payment in Trash and excludes it from totals.
- `payments restore PAYMENT_UUID` restores the original payment if its currency and amount still fit the bill.

Check the selected bill and its payments before adding a transaction. Supply
the bill UUID, actual amount and date. Stop if the currency is unknown or differs.
Match the returned payment UUID and every supplied field in `payments list BILL_UUID`,
then check `payments summary BILL_UUID`. A total alone cannot identify a payment.
For estimated or unknown bills
with a known currency, record actual payments and leave the balance and status
undetermined until the amount is confirmed. Save an idempotency key and the
exact payment arguments before recording evidence. Reconcile uncertain state
before any retry with both. A replay of an active payment returns its UUID and `replayed: true`.
A deleted payment returns `payment_inactive` with its original UUID. A changed
request using the same key returns `idempotency_conflict`. Use new keys only
for distinct payments. Keys are case-sensitive, workspace-local and permanent.
Unkeyed calls retain legacy duplicate protection, including records in Trash.
Method, channel and reference are optional and immutable after creation.

`cerebro bills -d PATH status` verifies SQLite and financial integrity without
writes. Inspect `issues` and `verification_complete` when it reports an error.
