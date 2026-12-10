"""Writes checked rows to QuickBooks (docs/upload.md, batch 2c).

Two passes: bills, expenses, invoices and deposits first, then the bill payments and
customer payments that link to them. Every record carries the row's txn_id in its
private note, so rows already in QuickBooks (from an earlier or interrupted upload)
are found and skipped instead of written twice."""

import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from app.qbo.client import BATCH_SIZE, QboClient, QboError, fault_message, quote
from app.qbo.setup import INCOME, UNCATEGORIZED, CompanyRefs, PartyRefs
from app.uploads.checks import Txn
from app.uploads.template import LINKS_TO

# Template type -> QuickBooks entity.
ENTITY = {
    "Bill": "Bill",
    "BillPayment": "BillPayment",
    "Expense": "Purchase",
    "Invoice": "Invoice",
    "Payment": "Payment",
    "Deposit": "Deposit",
}
FIRST_PASS = ("Bill", "Expense", "Invoice", "Deposit")
SECOND_PASS = ("BillPayment", "Payment")
VENDOR_TYPES = frozenset({"Bill", "BillPayment", "Expense"})
MAX_FAILURES = 50  # kept in the job's result; the count is always complete

NOTE_TXN_ID = re.compile(r"TXN_ID:\s*([A-Za-z0-9-]+)")


def private_note(t: Txn) -> str:
    parts = [f"TXN_ID: {t.txn_id}", f"ENTERED_BY: {t.entered_by}"]
    if t.approved_by:
        parts.append("APPROVED_BY: " + "; ".join(t.approved_by))
    return " | ".join(parts)


def parties(txns: Iterable[Txn]) -> tuple[set[str], set[str]]:
    """(vendors, customers) named in the rows."""
    vendors, customers = set(), set()
    for t in txns:
        (vendors if t.type in VENDOR_TYPES else customers).add(t.party)
    return vendors, customers


@dataclass
class Outcome:
    written: Counter = field(default_factory=Counter)  # by template type
    skipped: int = 0  # already in QuickBooks
    failed: int = 0
    failures: list[dict] = field(default_factory=list)
    unlinked_as_purchase: int = 0  # bill payments matching no bill, written as purchases
    unapplied_payments: int = 0  # customer payments matching no invoice

    def as_dict(self) -> dict:
        return {
            "written": sum(self.written.values()),
            "written_by_type": dict(self.written),
            "skipped": self.skipped,
            "failed": self.failed,
            "failures": self.failures,
            "unlinked_as_purchase": self.unlinked_as_purchase,
            "unapplied_payments": self.unapplied_payments,
        }


def _money(amount) -> float:
    return float(amount)


def _ref(value: str) -> dict:
    return {"value": value}


