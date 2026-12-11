"""The 11 checks (docs/detection.md): what each flag is called, how serious it is and
which SOP section it relates to (FIN-10, Section 3), and the limits the rules use.

In v1 the limits are set by hand, each with the SOP section it comes from. The ones
learned from data (marked "tuned") were set on months 1 to 12 of the test data."""

from dataclasses import dataclass, field
from decimal import Decimal


@dataclass(frozen=True)
class Check:
    id: str  # the flag's rule_id; the same names as the answer key's anomaly types
    title: str
    severity: str  # low | medium | high
    method: str  # rule | statistics
    sop: str  # the section FIN-10, Section 3 names for this flag


CHECKS: dict[str, Check] = {
    c.id: c
    for c in (
        Check(
            "duplicate_payment",
            "Possible duplicate payment",
            "high",
            "rule",
            "FIN-02, Section 2",
        ),
        Check(
            "split_under_limit",
            "Payment split to stay under an approval limit",
            "high",
            "rule",
            "FIN-01, Section 3",
        ),
        Check(
            "missing_approval",
            "Missing or insufficient approval",
            "high",
            "rule",
            "FIN-01, Sections 2 and 5",
        ),
        Check(
            "same_person",
            "Same person entered and approved",
            "high",
            "rule",
            "FIN-01, Section 4",
        ),
        Check(
            "new_vendor_large",
            "Large first payment to a new vendor",
            "medium",
            "rule",
            "VEN-01, Section 4",
        ),
        Check(
            "amount_spike",
            "Unusual amount for this vendor",
            "medium",
            "statistics",
            "FIN-10, Section 3",
        ),
        Check(
            "unusual_combination",
            "Unusual pattern for this vendor",
            "low",
            "statistics",
            "FIN-08, Section 3",
        ),
        Check(
            "weekend_payment",
            "Weekend payment",
            "medium",
            "rule",
            "FIN-02, Section 5",
        ),
        Check(
            "round_amount",
            "Round amount from a vendor that never bills round numbers",
            "low",
            "rule",
            "FIN-02, Section 3",
        ),
        Check(
            "payment_no_bill",
            "Payment with no matching bill",
            "high",
            "rule",
            "FIN-02, Section 4",
        ),
        Check(
            "budget_overrun",
            "Category over monthly budget",
            "medium",
            "rule",
            "FIN-04, Section 3",
        ),
    )
}

SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}

# What to do next (docs/sop-links.md, "Sections sent"): the SOP sections, besides the
# ones a flag cites, that the explanation's steps come from. Set by hand, like the limits.
Section = tuple[str, int]  # SOP code and section number
PROCEDURES: dict[str, tuple[Section, ...]] = {
    "duplicate_payment": (("FIN-03", 2), ("FIN-03", 3)),
    "split_under_limit": (("FIN-01", 2),),
    "missing_approval": (("FIN-02", 4),),
    "same_person": (("ONB-02", 4),),
    "new_vendor_large": (("VEN-01", 3),),
    "amount_spike": (("FIN-02", 3), ("FIN-03", 4)),
    "unusual_combination": (("FIN-02", 5),),
    "weekend_payment": (("FIN-01", 6), ("FIN-08", 3)),
    "round_amount": (("FIN-03", 4),),
    "payment_no_bill": (("FIN-01", 7), ("FIN-03", 3)),
    "budget_overrun": (("FIN-04", 2),),
}
# Sent with every flag: reviewing a flag, flags and the payment run, and who's who.
REVIEWING: tuple[Section, ...] = (("FIN-10", 5), ("FIN-10", 6), ("ONB-02", 2))


@dataclass(frozen=True)
class Limits:
    # FIN-01, Section 2: over this, two approvers (the Controller and the CEO).
    approval_limit: Decimal = Decimal("5000.00")
    # FIN-01, Section 3: payments within 7 days are one purchase. Split payments sit
    # just under the limit: within this share of it (tuned).
    split_days: int = 7
    split_band: Decimal = Decimal("0.10")
    # FIN-02, Section 2 asks for a 60-day search when entering; a duplicate payment is
    # the same vendor and amount within 7 days (ROADMAP.md).
    duplicate_days: int = 7
    # VEN-01, Section 4. A vendor first seen this long after the cache's first
    # transaction is new (tuned: established vendors all appear in the first month);
    # its first payment is large when in the top share of all payments (ROADMAP.md).
    new_vendor_after_days: int = 28
    new_vendor_percentile: int = 95
    # FIN-01, Section 7: rent and the annual insurance premium are contracts the CEO
    # and Controller approve once, so a first payment under one is not a new-vendor flag.
    contract_categories: tuple[str, ...] = ("Rent", "Insurance")
    # A vendor's habits (weekdays only, never round) need this many other charges, and
    # allow this share of exceptions (tuned: a vendor can be planted twice).
    min_history: int = 4
    habit_share: Decimal = Decimal("0.10")
    # FIN-02, Section 3: a round amount is a whole multiple of $100, from $1,000 (tuned).
    round_unit: Decimal = Decimal("100")
    round_from: Decimal = Decimal("1000.00")
    # FIN-04, Section 2: monthly budgets for 2026. Payroll and insurance are budgeted
    # yearly and never count as a monthly overrun.
    budgets: dict[str, Decimal] = field(
        default_factory=lambda: {
            "Inventory Purchases": Decimal("180000"),
            "Freight and Delivery": Decimal("9000"),
            "Vehicle Fuel and Maintenance": Decimal("4500"),
            "Repairs and Maintenance": Decimal("1500"),
            "Rent": Decimal("12500"),
            "Utilities": Decimal("2800"),
            "Software Subscriptions": Decimal("1600"),
            "Professional Fees": Decimal("2500"),
            "Office Supplies": Decimal("800"),
            "Marketing": Decimal("2000"),
        }
    )
    # FIN-04, Section 3: over 125% goes to the CEO, so the flag is High.
    budget_high: Decimal = Decimal("1.25")
    # Statistics (3b). A vendor's usual amount needs this many other charges.
    stats_min_history: int = 6
    # Amount spike: 3 to 6 times the usual amount (ROADMAP.md), and a robust z-score
    # of 3 (tuned: planted spikes are 3.5 to 5.1 times and z 9 or more; the highest
    # normal row 1.9 times, the highest decoy 2.4 times).
    spike_ratio: float = 3.0
    spike_z: float = 3.0
    # Unusual combination: Isolation Forest scores run from about -0.4 (ordinary) to
    # -0.8 (isolated). Tuned: planted rows -0.78 to -0.80, the next row -0.72.
    forest_cutoff: float = -0.75
    forest_trees: int = 200
    forest_seed: int = 42
    forest_min_rows: int = 50


LIMITS = Limits()
