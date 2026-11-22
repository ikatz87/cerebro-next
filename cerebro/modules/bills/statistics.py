"""Read-only Bills statistics over authoritative records and exact money."""

from calendar import monthrange
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum

from cerebro.module_sdk import ModuleError

from . import providers, service, validation as validate
from .currencies import CURRENCY_PRECISION_V1


class Basis(StrEnum):
    PAYMENT_DATE = "payment-date"
    DUE_DATE = "due-date"


class GroupBy(StrEnum):
    DAY = "day"
    MONTH = "month"


@dataclass(frozen=True)
class Interval:
    start: date
    end: date

    @property
    def calendar_months(self):
        return (self.end.year - self.start.year) * 12 + self.end.month - self.start.month + 1

    @property
    def whole_months(self):
        return self.start.day == 1 and self.end.day == monthrange(self.end.year, self.end.month)[1]


def _interval(year, month, start, end, *, prefix=""):
    if sum((year is not None, month is not None, start is not None or end is not None)) != 1:
        raise ModuleError(f"Choose one interval: --{prefix}year, --{prefix}month, or both --{prefix}from and "
                          f"--{prefix}to.", "invalid_filter")
    if year is not None:
        first = validate.iso_date(f"{year}-01-01")
        return Interval(date.fromisoformat(first), date(int(year), 12, 31))
    if month is not None:
        first = date.fromisoformat(validate.iso_date(f"{month}-01"))
        return Interval(first, first.replace(day=monthrange(first.year, first.month)[1]))
    if start is None or end is None:
        raise ModuleError(f"Provide both --{prefix}from and --{prefix}to for a date range.", "invalid_filter")
    first, last = map(date.fromisoformat, map(validate.iso_date, (start, end)))
    if first > last:
        raise ModuleError("The interval start must be on or before its end.", "invalid_filter")
    return Interval(first, last)


@dataclass
class _PaymentTotals:
    count: int = 0
    total: int = 0
    minimum: int | None = None
    maximum: int | None = None

    def add(self, amount):
        self.count += 1
        self.total += amount
        self.minimum = amount if self.minimum is None else min(self.minimum, amount)
        self.maximum = amount if self.maximum is None else max(self.maximum, amount)

    def group(self, period, currency):
        return {"period": period, "currency": currency, "payment_count": self.count,
                "total_paid": validate.format_amount(self.total, currency)}


@dataclass
class _DueTotals:
    counts: Counter = field(default_factory=Counter)
    total: int = 0

    def add(self, kind, amount):
        self.counts[kind] += 1
        if kind == "confirmed":
            self.total += amount

    def output(self, currency):
        return {"currency": currency, **_due_counts(self.counts),
                "total_due": validate.format_amount(self.total, currency) if self.counts["confirmed"] else None}


def _due_counts(counts):
    return {"bill_count": counts.total(), **{f"{kind}_bill_count": counts[kind] for kind in validate.AMOUNT_KINDS}}


def _average(total, count, currency):
    # Round to the nearest display minor unit, with ties rounded upward.
    quantum = validate.SCALE // 10 ** CURRENCY_PRECISION_V1[currency]
    denominator = count * quantum
    units, remainder = divmod(total, denominator)
    return validate.format_amount((units + (2 * remainder >= denominator)) * quantum, currency)


def _payment_statistics(rows, interval, group_by, average):
    totals = defaultdict(_PaymentTotals)
    monthly = defaultdict(lambda: defaultdict(_PaymentTotals))
    daily = defaultdict(_PaymentTotals)
    for paid_on, currency, amount in rows:
        totals[currency].add(amount)
        monthly[currency][paid_on[:7]].add(amount)
        if group_by == GroupBy.DAY:
            daily[paid_on, currency].add(amount)
    currency_totals = []
    groups = []
    for currency, total in sorted(totals.items()):
        months = sorted(monthly[currency].items())
        lowest = min(months, key=lambda item: item[1].total)
        highest = max(months, key=lambda item: item[1].total)
        entry = {
            "currency": currency,
            "payment_count": total.count,
            "total_paid": validate.format_amount(total.total, currency),
            "minimum_payment": validate.format_amount(total.minimum, currency),
            "maximum_payment": validate.format_amount(total.maximum, currency),
            "months_with_payments": len(months),
            "lowest_monthly_expenditure": lowest[1].group(lowest[0], currency),
            "highest_monthly_expenditure": highest[1].group(highest[0], currency),
        }
        if average:
            entry["average_per_payment"] = _average(total.total, total.count, currency)
            entry["average_per_month"] = (
                _average(total.total, interval.calendar_months, currency) if interval.whole_months else None
            )
        currency_totals.append(entry)
        if group_by == GroupBy.MONTH:
            groups.extend(bucket.group(month, currency) for month, bucket in months)
    if group_by == GroupBy.DAY:
        groups.extend(bucket.group(day, currency) for (day, currency), bucket in daily.items())
    return {
        "payment_count": sum(total.count for total in totals.values()),
        "currency_totals": currency_totals,
        "groups": sorted(groups, key=lambda item: (item["period"], item["currency"])),
        "coverage": {
            "historical_completeness": "unknown",
            "includes_payments_on_deleted_bills": True,
            "calendar_months": interval.calendar_months,
            "whole_month_interval": interval.whole_months,
            "monthly_average_denominator": interval.calendar_months if average and interval.whole_months else None,
            "average_rounding": "half_up" if average else None,
        },
    }


