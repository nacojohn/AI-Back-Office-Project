# Detection

Phase 3: rules and statistics check every cached QuickBooks transaction against the company's SOPs and save what they find as flags. Staff review the flags in the inbox. The checks never read the answer key and never write to QuickBooks. Explanations written by the LLM come in Phase 5.

## Batches

| Batch | Delivers |
| --- | --- |
| 3a. Rule checks and the scan | The nine rule checks, `POST /scan` (sync first, then check), flags saved once per check and transaction |
| 3b. Statistics checks | Amount spike (z-score) and unusual combination (Isolation Forest), tuned on months 1 to 12 |
| 3c. Flags inbox | The Flags page on real data: list by status and severity, the flagged transaction beside its related records, confirm, dismiss with a reason; "Run full scan" on the Overview and after an upload |
| 3d. Accuracy report | Precision and recall by anomaly type on months 13 to 18, and decoys correctly left alone |

## The checks

Each flag records the SOP section FIN-10, Section 3 names for it. The check names are the answer key's anomaly types, so the accuracy report can compare them directly.

| Check (`rule_id`) | Flags | Severity | SOP |
| --- | --- | --- | --- |
| `duplicate_payment` | A bill or expense with the same vendor, type and amount as one in the 7 days before it. The later one is flagged, next to the earlier one | High | FIN-02, Section 2 |
| `split_under_limit` | Two or more bills or expenses from one vendor within 7 days, each between $4,500 and $5,000: together they needed two approvers | High | FIN-01, Section 3 |
| `missing_approval` | A bill, bill payment or expense with no approver in its private note, or over $5,000 with fewer than two different approvers | High | FIN-01, Sections 2 and 5 |
| `same_person` | The person in `ENTERED_BY` is also in `APPROVED_BY` | High | FIN-01, Section 4 |
| `new_vendor_large` | A vendor's first bill or expense, when the vendor first appears 28 days or more after the cache's first transaction and the amount is in the top 5% of all bills and expenses. Rent and insurance contracts are left out (FIN-01, Section 7) | Medium | VEN-01, Section 4 |
| `amount_spike` | 3b | Medium | FIN-10, Section 3 |
| `unusual_combination` | 3b | Low | FIN-08, Section 3 |
| `weekend_payment` | A bill payment on a Saturday or Sunday; or an expense at a weekend from a vendor whose other charges (at least 4) are on weekdays, allowing 1 in 10 at weekends | Medium | FIN-02, Section 5 |
| `round_amount` | A bill or expense of $1,000 or more in whole hundreds from a vendor whose other charges (at least 4) are not round, allowing 1 in 10 | Low | FIN-02, Section 3 |
| `payment_no_bill` | A bill payment linked to no bill, or the expense the upload wrote for one ("Payment for &lt;ref&gt;", docs/upload.md 2c) | High | FIN-02, Section 4 |
| `budget_overrun` | The bill or expense that takes a FIN-04 category over its monthly budget. High when the month ends over 125%. Payroll and insurance have yearly budgets and are left out | Medium or High | FIN-04, Section 3 |

- **What is checked.** Every cached transaction not deleted in QuickBooks. Duplicates, splits, new vendors, round amounts, weekend charges and budgets look at bills and expenses: a bill payment repeats its bill, so checking both would flag each problem twice. Approvals and weekend payments also look at bill payments.
- **A vendor's history** is its other bills and expenses in the cache, before and after. A full scan sees the whole period; an event check (Phase 6) will see what came before.
- **Limits** are in `app/detection/catalog.py`, each with the SOP section it comes from. The ones learned from the test data were set on months 1 to 12 (Jul 2025 to Jun 2026):
  - the split band (within 10% under the limit);
  - 28 days before a vendor counts as new (every established vendor appears in the first month);
  - $1,000 as the smallest round amount;
  - 1 in 10 exceptions to a vendor's habit. "Never" missed vendors that were planted twice, such as Tri-County Fleet Parts charged at three weekends.

## The scan (3a)

`POST /scan` (any signed-in user; Staff can run a full scan) records a `jobs` row (`kind` scan) and runs in the background. The page polls `GET /scan/jobs/{id}`; `GET /scan/jobs/latest` picks up a running scan.

1. **Sync.** The cache is brought up to date with change data capture, or a full load when needed (docs/upload.md 2f).
2. **Check.** Every check runs on the whole cache, about 5 seconds for 4,719 transactions.
3. **Save.** One flag per check and transaction (`rule_id`, QuickBooks type and Id). A finding already flagged is skipped, whatever its status, so a dismissed flag is never raised again. A transaction can carry flags from several checks.

- Each flag stores its severity, the SOP section, `trigger` (`full_scan`; `event` in Phase 6), the related records (type, Id and `txn_id`), and in `details` the title, a plain-English reason, the transaction's `txn_id`, date, party and amount, and the check's own numbers (days apart, totals, budget).
- **Refused (409)** when QuickBooks is not connected, or while a scan, sync, upload or reset runs. A sync and a reset are refused while a scan runs. A scan that has not reported for 10 minutes is released.
- Flags are not closed when a later scan stops finding them; the reviewer confirms or dismisses them (3c). A reset deletes them all.

**Status:** 3a is done. On the dev cache (4,719 transactions from seed 42), the first scan saved 91 flags in 5.4 seconds: 10 of each rule type and 11 split rows. Scored against the answer key, every one is on a planted anomaly of its own type, none is on a decoy or a normal row, and all 91 rule-type anomalies are found, 55 in months 1 to 12 and 36 in months 13 to 18. This is expected: the generator keeps normal rows clear of every rule (docs/generator.md, "Planted anomalies"), so the rules are not tested by noise until data from somewhere else is used. The statistics checks (3b) are where precision will be harder.
