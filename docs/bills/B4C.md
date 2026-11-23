# Bills B4C comparative analytics

Engine 0.4.11 and Bills 1.5.0 compare two inclusive intervals using the
[B4B statistics engine](B4B.md). Both reads use one read-only SQLite
snapshot. Existing statistics commands retain their syntax and output.
Bills SQLite schema remains 4.

## CLI

```bash
cerebro bills -d PATH statistics compare --year 2025 --with-year 2026
cerebro bills -d PATH statistics compare --month 2025-05 --with-month 2026-05
cerebro bills -d PATH statistics compare --month 2026-01 --with-month 2026-02
cerebro bills -d PATH statistics compare --provider EPS --year 2025 --with-year 2026
cerebro bills -d PATH statistics compare --basis due-date --year 2025 --with-year 2026
cerebro bills -d PATH statistics compare --from 2025-01-01 --to 2025-06-30 --with-from 2026-01-01 --with-to 2026-06-30
```

Select one form for each interval. The forms can differ and the intervals
can overlap. Baseline options are `--year YYYY`, `--month YYYY-MM` or the
`--from YYYY-MM-DD --to YYYY-MM-DD` pair. The comparison forms use the
same options with the `--with-` prefix. Options follow `statistics compare`.
The command is also available under `cerebro modules bills`.

One set of filters applies to both periods. The default basis is
`payment-date`; `due-date` selects active bills due. `--provider` accepts
a provider UUID or exact normalized current name. A UUID continues to
work after a rename. Generated bills retain their own provider assignment.
`--category` accepts a category UUID and `--currency` accepts a supported
ISO currency code. See B4B for lookup and deletion rules.

## Output

The standard envelope uses `operation: "statistics_compare"`. The `data`
object contains the shared `basis` and resolved `filters`, plus:

- `baseline` and `comparison` contain inclusive dates (`from`, `to`),
  elapsed `duration_days` inclusive of both boundaries, `calendar_months`
  touched, `whole_month_interval`, matching record counts and B4B `coverage`.
- `comparability` reports `equal_duration_days` and `like_for_like_duration`,
  which require the same number of days. `matching_whole_calendar_month_counts`
  also identifies calendar-aligned intervals such as leap and non-leap
  Februaries. Totals and changes are always for the selected records as
  recorded, including when elapsed durations differ. `monthly_average_supported`
  requires the payment basis and whole calendar months on both sides.
- `count_change` compares the overall `payment_count` or `bill_count`.
- `currencies` lists the union of currencies found in either interval in
  currency-code order, with an unknown currency first. An explicitly
  requested currency appears even if both intervals are empty. Each row
  contains its `currency`, per-side `has_records`, `baseline` and
  `comparison` metrics, and `changes` keyed by metric. There is no combined
  monetary total or currency conversion.

On the payment basis, changes cover `total_paid`, `payment_count`,
`average_per_payment`, `average_per_month`, `minimum_payment`,
`maximum_payment`, `lowest_monthly_expenditure` and
`highest_monthly_expenditure`. The two monthly extreme values preserve
B4B's month, currency, payment count and total. Their changes use the
monthly totals. Ties select the earliest qualifying month. Monthly
averages use each interval's own selected calendar-month count and
are null on both sides if either interval contains a partial month.
Period coverage describes each interval independently. A complete-month
period can report an applicable coverage denominator while comparative
monthly averages are unavailable because the other side contains a partial
month.
With no matching payments for a currency, averages and extrema are null.
Active payments on deleted bills remain included and deleted payments
are excluded.

On the due-date basis, changes cover `total_due` and `bill_count`. Each
side also reports confirmed, estimated and unknown bill counts.
Confirmed face amounts include fully and partially settled bills.
Estimates and unknown amounts are excluded from monetary totals. A
currency with qualifying bills but no confirmed amounts has a null
total. Unknown currency has counts and a null total. Generated recurring
bills count and templates and deleted bills are excluded.

For a named currency that has no matching records on one side, that side
has zero recorded total and count and `has_records: false`. Each interval
reports `historical_completeness: "unknown"`. Empty results and zeros
describe recorded activity. Historical completeness cannot be inferred.

## Precision and undefined changes

Each change contains `absolute_change`, `percent_change` and `reason`.
The absolute change is the signed difference `comparison - baseline`.
Percent change is that difference divided by the baseline and multiplied
by 100. Percentages are strings with two decimal places, rounded half away
from zero using exact integer arithmetic. The reason is null when the
percentage is defined. A zero baseline yields null percent and
`baseline_zero`, including zero-to-zero. A positive baseline changing to
zero yields `"-100.00"`.

Monetary differences use the existing currency precision and are decimal
strings. Average differences use the published B4B averages, which are
rounded half up once to the currency's precision. Count differences are
integers. When either metric value is unavailable, both changes are
null. The reason is `no_payments`, `partial_month_interval`,
`no_confirmed_amounts` or `unknown_currency` as applicable.