def _due_statistics(rows, group_by):
    counts = Counter()
    totals = defaultdict(_DueTotals)
    groups = defaultdict(_DueTotals)
    for due_on, currency, amount, kind in rows:
        counts[kind] += 1
        totals[currency].add(kind, amount)
        if group_by is not None:
            period = due_on[:7] if group_by == GroupBy.MONTH else due_on
            groups[period, currency].add(kind, amount)
    return {
        **_due_counts(counts),
        "currency_totals": [totals[currency].output(currency) for currency in sorted(totals, key=lambda code: code or "")],
        "groups": [{"period": period, **bucket.output(currency)}
                   for (period, currency), bucket in sorted(groups.items(), key=lambda item: (item[0][0], item[0][1] or ""))],
        "coverage": {
            "historical_completeness": "unknown",
            "active_bills_only": True,
            "amounts": "confirmed_only",
            "confirmed_amounts_complete": None if not counts else counts["confirmed"] == counts.total(),
        },
    }


def query(root, *, year=None, month=None, start=None, end=None, basis=Basis.PAYMENT_DATE, group_by=None,
          provider=None, category=None, currency=None, average=False):
    interval = _interval(year, month, start, end)
    if basis not in tuple(Basis) or (group_by is not None and group_by not in tuple(GroupBy)):
        raise ModuleError("Use payment-date or due-date as basis and day or month for grouping.", "invalid_filter")
    if average and basis != Basis.PAYMENT_DATE:
        raise ModuleError("--average requires the payment-date basis.", "invalid_metric")
    currency = validate.currency_code(currency)
    with service._records(root) as db:
        filters = _resolve_filters(db, provider, category, currency)
        results = _query_period(db, interval, basis, filters, group_by=group_by, average=average)
    return {"basis": basis, "from": interval.start.isoformat(), "to": interval.end.isoformat(),
            "filters": filters, "group_by": group_by, **results}


def _resolve_filters(db, provider, category, currency):
    if provider is not None:
        provider = providers.resolve_provider_id(db, provider)
    if category is not None:
        category = validate.identifier(category)
        service._row(db, "categories", category)
    return {"provider_id": provider, "category_id": category, "currency": currency}


def _query_period(db, interval, basis, filters, *, group_by=None, average=False):
    start, end = interval.start.isoformat(), interval.end.isoformat()
    if basis == Basis.PAYMENT_DATE:
        select = ("SELECT p.payment_date, p.currency, p.amount FROM payments AS p "
                  "JOIN bills AS b ON b.id=p.bill_id")
        conditions = ["p.deleted_at IS NULL", "p.payment_date BETWEEN ? AND ?"]
        currency_column = "p.currency"
    else:
        select = "SELECT b.due_date, b.currency, b.amount, b.amount_kind FROM bills AS b"
        conditions = ["b.deleted_at IS NULL", "b.due_date BETWEEN ? AND ?"]
        currency_column = "b.currency"
    params = [start, end]
    for column, value in zip(("b.provider_id", "b.category_id", currency_column),
                             (filters["provider_id"], filters["category_id"], filters["currency"])):
        if value is not None:
            conditions.append(f"{column}=?")
            params.append(value)
    rows = db.execute(select + " WHERE " + " AND ".join(conditions), params)
    return (_payment_statistics(rows, interval, group_by, average) if basis == Basis.PAYMENT_DATE
            else _due_statistics(rows, group_by))
