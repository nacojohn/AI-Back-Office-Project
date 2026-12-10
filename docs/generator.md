# Test Data Generator

Phase 2, batch 1. A seeded script that writes 18 months of realistic transactions for Kestrel Lane Supply Co. in the upload template format, plus a separate answer key of planted anomalies and decoys.

## Purpose

- Fill the QuickBooks sandbox through the normal upload flow, so the generated file also tests the template checks and preview.
- Give Phase 3 an answer key for measuring the detector's precision and recall by anomaly type.
- Make the data repeatable: the same seed always gives the same files, so results can be compared after a reset.

## Output

`tools/generator/` is its own uv project. It has no QuickBooks or database access.

```
cd tools/generator
uv run python -m generator                 # seed 42, writes to output/ (git-ignored)
uv run python -m generator --seed 7 --out other/
uv run pytest                              # checks the files for the default seed
```

Run uv from PowerShell on this machine. To run the tests on another seed, set `GENERATOR_SEED`.

| File | Contents |
| --- | --- |
| `transactions.xlsx` | Template sheet with the header exactly as in `templates/Transaction Upload Template.xlsx` |
| `transactions.csv` | The same rows as CSV |
| `answer_key.csv` | Planted anomalies and decoys only. Never uploaded to QuickBooks |

## Period and volume

- Jul 1, 2025 to Dec 31, 2026: 18 full months. The fiscal year runs January to December.
- Detector thresholds are tuned on Jul 2025 to Jun 2026 (months 1 to 12) and scored on Jul to Dec 2026 (months 13 to 18).
- About 4,700 rows (seed 42 gives 4,719; other seeds give 4,550 to 4,950). `txn_id` runs from `KL-000001` in date order.
- The data runs about three weeks past the build date (Dec 10, 2026). QuickBooks accepts future-dated transactions.

| Type | Share | Notes |
| --- | --- | --- |
| Bill | About 26% | Vendor invoices; `ref_no` exactly as the vendor prints it, in each vendor's own format |
| BillPayment | About 25% | Paid in full on the Thursday payment run, the last one on or before the due date; linked by `linked_ref`. Bills due after Dec 31, 2026 stay unpaid |
| Invoice | About 19% | Customer orders; numbered `INV-10001` upward; due in 30 days |
| Payment | About 18% | Customers pay in full 15 to 60 days after the invoice; linked by `linked_ref` |
| Expense | About 11% | Card and check purchases, subscriptions and payroll |
| Deposit | About 1% | Counter sales, deposited on the 2nd and 4th Friday |

## Company and parties

- Kestrel Lane Supply Co. is a janitorial and paper supply distributor in South Bend.
- About 40 vendors and 35 customers, written by hand with no Faker. Each vendor has a profile: category, usual amount range, billing frequency, whether it bills round numbers, and whether it charges on weekends.
- A few vendors start partway through the period, so "new vendor" checks have cases to work on.

## Who enters transactions (ONB-02)

| Person | Role | Enters |
| --- | --- | --- |
| Luis Ortega | Accounts Payable Clerk | Most bills (about 85%) |
| Priya Raman | Senior Bookkeeper | The other bills, BillPayments, Expenses, Invoices, Payments, Deposits |
| Grace Kim | HR and Office Manager | Payroll |

Daniel Whitaker, Adaeze Okafor, Marcus Bello, Hannah Cole and Tyler Brooks don't enter transactions in normal data. Marcus Bello and Tyler Brooks can appear in memos as the person who asked for a purchase.

## Who approves (FIN-01)

`approved_by` is filled for money going out: Bill, BillPayment and Expense. A BillPayment carries the same approvers as its bill.

| Amount | Approver |
| --- | --- |
| Up to $1,000, operations account | Marcus Bello |
| Up to $1,000, any other account | Adaeze Okafor |
| $1,000.01 to $5,000 | Adaeze Okafor |
| Over $5,000 | Adaeze Okafor; Daniel Whitaker |

- The operations accounts are the four owned by the Operations Manager: Inventory Purchases, Freight and Delivery, Vehicle Fuel and Maintenance, and Repairs and Maintenance.
- Grace Kim, Hannah Cole and Tyler Brooks have no payment approval authority. Hannah Cole's refund and credit approvals have no template type, so she never appears in `approved_by`.
- The person who enters a transaction never approves it.

## Payroll (FIN-07)

- One Expense row for each payday: category Payroll, vendor "QuickBooks Payroll", payment method ACH.
- Paid on the 15th and the last day of the month. If that day is a Saturday, Sunday or US federal bank holiday, payroll is paid on the business day before. The generator has its own holiday list for 2025 and 2026.
- `entered_by` Grace Kim (prepares). `approved_by` Adaeze Okafor; Daniel Whitaker (Adaeze reviews; Daniel approves and submits).
- About $48,000 to $52,000 a run. Changes from one run to the next stay under 5%, except a few that come with an explanation in the memo.
- The December 15 payroll includes the annual bonus: one week's pay per employee, about $25,000 more.
- Example memo: "Payroll for Jun 16-30, paid from First Lakes Bank payroll account".

## Budgets (FIN-04, Section 2)

