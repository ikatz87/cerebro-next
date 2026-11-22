"""Financial and read-only contracts for Bills statistics."""

from collections import Counter
from pathlib import Path
from time import perf_counter
from uuid import uuid4

import pytest

from cerebro.core.modules import install_new_workspace_module
from cerebro.module_sdk import ModuleError
from cerebro.modules.bills import comparison, payments, providers, recurring, service, statistics, validation


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.delenv("HERMES_SKILLS_DIR", raising=False)
    install_new_workspace_module(tmp_path, "bills")
    return tmp_path


def bill(root, name, *, amount=None, currency="RSD", kind="confirmed", **kwargs):
    return service.create_bill(root, name, amount=amount, currency=currency, amount_kind=kind, **kwargs)["id"]


def pay(root, bill_id, amount, day):
    return payments.add_payment(root, bill_id, amount=amount, payment_date=day)["id"]


def test_payments_totals_averages_extrema_and_lifecycle(root):
    fully_paid = bill(root, "Settled", amount="5", due_date="2025-12-31")
    part_paid = bill(root, "Partial", amount="10", due_date="2027-01-01")
    retired = bill(root, "In Trash", amount="20", due_date="2026-05-02")
    pay(root, fully_paid, "1", "2026-01-01")
    pay(root, fully_paid, "4", "2026-01-02")
    pay(root, part_paid, "5", "2026-03-17")
    discarded = pay(root, part_paid, "4", "2026-02-01")
    payments.change_payment_lifecycle(root, discarded, deleted=True)
    pay(root, retired, "7", "2026-12-31")
    service.change_bill_lifecycle(root, retired, deleted=True)
    pay(root, part_paid, "1", "2027-01-01")

    result = statistics.query(root, year="2026", group_by="month", average=True)
    assert (result["basis"], result["from"], result["to"], result["payment_count"]) == (
        "payment-date", "2026-01-01", "2026-12-31", 4,
    )
    assert result["coverage"] == {
        "historical_completeness": "unknown", "includes_payments_on_deleted_bills": True,
        "calendar_months": 12, "whole_month_interval": True, "monthly_average_denominator": 12,
        "average_rounding": "half_up",
    }
    jan = {"period": "2026-01", "currency": "RSD", "payment_count": 2, "total_paid": "5.00"}
    march = {**jan, "period": "2026-03", "payment_count": 1}
    dec = {**march, "period": "2026-12", "total_paid": "7.00"}
    assert result["groups"] == [jan, march, dec]
    assert result["currency_totals"] == [{
        "currency": "RSD", "payment_count": 4, "total_paid": "17.00",
        "minimum_payment": "1.00", "maximum_payment": "7.00", "months_with_payments": 3,
        "lowest_monthly_expenditure": jan, "highest_monthly_expenditure": dec,
        "average_per_payment": "4.25", "average_per_month": "1.42",
    }]
    assert statistics.query(root, year="2026", basis="due-date")["bill_count"] == 0


def test_month_and_explicit_ranges_daily_grouping_and_coverage(root):
    record = bill(root, "Provisional", kind="unknown", due_date="2028-02-02")
    for amount, date in (("1", "2028-01-31"), ("2", "2028-02-01"), ("3", "2028-02-15"),
                         ("4", "2028-02-29"), ("5", "2028-03-01")):
        pay(root, record, amount, date)
    month = statistics.query(root, month="2028-02", average=True, group_by="day")
    assert month["to"] == "2028-02-29"
    assert month["payment_count"] == 3
    assert month["currency_totals"][0]["average_per_month"] == "9.00"
    assert [(item["period"], item["total_paid"]) for item in month["groups"]] == [
        ("2028-02-01", "2.00"), ("2028-02-15", "3.00"), ("2028-02-29", "4.00"),
    ]
    whole = statistics.query(root, start="2028-02-01", end="2028-03-31", average=True)
    assert whole["coverage"]["monthly_average_denominator"] == 2
    assert whole["currency_totals"][0]["average_per_month"] == "7.00"
    partial = statistics.query(root, start="2028-02-15", end="2028-03-01", average=True, group_by="month")
    assert partial["payment_count"] == 3 and partial["coverage"]["whole_month_interval"] is False
    assert partial["coverage"]["monthly_average_denominator"] is None
    assert partial["currency_totals"][0]["average_per_payment"] == "4.00"
    assert partial["currency_totals"][0]["average_per_month"] is None
    assert [item["total_paid"] for item in partial["groups"]] == ["7.00", "5.00"]


