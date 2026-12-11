# Upload

Phase 2: the Admin uploads the transaction file, the app checks every row, and the rows are written to QuickBooks. After an upload, QuickBooks is the source of truth, and the app reads it back into a cached copy (2f). "Run full scan" at the end of the flow comes in Phase 3.

## Principles

- **The file is never stored.** It is read into memory, checked and discarded. Nothing is written to disk or to the database.
- **QuickBooks holds the data.** The app records only that an upload happened: file name, size, SHA-256 fingerprint, who, when, status and counts, in one `jobs` row.
- **Rows are matched in QuickBooks.** Each transaction's `txn_id` goes into its QuickBooks private note, so a re-upload or an interrupted upload skips rows already written, and the answer key can be linked later.

## Flow

1. **Choose file.** The Admin picks an .xlsx or .csv file, up to 4 MB (Vercel's request limit is 4.5 MB). The generator's 4,700 rows are 320 KB as .xlsx.
2. **Check rows.** The browser sends the file; FastAPI parses it in memory, checks every row and returns the preview: rows ready, errors (skipped), warnings, and rows repeated in the file. Nothing is recorded.
3. **Write to QuickBooks.** The browser still holds the file and sends it again with the Admin's choice for repeated rows ("Keep first only" or "Keep both"). FastAPI checks it again, compares its fingerprint with the preview's, records the upload in `jobs` and writes the rows in a background task. The browser shows a progress bar; the tab can be closed.

## Batches

| Batch | Delivers |
| --- | --- |
| 2a. Checks and preview | `POST /uploads/check`, the checks below, the real upload page up to the preview, template download |
| 2b. QuickBooks connection | "Connect QuickBooks" on the Admin page (OAuth), encrypted refresh token in one `qbo_connection` row, client with pacing and 429 retries, setup of accounts, item, vendors and customers |
| 2c. Write | `POST /uploads/write`, background task, `jobs` row, progress bar, skip rows already in QuickBooks, failures listed |
| 2d. Labels upload | The answer key, matched to QuickBooks IDs through the `txn_id` in private notes, saved in `labels` |
| 2e. Reset | "Reset QuickBooks data" on the Admin page (type CLEAR): deletes every transaction in QuickBooks, and the app's flags and labels |
| 2f. Reading back | Change data capture into a cached copy in Neon (`qbo_transactions`), sync job and "Sync now", the Transactions page on real data |

## Checks (2a)

The Column Guide in `templates/Transaction Upload Template.xlsx` is the rule book. The upload checks format only. Company policy (approval limits, budgets, who may approve) is the detector's job in Phase 3, so planted anomalies pass the upload.

**File:** .xlsx (sheet "Template", or the first sheet) or .csv; header exactly as in the template; at least one row; 4 MB at most. Blank rows are ignored.

**Errors (the row is skipped):**

| Column | Rule |
| --- | --- |
| `txn_id` | Required; letters, numbers and dashes; unique within the file |
| `date` | Required; YYYY-MM-DD and a real date |
| `type` | Required; Bill, BillPayment, Expense, Invoice, Payment or Deposit |
| `vendor_or_customer` | Required |
| `category` | Required for Bill and Expense; one of the 10 FIN-04 accounts, Payroll or Insurance |
| `amount` | Required; a positive number with up to 2 decimals; no $ sign or commas |
| `ref_no` | Required for Bill and Invoice |
| `linked_ref` | Required for BillPayment and Payment |
| `payment_method` | Required for Expense and BillPayment; ACH, Check, Card or Cash when given |
| `due_date` | YYYY-MM-DD when given; not before `date` |
| `entered_by` | Required; a name from ONB-02 |
| `approved_by` | Required for Bill, BillPayment and Expense: one ONB-02 name, or two different names separated by a semicolon |

**Warnings (the row is still written):**

- `linked_ref` matches no bill or invoice in the file. It may already be in QuickBooks; that is checked when writing.
- A value is given in a column the type doesn't use, such as `category` on an Invoice. It is ignored.

**Repeated rows:** rows of the same type with the same `vendor_or_customer`, `amount`, `ref_no` and `date` as an earlier row. Payments have no `ref_no`, so their `linked_ref` is used instead: two payments of the same amount to one vendor on one day are not repeats when they pay different bills. The Admin chooses to keep the first only or keep both.

**Status:** 2a is done. The generator's file (4,719 rows) passes with 0 errors and 0 repeats; its 10 warnings are the planted payments with no bill.

## QuickBooks connection (2b)

- **Connect.** "Connect QuickBooks" on the Admin page opens `/api/qbo/connect`, which makes a random state, keeps it in an http-only cookie (`bo_qbo_state`, 10 minutes, path `/api/qbo`) and sends the Admin to Intuit. Intuit returns to `/api/qbo/callback` (`QBO_REDIRECT_URI`); the state must match the cookie, then FastAPI swaps the code for tokens (`POST /qbo/connect`). Only Admins can start or finish it.
- **Tokens.** The access token (1 hour) and refresh token (about 100 days, rotating) are Fernet-encrypted with `QBO_TOKEN_KEY` in the one `qbo_connection` row, with the company ID and name. A token is refreshed 5 minutes before it expires, or once after a 401, under a row lock so two workers never spend the same refresh token. If Intuit refuses the refresh token, the Admin is asked to connect again. "Disconnect" revokes the tokens at Intuit and deletes the row.
- **Client** (`app/qbo/client.py`). Paced to 450 requests and 36 batch requests a minute (Intuit's limits are 500 and 40). 429 and 503 are retried with backoff, honoring `Retry-After`; other 5xx and network errors are retried for reads only, because a write may have landed. Intuit's fault messages are kept for the failure list.
- **Setup** (`app/qbo/setup.py`), found by name and created only when missing, so it can run before every upload:
  - one account per category: Inventory Purchases as Cost of Goods Sold, the other 11 as Expense. An existing account with the same name is reused; one of another type stops setup with a message.
  - bank account "First Lakes Bank Operating", credit card "First Lakes Business Card", income account "Supply Sales", and "Uncategorized Expense" for bill payments that match no bill
  - payment methods ACH, Check, Card and Cash
  - customers are created non-taxable: the sandbox has sales tax on, and the template's amounts are totals
  - service item "Janitorial and Paper Supplies" for invoice lines
  - every vendor and customer named in the file, created in batches of 30 (used by 2c). QuickBooks names must be unique across vendors, customers and employees; refusals are listed.
- Connecting runs the account and item setup at once. If it fails, the connection is kept and the upload tries again.

**Status:** 2b is done. Tested against a fake Intuit; the first live connection to the sandbox is made from the Admin page.

## Writing (2c)

`POST /uploads/write?name=…&sha256=…&keep_repeats=…` (Admin only) takes the same file again. It is checked again and refused (409) if its fingerprint differs from the preview's, if QuickBooks is not connected, or if another upload is running. The upload is recorded in `jobs` and written by a background task in the same process, because the file is never stored for a separate job to read. The page polls `GET /uploads/jobs/{id}` every 2 seconds; `GET /uploads/jobs/latest` lets a reopened page pick up a running upload. A running job that has not reported progress for 10 minutes is marked failed, so a crash can't block uploads.

1. **Setup:** the accounts, item and payment methods, then every vendor and customer in the file (see 2b).
2. **Skip what is there:** every transaction in QuickBooks dated within the file's first and last dates is read, and rows whose `txn_id` is in a private note are skipped. Running an interrupted upload again writes only the rest.
3. **Two passes:** Bills, Expenses, Invoices and Deposits first; then BillPayments and Payments, so the records they link to exist. 30 rows per batch request, paced under 36 batch requests a minute. QuickBooks takes about 6 seconds to answer a batch, so the wait for answers, not the pacing, sets the speed: about 280 rows a minute, or 15 to 20 minutes for 4,700 rows. Sending 3 or 4 batches at once (Intuit allows 10 requests at a time) would bring it near 5 minutes if needed.

| Template type | QuickBooks record |
| --- | --- |
| Bill | Bill: one expense line on the category's account |
| BillPayment | BillPayment linked to the bill: Check from the bank account, or Credit Card from the company card when paid by card |
| Expense | Purchase: Credit Card (card), Check, or Cash (ACH and cash) |
| Invoice | Invoice: one non-taxable line of the item, so the total is the template's amount |
| Payment | Payment linked to the invoice, deposited to the bank account |
| Deposit | Deposit to the bank account, income account "Supply Sales", with the customer on the line |

- Every record carries `TxnDate` and the private note `TXN_ID: KL-000101 | ENTERED_BY: Luis Ortega | APPROVED_BY: Adaeze Okafor` (no `APPROVED_BY` when the row has none). Bills and invoices also carry `DocNumber` (from `ref_no`) and `DueDate`; the memo goes on the line, and on an invoice also in the customer memo. Purchases and payments carry the payment method (ACH, Check, Card or Cash).
- **Linking.** A payment's `linked_ref` is matched to a bill or invoice of the same vendor or customer, from this upload or already in QuickBooks (looked up by `DocNumber` when outside the file's dates). With repeated references, each payment takes one not yet paid in this upload.
- A bill payment whose `linked_ref` matches no bill is written as a Purchase with the memo "Payment for <ref>", on the vendor's usual category in the file, or "Uncategorized Expense". A customer payment that matches no invoice is written unapplied.
- Rows QuickBooks refuses are counted and the first 50 are listed with Intuit's message; the other rows are still written. If a whole batch request fails, only its rows fail.
- Event checks are paused while an upload job is running (the webhooks arrive in Phase 6).

**Status:** 2c is done. Seven real rows of the generator's file (one of each type, with the payments for the bill and invoice) were written to the sandbox and read back: payments linked, bill and invoice balances 0, invoice tax 0, private notes in place; running them again wrote nothing. The full 4,719-row upload then ran from the Upload page: the first run stopped at 3,852 rows when the local server stopped, and uploading again released the stuck job, skipped those 3,852 and wrote the other 867 in 3 minutes, with 0 failures.

**Decision for Phase 6: keep the background task, upload again if it stops.** This is a demo with one Admin, and uploading again is safe: rows already in QuickBooks are skipped and a stuck job is released after 10 minutes.

- On Cloud Run's default (request-based) billing, CPU is cut back as soon as `POST /uploads/write` has answered, so every upload runs throttled, not only an unlucky one. The page's progress checks every 2 seconds give the instance short bursts of full CPU and keep it from shutting down for being idle, but only when they reach the same instance. How slow it gets is only known by running one upload on Cloud Run.
- In Phase 6, run one full upload on Cloud Run and decide. If it crawls:
  1. Run uploads from a local server instead. The rows land in the same QuickBooks sandbox the deployed app reads. Point the local `DATABASE_URL` at the `production` branch so the `jobs` row, and the labels (2d), land in the database the deployed app uses.
  2. Or turn on CPU always allocated (`--no-cpu-throttling`) only for demo days and turn it off afterwards, so the cost stays limited to those days.
- Not chosen: a Cloud Run job (needs the checked rows held in storage while it runs), the browser sending rows in chunks (the tab must stay open), Cloud Tasks (the rows are over its 1 MB limit, so it needs storage too).

## Labels upload (2d)

The answer key (`answer_key.csv` from the generator: `txn_id`, `label`, `anomaly_type`, `related_txn_ids`, `note`) is uploaded from the "Answer key" card on the Upload page, after the transactions are in QuickBooks. It is optional and only for test data.

- `POST /labels?name=…` (Admin only) reads the .csv or .xlsx in memory, up to 4 MB. Every row must pass, or nothing is saved and the problems are listed (first 50): `txn_id` required, letters, numbers and dashes, unique; `label` anomaly or decoy; `anomaly_type` one of the 11 planted types for an anomaly and empty for a decoy; `related_txn_ids` separated by semicolons, not the row itself.
- It is refused (409) when QuickBooks is not connected or an upload is running.
- Every transaction in QuickBooks is read (the key has no dates) and each `txn_id` is found through its private note. Only reads: nothing is written to QuickBooks.
- The saved labels are replaced by the rows found. Rows not found are listed and not saved; upload those transactions, then the key again. Related rows not found are kept with empty QuickBooks fields.
- Each label stores the template `txn_id`, the QuickBooks type and Id (Ids are unique per type only), label, anomaly type, related rows with their QuickBooks type and Id, and the note. `GET /labels` gives the counts and when the key was saved.

**Status:** 2d is done. The generator's key was matched against the sandbox: 150 of 150 rows found among 4,719 transactions (111 anomalies, 39 decoys, every related row found). Reading the sandbox takes about 15 seconds, so the request answers directly rather than as a job.

## Reset (2e)

The Admin types CLEAR on the Admin page and presses "Reset QuickBooks data". `POST /reset` (Admin only) takes `{"confirm": "CLEAR"}`, checked by the server as well as the page. It is refused (409) when QuickBooks is not connected or an upload or another reset is running; uploads and the labels upload are refused while a reset runs. The reset is recorded in `jobs` (`kind` reset) and runs as a background task, like the upload; the page polls `GET /reset/jobs/{id}` every 2 seconds and `GET /reset/jobs/latest` picks up a running reset. A reset that has not reported for 10 minutes is marked failed.

- **Scope: every transaction** in the connected company, including the sample data the sandbox came with (about 126 transactions before the first upload, dated July to December 2026, inside the generated data's months; left in place they would be unlabelled noise in Phase 3's accuracy report). Vendors, customers, accounts, the item and payment methods stay: QuickBooks can't delete them, and the next upload reuses them.
- **In the app:** flags, labels and the cached copy of QuickBooks (2f) are deleted once QuickBooks has answered the count, before any transaction is deleted, because they point at records about to go. The sync time is cleared too, so the next sync is a full load. Upload, reset and sync `jobs` rows are kept as history. A reset is refused while a sync runs, which would put rows back.
- **Order:** 16 transaction types, deleted so a record goes before what it links to: Deposit, Payment, BillPayment, CreditCardPayment, RefundReceipt, CreditMemo, SalesReceipt, Transfer, Purchase, VendorCredit, JournalEntry, TimeActivity, Bill, Invoice, Estimate, PurchaseOrder. 30 deletes per batch request, each with the record's `SyncToken`.
- **Passes:** what QuickBooks refuses (a record still linked, a failed batch) is tried again in a second and third pass, once everything else is gone. It stops early when a pass deletes nothing more. What is left is counted and the first 50 are listed with type, Id, date and Intuit's message; running the reset again retries them.
- **Speed:** about the upload's, since QuickBooks takes about 6 seconds a batch: 15 to 20 minutes for 4,850 transactions.
- Event checks are paused while a reset runs, as during an upload (webhooks arrive in Phase 6).

**Status:** 2e is built and tested against the fake Intuit only. It has not been run against the sandbox, which still holds the 4,719 uploaded transactions and the answer key; the Admin runs it from the Admin page when a fresh start is wanted.

## Reading back (2f)

Detection (Phase 3) and the Transactions page read a cached copy of QuickBooks in Neon, `qbo_transactions`, not QuickBooks itself. The sync (`app/qbo/sync.py`) only reads from QuickBooks.

- **What is cached:** every Bill, BillPayment, Purchase, Invoice, Payment and Deposit (the types the upload writes), keyed by QuickBooks type and Id. Each row holds the template `txn_id`, `entered_by` and `approved_by` from the private note, the date, due date, `DocNumber`, vendor or customer (type, Id and name), expense account name (bills and purchases), total, payment method, linked records (a payment's bill or invoice, a bill's payments), `SyncToken`, QuickBooks' created and last-updated times, and the whole QuickBooks object as JSON, so Phase 3 can use a field without another sync. A record deleted in QuickBooks is marked (`deleted_at`), not removed, so a flag on it can still say what it was.
- **Changes only (normal):** one change data capture request (`GET /cdc?entities=…&changedSince=…`) returns everything created, changed or deleted in those six types since the last sync. A record already cached with the same `SyncToken` and last-updated time counts as unchanged, so syncing again changes nothing.
- **Full load:** every record, 1,000 a page, after a `COUNT(*)` per type for the progress bar. Cached rows it does not see are marked deleted, so it also repairs the cache. Used when:
  - there has been no sync yet (or after a reset, or connecting a company);
  - the last sync is over 29 days old (change data capture reaches back 30 days);
  - any type comes back with 1,000 changes, the most one answer holds. Real QuickBooks does this: the day after the 4,719-row upload, Bills and BillPayments each came back at exactly 1,000;
  - it is asked for (`POST /sync?full=true`).
- **Where it resumes:** `qbo_connection.synced_through` is set to the time the sync started, less 5 minutes. The overlap covers a difference between this server's clock and Intuit's, and records saved while the sync was reading; re-reading them changes nothing. It is not saved if the sync fails, or if the company was disconnected or changed meanwhile.
- **Clearing:** a reset deletes the cache and the sync time. Connecting a company clears them too, unless it is a reconnect to the same company without disconnecting first. Disconnecting deletes the connection row and with it the sync time, so the next connect starts over.
- **When it runs:** "Sync now" on the Transactions page (any signed-in user: it only reads, and Staff can run a full scan); automatically after every upload that finishes, as a second background task, so the cache is current before "Run full scan?". Phase 3's scan will call `Syncer.run()` first and Phase 6's webhooks will use the changes-only path.
- **Endpoints:** `POST /sync` starts a `jobs` row (`kind` sync) as a background task; `GET /sync/jobs/{id}` and `GET /sync/jobs/latest` report progress; `GET /sync/status` gives the company, `synced_through`, the cached count by type and the latest sync. One sync at a time; a sync is refused while a reset runs; it may run during an upload (rows written after it started are picked up next time). A sync that has not reported for 10 minutes is released.
- **Transactions page:** `GET /transactions` (any signed-in user) reads only the cache, newest first, 50 a page (at most 200): filters by template type, text (vendor or customer name, `DocNumber` or `txn_id`), dates and "flagged only" (open flags). Each row carries the `DocNumber`s of the bill or invoice a payment pays, and its open flags. Browsing costs no QuickBooks calls.
- **For Phase 3:** a bill payment that matched no bill was written as a Purchase with the memo "Payment for <ref>" (2c), so it is cached as an Expense. The "payment with no bill" check needs to recognise those through that memo, or through the answer key's `txn_id`.

**Status:** 2f is done. Against the sandbox: the first sync was a full load of 4,831 transactions in 19 seconds (1,255 bills, 1,204 bill payments, 559 purchases, 921 invoices, 851 payments, 41 deposits). 4,719 carry a `TXN_ID` and 112 are the sandbox's sample data. All 150 answer-key labels matched a cached row. A second sync was changes only, found nothing and took 0.8 seconds.

## What the database holds

| Table | Contents |
| --- | --- |
| `jobs` | One row per confirmed upload (`kind` upload): file name, size, fingerprint, who, when, status, progress, final counts, up to 50 failure messages. One row per reset (`kind` reset): who, when, status, progress, counts deleted, up to 50 transactions left. One row per sync (`kind` sync): who, when, mode, counts added, changed and deleted |
| `qbo_connection` | Company ID and encrypted refresh token (2b); `synced_through`, where the next sync starts (2f) |
| `labels` | The answer key, which by design lives only in the app: one row per planted anomaly or decoy, with its QuickBooks type and Id (2d) |
| `qbo_transactions` | The cached copy of QuickBooks' transactions, written only by the sync (2f) |
