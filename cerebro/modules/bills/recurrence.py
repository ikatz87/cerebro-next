"""Calendar-only recurrence calculations anchored to the original day."""

from calendar import monthrange
from datetime import date


MONTH_STEPS = {"monthly": 1, "quarterly": 3, "yearly": 12}


def occurrences(anchor, frequency, lower, upper):
    """Yield scheduled dates within the inclusive bounds in chronological order."""
    step = MONTH_STEPS[frequency]
    origin = anchor.year * 12 + anchor.month - 1
    first = lower.year * 12 + lower.month - 1
    last = upper.year * 12 + upper.month - 1
    offset = max(0, (first - origin + step - 1) // step) * step
    for month_index in range(origin + offset, last + 1, step):
        year, zero_based_month = divmod(month_index, 12)
        month = zero_based_month + 1
        due = date(year, month, min(anchor.day, monthrange(year, month)[1]))
        if lower <= due <= upper:
            yield due
