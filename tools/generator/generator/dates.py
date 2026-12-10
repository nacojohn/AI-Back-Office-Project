"""Calendar helpers: months in the period, business days and paydays."""

import calendar
from datetime import date, timedelta

from .config import BANK_HOLIDAYS, END, START, TRAIN_MONTHS

ONE_DAY = timedelta(days=1)


def months() -> list[tuple[int, int]]:
    out, y, m = [], START.year, START.month
    while date(y, m, 1) <= END:
        out.append((y, m))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def month_index(d: date) -> int:
    """1 for the first month of the period, 18 for the last."""
    return (d.year - START.year) * 12 + d.month - START.month + 1


def month_of(index: int) -> tuple[int, int]:
    return months()[index - 1]


def in_test_window(d: date) -> bool:
    return month_index(d) > TRAIN_MONTHS


def last_day(y: int, m: int) -> date:
    return date(y, m, calendar.monthrange(y, m)[1])


def is_business_day(d: date) -> bool:
    return d.weekday() < 5 and d not in BANK_HOLIDAYS


def on_or_before_business(d: date) -> date:
    while not is_business_day(d):
        d -= ONE_DAY
    return d


def on_or_after_business(d: date) -> date:
    while not is_business_day(d):
        d += ONE_DAY
    return d


def days_in_month(y: int, m: int) -> list[date]:
    return [date(y, m, day) for day in range(1, last_day(y, m).day + 1)]


def business_days(y: int, m: int) -> list[date]:
    return [d for d in days_in_month(y, m) if is_business_day(d)]


def weekend_days(y: int, m: int) -> list[date]:
    return [d for d in days_in_month(y, m) if d.weekday() >= 5]


def paydays() -> list[date]:
    """FIN-07, Section 2: the 15th and the last day, moved back to a business day."""
    out = []
    for y, m in months():
        out.append(on_or_before_business(date(y, m, 15)))
        out.append(on_or_before_business(last_day(y, m)))
    return out


def payment_run(bill_date: date, due: date) -> date:
    """The Thursday payment run: the last Thursday on or before the due date that is after
    the bill date, else the first Thursday after the bill date. A Thursday holiday moves the
    run to the Wednesday before (or the Friday after, if Wednesday is too early)."""
    d = due
    while d.weekday() != 3:
        d -= ONE_DAY
    if d <= bill_date:
        d = bill_date + ONE_DAY
        while d.weekday() != 3:
            d += ONE_DAY
    if not is_business_day(d):
        d = d - ONE_DAY if d - ONE_DAY > bill_date else d + ONE_DAY
    return d
