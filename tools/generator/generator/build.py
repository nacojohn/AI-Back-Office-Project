"""Builds every transaction: normal activity, then planted anomalies and decoys.

Normal rows follow the rules in policy.py and docs/generator.md. Each anomaly breaks exactly
one of the detector's checks; each decoy looks suspicious but is allowed.
"""

from __future__ import annotations

import math
import random
from collections import defaultdict
from collections.abc import Callable
from datetime import date, timedelta

from . import config as C
from .dates import (
    business_days,
    days_in_month,
    in_test_window,
    last_day,
    month_index,
    month_of,
    months,
    on_or_after_business,
    on_or_before_business,
    paydays,
    payment_run,
    weekend_days,
)
from .model import Txn
from .parties import (
    COUNTER_SALES,
    CUSTOMERS,
    INSURER,
    INTERNET,
    INV,
    INVOICE_MEMOS,
    NEW_VENDOR_NAMES,
    PAYROLL,
    POWER,
    RENT,
    RETAINER,
    SUBSCRIPTIONS,
    VARIABLE_VENDORS,
    WATER,
    Vendor,
    usd,
)
from .policy import approvers, in_split_band, is_round

MONTHS = (
    "",
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)
DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
OVERRUN_CATEGORIES = (
    "Freight and Delivery",
    "Vehicle Fuel and Maintenance",
    "Repairs and Maintenance",
    "Office Supplies",
    "Marketing",
    "Professional Fees",
)
BUDGETED = ("Bill", "Expense")  # rows that count against a category's monthly budget


def _vendor(name: str) -> Vendor:
    return next(v for v in VARIABLE_VENDORS if v.name == name)


def _established(category: str = INV, kind: str = "bill") -> list[Vendor]:
    return [
        v for v in VARIABLE_VENDORS if v.category == category and v.kind == kind and v.start is None
    ]


def _usable(v: Vendor, d: date) -> bool:
    return (v.weekend_ok or d in business_days(d.year, d.month)) and d <= C.END


def _duplicate_dates(t: Txn) -> list[date]:
    """Dates a duplicate of t can fall on: a bill up to 7 days later, a card charge up to 3."""
    gaps = range(1, 8) if t.type == "Bill" else range(1, 4)
    return [t.date + timedelta(g) for g in gaps if _usable(t.vendor, t.date + timedelta(g))]


