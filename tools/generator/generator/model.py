from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from .parties import Vendor


@dataclass(eq=False)
class Txn:
    type: str
    date: date
    party: str
    amount: int  # cents
    seq: int = 0  # creation order; breaks ties between rows on the same date
    category: str | None = None
    ref_no: str | None = None
    linked: Txn | None = None  # the bill or invoice a payment settles
    linked_ref_text: str | None = None  # a linked_ref that matches nothing (payment_no_bill)
    method: str | None = None
    due: date | None = None
    memo: str = ""
    entered_by: str = ""
    approved_by: tuple[str, ...] = ()
    vendor: Vendor | None = None
    locked: bool = False  # never removed when trimming to budget
    dup_of: Txn | None = None  # the original bill this one duplicates
    dup_style: str = ""
    payment: Txn | None = None  # the BillPayment for this bill
    label: str | None = None  # "anomaly" or "decoy"
    anomaly_type: str | None = None
    related: list[Txn] = field(default_factory=list)
    note: str = ""
    txn_id: str = ""

    @property
    def linked_ref(self) -> str | None:
        return self.linked.ref_no if self.linked else self.linked_ref_text

    def mark(self, label: str, anomaly_type: str | None, note: str, related=()) -> Txn:
        self.label, self.anomaly_type, self.note = label, anomaly_type, note
        self.related.extend(related)
        self.locked = True
        return self