| Expense category | Budget owner | Monthly budget |
| --- | --- | --- |
| Inventory Purchases | Operations Manager | $180,000 |
| Freight and Delivery | Operations Manager | $9,000 |
| Vehicle Fuel and Maintenance | Operations Manager | $4,500 |
| Repairs and Maintenance | Operations Manager | $1,500 |
| Rent | Controller | $12,500 |
| Utilities | Controller | $2,800 |
| Software Subscriptions | Controller | $1,600 |
| Professional Fees | Controller | $2,500 |
| Office Supplies | HR and Office Manager | $800 |
| Marketing | Sales Manager | $2,000 |

- In normal months, each variable category is filled to 72 to 90% of its budget (90 to 95% in a month chosen for a planted overrun). Rent is exactly its budget.
- Planted rows add spending, so normal rows are then removed where needed to keep every category within budget. Only planted overruns cross a budget.
- Payroll and Insurance are budgeted by year, not by month, and never count as a monthly overrun.
- The annual business insurance premium of $18,600 is paid in one payment in March 2026.

## Planted anomalies

About 2.4% of rows (111 for seed 42: 10 of each type, 11 split rows), spread across both the tuning and scoring windows. Every type appears in both windows.

To keep each check's results clean, normal rows never trip a rule check by accident: no amounts between $4,500 and $4,999.99, no repeat of the same vendor and amount within 7 days, no round amounts from vendors that don't bill in round numbers, and no weekend payments to weekday-only vendors.

| Type (`anomaly_type`) | How it is planted |
| --- | --- |
| `duplicate_payment` | Same vendor and amount within 7 days, reference slightly changed (for example `-A`). The references always differ, so the upload's in-file duplicate check doesn't catch it |
| `split_under_limit` | Two or three bills of $4,500 to $4,999.99 from one vendor on one day, with the same PO |
| `missing_approval` | A bill payment over $5,000 with only one approver |
| `same_person` | The person in `entered_by` is also in `approved_by`: expenses Adaeze Okafor or Marcus Bello entered and approved, and payrolls Grace Kim prepared and approved |
| `new_vendor_large` | A new vendor's first payment is in the top 5% of amounts |
| `amount_spike` | 3 to 6 times the vendor's usual amount |
| `unusual_combination` | A card expense from a vendor that always sends bills, about twice its usual amount |
| `weekend_payment` | A vendor that only works weekdays is charged or paid on a Saturday or Sunday |
| `round_amount` | A round amount such as $5,000.00 from a vendor that never bills round numbers |
| `payment_no_bill` | A BillPayment whose `linked_ref` matches no bill |
| `budget_overrun` | The transaction that takes a category over its monthly budget |

## Decoys

39 rows that look suspicious but are allowed, so we can measure how many the detector correctly leaves alone.

| Decoy | Rows |
| --- | --- |
| The annual insurance premium in March 2026 | 1 |
| The December 15 payrolls with the bonus | 2 |
| A payroll up more than 5% after two hires, explained in the memo | 2 |
| Identical monthly subscriptions | 12 |
| Rent: the same round amount every month | 4 |
| Weekend fuel from a vendor that is open on weekends | 6 |
| Larger December inventory orders for the season | 6 |
| A standing order: same vendor and amount every 14 days | 6 |

Subscriptions, rent and weekend fuel recur all year; a sample of them is labelled.

## Answer key

`answer_key.csv` lists only anomalies and decoys. Normal rows are left out.

| Column | Meaning |
| --- | --- |
| `txn_id` | The row in `transactions.xlsx` |
| `label` | `anomaly` or `decoy` |
| `anomaly_type` | One of the types above; empty for decoys |
| `related_txn_ids` | Other rows involved, such as the original bill of a duplicate or the payment of a planted bill; separated by semicolons. A flag on a related row counts as catching the anomaly |
| `note` | A short description |

```
txn_id,label,anomaly_type,related_txn_ids,note
KL-001842,anomaly,duplicate_payment,KL-001790,"Same vendor and amount 3 days later, ref MPP-88412-A"
KL-002310,anomaly,missing_approval,,"$7,200 bill with only Adaeze Okafor"
KL-000913,decoy,,,"Annual insurance premium, allowed"
```

The Admin uploads the answer key separately through the labels upload. It is stored in Neon, linked to QuickBooks transaction IDs after the upload, and never written to QuickBooks.

## Tests

`pytest` in `tools/generator` checks the generated files:

- The header matches the template exactly.
- Each type has its required fields, dates use YYYY-MM-DD, and `type` and `payment_method` use the allowed values.
- Every `linked_ref` matches a bill or invoice, except planted `payment_no_bill` rows.
- Every row that isn't an anomaly follows the entry and approval rules above.
- Monthly totals stay within budget, except planted overruns.
- Payroll dates follow the pay schedule.
- The anomaly rate is 2 to 3%, and every type appears in both windows.
- Every `txn_id` in the answer key exists in the transactions file.
- The same seed gives byte-identical CSV files and the same cells in the xlsx (the xlsx file itself carries a zip timestamp).

The tests were also run on seeds 1 to 40, and all passed.

## Sources

- `templates/Transaction Upload Template.xlsx`: columns and allowed values.
- ONB-02: people, roles and who enters transactions.
- FIN-01: approval limits.
- FIN-04, Section 2: categories and monthly budgets.
- FIN-07, Sections 2, 3 and 5: pay schedule, payroll steps and the December bonus.

The SOPs written in Phase 4 must match these rules.