class Builder:
    def __init__(self, seed: int):
        self.rng = random.Random(seed)
        self.txns: list[Txn] = []
        self._seq = 0
        self._seen: dict[tuple[str, int], list[date]] = defaultdict(list)
        self._po = 300

    # ---------------------------------------------------------------- basics

    def add(self, t: Txn) -> Txn:
        self._seq += 1
        t.seq = self._seq
        self.txns.append(t)
        if t.type in BUDGETED:
            self._seen[(t.party, t.amount)].append(t.date)
        return t

    def drop(self, t: Txn) -> None:
        self.txns.remove(t)
        if t.type in BUDGETED:
            self._seen[(t.party, t.amount)].remove(t.date)

    def clashes(self, party: str, amount: int, d: date) -> bool:
        """Same vendor and amount within 7 days: the duplicate check would fire."""
        return any(abs((d - x).days) <= 7 for x in self._seen[(party, amount)])

    def amount_for(self, v: Vendor, scale: float = 1.0) -> int:
        for _ in range(1000):
            cents = round(self.rng.triangular(v.low, v.high) * scale)
            if v.round_amounts:
                cents = max(5_000, round(cents / 5_000) * 5_000)
            elif is_round(cents):
                continue
            if not in_split_band(cents):
                return cents
        raise RuntimeError(f"no usable amount for {v.name}")

    def scaled(self, base: int, low: float, high: float) -> int:
        """A non-round amount of base times a factor in [low, high], outside the split band."""
        for _ in range(1000):
            cents = round(base * self.rng.uniform(low, high))
            if not is_round(cents) and not in_split_band(cents):
                return cents
        raise RuntimeError(f"no usable amount near {base} x {low}-{high}")

    def valid_days(self, v: Vendor, y: int, m: int) -> list[date]:
        days = days_in_month(y, m) if v.weekend_ok else business_days(y, m)
        return [d for d in days if v.start is None or d >= v.start]

    def free_date(self, v: Vendor, y: int, m: int, amount: int) -> date | None:
        days = self.valid_days(v, y, m)
        for _ in range(25 if days else 0):
            d = self.rng.choice(days)
            if not self.clashes(v.name, amount, d):
                return d
        return None

    def date_for(self, v: Vendor, y: int, m: int, amount: int) -> date:
        d = self.free_date(v, y, m, amount)
        if d is None:
            raise RuntimeError(f"no free date for {v.name} in {y}-{m:02d}")
        return d

    def next_po(self, d: date) -> str:
        self._po += 1
        return f"{d.year}-{self._po}"

    def memo_for(self, v: Vendor, d: date) -> str:
        if not v.memos:
            return ""
        return self.rng.choice(v.memos).format(
            po=self.next_po(d),
            pro=self.rng.randint(1_000_000, 9_999_999),
            truck=self.rng.randint(1, 6),
            mon=MONTHS[d.month],
        )

    def outgoing(
        self,
        v: Vendor,
        d: date,
        amount: int,
        memo: str | None = None,
        *,
        kind: str | None = None,
        entered: str | None = None,
        approved: tuple[str, ...] | None = None,
        method: str | None = None,
        due: date | None = None,
        ref: str | None = None,
        locked: bool = False,
    ) -> Txn:
        """A Bill or Expense: money going out, with FIN-01 approvers unless given."""
        kind = kind or ("Bill" if v.kind == "bill" else "Expense")
        if entered is None:
            bill_clerk = C.LUIS if self.rng.random() < 0.85 else C.PRIYA
            entered = bill_clerk if kind == "Bill" else C.PRIYA
        t = Txn(
            kind,
            d,
            v.name,
            amount,
            category=v.category,
            ref_no=ref,
            memo=self.memo_for(v, d) if memo is None else memo,
            entered_by=entered,
            approved_by=approvers(v.category, amount) if approved is None else approved,
            vendor=v,
            locked=locked,
        )
        if kind == "Bill":
            t.due = due or d + timedelta(days=v.terms)
        else:
            t.method = method or v.method
        return self.add(t)

    def rows_in(self, category: str, y: int, m: int) -> list[Txn]:
        return [
            t
            for t in self.txns
            if t.type in BUDGETED
            and t.category == category
            and t.date.year == y
            and t.date.month == m
        ]

    def spent(self, category: str, y: int, m: int) -> int:
        return sum(t.amount for t in self.rows_in(category, y, m))

    def spread(self, n_train: int, n_test: int, first: int = 1) -> list[tuple[int, int]]:
        """Months for planted rows: n_train in months first..12, n_test in months 13..18."""
        last = len(months())
        picks = [self.rng.randint(first, C.TRAIN_MONTHS) for _ in range(n_train)]
        picks += [self.rng.randint(C.TRAIN_MONTHS + 1, last) for _ in range(n_test)]
        return [month_of(i) for i in picks]

    def pick_in_window(self, y: int, m: int, find: Callable[[int, int], list[Txn]]) -> Txn:
        """A row from find(y, m), falling back to other months in the same window."""
        test = month_index(date(y, m, 1)) > C.TRAIN_MONTHS
        window = [i for i in range(1, len(months()) + 1) if (i > C.TRAIN_MONTHS) == test]
        self.rng.shuffle(window)
        for ym in [(y, m), *(month_of(i) for i in window)]:
            pool = find(*ym)
            if pool:
                return self.rng.choice(pool)
        raise RuntimeError(f"no candidate row near {y}-{m:02d}")

    def fits(self, category: str, d: date, amount: int) -> bool:
        """Room under the budget for a planted row, counting only rows trimming can't remove."""
        budget = C.MONTHLY_BUDGETS.get(category)
        if budget is None:
            return True
        locked = sum(t.amount for t in self.rows_in(category, d.year, d.month) if t.locked)
        return locked + amount <= budget

    def other_month(self, y: int, m: int) -> tuple[int, int]:
        """A random month in the same window (tuning or scoring) as y-m."""
        if month_index(date(y, m, 1)) > C.TRAIN_MONTHS:
            return self.spread(0, 1)[0]
        return self.spread(1, 0)[0]

    def unlocked(self, y: int, m: int, kind: str) -> list[Txn]:
        return [
            t
            for t in self.txns
            if t.type == kind
            and not t.locked
            and t.label is None
            and t.date.year == y
            and t.date.month == m
        ]

    # ---------------------------------------------------------------- build

    def build(self) -> list[Txn]:
        self.recurring()
        self.insurance()
        self.standing_orders()
        self.december_orders()
        overrun_slots = self.pick_overrun_slots()
        self.fill_budgets(overrun_slots)

        self.plant_duplicates()
        self.plant_splits()
        self.plant_new_vendors()
        self.plant_spikes()
        self.plant_unusual()
        self.plant_weekend_expenses()
        self.plant_round_amounts()
        self.plant_same_person_expenses()
        self.trim_to_budget()
        self.plant_overruns(overrun_slots)

        self.bill_payments()
        self.plant_missing_approvals()
        self.plant_payments_without_bills()
        self.plant_weekend_bill_payments()

        self.payroll()
        self.sales()
        self.pick_decoys()
        self.finalize()
        return self.txns

    # ---------------------------------------------------------------- normal activity

    def recurring(self) -> None:
        """Rent, utilities, subscriptions and the accountant's retainer, every month."""
        for y, m in months():
            name = MONTHS[m]
            self.outgoing(
                RENT,
                on_or_after_business(date(y, m, 1)),
                RENT.low,
                f"{name} rent, South Bend facility",
                ref=f"LPG-{y}-{m:02d}",
                due=date(y, m, 5),
                locked=True,
            )
            season = 1.35 if m in (12, 1, 2) else 1.15 if m in (6, 7, 8) else 1.0
            power = round(self.rng.uniform(usd(1150), usd(1450)) * season)
            water = self.rng.randint(WATER.low, WATER.high)
            power += 37 if is_round(power) else 0
            water += 13 if is_round(water) else 0
            self.outgoing(
                POWER,
                on_or_after_business(date(y, m, 18)),
                power,
                f"Electric and gas, {name} service",
                locked=True,
            )
            self.outgoing(
                WATER,
                on_or_after_business(date(y, m, 22)),
                water,
                f"Water and sewer, {name}",
                locked=True,
            )
            self.outgoing(
                INTERNET, date(y, m, 12), INTERNET.low, f"Internet service, {name}", locked=True
            )
            for v, day in SUBSCRIPTIONS:
                self.outgoing(
                    v, date(y, m, day), v.low, f"{v.name} subscription, {name}", locked=True
                )
            self.outgoing(
                RETAINER,
                on_or_after_business(date(y, m, 5)),
                RETAINER.low,
                f"Monthly bookkeeping review retainer, {name}",
                locked=True,
            )

    def fill_budgets(self, overrun_slots: list[tuple[str, int]]) -> None:
        """Draw variable spending until each category reaches 72-90% of its budget
        (90-95% in months chosen for a planted overrun)."""
        slots = set(overrun_slots)
        categories = sorted({v.category for v in VARIABLE_VENDORS})
        for y, m in months():
            idx = month_index(date(y, m, 1))
            for cat in categories:
                high = (cat, idx) in slots
                share = self.rng.uniform(0.90, 0.95) if high else self.rng.uniform(0.72, 0.90)
                self.fill(cat, y, m, share)

    def fill(self, category: str, y: int, m: int, share: float) -> None:
        left = int(C.MONTHLY_BUDGETS[category] * share) - self.spent(category, y, m)
        vendors = [
            v for v in VARIABLE_VENDORS if v.category == category and self.valid_days(v, y, m)
        ]
        weights = [v.weight for v in vendors]
        misses = 0
        while misses < 12:
            v = self.rng.choices(vendors, weights)[0]
            amount = self.amount_for(v)
            d = self.free_date(v, y, m, amount) if amount <= left else None
            if d is None:
                misses += 1
                continue
            self.outgoing(v, d, amount)
            left -= amount

    def bill_payments(self) -> None:
        """Each bill is paid in full on the Thursday run, with the bill's approvers."""
        for bill in sorted(
            (t for t in self.txns if t.type == "Bill"), key=lambda t: (t.date, t.seq)
        ):
            d = payment_run(bill.date, bill.due)
            if d > C.END:
                continue  # still open at the end of the period
            p = self.add(
                Txn(
                    "BillPayment",
                    d,
                    bill.party,
                    bill.amount,
                    linked=bill,
                    method=bill.vendor.method,
                    memo="Thursday payment run",
                    entered_by=C.PRIYA,
                    approved_by=bill.approved_by,
                    vendor=bill.vendor,
                )
            )
            bill.payment = p
            if bill.label:
                bill.related.append(p)
                p.locked = True

    def payroll(self) -> None:
        """FIN-07: paid on the 15th and the last day; Grace Kim prepares, Adaeze Okafor
        reviews and Daniel Whitaker approves."""
        days = paydays()
        regular = [i for i, d in enumerate(days) if d.month != 12]
        train = [i for i in regular if not in_test_window(days[i])]
        test = [i for i in regular if in_test_window(days[i])]
        hires = [self.rng.choice(train), self.rng.choice(test)]
        same = [
            self.rng.choice([i for i in train if i not in hires]),
            self.rng.choice([i for i in test if i not in hires]),
        ]

        base = amount = usd(49_200)
        after_bonus = False
        for i, d in enumerate(days):
            if i in hires:
                base = round(base * self.rng.uniform(1.055, 1.07))
                amount = base
            elif i:
                amount = round(
                    amount * (1 + self.rng.uniform(-0.018, 0.018)) + 0.1 * (base - amount)
                )
            first, end = (1, 15) if d.day <= 15 else (16, last_day(d.year, d.month).day)
            memo = (
                f"Payroll for {MONTHS[d.month][:3]} {first}-{end}, "
                "paid from First Lakes Bank payroll account"
            )
            run = amount
            bonus = d.month == 12 and d.day <= 15
            if bonus:
                run += round(amount * 24 / 52)  # one week's pay
                memo += "; includes annual employee bonus (FIN-07, Section 5)"
            elif after_bonus:
                memo += "; regular pay after the Dec 15 bonus"
            if i in hires:
                memo += "; two warehouse hires started, change over 5% explained by Adaeze Okafor"
            run += 41 if is_round(run) else 0
            t = self.outgoing(PAYROLL, d, run, memo, entered=C.GRACE, locked=True)
            after_bonus = bonus
            if bonus:
                t.mark(
                    "decoy", None, "December payroll includes the annual bonus (FIN-07, Section 5)"
                )
            elif i in hires:
                t.mark(
                    "decoy", None, "Payroll up more than 5% after two hires, explained in the memo"
                )
            elif i in same:
                t.approved_by = (C.GRACE, C.DANIEL)
                t.mark(
                    "anomaly",
                    "same_person",
                    "Grace Kim prepared and approved this payroll (FIN-07, Section 3)",
                )

    def sales(self) -> None:
        """Invoices, customer payments and twice-monthly counter-sales deposits."""
        invoice_no = 10001
        for y, m in months():
            batch = []
            for c in CUSTOMERS:
                for _ in range(self.poisson(c.rate)):
                    d = self.rng.choice(business_days(y, m))
                    batch.append((d, c.name, c, self.rng.randint(c.low, c.high)))
            batch.sort(key=lambda b: (b[0], b[1]))
            for d, name, c, amount in batch:
                inv = self.add(
                    Txn(
                        "Invoice",
                        d,
                        name,
                        amount,
                        ref_no=f"INV-{invoice_no}",
                        due=d + timedelta(days=30),
                        entered_by=C.PRIYA,
                        memo=self.rng.choice(INVOICE_MEMOS).format(mon=MONTHS[m]),
                    )
                )
                invoice_no += 1
                paid = on_or_after_business(d + timedelta(self.rng.randint(c.pay_min, c.pay_max)))
                if paid > C.END:
                    continue
                method = self.rng.choice(c.methods)
                memo = (
                    f"Check {self.rng.randint(1000, 9999)}"
                    if method == "Check"
                    else ("Paid in full")
                )
                self.add(
                    Txn(
                        "Payment",
                        paid,
                        name,
                        amount,
                        linked=inv,
                        method=method,
                        memo=memo,
                        entered_by=C.PRIYA,
                    )
                )
            fridays = [d for d in days_in_month(y, m) if d.weekday() == 4]
            for friday in (fridays[1], fridays[3]):
                self.add(
                    Txn(
                        "Deposit",
                        on_or_before_business(friday),
                        COUNTER_SALES,
                        self.rng.randint(usd(600), usd(1800)),
                        memo="Counter sales, cash and checks",
                        entered_by=C.PRIYA,
                    )
                )

    def poisson(self, lam: float) -> int:
        limit, k, p = math.exp(-lam), 0, 1.0
        while True:
            p *= self.rng.random()
            if p < limit:
                return k
            k += 1

    # ---------------------------------------------------------------- decoys

    def insurance(self) -> None:
        d = on_or_after_business(date(2026, 3, 2))
        self.outgoing(
            INSURER, d, INSURER.low, "Annual business insurance premium, Apr 2026 to Mar 2027"
        ).mark("decoy", None, "Annual insurance premium, paid once each March (FIN-04, Section 2)")

    def standing_orders(self) -> None:
        v = _vendor("Northern Tissue Mills")
        for start in (date(2025, 9, 8), date(2026, 8, 3)):
            for k in range(3):
                self.outgoing(
                    v,
                    start + timedelta(days=14 * k),
                    usd(3412.50),
                    "Standing order, jumbo roll tissue, every two weeks",
                ).mark(
                    "decoy",
                    None,
                    "Standing order: same vendor and amount every 14 days, not a duplicate",
                )

    def december_orders(self) -> None:
        for y in (2025, 2026):
            for v in self.rng.sample(_established(), 3):
                amount = self.amount_for(v, scale=self.rng.uniform(1.7, 2.0))
                d = self.date_for(v, y, 12, amount)
                self.outgoing(v, d, amount, f"Holiday stock-up: {self.memo_for(v, d)}").mark(
                    "decoy", None, "Seasonal December order, larger than usual for this vendor"
                )

    def pick_decoys(self) -> None:
        subscription_names = [v.name for v, _ in SUBSCRIPTIONS]
        subs = [t for t in self.txns if t.party in subscription_names]
        for t in self.rng.sample(subs, 12):
            t.mark("decoy", None, "Monthly subscription: same vendor and amount every month")
        rent = [t for t in self.txns if t.party == RENT.name and t.type == "Bill"]
        for t in self.rng.sample(rent, 4):
            t.mark(
                "decoy",
                None,
                "Monthly rent: a round amount every month",
                [t.payment] if t.payment else [],
            )
        fuel = [
            t
            for t in self.txns
            if t.party == "Lincolnway Fuel Center" and t.date.weekday() >= 5 and t.label is None
        ]
        for t in self.rng.sample(fuel, 6):
            t.mark("decoy", None, "Fuel station: weekend charges are normal for this vendor")

    # ---------------------------------------------------------------- anomalies

    def plant_duplicates(self) -> None:
        kinds = ["Bill"] * 6 + ["Expense"] * 4
        self.rng.shuffle(kinds)
        for (y, m), kind in zip(self.spread(6, 4), kinds, strict=True):

            def find(yy: int, mm: int, kind: str = kind) -> list[Txn]:
                # The original is locked and the copy added, so both must fit the budget.
                return [
                    t
                    for t in self.unlocked(yy, mm, kind)
                    if _duplicate_dates(t)
                    and self.fits(t.category, t.date, 2 * t.amount)
                    and self.fits(t.category, t.date + timedelta(7), 2 * t.amount)
                ]

            orig = self.pick_in_window(y, m, find)
            d = self.rng.choice(_duplicate_dates(orig))
            orig.locked = True
            dup = self.outgoing(
                orig.vendor,
                d,
                orig.amount,
                orig.memo,
                kind=kind,
                approved=orig.approved_by,
                method=orig.method,
            )
            gap = (d - orig.date).days
            if kind == "Bill":
                dup.dup_of = orig
                dup.dup_style = self.rng.choice(("suffix", "swap", "nodash"))
                note = (
                    f"Same vendor and amount as the related bill {gap} days earlier; "
                    "reference slightly changed"
                )
            else:
                note = f"Same vendor and amount as the related expense {gap} days earlier"
            dup.mark("anomaly", "duplicate_payment", note, [orig])

    def plant_splits(self) -> None:
        sizes = [2, 2, 3, 2, 2]
        for (y, m), size in zip(self.spread(3, 2), sizes, strict=True):
            v = self.rng.choice(_established())
            d = self.rng.choice(business_days(y, m))
            memo = self.memo_for(v, d)
            amounts: set[int] = set()
            while len(amounts) < size:
                cents = self.rng.randint(C.SPLIT_BAND[0], C.SPLIT_BAND[1] - 1)
                if not is_round(cents) and not self.clashes(v.name, cents, d):
                    amounts.add(cents)
            rows = [self.outgoing(v, d, cents, memo) for cents in sorted(amounts)]
            for r in rows:
                r.mark(
                    "anomaly",
                    "split_under_limit",
                    f"{size} bills from one vendor on one day, each just under the $5,000 "
                    "two-approver limit (FIN-01)",
                    [o for o in rows if o is not r],
                )

    def plant_new_vendors(self) -> None:
        names = self.rng.sample(NEW_VENDOR_NAMES, 10)
        for (y, m), (name, prefix) in zip(self.spread(6, 4, first=2), names, strict=True):
            d = self.rng.choice(business_days(y, m))
            v = Vendor(
                name,
                prefix,
                INV,
                usd(15_000),
                usd(25_000),
                method=self.rng.choice(("ACH", "Check")),
                terms=self.rng.choice((15, 30)),
                start=d,
            )
            self.outgoing(
                v,
                d,
                self.amount_for(v),
                f"Opening order, bulk janitorial stock, PO {self.next_po(d)}",
            ).mark(
                "anomaly",
                "new_vendor_large",
                "First payment to a new vendor, in the top 5% of amounts",
            )

    def plant_spikes(self) -> None:
        pool = [*_established(), _vendor("Michiana Courier")]
        for y, m in self.spread(6, 4, first=4):
            v = self.rng.choice(pool)
            amount = self.scaled(v.mean, 3.0, 6.0)
            d = self.date_for(v, y, m, amount)
            self.outgoing(v, d, amount).mark(
                "anomaly",
                "amount_spike",
                f"About {amount / v.mean:.1f} times this vendor's usual amount",
            )

    def plant_unusual(self) -> None:
        for y, m in self.spread(6, 4):
            v = self.rng.choice(_established())
            amount = self.scaled(v.mean, 1.8, 2.5)
            d = self.date_for(v, y, m, amount)
            self.outgoing(
                v,
                d,
                amount,
                f"Rush card purchase: {self.memo_for(v, d)}",
                kind="Expense",
                method="Card",
            ).mark(
                "anomaly",
                "unusual_combination",
                "Card expense from a vendor that always sends bills, about twice its usual amount",
            )

    def plant_weekend_expenses(self) -> None:
        pool = [
            v
            for v in VARIABLE_VENDORS
            if v.kind == "expense" and not v.weekend_ok and v.start is None
        ]
        for y, m in self.spread(4, 3):
            v = self.rng.choice(pool)
            amount = self.amount_for(v)
            while not self.fits(v.category, date(y, m, 1), amount):
                y, m = self.other_month(y, m)
            days = [d for d in weekend_days(y, m) if not self.clashes(v.name, amount, d)]
            d = self.rng.choice(days)
            self.outgoing(v, d, amount).mark(
                "anomaly",
                "weekend_payment",
                f"Weekday-only vendor charged on a {DAY_NAMES[d.weekday()]}",
            )

    def plant_round_amounts(self) -> None:
        for y, m in self.spread(6, 4):
            v = self.rng.choice(_established())
            first = -(-max(v.low, usd(1000)) // usd(500)) * usd(500)
            options = [c for c in range(first, v.high + 1, usd(500)) if not in_split_band(c)]
            amount = self.rng.choice(options)
            d = self.date_for(v, y, m, amount)
            self.outgoing(v, d, amount).mark(
                "anomaly",
                "round_amount",
                "Round amount from a vendor that never bills round numbers",
            )

    def plant_same_person_expenses(self) -> None:
        office = [_vendor("Paperclip Office Supply"), _vendor("Bulk Breakroom Co.")]
        fleet = [_vendor("Tri-County Fleet Parts")]
        plan = [(C.ADAEZE, office)] * 5 + [(C.MARCUS, fleet)] * 3
        self.rng.shuffle(plan)
        for (y, m), (person, vendors) in zip(self.spread(5, 3), plan, strict=True):
            v = self.rng.choice(vendors)
            amount = self.amount_for(v)
            while not self.fits(v.category, date(y, m, 1), amount):
                y, m = self.other_month(y, m)
            d = self.date_for(v, y, m, amount)
            self.outgoing(v, d, amount, entered=person, approved=(person,)).mark(
                "anomaly", "same_person", f"{person} entered and approved this expense"
            )

    def trim_to_budget(self) -> None:
        """Planted rows add spending; remove normal rows so no category goes over budget
        by accident. Only planted overruns may cross a budget."""
        for y, m in months():
            for cat, budget in C.MONTHLY_BUDGETS.items():
                rows = self.rows_in(cat, y, m)
                total = sum(t.amount for t in rows)
                while total > budget:
                    pool = [t for t in rows if not t.locked]
                    if not pool:
                        raise RuntimeError(f"{cat} {y}-{m:02d} over budget, nothing to remove")
                    t = self.rng.choice(pool)
                    rows.remove(t)
                    self.drop(t)
                    total -= t.amount

    def pick_overrun_slots(self) -> list[tuple[str, int]]:
        slots: set[tuple[str, int]] = set()
        for lo, hi, n in ((1, C.TRAIN_MONTHS, 6), (C.TRAIN_MONTHS + 1, len(months()), 4)):
            while sum(1 for _, i in slots if lo <= i <= hi) < n:
                slots.add((self.rng.choice(OVERRUN_CATEGORIES), self.rng.randint(lo, hi)))
        return sorted(slots)

    def plant_overruns(self, slots: list[tuple[str, int]]) -> None:
        """The last row of the month that takes the category past its budget."""
        for cat, idx in slots:
            y, m = month_of(idx)
            budget = C.MONTHLY_BUDGETS[cat]
            v = self.rng.choice(
                [v for v in VARIABLE_VENDORS if v.category == cat and self.valid_days(v, y, m)]
            )
            d = on_or_before_business(last_day(y, m))
            before = sum(t.amount for t in self.rows_in(cat, y, m) if t.date <= d)
            need = budget - before + round(budget * self.rng.uniform(0.04, 0.12))
            if v.round_amounts:
                amount = -(-need // 5_000) * 5_000
            else:
                amount = need + self.rng.randint(1, 99)
                amount += 1 if is_round(amount) else 0
            while self.clashes(v.name, amount, d):
                amount += 5_000 if v.round_amounts else 1
            t = self.outgoing(v, d, amount)
            total = self.spent(cat, y, m)
            t.mark(
                "anomaly",
                "budget_overrun",
                f"Takes {cat} to ${total / 100:,.2f} in {MONTHS[m]} {y}, over its "
                f"${budget / 100:,.0f} monthly budget (FIN-04, Section 2)",
            )

    def plant_missing_approvals(self) -> None:
        def find(y: int, m: int) -> list[Txn]:
            return [
                p
                for p in self.txns
                if p.type == "BillPayment"
                and p.label is None
                and p.linked.label is None
                and p.amount > C.APPROVAL_LIMIT
                and p.date.year == y
                and p.date.month == m
            ]

        for y, m in self.spread(6, 4):
            p = self.pick_in_window(y, m, find)
            p.approved_by = (C.ADAEZE,)
            p.mark(
                "anomaly",
                "missing_approval",
                f"${p.amount / 100:,.2f} payment with one approver; over $5,000 needs two (FIN-01)",
                [p.linked],
            )

    def plant_payments_without_bills(self) -> None:
        pool = [
            *_established(),
            _vendor("Crossroads Freight Lines"),
            _vendor("Bendix Facility Services"),
        ]
        for y, m in self.spread(6, 4):
            v = self.rng.choice(pool)
            d = self.rng.choice([d for d in business_days(y, m) if d.weekday() == 3])
            amount = self.amount_for(v)
            p = self.add(
                Txn(
                    "BillPayment",
                    d,
                    v.name,
                    amount,
                    method=v.method,
                    memo="Thursday payment run",
                    entered_by=C.PRIYA,
                    approved_by=approvers(v.category, amount),
                    vendor=v,
                    linked_ref_text="",  # a reference matching no bill, set in finalize()
                )
            )
            p.mark("anomaly", "payment_no_bill", "Bill payment whose linked_ref matches no bill")

    def plant_weekend_bill_payments(self) -> None:
        def find(y: int, m: int) -> list[Txn]:
            return [
                p
                for p in self.txns
                if p.type == "BillPayment"
                and p.label is None
                and p.linked is not None
                and p.linked.label is None
                and not p.vendor.weekend_ok
                and p.date.weekday() == 3
                and p.date + timedelta(2) <= C.END
                and p.date.year == y
                and p.date.month == m
            ]

        for y, m in self.spread(2, 1):
            p = self.pick_in_window(y, m, find)
            p.date += timedelta(days=2)
            p.mark(
                "anomaly", "weekend_payment", "Weekday-only vendor paid on a Saturday", [p.linked]
            )

    # ---------------------------------------------------------------- finish

    def finalize(self) -> None:
        self.assign_bill_refs()
        self.txns.sort(key=lambda t: (t.date, t.seq))
        for i, t in enumerate(self.txns, 1):
            t.txn_id = f"KL-{i:06d}"

    def assign_bill_refs(self) -> None:
        """Vendor invoice numbers rise over time, each vendor in its own format."""
        ordered = sorted(self.txns, key=lambda t: (t.date, t.seq))
        used: set[str] = {t.ref_no for t in ordered if t.ref_no}
        by_vendor: dict[str, list[Txn]] = {}
        for t in ordered:
            if t.type == "Bill" and t.ref_no is None and t.dup_of is None:
                by_vendor.setdefault(t.party, []).append(t)
        spans: dict[str, tuple[int, int]] = {}
        for name, bills in by_vendor.items():
            n = first = self.rng.randint(10_000, 89_999)
            for b in bills:
                n += self.rng.randint(3, 60)
                b.ref_no = self.format_ref(b.vendor, n, b.date)
                used.add(b.ref_no)
            spans[name] = (first, n + 60)

        for t in ordered:
            if t.dup_of is not None:
                t.ref_no = self.dup_ref(t.dup_of.ref_no, t.dup_style, used)
                used.add(t.ref_no)
        for t in ordered:
            if t.linked_ref_text == "":
                lo, hi = spans.get(t.party, (10_000, 99_999))
                ref = None
                while ref is None or ref in used:
                    ref = self.format_ref(t.vendor, self.rng.randint(lo, hi), t.date)
                t.linked_ref_text = ref
                used.add(ref)

    @staticmethod
    def format_ref(v: Vendor, n: int, d: date) -> str:
        if v.ref_style == "plain":
            return f"{v.prefix}{n}"
        if v.ref_style == "year":
            return f"{v.prefix}-{d.year}-{n % 10_000:04d}"
        return f"{v.prefix}-{n}"

    @staticmethod
    def dup_ref(ref: str, style: str, used: set[str]) -> str:
        if style == "swap" and ref[-1] != ref[-2] and ref[-2].isdigit():
            candidate = ref[:-2] + ref[-1] + ref[-2]
        elif style == "nodash" and "-" in ref:
            candidate = ref.replace("-", "", 1)
        else:
            candidate = ref + "-A"
        return candidate if candidate not in used else ref + "-A"