def test_currency_precision_half_up_and_totals_beyond_sqlite_integer_range(root):
    for code, amounts in (("JPY", ("1", "2")), ("RSD", ("0.01", "0.02")), ("BHD", ("0.001", "0.002")),
                          ("CLF", ("922337203685477.5807", "922337203685477.5807"))):
        record = bill(root, code, currency=code, kind="unknown")
        pay(root, record, amounts[0], "2026-03-01")
        pay(root, record, amounts[1], "2026-03-02")
    result = statistics.query(root, month="2026-03", average=True, group_by="day")
    assert [(item["currency"], item["total_paid"], item["average_per_payment"]) for item in result["currency_totals"]] == [
        ("BHD", "0.003", "0.002"), ("CLF", "1844674407370955.1614", "922337203685477.5807"),
        ("JPY", "3", "2"), ("RSD", "0.03", "0.02"),
    ]
    assert [(row["period"], row["currency"]) for row in result["groups"]] == sorted(
        (day, code) for day in ("2026-03-01", "2026-03-02") for code in ("JPY", "RSD", "BHD", "CLF")
    )
    filtered = statistics.query(root, month="2026-03", currency="bhd")
    assert filtered["filters"]["currency"] == "BHD" and filtered["payment_count"] == 2
    assert [item["currency"] for item in filtered["currency_totals"]] == ["BHD"]
    assert "average_per_payment" not in filtered["currency_totals"][0]
    for _ in range(2):
        bill(root, "Confirmed CLF", amount="922337203685477.5807", currency="CLF", due_date="2026-03-01")
    due = statistics.query(root, month="2026-03", basis="due-date")
    assert due["currency_totals"][0]["total_due"] == "1844674407370955.1614"


def test_due_obligation_coverage_and_zero_are_distinct(root):
    zero = bill(root, "Confirmed zero", amount="0", due_date="2026-05-01")
    another = bill(root, "Confirmed amount", amount="15", currency="EUR", due_date="2026-05-02")
    pay(root, another, "5", "2026-07-01")
    bill(root, "Estimated", kind="estimated", amount="20", currency="EUR", due_date="2026-05-31")
    bill(root, "Unknown in JPY", kind="unknown", currency="JPY", due_date="2026-05-31")
    bill(root, "Unknown also currency", kind="unknown", currency=None, due_date="2026-05-31")
    trash = bill(root, "Retired", amount="99", due_date="2026-05-31")
    service.change_bill_lifecycle(root, trash, deleted=True)
    bill(root, "Undated", amount="15")
    recurring.create_template(root, "Future ungenerated", frequency="monthly", start_date="2026-05-05")

    summary = statistics.query(root, month="2026-05", basis="due-date", group_by="day")
    assert summary["bill_count"] == 5 and summary["confirmed_bill_count"] == 2
    assert summary["estimated_bill_count"] == 1 and summary["unknown_bill_count"] == 2
    assert summary["coverage"]["confirmed_amounts_complete"] is False
    assert [(entry["currency"], entry["total_due"]) for entry in summary["currency_totals"]] == [
        (None, None), ("EUR", "15.00"), ("JPY", None), ("RSD", "0.00"),
    ]
    assert [(x["period"], x["currency"], x["bill_count"], x["total_due"]) for x in summary["groups"]] == [
        ("2026-05-01", "RSD", 1, "0.00"), ("2026-05-02", "EUR", 1, "15.00"),
        ("2026-05-31", None, 1, None), ("2026-05-31", "EUR", 1, None), ("2026-05-31", "JPY", 1, None),
    ]
    assert "payment_count" not in summary and "total_paid" not in summary["currency_totals"][1]
    monthly = statistics.query(root, month="2026-05", basis="due-date", group_by="month", currency="EUR")
    assert monthly["groups"] == [{"period": "2026-05", **monthly["currency_totals"][0]}]
    assert monthly["groups"][0]["bill_count"] == 2
    assert statistics.query(root, month="2026-05")["payment_count"] == 0
    assert service.get_bill(root, zero)["amount"] == "0.00"


