"""The nine rule checks (docs/detection.md). Each takes the whole book of cached
transactions and returns what it found; none of them reads QuickBooks or the answer key."""

import math
from collections import defaultdict
from collections.abc import Callable, Iterator

from app.detection.catalog import Limits
from app.detection.rows import OUTGOING, Book, Hit, Row

DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def money(amount) -> str:
    return f"${amount:,.2f}"


def _ref(row: Row) -> str:
    return row.doc_number or row.txn_id or f"{row.qbo_type} {row.qbo_id}"


def duplicate_payment(book: Book, limits: Limits) -> Iterator[Hit]:
    """The same vendor charged the same amount again within 7 days. The later one is
    flagged, next to the earlier one."""
    for rows in book.vendor_charges.values():
        for i, row in enumerate(rows):
            for earlier in reversed(rows[:i]):
                gap = (row.date - earlier.date).days
                if gap > limits.duplicate_days:
                    break
                if earlier.kind == row.kind and earlier.amount == row.amount:
                    same_ref = row.doc_number and row.doc_number == earlier.doc_number
                    yield Hit(
                        "duplicate_payment",
                        row,
                        f"{row.party} was charged {money(row.amount)} {gap} days after "
                        f"{_ref(earlier)} for the same amount"
                        + (", with the same reference." if same_ref else "."),
                        [earlier],
                        {"days_apart": gap, "earlier_ref": earlier.doc_number},
                    )
                    break


def split_under_limit(book: Book, limits: Limits) -> Iterator[Hit]:
    """Two or more charges from one vendor within 7 days, each just under the approval
    limit, so together they needed two approvers (FIN-01, Section 3)."""
    low = limits.approval_limit * (1 - limits.split_band)
    for rows in book.vendor_charges.values():
        near = [r for r in rows if low <= r.amount <= limits.approval_limit]
        for row in near:
            group = [r for r in near if abs((r.date - row.date).days) <= limits.split_days]
            if len(group) < 2:
                continue
            total = sum(r.amount for r in group)
            yield Hit(
                "split_under_limit",
                row,
                f"{len(group)} charges from {row.party} within {limits.split_days} days, each "
                f"under {money(limits.approval_limit)}, total {money(total)}: as one purchase "
                "it needs the Controller and the CEO.",
                [r for r in group if r is not row],
                {"total": str(total), "count": len(group)},
            )


def missing_approval(book: Book, limits: Limits) -> Iterator[Hit]:
    """No approver in the private note, or one approver for an amount over the limit."""
    for row in book.rows:
        if row.kind not in OUTGOING:
            continue
        approvers = set(row.approved_by)
        if not approvers:
            reason = "The private note names no approver (FIN-01, Section 5)."
        elif row.amount > limits.approval_limit and len(approvers) < 2:
            reason = (
                f"{money(row.amount)} is over {money(limits.approval_limit)} and needs two "
                f"approvers; the note names only {row.approved_by[0]}."
            )
        else:
            continue
        bill = book.linked_bill(row)
        yield Hit(
            "missing_approval",
            row,
            reason,
            [bill] if bill else [],
            {"approved_by": list(row.approved_by)},
        )


def same_person(book: Book, limits: Limits) -> Iterator[Hit]:
    """The person who entered the transaction also approved it (FIN-01, Section 4)."""
    for row in book.rows:
        if row.kind in OUTGOING and row.entered_by and row.entered_by in row.approved_by:
            yield Hit(
                "same_person",
                row,
                f"{row.entered_by} entered this {row.kind.lower()} and approved it.",
                details={"person": row.entered_by},
            )


def _percentile(values: list, pct: int):
    """Nearest-rank percentile."""
    ordered = sorted(values)
    return ordered[max(0, math.ceil(pct / 100 * len(ordered)) - 1)]


def new_vendor_large(book: Book, limits: Limits) -> Iterator[Hit]:
    """A vendor's first charge, when the vendor is new and the amount is among the
    largest the company pays (VEN-01, Section 4)."""
    if not book.charges:
        return
    top = _percentile([r.amount for r in book.charges], limits.new_vendor_percentile)
    for rows in book.vendor_charges.values():
        first = rows[0]
        if (first.date - book.start).days < limits.new_vendor_after_days:
            continue  # there from the start: not new
        if first.category in limits.contract_categories:
            continue
        if first.amount >= top:
            yield Hit(
                "new_vendor_large",
                first,
                f"First charge from {first.party}, a new vendor: {money(first.amount)}, "
                f"in the top {100 - limits.new_vendor_percentile}% of amounts (from "
                f"{money(top)}). Check the W-9 is on file and the Controller has reviewed it.",
                details={"threshold": str(top)},
            )


