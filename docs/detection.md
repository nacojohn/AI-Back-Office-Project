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
| `amount_spike` | A bill or expense at least 3 times the vendor's usual amount (the median of its other charges, at least 6) and with a robust z-score of 3 or more (spread from the median absolute deviation) | Medium | FIN-10, Section 3 |
| `unusual_combination` | A bill or expense an Isolation Forest scores -0.75 or lower, on three features: the amount against the vendor's usual one (log ratio), how rare its type is for the vendor (a card expense from a vendor that sends bills), and how rare a weekend is for it | Low | FIN-08, Section 3 |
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

## Statistics (3b)

`app/detection/stats/checks.py`. Both work on bills and expenses whose vendor has at least 6 other charges in the cache, and run in the same scan as the rules.

- **The vendor's usual amount** is the median of its other charges, and the spread is their median absolute deviation (times 1.4826, to stand in for a standard deviation). Unlike a mean and standard deviation, a spike, or a second spike for the same vendor, doesn't drag them up.
- **Amount spike needs both** the ratio and the z-score. Payroll hardly varies, so the December payroll with the bonus has a z-score of 28 at only 1.4 times the usual run; the ratio leaves it alone. A subscription that never varies has no spread, so any rise has an infinite z-score; the ratio decides.
- **Unusual combination** fits an Isolation Forest (200 trees, seed 42, so the same cache always gives the same flags) on every eligible charge and flags the most isolated. Its reason says which features stand out, for example "A card expense from Northern Tissue Mills, which otherwise sends bills (99% of its other 108 charges), at 2.3 times its usual $5,122.50." FIN-10 lists it as "card charge from a vendor that sends bills"; the forest also weighs amount and timing, so it can find mixes no rule names. Fewer than 50 eligible charges and it doesn't run.
- scikit-learn (with numpy and scipy) is a new dependency of the API. It loads on this machine despite Smart App Control, and is imported only when a scan runs, so it doesn't slow the service's start.

**Tuning (months 1 to 12 of seed 42).**

| Limit | Planted rows | Nearest other rows |
| --- | --- | --- |
| Spike: 3 times the usual amount | Spikes 3.5 to 5.1 times | Normal at most 1.9 times; the December-order decoy 2.4 times; split and overrun rows up to 3.2 times (anomalies of other types) |
| Spike: z-score 3 | Spikes 9.5 or more | Not needed to separate seed 42: it guards against vendors with wide ranges |
| Forest: -0.75 | Combinations -0.775 to -0.796 | Next row -0.719 (a weekend anomaly) |

**Checked on other seeds.** The generator plants spikes at 3 to 6 times the vendor's *mean*, and its December orders reach about 2.9 times, so near 3 the two overlap. The checks were run in memory on the generator's files for seeds 1 to 30 and 42 (not through QuickBooks): every other check found all its anomalies with no flag on a decoy or normal row. For the spike, over 310 planted spikes:

| Spike ratio | Spikes missed | Decoys flagged | Normal rows flagged |
| --- | --- | --- | --- |
| 2.75 | 0 | 5 | 0 |
| 2.9 | 1 | 1 | 0 |
| 3.0 (chosen) | 6 | 0 | 0 |

3.0 is ROADMAP.md's "3 to 6 times" and what months 1 to 12 support. The 6 misses are spikes at 2.8 to 2.98 times: vendors planted with several anomalies, whose median those raise (seed 5's Keystone Cleaning Tools has 3 spikes and 3 split rows).