def test_provider_uuid_name_lifecycle_and_recurring_history(root):
    category = service.create_category(root, "Utility")["id"]
    first = providers.create_provider(root, "Žiča")["id"]
    second = providers.create_provider(root, "Other")["id"]
    template = recurring.create_template(root, "Recurring", frequency="monthly", start_date="2026-01-28",
                                         currency="RSD", category_id=category, provider_id=first)["id"]
    jan = recurring.schedule(root, through="2026-01-28", generate=True)["items"][0]["bill_id"]
    recurring.update_template(root, template, provider_id=second)
    feb = recurring.schedule(root, through="2026-02-28", generate=True)["items"][1]["bill_id"]
    pay(root, jan, "3", "2026-01-28")
    pay(root, feb, "5", "2026-02-28")
    same_name = bill(root, "Žiča", kind="unknown")
    pay(root, same_name, "9", "2026-01-28")
    by_id = statistics.query(root, year="2026", provider=first, category=category)
    assert statistics.query(root, year="2026", provider=" Z\u030cIC\u030cA ", category=category) == by_id
    assert (by_id["payment_count"], by_id["currency_totals"][0]["total_paid"]) == (1, "3.00")
    providers.update_provider(root, first, name="Žiča Energy")
    service.change_category_lifecycle(root, category, deleted=True)
    providers.change_provider_lifecycle(root, first, deleted=True)
    assert statistics.query(root, year="2026", provider="žiča ENERGY", category=category) == by_id
    assert statistics.query(root, year="2026", provider=first, category=category) == by_id
    assert statistics.query(root, year="2026", provider=second)["currency_totals"][0]["total_paid"] == "5.00"
    assert statistics.query(root, year="2026", basis="due-date", provider=first)["bill_count"] == 1
    both = statistics.query(root, year="2026", basis="due-date")
    assert both["bill_count"] == 2 and both["unknown_bill_count"] == 2


@pytest.mark.parametrize(("options", "code"), [
    ({}, "invalid_filter"), ({"year": "2026", "month": "2026-01"}, "invalid_filter"),
    ({"year": "2026", "start": "2026-01-01"}, "invalid_filter"),
    ({"start": "2026-01-01"}, "invalid_filter"), ({"end": "2026-01-01"}, "invalid_filter"),
    ({"start": "2026-02-01", "end": "2026-01-01"}, "invalid_filter"),
    ({"year": "26"}, "invalid_date"), ({"year": "0000"}, "invalid_date"),
    ({"month": "2026-13"}, "invalid_date"), ({"month": "2026-1"}, "invalid_date"),
    ({"start": "2026-02-29", "end": "2026-03-01"}, "invalid_date"),
    ({"year": "2026", "basis": "due-date", "average": True}, "invalid_metric"),
    ({"year": "2026", "basis": "created-at"}, "invalid_filter"),
    ({"year": "2026", "group_by": "year"}, "invalid_filter"),
    ({"year": "2026", "provider": "Unknown"}, "provider_not_found"),
    ({"year": "2026", "category": "bad"}, "invalid_uuid"),
    ({"year": "2026", "currency": "ZZZ"}, "invalid_currency"),
])
def test_statistics_reject_invalid_filters(root, options, code):
    with pytest.raises(ModuleError) as error:
        statistics.query(root, **options)
    assert error.value.code == code


def test_empty_and_repeated_queries_are_read_only(root):
    same = statistics.query(root, year="9999", currency="RSD", group_by="day", average=True)
    assert (same["from"], same["to"], same["payment_count"], same["currency_totals"], same["groups"]) == (
        "9999-01-01", "9999-12-31", 0, [], [],
    )
    due = statistics.query(root, month="0001-01", basis="due-date")
    assert due["bill_count"] == 0 and due["coverage"]["confirmed_amounts_complete"] is None
    record = bill(root, "Example", amount="10", due_date="2026-06-05")
    pay(root, record, "5", "2026-06-01")
    db_path = Path(service.status(root)["database"])
    before = db_path.read_bytes()
    snapshots = {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}
    for basis in ("payment-date", "due-date"):
        options = {"year": "2026", "basis": basis, "group_by": "month"}
        result = statistics.query(root, **options)
        assert statistics.query(root, **options) == result
    assert db_path.read_bytes() == before
    assert {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()} == snapshots