def weekend_payment(book: Book, limits: Limits) -> Iterator[Hit]:
    """A bill payment on a Saturday or Sunday, or a charge on a weekend from a vendor
    that is otherwise only ever charged on weekdays (FIN-02, Section 5)."""
    for row in book.rows:
        if not row.weekend:
            continue
        day = DAY_NAMES[row.date.weekday()]
        if row.kind == "BillPayment":
            bill = book.linked_bill(row)
            yield Hit(
                "weekend_payment",
                row,
                f"Bill payment to {row.party} released on a {day}; payments are released "
                "on the Thursday run, never at weekends.",
                [bill] if bill else [],
                {"day": day},
            )
        elif row.kind == "Expense" and row.charge:
            history = book.others(row)
            weekends = sum(r.weekend for r in history)
            if _rare(weekends, history, limits):
                yield Hit(
                    "weekend_payment",
                    row,
                    f"{row.party} was charged on a {day}; "
                    + _habit(weekends, len(history), "on weekdays"),
                    details={"day": day, "history": len(history), "weekend_before": weekends},
                )


def _rare(count: int, history: list[Row], limits: Limits) -> bool:
    """A vendor's habit: enough history, and this is at most a rare exception to it."""
    return len(history) >= limits.min_history and count <= limits.habit_share * len(history)


def _habit(exceptions: int, total: int, habit: str) -> str:
    if exceptions == 0:
        return f"its other {total} charges were all {habit}."
    return f"{total - exceptions} of its other {total} charges were {habit}."


def round_amount(book: Book, limits: Limits) -> Iterator[Hit]:
    """A round amount from a vendor whose other charges are almost never round."""
    for row in book.charges:
        if row.amount < limits.round_from or row.amount % limits.round_unit:
            continue
        history = book.others(row)
        rounds = sum(r.amount % limits.round_unit == 0 for r in history)
        if _rare(rounds, history, limits):
            yield Hit(
                "round_amount",
                row,
                f"{money(row.amount)} is a round amount from {row.party}; "
                + _habit(rounds, len(history), "not round"),
                details={"history": len(history), "round_before": rounds},
            )


def payment_no_bill(book: Book, limits: Limits) -> Iterator[Hit]:
    """A payment to a vendor that pays no bill (FIN-02, Section 4)."""
    for row in book.rows:
        if row.kind in ("BillPayment", "Expense") and row.unlinked_payment:
            yield Hit(
                "payment_no_bill",
                row,
                f"{money(row.amount)} paid to {row.party} with no bill to match"
                + (f" ({row.memo})." if row.memo else "."),
            )


def budget_overrun(book: Book, limits: Limits) -> Iterator[Hit]:
    """The charge that takes a category over its monthly budget (FIN-04, Section 3)."""
    months: dict[tuple, list[Row]] = defaultdict(list)
    for row in book.charges:
        if row.category in limits.budgets:
            months[(row.category, row.date.year, row.date.month)].append(row)
    for (category, year, month), rows in months.items():
        budget = limits.budgets[category]
        running = 0
        for row in rows:
            running += row.amount
            if running > budget:
                total = sum(r.amount for r in rows)
                share = total / budget
                yield Hit(
                    "budget_overrun",
                    row,
                    f"Takes {category} to {money(running)} in {row.date:%B %Y}, over its "
                    f"{money(budget)} monthly budget; the month ends at {money(total)} "
                    f"({share:.0%}).",
                    details={
                        "category": category,
                        "month": f"{year}-{month:02d}",
                        "budget": str(budget),
                        "month_to_date": str(running),
                        "month_total": str(total),
                    },
                    severity="high" if share > limits.budget_high else None,
                )
                break


RULES: dict[str, Callable[[Book, Limits], Iterator[Hit]]] = {
    "duplicate_payment": duplicate_payment,
    "split_under_limit": split_under_limit,
    "missing_approval": missing_approval,
    "same_person": same_person,
    "new_vendor_large": new_vendor_large,
    "weekend_payment": weekend_payment,
    "round_amount": round_amount,
    "payment_no_bill": payment_no_bill,
    "budget_overrun": budget_overrun,
}
