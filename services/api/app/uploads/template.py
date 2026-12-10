"""The upload template's rules, from the Column Guide in
templates/Transaction Upload Template.xlsx. Names and accounts must match the SOPs
(ONB-02, FIN-04) and tools/generator/generator/config.py."""

import re

MAX_BYTES = 4 * 1024 * 1024  # Vercel rejects request bodies over 4.5 MB
FILE_TYPES = (".xlsx", ".csv")
SHEET = "Template"

COLUMNS = (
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
)
TYPES = ("Bill", "BillPayment", "Expense", "Invoice", "Payment", "Deposit")
METHODS = ("ACH", "Check", "Card", "Cash")

# FIN-04, Section 2, plus the two categories budgeted by year.
CATEGORIES = (
    "Inventory Purchases",
    "Freight and Delivery",
    "Vehicle Fuel and Maintenance",
    "Repairs and Maintenance",
    "Rent",
    "Utilities",
    "Software Subscriptions",
    "Professional Fees",
    "Office Supplies",
    "Marketing",
    "Payroll",
    "Insurance",
)

# ONB-02.
PEOPLE = (
    "Daniel Whitaker",
    "Adaeze Okafor",
    "Marcus Bello",
    "Hannah Cole",
    "Priya Raman",
    "Luis Ortega",
    "Grace Kim",
    "Tyler Brooks",
)

TXN_ID = re.compile(r"[A-Za-z0-9-]+")
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
AMOUNT = re.compile(r"\d+(\.\d{1,2})?")

# Columns each type must fill in.
REQUIRED: dict[str, set[str]] = {
    "category": {"Bill", "Expense"},
    "ref_no": {"Bill", "Invoice"},
    "linked_ref": {"BillPayment", "Payment"},
    "payment_method": {"Expense", "BillPayment"},
    "approved_by": {"Bill", "BillPayment", "Expense"},
}

# Columns only some types use; a value elsewhere is ignored with a warning.
USED_BY: dict[str, set[str]] = {
    **REQUIRED,
    "payment_method": {"Expense", "BillPayment", "Payment"},
    "due_date": {"Bill", "Invoice"},
}

# What a linked_ref must point to.
LINKS_TO = {"BillPayment": "Bill", "Payment": "Invoice"}