def test_realistic_statistics_workload(root):
    provider_ids = [providers.create_provider(root, f"Provider {idx}")["id"] for idx in range(6)]
    currencies = ("RSD", "EUR", "JPY", "BHD")
    bill_rows, payment_rows = [], []
    expected = Counter()
    now = "2026-01-01T00:00:00.000000Z"
    for year in range(2022, 2027):
        for month in range(1, 13):
            for idx, provider in enumerate(provider_ids):
                for part in range(2):
                    currency = currencies[(idx + month + part) % len(currencies)]
                    bill_id = str(uuid4())
                    prefix = f"{year:04d}-{month:02d}"
                    bill_rows.append((bill_id, f"Bill {len(bill_rows)}", currency, f"{prefix}-10", provider, now, now))
                    for day in range(1, 9):
                        payment_rows.append((str(uuid4()), bill_id, validation.SCALE, currency, f"{prefix}-{day:02d}", now, now))
                    expected[year, provider, currency] += 8
    with service._records(root, write=True) as db:
        db.executemany("INSERT INTO bills (id, name, currency, amount_kind, due_date, provider_id, created_at, updated_at) "
                       "VALUES (?, ?, ?, 'unknown', ?, ?, ?, ?)", bill_rows)
        db.executemany("INSERT INTO payments (id, bill_id, amount, currency, payment_date, created_at, updated_at) "
                       "VALUES (?, ?, ?, ?, ?, ?, ?)", payment_rows)
    start = perf_counter()
    results = statistics.query(root, start="2022-01-01", end="2026-12-31", group_by="month", average=True)
    selected = statistics.query(root, year="2026", provider=provider_ids[0], group_by="day")
    elapsed = perf_counter() - start
    assert (len(bill_rows), len(payment_rows)) == (720, 5760)
    assert results["payment_count"] == len(payment_rows) and len(results["groups"]) == 60 * len(currencies)
    for entry in selected["currency_totals"]:
        currency = entry["currency"]
        count = expected[2026, provider_ids[0], currency]
        assert (entry["payment_count"], entry["total_paid"]) == (
            count, validation.format_amount(count * validation.SCALE, currency),
        )
    assert selected["payment_count"] == 192
    print(f"Statistics workload: 720 bills, 5,760 payments, 6 providers, 4 currencies, 5 years, 2 queries in {elapsed:.3f}s")
    start = perf_counter()
    periods = {"start": "2022-01-01", "end": "2024-12-31", "with_start": "2025-01-01", "with_end": "2026-12-31"}
    for provider in (None, provider_ids[0]):
        metrics = comparison.query(root, **periods, provider=provider)
        assert metrics["comparability"]["like_for_like_duration"] is False
        for row in metrics["currencies"]:
            previous = sum(count for (year, source, code), count in expected.items()
                           if year <= 2024 and provider in (None, source) and code == row["currency"])
            current = sum(count for (year, source, code), count in expected.items()
                          if year >= 2025 and provider in (None, source) and code == row["currency"])
            assert (row["baseline"]["payment_count"], row["comparison"]["payment_count"]) == (previous, current)
            assert row["changes"]["total_paid"]["absolute_change"] == (
                str(current - previous) + {"JPY": "", "BHD": ".000", "RSD": ".00", "EUR": ".00"}[row["currency"]]
            )
            assert row["changes"]["total_paid"]["percent_change"] == "-33.33"
    print(f"Comparison workload: same 5,760 payments, two comparisons in {perf_counter() - start:.3f}s")


