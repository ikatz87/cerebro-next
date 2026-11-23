# Bills B4B statistics

Engine 0.4.10 and Bills 1.4.0 read existing Bills schema 4. Statistics use a
read-only SQLite snapshot and the normal Bills JSON envelope. The operation is
`statistics`. The same command is available under `cerebro modules bills`.

## CLI

```bash
cerebro bills -d PATH statistics --year 2026
cerebro bills -d PATH statistics --month 2026-05 --group-by day
cerebro bills -d PATH statistics --provider "EPS" --year 2026 --average
cerebro bills -d PATH statistics --from 2026-01-01 --to 2026-06-30 --group-by month
cerebro bills -d PATH statistics --month 2026-05 --basis due-date --currency RSD
```

Select exactly one `--year YYYY`, `--month YYYY-MM`, or inclusive
`--from YYYY-MM-DD --to YYYY-MM-DD` pair. `--basis` defaults to
`payment-date`. Add `--group-by day` or `--group-by month` for a breakdown.

`--provider` accepts a full UUID or an exact normalized current name, using
the same whitespace, Unicode NFC and case folding rules as [B4A](B4A.md).
A UUID-shaped value always means a UUID. Rename-safe queries should use the
UUID. The filter matches the associated bill's provider, including a provider
in Trash. Template changes apply to later instances. Editing an individual
bill's provider changes how its payments are attributed in future queries.
`--category` accepts a category UUID, including a category in Trash. An
unknown provider or category returns its standard Bills lookup error. A
historical query uses each bill's current provider and category associations.
Reassigning a bill can change which historical records match a later query.
`--currency` accepts a supported ISO currency code, case-insensitively.
Currency filtering on obligations excludes bills with unknown currency.

## Payment-date basis

The date range applies to each active payment's recorded date. Multiple
payments against one bill are counted individually. A payment in Trash is
excluded, and an active payment associated with a bill in Trash stays in
the history. Bill due dates do not affect this basis. Payment currency
comes from the payment record.

- `payment_count` counts all qualifying payments. Each currency has its own
  count, `total_paid`, `minimum_payment` and `maximum_payment`.
- `lowest_monthly_expenditure` and `highest_monthly_expenditure` contain
  the period, currency, payment count and total of a month with matching
  payments. Ties select the earliest month. Months without matching
  records have no extremum entry. In a partial-month interval, the
  extrema use only the selected days of each month.
- `--average` adds `average_per_payment` and `average_per_month`.
  The payment average divides each currency total by its payment count.
  The monthly average divides each currency total by all selected calendar
  months when the interval contains whole months, including 12 for a full
  year. A partial-month interval returns null for `average_per_month`.
  An interval without payments has no currency rows or averages.
- `coverage` reports the calendar months touched, whether the interval
  consists of whole months, the monthly average denominator when
  applicable, the rounding rule when requested, and that active payments
  on deleted bills are included. `months_with_payments` in each currency
  row reports how many selected months contain recorded activity. The
  difference from `calendar_months` is the number of months without
  qualifying records. Their contribution to a whole-month average of
  recorded expenditure is zero. Historical completeness is unknown.

## Due-date basis

Use `--basis due-date` for active bill instances with a due date in range.
Generated recurring bills count. Templates, deleted bills, and undated
bills are excluded. Every qualifying bill contributes to `bill_count`
and one of `confirmed_bill_count`, `estimated_bill_count` and
`unknown_bill_count`. `total_due` sums only confirmed face amounts
for the given currency. The balance after payments is a different
metric available through the individual payment summary.

- `total_due` is null for a currency or group with no confirmed bills.
  A confirmed zero amount is represented by a formatted zero. When
  some bills have provisional amounts, a monetary total covers only
  the confirmed subset. Currency-null rows report counts of bills
  whose currency is unknown.
- `coverage.confirmed_amounts_complete` is false when any qualifying
  bill has an estimated or unknown amount, true when all qualifying
  bills are confirmed, and null for an empty result. Historical
  completeness is still unknown.
- `--average` requires `payment-date`. Using it with `due-date`
  returns a structured `invalid_metric` error.

## JSON output and precision

The envelope has `status`, `operation` and `data`. The data contains
`basis`, inclusive `from` and `to`, `filters` (resolved `provider_id`,
`category_id` and `currency`), `group_by`, basis-specific totals and
counts, `coverage`, and `groups`. Unset filters and grouping are null.
`currency_totals` lists only currencies present in matched rows, ordered
by currency code, with an unknown currency first. `groups` contains only
populated periods and is sorted by period and currency in the same
order. Periods are `YYYY-MM-DD` or `YYYY-MM`. Each group has its
currency, the basis-specific counts and `total_paid` or `total_due`.
`groups` is empty without requested grouping. Both arrays are empty for
an empty result and the basis-specific counts are zero.

Money values are decimal strings at the currency's supported precision,
including zero, two, three and four decimal places. Each currency uses
exact integer accumulation. Averages round once to the nearest currency
minor unit, with a tie rounded upward. There is no currency conversion
or combined monetary total. A reported zero is a value of the selected
records at display precision and carries no proof of complete history.
