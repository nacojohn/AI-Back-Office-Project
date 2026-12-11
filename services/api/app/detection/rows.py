"""What the checks see: one cached QuickBooks transaction (qbo_transactions), with the
template's names, and what a check found."""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

from app.db.models import QboTransaction
from app.qbo.sync import TEMPLATE_TYPE

# Money going out: approvals and policy apply.
OUTGOING = ("Bill", "BillPayment", "Expense")
# A bill payment the upload couldn't link was written as a Purchase with this memo
# (docs/upload.md, "Writing (2c)").
UNLINKED_MEMO = "Payment for "


@dataclass(frozen=True)
class Row:
    qbo_type: str  # Bill, BillPayment, Purchase...
    qbo_id: str
    kind: str  # the template's type: Bill, BillPayment, Expense...
    txn_id: str | None
    date: date
    party: str  # vendor or customer name
    category: str | None
    amount: Decimal
    method: str | None
    entered_by: str | None
    approved_by: tuple[str, ...]
    linked: tuple[tuple[str, str], ...]  # (QuickBooks type, Id)
    doc_number: str | None = None
    memo: str | None = None
    created_at: datetime | None = None

    @property
    def key(self) -> tuple[str, str]:
        return self.qbo_type, self.qbo_id

    @property
    def order(self) -> tuple:
        """Date order; the template's txn_id keeps rows of one day in file order."""
        return (self.date, self.txn_id or "~", self.created_at or datetime.max, self.qbo_id)

    @property
    def unlinked_payment(self) -> bool:
        """A payment to a vendor that pays no bill."""
        if self.kind == "BillPayment":
            return not any(t == "Bill" for t, _ in self.linked)
        return self.kind == "Expense" and (self.memo or "").startswith(UNLINKED_MEMO)

    @property
    def charge(self) -> bool:
        """What the company was charged: a bill or an expense, not a payment of a bill.
        Duplicates, splits, budgets and a vendor's usual amounts are judged on these."""
        return self.kind in ("Bill", "Expense") and not self.unlinked_payment

    @property
    def weekend(self) -> bool:
        return self.date.weekday() >= 5


@dataclass
class Hit:
    check: str
    row: Row
    reason: str
    related: list[Row] = field(default_factory=list)
    details: dict = field(default_factory=dict)
    severity: str | None = None  # None: the check's own


def _memo(data: dict) -> str | None:
    for line in data.get("Line") or []:
        if line.get("Description"):
            return line["Description"]
    return data.get("CustomerMemo", {}).get("value") if data.get("CustomerMemo") else None


def to_row(t: QboTransaction) -> Row | None:
    """None for a row the checks can't use (no date or amount)."""
    if t.txn_date is None or t.amount is None:
        return None
    return Row(
        qbo_type=t.qbo_type,
        qbo_id=t.qbo_id,
        kind=TEMPLATE_TYPE.get(t.qbo_type, t.qbo_type),
        txn_id=t.txn_id,
        date=t.txn_date,
        party=t.party_name or t.party_id or "",
        category=t.category,
        amount=Decimal(t.amount),
        method=t.payment_method,
        entered_by=t.entered_by,
        approved_by=tuple(t.approved_by or ()),
        linked=tuple((link.get("type"), str(link.get("id"))) for link in t.linked or ()),
        doc_number=t.doc_number,
        memo=_memo(t.data or {}),
        created_at=t.qbo_created_at,
    )


class Book:
    """Every cached transaction, indexed the ways the checks need."""

    def __init__(self, rows: list[Row]):
        self.rows = sorted(rows, key=lambda r: r.order)
        self.by_key = {r.key: r for r in self.rows}
        self.charges = [r for r in self.rows if r.charge]
        self.vendor_charges: dict[str, list[Row]] = defaultdict(list)
        for r in self.charges:
            self.vendor_charges[r.party].append(r)
        self.start = self.rows[0].date if self.rows else None

    def get(self, qbo_type: str, qbo_id: str) -> Row | None:
        return self.by_key.get((qbo_type, qbo_id))

    def linked_bill(self, row: Row) -> Row | None:
        for t, i in row.linked:
            if t == "Bill":
                return self.get(t, i)
        return None

    def others(self, row: Row) -> list[Row]:
        """The vendor's other charges: its history, without this one."""
        return [r for r in self.vendor_charges.get(row.party, ()) if r.key != row.key]