def test_year_comparison_uses_currency_specific_statistics(root):
    for code, values in (
        ("EUR", [("2025-01-01", "10"), ("2025-12-31", "30"), ("2026-01-01", "20"),
                 ("2026-05-31", "10"), ("2026-12-31", "30")]),
        ("USD", [("2025-01-01", "100"), ("2026-12-31", "80")]),
        ("JPY", [("2025-01-01", "100")]),
        ("BHD", [("2026-01-01", "0.125")]),
        ("CLF", [("2025-01-01", "922337203685477.5807"), ("2025-01-02", "922337203685477.5807"),
                 ("2026-01-01", "922337203685477.5807")]),
    ):
        record = bill(root, code, kind="unknown", currency=code)
        for day, amount in values:
            pay(root, record, amount, day)
    result = comparison.query(root, year="2025", with_year="2026")
    assert result["basis"] == "payment-date"
    assert result["baseline"]["from"] == "2025-01-01"
    assert result["comparison"]["to"] == "2026-12-31"
    assert result["comparability"] == {
        "equal_duration_days": True, "like_for_like_duration": True,
        "matching_whole_calendar_month_counts": True, "monthly_average_supported": True,
    }
    assert result["baseline"]["coverage"]["historical_completeness"] == "unknown"
    assert (result["baseline"]["payment_count"], result["comparison"]["payment_count"]) == (6, 6)
    assert result["count_change"]["payment_count"] == {
        "absolute_change": 0, "percent_change": "0.00", "reason": None,
    }
    rows = {row["currency"]: row for row in result["currencies"]}
    assert list(rows) == ["BHD", "CLF", "EUR", "JPY", "USD"]
    eur = rows["EUR"]
    assert eur["baseline"]["total_paid"] == "40.00"
    assert eur["comparison"]["total_paid"] == "60.00"
    assert eur["baseline"]["months_with_payments"] == 2
    assert eur["comparison"]["months_with_payments"] == 3
    assert eur["changes"] == {
        "payment_count": {"absolute_change": 1, "percent_change": "50.00", "reason": None},
        "total_paid": {"absolute_change": "20.00", "percent_change": "50.00", "reason": None},
        "average_per_payment": {"absolute_change": "0.00", "percent_change": "0.00", "reason": None},
        "average_per_month": {"absolute_change": "1.67", "percent_change": "50.15", "reason": None},
        "minimum_payment": {"absolute_change": "0.00", "percent_change": "0.00", "reason": None},
        "maximum_payment": {"absolute_change": "0.00", "percent_change": "0.00", "reason": None},
        "lowest_monthly_expenditure": {"absolute_change": "0.00", "percent_change": "0.00", "reason": None},
        "highest_monthly_expenditure": {"absolute_change": "0.00", "percent_change": "0.00", "reason": None},
    }
    assert eur["comparison"]["lowest_monthly_expenditure"]["period"] == "2026-05"
    assert rows["USD"]["changes"]["total_paid"] == {
        "absolute_change": "-20.00", "percent_change": "-20.00", "reason": None,
    }
    assert rows["BHD"]["has_records"] == {"baseline": False, "comparison": True}
    assert rows["BHD"]["baseline"]["total_paid"] == "0.000"
    assert rows["BHD"]["changes"]["total_paid"] == {
        "absolute_change": "0.125", "percent_change": None, "reason": "baseline_zero",
    }
    assert rows["BHD"]["changes"]["average_per_payment"]["reason"] == "no_payments"
    assert rows["JPY"]["has_records"] == {"baseline": True, "comparison": False}
    assert rows["JPY"]["changes"]["total_paid"] == {
        "absolute_change": "-100", "percent_change": "-100.00", "reason": None,
    }
    assert rows["CLF"]["changes"]["total_paid"] == {
        "absolute_change": "-922337203685477.5807", "percent_change": "-50.00", "reason": None,
    }
    reverse = comparison.query(root, year="2026", with_year="2025", currency="eur")["currencies"][0]
    assert reverse["changes"]["total_paid"] == {
        "absolute_change": "-20.00", "percent_change": "-33.33", "reason": None,
    }


