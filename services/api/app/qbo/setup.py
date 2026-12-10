"""Sets up the QuickBooks company so uploaded rows have somewhere to land: one account
per category (FIN-04), a bank account, a company card, an income account, a fallback
expense account, the item invoices sell and the four payment methods, plus every vendor
and customer named in the file.

Everything is found by name first and created only when missing, so setup can run
before every upload. Names must match app/uploads/template.py and the generator."""

from collections.abc import Iterable
from dataclasses import dataclass, field

from app.qbo.client import QboClient, fault_message
from app.uploads.template import CATEGORIES, METHODS

# Category accounts. Inventory is a cost of goods sold; the rest are expenses.
CATEGORY_TYPES = {c: "Expense" for c in CATEGORIES} | {"Inventory Purchases": "Cost of Goods Sold"}

BANK = "First Lakes Bank Operating"
CARD = "First Lakes Business Card"
INCOME = "Supply Sales"
ITEM = "Janitorial and Paper Supplies"
# For a bill payment that matches no bill, from a vendor with no category in the file.
UNCATEGORIZED = "Uncategorized Expense"

ACCOUNTS: dict[str, str] = {
    **CATEGORY_TYPES,
    BANK: "Bank",
    CARD: "Credit Card",
    INCOME: "Income",
    UNCATEGORIZED: "Expense",
}
# Template payment method -> QuickBooks PaymentMethod type.
METHOD_TYPES = {m: "CREDIT_CARD" if m == "Card" else "NON_CREDIT_CARD" for m in METHODS}

ACTIVE_OR_NOT = "Active IN (true, false)"
MAX_LISTED = 10


class SetupError(Exception):
    pass


@dataclass
class CompanyRefs:
    """QuickBooks IDs the upload writes against."""

    accounts: dict[str, str]  # every name in ACCOUNTS -> Account Id
    item: str
    methods: dict[str, str]  # ACH, Check, Card, Cash -> PaymentMethod Id
    created: list[str] = field(default_factory=list)

    @property
    def bank(self) -> str:
        return self.accounts[BANK]

    @property
    def card(self) -> str:
        return self.accounts[CARD]


@dataclass
class PartyRefs:
    vendors: dict[str, str]  # DisplayName -> Vendor Id
    customers: dict[str, str]  # DisplayName -> Customer Id
    created: list[str] = field(default_factory=list)


def _reactivate(client: QboClient, entity: str, obj: dict) -> dict:
    if obj.get("Active", True):
        return obj
    return client.update(entity, {**obj, "Active": True}, sparse=False)


def ensure_company(client: QboClient) -> CompanyRefs:
    """The accounts and the item. Raises SetupError if a name is taken by an account of
    another type, since writing to it would put money in the wrong place."""
    created: list[str] = []
    by_name: dict[str, list[dict]] = {}
    for acct in client.query_all("Account", ACTIVE_OR_NOT):
        by_name.setdefault(acct.get("Name", ""), []).append(acct)

    ids: dict[str, str] = {}
    for name, kind in ACCOUNTS.items():
        found = by_name.get(name, [])
        # Prefer a top-level account over a sub-account of the same name.
        found.sort(key=lambda a: bool(a.get("SubAccount")))
        if found:
            acct = found[0]
            if acct.get("AccountType") != kind:
                raise SetupError(
                    f'QuickBooks already has an account named "{name}" of type '
                    f"{acct.get('AccountType')}, not {kind}. "
                    "Rename it in QuickBooks, then try again."
                )
            acct = _reactivate(client, "Account", acct)
        else:
            acct = client.create("Account", {"Name": name, "AccountType": kind})
            created.append(f"account {name}")
        ids[name] = acct["Id"]

    items = [i for i in client.query_all("Item", ACTIVE_OR_NOT) if i.get("Name") == ITEM]
    if items:
        item = _reactivate(client, "Item", items[0])
    else:
        item = client.create(
            "Item", {"Name": ITEM, "Type": "Service", "IncomeAccountRef": {"value": ids[INCOME]}}
        )
        created.append(f"item {ITEM}")

    existing = {m.get("Name"): m for m in client.query_all("PaymentMethod", ACTIVE_OR_NOT)}
    methods: dict[str, str] = {}
    for name, kind in METHOD_TYPES.items():
        if name in existing:
            methods[name] = _reactivate(client, "PaymentMethod", existing[name])["Id"]
        else:
            methods[name] = client.create("PaymentMethod", {"Name": name, "Type": kind})["Id"]
            created.append(f"payment method {name}")
    return CompanyRefs(accounts=ids, item=item["Id"], methods=methods, created=created)


def _ensure_named(
    client: QboClient, entity: str, names: Iterable[str], extra: dict | None = None
) -> tuple[dict, list]:
    wanted = sorted({n.strip() for n in names if n and n.strip()})
    existing: dict[str, dict] = {}
    for obj in client.query_all(entity, ACTIVE_OR_NOT):
        existing.setdefault(obj.get("DisplayName", ""), obj)

    ids: dict[str, str] = {}
    missing: list[str] = []
    for name in wanted:
        if name in existing:
            ids[name] = _reactivate(client, entity, existing[name])["Id"]
        else:
            missing.append(name)

    requests = [
        {"bId": str(i), "operation": "create", entity: {"DisplayName": name, **(extra or {})}}
        for i, name in enumerate(missing)
    ]
    failures: list[str] = []
    for name, resp in zip(missing, client.batch(requests), strict=True):
        if entity in resp:
            ids[name] = resp[entity]["Id"]
        else:
            failures.append(f"{name}: {fault_message(resp.get('Fault', {}))}")
    if failures:
        shown = "; ".join(failures[:MAX_LISTED])
        more = f" (and {len(failures) - MAX_LISTED} more)" if len(failures) > MAX_LISTED else ""
        raise SetupError(f"QuickBooks refused {len(failures)} {entity.lower()}s: {shown}{more}")
    return ids, [f"{entity.lower()} {n}" for n in missing]


def ensure_parties(
    client: QboClient, vendors: Iterable[str], customers: Iterable[str]
) -> PartyRefs:
    """Every vendor and customer, created in batches when missing. QuickBooks names
    must be unique across vendors, customers and employees. Customers are created
    non-taxable: the company sells to resellers and institutions, and the template's
    amounts are totals."""
    vendor_ids, made_v = _ensure_named(client, "Vendor", vendors)
    customer_ids, made_c = _ensure_named(client, "Customer", customers, {"Taxable": False})
    return PartyRefs(vendors=vendor_ids, customers=customer_ids, created=made_v + made_c)
