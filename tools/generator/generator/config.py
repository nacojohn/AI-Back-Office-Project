"""Company facts and policy numbers. Sources are named on each block; see docs/generator.md."""

from datetime import date

COMPANY = "Kestrel Lane Supply Co."
DEFAULT_SEED = 42

# Period: 18 full months. Months 1-12 tune the detector, months 13-18 score it.
START = date(2025, 7, 1)
END = date(2026, 12, 31)
TRAIN_MONTHS = 12

# Template columns, in order (templates/Transaction Upload Template.xlsx).
COLUMNS = [
    "txn_id",
    "date",
    "type",
    "vendor_or_customer",
    "category",
    "amount",
    "ref_no",
    "linked_ref",
    "payment_method",
    "due_date",
    "memo",
    "entered_by",
    "approved_by",
]
TYPES = ("Bill", "BillPayment", "Expense", "Invoice", "Payment", "Deposit")
METHODS = ("ACH", "Check", "Card", "Cash")
OUTGOING = ("Bill", "BillPayment", "Expense")

ANSWER_KEY_COLUMNS = ["txn_id", "label", "anomaly_type", "related_txn_ids", "note"]
ANOMALY_TYPES = (
    "duplicate_payment",
    "split_under_limit",
    "missing_approval",
    "same_person",
    "new_vendor_large",
    "amount_spike",
    "unusual_combination",
    "weekend_payment",
    "round_amount",
    "payment_no_bill",
    "budget_overrun",
)

# People (ONB-02).
DANIEL = "Daniel Whitaker"  # Owner and CEO
ADAEZE = "Adaeze Okafor"  # Controller
MARCUS = "Marcus Bello"  # Operations Manager
HANNAH = "Hannah Cole"  # Sales Manager
PRIYA = "Priya Raman"  # Senior Bookkeeper
LUIS = "Luis Ortega"  # Accounts Payable Clerk
GRACE = "Grace Kim"  # HR and Office Manager
TYLER = "Tyler Brooks"  # Warehouse Lead
PEOPLE = (DANIEL, ADAEZE, MARCUS, HANNAH, PRIYA, LUIS, GRACE, TYLER)

# Approval limits in cents (FIN-01).
APPROVAL_LIMIT = 500_000  # over this needs two approvers
OPS_LIMIT = 100_000  # Operations Manager approves operations purchases up to this
SPLIT_BAND = (450_000, 500_000)  # normal data never has amounts in [low, high)

# Monthly budgets in cents (FIN-04, Section 2).
MONTHLY_BUDGETS = {
    "Inventory Purchases": 18_000_000,
    "Freight and Delivery": 900_000,
    "Vehicle Fuel and Maintenance": 450_000,
    "Repairs and Maintenance": 150_000,
    "Rent": 1_250_000,
    "Utilities": 280_000,
    "Software Subscriptions": 160_000,
    "Professional Fees": 250_000,
    "Office Supplies": 80_000,
    "Marketing": 200_000,
}
OPS_CATEGORIES = frozenset(
    {
        "Inventory Purchases",
        "Freight and Delivery",
        "Vehicle Fuel and Maintenance",
        "Repairs and Maintenance",
    }
)
YEARLY_CATEGORIES = ("Payroll", "Insurance")  # budgeted by year, never a monthly overrun

# Federal Reserve bank holidays (FIN-07, Section 2: pay moves to the business day before).
# A holiday on a Saturday is not moved, so Jul 4, 2026 is not listed.
BANK_HOLIDAYS = frozenset(
    {
        date(2025, 1, 1),
        date(2025, 1, 20),
        date(2025, 2, 17),
        date(2025, 5, 26),
        date(2025, 6, 19),
        date(2025, 7, 4),
        date(2025, 9, 1),
        date(2025, 10, 13),
        date(2025, 11, 11),
        date(2025, 11, 27),
        date(2025, 12, 25),
        date(2026, 1, 1),
        date(2026, 1, 19),
        date(2026, 2, 16),
        date(2026, 5, 25),
        date(2026, 6, 19),
        date(2026, 9, 7),
        date(2026, 10, 12),
        date(2026, 11, 11),
        date(2026, 11, 26),
        date(2026, 12, 25),
    }
)