@pytest.mark.parametrize(("options", "days", "same_months", "monthly", "totals"), [
    ({"month": "2025-05", "with_month": "2026-05"}, (31, 31), True, True, ("32.00", "33.00")),
    ({"month": "2026-05", "with_month": "2026-06"}, (31, 30), True, True, ("33.00", "31.00")),
    ({"month": "2026-02", "with_month": "2028-02"}, (28, 29), True, True, ("3.00", "4.00")),
    ({"start": "2025-01-01", "end": "2025-06-30", "with_start": "2026-01-01", "with_end": "2026-06-30"},
     (181, 181), True, True, ("32.00", "71.00")),
    ({"start": "2025-05-10", "end": "2025-05-19", "with_start": "2026-05-10", "with_end": "2026-08-17"},
     (10, 100), False, False, ("32.00", "64.00")),
    ({"month": "2025-05", "with_start": "2026-05-10", "with_end": "2026-05-19"},
     (31, 10), False, False, ("32.00", "33.00")),
])
def test_period_comparability(root, options, days, same_months, monthly, totals):
    record = bill(root, "Utilities", kind="unknown")
    for day, amount in (("2025-05-10", "15"), ("2025-05-19", "17"), ("2026-05-10", "33"),
                        ("2026-06-30", "31"), ("2026-01-01", "4"), ("2026-02-28", "3"), ("2028-02-29", "4")):
        pay(root, record, amount, day)
    result = comparison.query(root, **options)
    assert tuple(result[side]["duration_days"] for side in ("baseline", "comparison")) == days
    assert result["comparability"] == {
        "equal_duration_days": days[0] == days[1], "like_for_like_duration": days[0] == days[1],
        "matching_whole_calendar_month_counts": same_months, "monthly_average_supported": monthly,
    }
    row = result["currencies"][0]
    assert tuple(row[side]["total_paid"] for side in ("baseline", "comparison")) == totals
    if not monthly:
        assert row["baseline"]["average_per_month"] is row["comparison"]["average_per_month"] is None
        assert row["changes"]["average_per_month"]["reason"] == "partial_month_interval"
    if days == (31, 31):
        assert row["changes"]["total_paid"]["percent_change"] == "3.13"
        reverse = comparison.query(root, month="2025-05", with_month="2026-06")
        assert reverse["currencies"][0]["changes"]["total_paid"]["percent_change"] == "-3.13"


def test_comparison_uses_recorded_due_amounts_and_payment_lifecycle(root):
    settled = bill(root, "Settled", amount="12", due_date="2025-01-01")
    partial = bill(root, "Partial", amount="20", due_date="2026-12-31")
    deleted = bill(root, "Deleted", amount="99", due_date="2026-04-30")
    bill(root, "Estimate", amount="100", kind="estimated", due_date="2026-04-30")
    bill(root, "Estimate only", amount="4", kind="estimated", currency="USD", due_date="2026-04-30")
    bill(root, "Unknown", kind="unknown", currency=None, due_date="2026-06-01")
    bill(root, "Zero", amount="0", currency="EUR", due_date="2025-12-31")
    bill(root, "Due", amount="4", currency="EUR", due_date="2026-01-01")
    recurring.create_template(root, "Future", frequency="monthly", start_date="2026-03-05",
                              amount="50", currency="RSD", amount_kind="confirmed")
    pay(root, settled, "12", "2026-01-01")
    pay(root, partial, "5", "2026-12-31")
    pay(root, deleted, "7", "2025-11-01")
    erased = pay(root, partial, "3", "2026-07-08")
    payments.change_payment_lifecycle(root, erased, deleted=True)
    service.change_bill_lifecycle(root, deleted, deleted=True)
    snapshot = {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}
    opts = {"year": "2025", "with_year": "2026"}
    due = comparison.query(root, **opts, basis="due-date")
    assert due["baseline"]["bill_count"] == 2
    assert due["comparison"]["bill_count"] == 5
    assert due["comparison"]["coverage"]["confirmed_amounts_complete"] is False
    assert due["comparability"]["monthly_average_supported"] is False
    rows = {row["currency"]: row for row in due["currencies"]}
    assert list(rows) == [None, "EUR", "RSD", "USD"]
    assert rows[None]["comparison"]["unknown_bill_count"] == 1
    assert rows[None]["changes"]["total_due"]["reason"] == "unknown_currency"
    assert rows["RSD"]["changes"] == {
        "bill_count": {"absolute_change": 1, "percent_change": "100.00", "reason": None},
        "total_due": {"absolute_change": "8.00", "percent_change": "66.67", "reason": None},
    }
    assert rows["EUR"]["baseline"]["total_due"] == "0.00"
    assert rows["EUR"]["has_records"]["baseline"] is True
    assert rows["EUR"]["changes"]["total_due"]["reason"] == "baseline_zero"
    assert rows["USD"]["comparison"]["total_due"] is None
    assert rows["USD"]["changes"]["total_due"]["reason"] == "no_confirmed_amounts"
    paid = comparison.query(root, **opts)
    assert paid["currencies"][0]["baseline"]["total_paid"] == "7.00"
    assert paid["currencies"][0]["comparison"]["total_paid"] == "17.00"
    assert paid["comparison"]["payment_count"] == 2
    assert comparison.query(root, **opts, basis="due-date") == due
    assert comparison.query(root, **opts) == paid
    assert {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()} == snapshot