class Writer:
    def __init__(
        self,
        client: QboClient,
        company: CompanyRefs,
        refs: PartyRefs,
        progress: Callable[[int], None] = lambda done: None,
    ):
        self.client = client
        self.company = company
        self.refs = refs
        self.progress = progress
        self.done = 0
        self.outcome = Outcome()
        # (template type of target, party Id, DocNumber) -> Ids of bills or invoices
        self.links: dict[tuple[str, str, str], list[str]] = defaultdict(list)
        self.looked_up: set[tuple[str, str, str]] = set()
        self.used: set[str] = set()  # bills and invoices already paid in this upload
        self.usual_category: dict[str, str] = {}

    def run(self, txns: list[Txn]) -> Outcome:
        self._usual_categories(txns)
        existing = self._scan(txns)
        todo = [t for t in txns if t.txn_id not in existing]
        self.outcome.skipped = len(txns) - len(todo)
        self._advance(self.outcome.skipped)
        self._write([t for t in todo if t.type in FIRST_PASS])
        self._write([t for t in todo if t.type in SECOND_PASS])
        return self.outcome

    # Before writing

    def _usual_categories(self, txns: list[Txn]) -> None:
        """Each vendor's most common category, for a bill payment that matches no bill."""
        counts: dict[str, Counter] = defaultdict(Counter)
        for t in txns:
            if t.category and t.type in ("Bill", "Expense"):
                counts[t.party][t.category] += 1
        self.usual_category = {p: c.most_common(1)[0][0] for p, c in counts.items()}

    def _scan(self, txns: list[Txn]) -> set[str]:
        """txn_ids already in QuickBooks within the file's dates, and the bills and
        invoices there that payments can link to."""
        if not txns:
            return set()
        first = min(t.date for t in txns).isoformat()
        last = max(t.date for t in txns).isoformat()
        where = f"TxnDate >= '{first}' AND TxnDate <= '{last}'"
        found: set[str] = set()
        for entity in dict.fromkeys(ENTITY.values()):
            for obj in self.client.query_all(entity, where):
                match = NOTE_TXN_ID.search(obj.get("PrivateNote") or "")
                if match:
                    found.add(match.group(1))
                if entity in LINKS_TO.values():  # Bill and Invoice share their template names
                    self._remember(entity, obj)
        return found

    def _remember(self, kind: str, obj: dict) -> None:
        party = (obj.get("VendorRef") or obj.get("CustomerRef") or {}).get("value")
        number = obj.get("DocNumber")
        if party and number and obj["Id"] not in self.links[(kind, party, number)]:
            self.links[(kind, party, number)].append(obj["Id"])

    def _link(self, t: Txn) -> str | None:
        """The bill or invoice a payment pays: one from this upload or already in
        QuickBooks, preferring one not yet paid in this upload."""
        kind = LINKS_TO[t.type]
        party = self._party_id(t)
        key = (kind, party, t.linked_ref or "")
        if not self.links.get(key) and key not in self.looked_up:
            self.looked_up.add(key)
            for obj in self.client.query_all(ENTITY[kind], f"DocNumber = {quote(key[2])}"):
                self._remember(kind, obj)
        ids = self.links.get(key, [])
        free = [i for i in ids if i not in self.used]
        chosen = (free or ids or [None])[0]
        if chosen:
            self.used.add(chosen)
        return chosen

    def _party_id(self, t: Txn) -> str:
        names = self.refs.vendors if t.type in VENDOR_TYPES else self.refs.customers
        return names[t.party]

    # Records

    def _purchase(self, t: Txn, account: str, description: str) -> dict:
        card = t.payment_method == "Card"
        body = {
            "PaymentType": "CreditCard"
            if card
            else "Check"
            if t.payment_method == "Check"
            else "Cash",
            "AccountRef": _ref(self.company.card if card else self.company.bank),
            "EntityRef": {"value": self._party_id(t), "type": "Vendor"},
            "TxnDate": t.date.isoformat(),
            "PrivateNote": private_note(t),
            "Line": [
                {
                    "Amount": _money(t.amount),
                    "DetailType": "AccountBasedExpenseLineDetail",
                    "Description": description,
                    "AccountBasedExpenseLineDetail": {"AccountRef": _ref(account)},
                }
            ],
        }
        if t.payment_method:
            body["PaymentMethodRef"] = _ref(self.company.methods[t.payment_method])
        return body

    def build(self, t: Txn) -> tuple[str, dict]:
        """The QuickBooks entity and body for a row."""
        amount = _money(t.amount)
        when = t.date.isoformat()
        note = private_note(t)
        accounts = self.company.accounts

        if t.type == "Bill":
            body = {
                "VendorRef": _ref(self._party_id(t)),
                "TxnDate": when,
                "DocNumber": t.ref_no,
                "PrivateNote": note,
                "Line": [
                    {
                        "Amount": amount,
                        "DetailType": "AccountBasedExpenseLineDetail",
                        "Description": t.memo,
                        "AccountBasedExpenseLineDetail": {"AccountRef": _ref(accounts[t.category])},
                    }
                ],
            }
            if t.due_date:
                body["DueDate"] = t.due_date.isoformat()
            return "Bill", body

        if t.type == "Expense":
            return "Purchase", self._purchase(t, accounts[t.category], t.memo)

        if t.type == "Invoice":
            body = {
                "CustomerRef": _ref(self._party_id(t)),
                "TxnDate": when,
                "DocNumber": t.ref_no,
                "PrivateNote": note,
                "Line": [
                    {
                        "Amount": amount,
                        "DetailType": "SalesItemLineDetail",
                        "Description": t.memo,
                        "SalesItemLineDetail": {
                            "ItemRef": _ref(self.company.item),
                            "Qty": 1,
                            "UnitPrice": amount,
                            "TaxCodeRef": _ref("NON"),
                        },
                    }
                ],
            }
            if t.memo:
                body["CustomerMemo"] = {"value": t.memo[:1000]}
            if t.due_date:
                body["DueDate"] = t.due_date.isoformat()
            return "Invoice", body

        if t.type == "Deposit":
            return "Deposit", {
                "DepositToAccountRef": _ref(self.company.bank),
                "TxnDate": when,
                "PrivateNote": note,
                "Line": [
                    {
                        "Amount": amount,
                        "DetailType": "DepositLineDetail",
                        "Description": t.memo or f"Deposit from {t.party}",
                        "DepositLineDetail": {
                            "AccountRef": _ref(accounts[INCOME]),
                            "Entity": {"value": self._party_id(t), "type": "Customer"},
                        },
                    }
                ],
            }

        if t.type == "BillPayment":
            bill = self._link(t)
            if bill is None:
                self.outcome.unlinked_as_purchase += 1
                account = accounts[self.usual_category.get(t.party, UNCATEGORIZED)]
                memo = f"Payment for {t.linked_ref}" + (f". {t.memo}" if t.memo else "")
                return "Purchase", self._purchase(t, account, memo)
            body = {
                "VendorRef": _ref(self._party_id(t)),
                "TotalAmt": amount,
                "TxnDate": when,
                "PrivateNote": note,
                "Line": [{"Amount": amount, "LinkedTxn": [{"TxnId": bill, "TxnType": "Bill"}]}],
            }
            if t.payment_method == "Card":
                body["PayType"] = "CreditCard"
                body["CreditCardPayment"] = {"CCAccountRef": _ref(self.company.card)}
            else:
                body["PayType"] = "Check"
                body["CheckPayment"] = {"BankAccountRef": _ref(self.company.bank)}
            return "BillPayment", body

        if t.type == "Payment":
            invoice = self._link(t)
            body = {
                "CustomerRef": _ref(self._party_id(t)),
                "TotalAmt": amount,
                "TxnDate": when,
                "PrivateNote": note,
                "DepositToAccountRef": _ref(self.company.bank),
            }
            if t.payment_method:
                body["PaymentMethodRef"] = _ref(self.company.methods[t.payment_method])
            if invoice:
                body["Line"] = [
                    {"Amount": amount, "LinkedTxn": [{"TxnId": invoice, "TxnType": "Invoice"}]}
                ]
            else:
                self.outcome.unapplied_payments += 1
            return "Payment", body

        raise ValueError(f"Unknown type {t.type}")

    # Writing

    def _write(self, txns: list[Txn]) -> None:
        for i in range(0, len(txns), BATCH_SIZE):
            chunk = txns[i : i + BATCH_SIZE]
            requests = []
            for t in chunk:
                entity, body = self.build(t)
                requests.append({"bId": t.txn_id, "operation": "create", entity: body})
            try:
                responses = self.client.batch(requests)
            except QboError as e:
                for t in chunk:
                    self._fail(t, str(e))
            else:
                for t, req, resp in zip(chunk, requests, responses, strict=True):
                    entity = next(k for k in req if k not in ("bId", "operation"))
                    if entity in resp:
                        self.outcome.written[t.type] += 1
                        if t.type in LINKS_TO.values():
                            self._remember(t.type, resp[entity])
                    else:
                        self._fail(t, fault_message(resp.get("Fault", {})))
            self._advance(len(chunk))

    def _fail(self, t: Txn, problem: str) -> None:
        self.outcome.failed += 1
        if len(self.outcome.failures) < MAX_FAILURES:
            self.outcome.failures.append(
                {"row": t.row, "txn_id": t.txn_id, "type": t.type, "problem": problem}
            )

    def _advance(self, n: int) -> None:
        if n:
            self.done += n
            self.progress(self.done)
