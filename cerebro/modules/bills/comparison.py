"""Compare two Bills statistics results from a single read-only snapshot."""

from cerebro.module_sdk import ModuleError

from . import service, statistics, validation as validate
from .currencies import CURRENCY_PRECISION_V1


_PAYMENT_METRICS = ("total_paid", "average_per_payment", "average_per_month", "minimum_payment", "maximum_payment")
_MONTHLY_EXTREMA = ("lowest_monthly_expenditure", "highest_monthly_expenditure")
_DUE_COUNTS = ("bill_count", "confirmed_bill_count", "estimated_bill_count", "unknown_bill_count")


def _change(baseline, comparison, unavailable="metric_unavailable"):
    if baseline is None or comparison is None:
        return {"absolute_change": None, "percent_change": None, "reason": unavailable}
    difference = comparison - baseline
    if baseline == 0:
        return {"absolute_change": difference, "percent_change": None, "reason": "baseline_zero"}
    # Divide exact integers, rounding percentage hundredths half away from zero.
    units, remainder = divmod(abs(difference) * 10_000, baseline)
    units += 2 * remainder >= baseline
    sign = "-" if difference < 0 and units else ""
    return {"absolute_change": difference, "percent_change": f"{sign}{units // 100}.{units % 100:02d}", "reason": None}


def _money_change(baseline, comparison, currency, unavailable="metric_unavailable"):
    def minor_units(amount):
        # B4B formats values at a fixed precision for each currency.
        return None if amount is None else int(amount.replace(".", ""))

    result = _change(minor_units(baseline), minor_units(comparison), unavailable)
    difference = result["absolute_change"]
    if difference is not None:
        quantum = validate.SCALE // 10 ** CURRENCY_PRECISION_V1[currency]
        sign = "-" if difference < 0 else ""
        result["absolute_change"] = sign + validate.format_amount(abs(difference) * quantum, currency)
    return result


def _payment_row(row, currency, monthly_average):
    if row is None:
        row = dict.fromkeys((*_PAYMENT_METRICS, *_MONTHLY_EXTREMA))
        row.update(payment_count=0, months_with_payments=0, total_paid=validate.format_amount(0, currency))
    return {**row, "average_per_month": row["average_per_month"] if monthly_average else None}


def _due_row(row, currency):
    if row is None:
        zero = validate.format_amount(0, currency) if currency is not None else None
        return {**dict.fromkeys(_DUE_COUNTS, 0), "total_due": zero}
    return row


def _compare_currency(currency, baseline, comparison, basis, monthly_average):
    record_presence = {"baseline": baseline is not None, "comparison": comparison is not None}
    if basis == statistics.Basis.PAYMENT_DATE:
        baseline = _payment_row(baseline, currency, monthly_average)
        comparison = _payment_row(comparison, currency, monthly_average)
        changes = {"payment_count": _change(baseline["payment_count"], comparison["payment_count"])}
        for key in _PAYMENT_METRICS:
            unavailable = "partial_month_interval" if key == "average_per_month" and not monthly_average else "no_payments"
            changes[key] = _money_change(baseline[key], comparison[key], currency, unavailable)
        for key in _MONTHLY_EXTREMA:
            changes[key] = _money_change((baseline[key] or {}).get("total_paid"),
                                         (comparison[key] or {}).get("total_paid"), currency, "no_payments")
    else:
        baseline = _due_row(baseline, currency)
        comparison = _due_row(comparison, currency)
        changes = {"bill_count": _change(baseline["bill_count"], comparison["bill_count"])}
        unavailable = "unknown_currency" if currency is None else "no_confirmed_amounts"
        changes["total_due"] = _money_change(baseline["total_due"], comparison["total_due"], currency, unavailable)
    return {"currency": currency, "has_records": record_presence, "baseline": baseline,
            "comparison": comparison, "changes": changes}


def _period(interval, stats, count_keys):
    return {
        "from": interval.start.isoformat(), "to": interval.end.isoformat(),
        "duration_days": (interval.end - interval.start).days + 1,
        "calendar_months": interval.calendar_months, "whole_month_interval": interval.whole_months,
        **{key: stats[key] for key in count_keys}, "coverage": stats["coverage"],
    }


def query(root, *, year=None, month=None, start=None, end=None, with_year=None, with_month=None,
          with_start=None, with_end=None, basis=statistics.Basis.PAYMENT_DATE, provider=None, category=None,
          currency=None):
    baseline_interval = statistics._interval(year, month, start, end)
    comparison_interval = statistics._interval(with_year, with_month, with_start, with_end, prefix="with-")
    if basis not in tuple(statistics.Basis):
        raise ModuleError("Use payment-date or due-date as basis.", "invalid_filter")
    currency = validate.currency_code(currency)
    payments = basis == statistics.Basis.PAYMENT_DATE
    whole_months = baseline_interval.whole_months and comparison_interval.whole_months
    monthly_average = payments and whole_months
    with service._records(root) as db:
        filters = statistics._resolve_filters(db, provider, category, currency)
        first = statistics._query_period(db, baseline_interval, basis, filters, average=payments)
        second = statistics._query_period(db, comparison_interval, basis, filters, average=payments)

    count_keys = ("payment_count",) if payments else _DUE_COUNTS
    baseline = _period(baseline_interval, first, count_keys)
    comparison = _period(comparison_interval, second, count_keys)
    same_days = baseline["duration_days"] == comparison["duration_days"]
    first_rows, second_rows = (
        {row["currency"]: {key: value for key, value in row.items() if key != "currency"}
         for row in stats["currency_totals"]}
        for stats in (first, second)
    )
    currencies = first_rows.keys() | second_rows.keys()
    if currency is not None:
        currencies.add(currency)
    count_key = count_keys[0]
    return {
        "basis": basis, "filters": filters, "baseline": baseline, "comparison": comparison,
        "comparability": {
            "equal_duration_days": same_days, "like_for_like_duration": same_days,
            "matching_whole_calendar_month_counts": whole_months
            and baseline_interval.calendar_months == comparison_interval.calendar_months,
            "monthly_average_supported": monthly_average,
        },
        "count_change": {count_key: _change(baseline[count_key], comparison[count_key])},
        "currencies": [_compare_currency(code, first_rows.get(code), second_rows.get(code), basis, monthly_average)
                       for code in sorted(currencies, key=lambda code: code or "")],
    }
