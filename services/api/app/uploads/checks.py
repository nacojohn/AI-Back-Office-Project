"""Checks every row against the template's Column Guide. Format only: company policy
(approval limits, budgets) is the detector's job, so planted anomalies pass."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from app.uploads.parse import RawRow
from app.uploads.template import (
    AMOUNT,
    CATEGORIES,
    DATE,
    LINKS_TO,
    METHODS,
    PEOPLE,
    REQUIRED,
    TXN_ID,
    TYPES,
    USED_BY,
)

PREVIEW_LIMIT = 200  # problems listed in a preview; counts are always complete


@dataclass(frozen=True)
class Problem:
    row: int
    txn_id: str
    column: str
    problem: str


@dataclass(frozen=True)
class Txn:
    """A row that passed every check, in typed form, ready to write."""

    row: int
    txn_id: str
    date: date
    type: str
    party: str
    category: str | None
    amount: Decimal
    ref_no: str | None
    linked_ref: str | None
    payment_method: str | None
    due_date: date | None
    memo: str
    entered_by: str
    approved_by: tuple[str, ...]

    @property
    def repeat_key(self) -> tuple:
        """Upload rule 4: same party, amount, reference and date. Payments carry no ref_no,
        so the bill or invoice they pay stands in for it."""
        return (self.type, self.party, self.amount, self.ref_no or self.linked_ref or "", self.date)


@dataclass
class Report:
    total: int = 0
    valid: list[Txn] = field(default_factory=list)
    errors: list[Problem] = field(default_factory=list)
    warnings: list[Problem] = field(default_factory=list)
    repeats: list[list[Txn]] = field(default_factory=list)  # groups of 2 or more

    @property
    def error_rows(self) -> int:
        return len({p.row for p in self.errors})

    @property
    def repeat_rows(self) -> int:
        """Rows dropped by "Keep first only"."""
        return sum(len(g) - 1 for g in self.repeats)

    def ready(self, keep_repeats: bool) -> list[Txn]:
        if keep_repeats:
            return list(self.valid)
        later = {t.row for g in self.repeats for t in g[1:]}
        return [t for t in self.valid if t.row not in later]

    def preview(self) -> dict:
        ready = self.ready(keep_repeats=False)
        dates = [t.date for t in self.valid]
        return {
            "rows": self.total,
            "ready": len(ready),
            "ready_keep_repeats": len(self.valid),
            "error_rows": self.error_rows,
            "repeat_rows": self.repeat_rows,
            "by_type": dict(Counter(t.type for t in ready)),
            "first_date": min(dates).isoformat() if dates else None,
            "last_date": max(dates).isoformat() if dates else None,
            "errors": [_problem(p) for p in self.errors[:PREVIEW_LIMIT]],
            "errors_total": len(self.errors),
            "warnings": [_problem(p) for p in self.warnings[:PREVIEW_LIMIT]],
            "warnings_total": len(self.warnings),
            "repeats": [
                {
                    "rows": [t.row for t in g],
                    "txn_ids": [t.txn_id for t in g],
                    "vendor_or_customer": g[0].party,
                    "amount": f"{g[0].amount:.2f}",
                    "ref_no": g[0].ref_no or "",
                    "date": g[0].date.isoformat(),
                }
                for g in self.repeats[:PREVIEW_LIMIT]
            ],
        }


def _problem(p: Problem) -> dict:
    return {"row": p.row, "txn_id": p.txn_id, "column": p.column, "problem": p.problem}


def check(rows: list[RawRow]) -> Report:
    report = Report(total=len(rows))
    first_use: dict[str, int] = {}
    for number, raw in rows:
        txn, errors, warnings = _check_row(number, raw, first_use)
        report.errors += errors
        report.warnings += warnings
        if txn:
            report.valid.append(txn)
    report.warnings += _unlinked(report.valid)
    report.warnings.sort(key=lambda p: p.row)

    groups: dict[tuple, list[Txn]] = defaultdict(list)
    for t in report.valid:
        groups[t.repeat_key].append(t)
    report.repeats = [g for g in groups.values() if len(g) > 1]
    return report


def _check_row(
    number: int, raw: dict[str, object], first_use: dict[str, int]
) -> tuple[Txn | None, list[Problem], list[Problem]]:
    txn_id = _text(raw["txn_id"])
    errors: list[Problem] = []
    warnings: list[Problem] = []

    def error(column: str, problem: str) -> None:
        errors.append(Problem(number, txn_id, column, problem))

    if not txn_id:
        error("txn_id", "txn_id is missing.")
    elif not TXN_ID.fullmatch(txn_id):
        error("txn_id", "Use letters, numbers and dashes only.")
    elif txn_id in first_use:
        error("txn_id", f"{txn_id} is already used on row {first_use[txn_id]:,}.")
    else:
        first_use[txn_id] = number

    when, problem = _date(raw["date"])
    if problem:
        error("date", f"Date {problem}. Use YYYY-MM-DD.")

    kind = _text(raw["type"])
    if not kind:
        error(
            "type", "Type is missing. Use Bill, BillPayment, Expense, Invoice, Payment or Deposit."
        )
    elif kind not in TYPES:
        error(
            "type",
            f'"{kind}" is not a type. Use Bill, BillPayment, Expense, Invoice, Payment or Deposit.',
        )
        kind = ""

    party = _text(raw["vendor_or_customer"])
    if not party:
        error("vendor_or_customer", "Vendor or customer name is missing.")

    amount, problem = _amount(raw["amount"])
    if problem:
        error("amount", problem)

    values = {col: _text(raw[col]) for col in USED_BY}
    if kind:
        for col, types in REQUIRED.items():
            if kind in types and not values[col]:
                error(col, f"{col} is required for {kind}.")
        for col, types in USED_BY.items():
            if values[col] and kind not in types:
                warnings.append(
                    Problem(number, txn_id, col, f"{col} is not used for {kind} and is ignored.")
                )
                values[col] = ""

    if values["category"] and values["category"] not in CATEGORIES:
        error("category", f'"{values["category"]}" is not an account in FIN-04, Section 2.')
    if values["payment_method"] and values["payment_method"] not in METHODS:
        error(
            "payment_method",
            f'"{values["payment_method"]}" is not a payment method. Use ACH, Check, Card or Cash.',
        )

    due = None
    if values["due_date"]:
        due, problem = _date(raw["due_date"])
        if problem:
            error("due_date", f"Due date {problem}. Use YYYY-MM-DD.")
        elif when and due < when:
            error("due_date", "Due date is before the transaction date.")

    entered_by = _text(raw["entered_by"])
    if not entered_by:
        error("entered_by", "entered_by is missing. Use a full name from ONB-02.")
    elif entered_by not in PEOPLE:
        error("entered_by", f'"{entered_by}" is not a name in ONB-02.')

    approvers: tuple[str, ...] = ()
    if values["approved_by"]:
        approvers = tuple(n.strip() for n in values["approved_by"].split(";") if n.strip())
        unknown = [n for n in approvers if n not in PEOPLE]
        if unknown:
            error("approved_by", f'"{unknown[0]}" is not a name in ONB-02.')
        elif not 1 <= len(approvers) <= 2 or len(set(approvers)) != len(approvers):
            error(
                "approved_by",
                "Give one approver, or two different names separated by a semicolon.",
            )

    if errors:
        return None, errors, warnings
    txn = Txn(
        row=number,
        txn_id=txn_id,
        date=when,
        type=kind,
        party=party,
        category=values["category"] or None,
        amount=amount,
        ref_no=values["ref_no"] or None,
        linked_ref=values["linked_ref"] or None,
        payment_method=values["payment_method"] or None,
        due_date=due,
        memo=_text(raw["memo"]),
        entered_by=entered_by,
        approved_by=approvers,
    )
    return txn, errors, warnings


def _unlinked(valid: list[Txn]) -> list[Problem]:
    """Payments whose linked_ref matches no bill or invoice of the same party in the file."""
    targets = {(t.type, t.party, t.ref_no) for t in valid if t.type in LINKS_TO.values()}
    out = []
    for t in valid:
        target = LINKS_TO.get(t.type)
        if target and (target, t.party, t.linked_ref) not in targets:
            out.append(
                Problem(
                    t.row,
                    t.txn_id,
                    "linked_ref",
                    f"No {target} {t.linked_ref} for {t.party} in this file. It is looked up "
                    "in QuickBooks when writing.",
                )
            )
    return out


def _text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return str(value).strip()


def _date(value: object) -> tuple[date | None, str | None]:
    if isinstance(value, datetime):
        return value.date(), None
    if isinstance(value, date):
        return value, None
    text = _text(value)
    if not text:
        return None, "is missing"
    if not DATE.fullmatch(text):
        return None, f'"{text}" is not in the right form'
    try:
        return date.fromisoformat(text), None
    except ValueError:
        return None, f'"{text}" is not a real date'


def _amount(value: object) -> tuple[Decimal | None, str | None]:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None, "Amount is missing."
    if isinstance(value, bool):
        return None, "Use a positive number with up to 2 decimals."
    if isinstance(value, int | float):
        try:
            amount = Decimal(repr(value)) if isinstance(value, float) else Decimal(value)
        except InvalidOperation:
            return None, "Use a positive number with up to 2 decimals."
    else:
        text = str(value).strip()
        if "$" in text or "," in text:
            return None, "Use a plain number with no $ sign or commas."
        if not AMOUNT.fullmatch(text):
            return None, "Use a positive number with up to 2 decimals."
        amount = Decimal(text)
    if not amount.is_finite() or amount.as_tuple().exponent < -2:
        return None, "Use a positive number with up to 2 decimals."
    if amount <= 0:
        return None, "Amount must be more than 0."
    return amount.quantize(Decimal("0.01")), None