**Status:** 3b is done. On the dev cache the scan added 24 flags in 4.7 seconds beside the 91 from 3a: 14 spikes (the 10 planted, plus 3 split rows and 1 overrun row more than 3 times their vendor's usual amount) and 10 unusual combinations, all planted. Every anomaly of all 11 types is found in both windows, with no flag on a decoy or a normal row.

## Flags inbox (3c)

The Flags page shows one status at a time (Open, Confirmed, Dismissed, with counts), High first, then the newest transaction, 50 a page. Choosing a flag shows it beside its related records. It reads only the app's database; reviewing never writes to QuickBooks.

- **Endpoints** (any signed-in user, `app/routers/flags.py`): `GET /flags?status=&severity=&page=&page_size=` (the list and the counts by status); `GET /flags/summary` (counts, open flags by severity, transactions cached, the latest scan, bills held); `GET /flags/{id}`; `POST /flags/{id}/review` with `{"action": "confirm" | "dismiss" | "reopen", "note"}`.
- **One flag:** the reason, the check's numbers, the flagged record and its related records from the cache (date, amount, vendor and category, memo, who entered and approved it, and where it stands: "Paid Dec 3, 2026 by ACH", "Unpaid · due Jan 6, 2027", "Pays bill MPP-88412", "Paid by Card"), the other flags on the same transaction, and the reviewer, date and note.
- **The SOP sections** a flag cites are quoted from the active SOP index ("FIN-01, Sections 2 and 5" gives both sections, each with its Drive link). Without an index, or for a section it doesn't hold, the section is named without its text. The plain-English explanation written by the LLM, "What should I do?" and the follow-up email come in Phase 5.
- **Review (FIN-10, Section 5):** Confirm takes an optional note; Dismiss needs a reason (at most 1,000 characters); Reopen puts a reviewed flag back to open and clears the review. The reviewer and time are recorded. A dismissed flag is not raised again by the next scan (3a).
- **High flags are dismissed by an Admin.** FIN-10, Section 5 leaves dismissing a High flag to the Controller; the app has no Controller role, so an Admin stands in for it. Staff can confirm a High flag and reopen it, and confirm or dismiss Medium and Low flags. The server refuses (403) and the page shows no Dismiss button.
- **Not enforced:** FIN-10, Section 4 says nobody reviews a flag on a transaction they entered or approved. Sign-ins are not linked to ONB-02 names, so the app can't tell.
- **Run full scan** is on the Overview, Transactions and Flags pages, and at the end of a finished upload. It is refused while the sync that follows an upload is still running; the button shows why.
- **Overview** now shows real numbers: open flags by severity, transactions cached, the last scan, and bills held from the payment run (unpaid bills with an open High flag, FIN-10, Section 6), with the four most urgent open flags. The menu's Flags badge counts open flags.
- `flags.dismiss_reason` became `review_note` (0009), since confirming takes a note too.

**Status:** 3c is done. Against the dev database the API gives 115 open flags (51 High, 44 Medium, 20 Low) and 17 bills held (wrong: paid bills read as unpaid, fixed in Phase 5, docs/sop-links.md; really 0); a separation-of-duties flag quotes FIN-01, Section 4 from the index. The pages build and the web tests pass; the inbox has not yet been clicked through in a browser.

## Accuracy report (3d)

`app/detection/accuracy.py`, `GET /accuracy` (Admin only, like the answer key). It reads only the app's database: the saved flags, the saved labels (2d) and the cache. The Upload page shows it under the answer key, months 13 to 18 first and months 1 to 12 a click away, with a Refresh button for after a scan or a new key.

- **Windows.** Month 1 is the month of the cache's first transaction. Months 1 to 12 tuned the limits; months 13 on are the test. A label or flag belongs to the month of its own transaction's date. Rows deleted in QuickBooks are left out, and labels on them are counted as not scored.
- **Recall** by type: anomalies of that type with a flag of the same type on the labelled row or on one of its related rows (generator.md: a flag on a related row counts as a catch), over the anomalies of that type.
- **Precision** by type: flags of that type on a row of an anomaly of the same type, over all flags of that type. Wrong flags are split by where they landed: on an anomaly of another type, on a decoy, or on a normal row. The first kind counts against precision, though a reviewer would still want to see that row.
- **Decoys left alone:** decoys with no flag of any type.
- **Every flag counts**, whatever its review status: the report measures what the checks raised, not what reviewers decided.
- Each check lists its missed anomalies and wrong flags by `txn_id` (up to 50), and the flagged decoys with their checks.

**Results on the dev cache** (seed 42, the 115 flags from 3a and 3b, 150 labels):

| Check | Planted (13 to 18) | Found | Recall | Flags | Precision | Other flags |
| --- | --- | --- | --- | --- | --- | --- |
| Duplicate payment | 4 | 4 | 100% | 4 | 100% | |
| Split under limit | 4 | 4 | 100% | 4 | 100% | |
| Missing approval | 4 | 4 | 100% | 4 | 100% | |
| Same person | 4 | 4 | 100% | 4 | 100% | |
| New vendor, large | 4 | 4 | 100% | 4 | 100% | |
| Amount spike | 4 | 4 | 100% | 5 | 80% | 1 on a budget overrun (KL-003687) |
| Unusual combination | 4 | 4 | 100% | 4 | 100% | |
| Weekend payment | 4 | 4 | 100% | 4 | 100% | |
| Round amount | 4 | 4 | 100% | 4 | 100% | |
| Payment with no bill | 4 | 4 | 100% | 4 | 100% | |
| Budget overrun | 4 | 4 | 100% | 4 | 100% | |
| **All** | **44** | **44** | **100%** | **45** | **97.8%** | |

13 of 13 decoys in months 13 to 18 were left alone. On months 1 to 12: 67 of 67 found, precision 95.7% (70 flags; 3 spikes on 2 split rows and an overrun row), 26 of 26 decoys left alone. No flag in either window is on a decoy or a normal row.

These are high because the generator keeps normal rows clear of every rule (3a). They say the checks find what was planted without crying wolf on the decoys; they don't yet say how the checks behave on a real company's books.

**Status:** 3d is done, and with it Phase 3. The numbers above come from the report run on the dev database; the panel builds and its tests pass, but has not yet been clicked through in a browser.