def test_comparison_filters_resolve_current_name_and_keep_instance_associations(root):
    category = service.create_category(root, "Power")["id"]
    original = providers.create_provider(root, "Žiča")["id"]
    other = providers.create_provider(root, "Other")["id"]
    template = recurring.create_template(root, "Power", frequency="monthly", start_date="2025-12-28",
                                         currency="RSD", category_id=category, provider_id=original)["id"]
    dec = recurring.schedule(root, through="2025-12-28", generate=True)["items"][0]["bill_id"]
    recurring.update_template(root, template, provider_id=other)
    jan = recurring.schedule(root, through="2026-01-28", generate=True)["items"][1]["bill_id"]
    pay(root, dec, "5", "2025-12-28")
    pay(root, jan, "7", "2026-01-28")
    pay(root, bill(root, "Excluded category", kind="unknown", provider_id=original), "9", "2026-01-28")
    pay(root, bill(root, "Žiča", kind="unknown", category_id=category), "10", "2026-01-28")
    opts = {"month": "2025-12", "with_month": "2026-01", "category": category}
    result = comparison.query(root, **opts, provider=original)
    assert result["filters"] == {"provider_id": original, "category_id": category, "currency": None}
    assert result["currencies"][0]["changes"]["total_paid"]["absolute_change"] == "-5.00"
    assert comparison.query(root, **opts, provider=" Z\u030cIC\u030cA ") == result
    providers.update_provider(root, original, name="Žiča Energy")
    providers.change_provider_lifecycle(root, original, deleted=True)
    service.change_category_lifecycle(root, category, deleted=True)
    assert comparison.query(root, **opts, provider="žiča ENERGY") == result
    assert comparison.query(root, **opts, provider=original) == result
    due = comparison.query(root, **opts, provider=original, basis="due-date")
    assert (due["baseline"]["bill_count"], due["comparison"]["bill_count"]) == (1, 0)
    assert comparison.query(root, **opts, provider=other)["currencies"][0]["comparison"]["total_paid"] == "7.00"


@pytest.mark.parametrize("basis,total,count", [
    ("payment-date", "total_paid", "payment_count"), ("due-date", "total_due", "bill_count"),
])
def test_empty_comparison_distinguishes_zero_from_unknown_coverage(root, basis, total, count):
    opts = {"year": "2025", "with_year": "2026", "basis": basis}
    result = comparison.query(root, **opts)
    assert result["currencies"] == []
    assert result["count_change"][count] == {"absolute_change": 0, "percent_change": None, "reason": "baseline_zero"}
    for period in ("baseline", "comparison"):
        assert result[period][count] == 0
        assert result[period]["coverage"]["historical_completeness"] == "unknown"
    row = comparison.query(root, **opts, currency="RSD")["currencies"][0]
    assert row["has_records"] == {"baseline": False, "comparison": False}
    assert row["changes"][total] == {"absolute_change": "0.00", "percent_change": None, "reason": "baseline_zero"}


@pytest.mark.parametrize(("options", "code"), [
    ({}, "invalid_filter"), ({"with_start": "2026-01-01"}, "invalid_filter"),
    ({"with_year": "2026", "with_month": "2026-05"}, "invalid_filter"),
    ({"with_month": "2026-13"}, "invalid_date"),
    ({"with_start": "2026-02-01", "with_end": "2026-01-01"}, "invalid_filter"),
    ({"with_year": "2026", "basis": "bill-date"}, "invalid_filter"),
    ({"with_year": "2026", "provider": "Missing"}, "provider_not_found"),
    ({"with_year": "2026", "category": "bad"}, "invalid_uuid"),
    ({"with_year": "2026", "currency": "ZZZ"}, "invalid_currency"),
])
def test_comparison_rejects_invalid_arguments(root, options, code):
    with pytest.raises(ModuleError) as error:
        comparison.query(root, year="2025", **options)
    assert error.value.code == code
