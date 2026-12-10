# Upload

Phase 2: the Admin uploads the transaction file, the app checks every row, and the rows are written to QuickBooks. After an upload, QuickBooks is the source of truth. "Run full scan" at the end of the flow comes in Phase 3.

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

The reset job (CLEAR) and reading data back through change data capture follow as later Phase 2 batches.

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
  - bank account "First Lakes Bank Operating", credit card "First Lakes Business Card", income account "Supply Sales"
  - service item "Janitorial and Paper Supplies" for invoice lines
  - every vendor and customer named in the file, created in batches of 30 (used by 2c). QuickBooks names must be unique across vendors, customers and employees; refusals are listed.
- Connecting runs the account and item setup at once. If it fails, the connection is kept and the upload tries again.

**Status:** 2b is done. Tested against a fake Intuit; the first live connection to the sandbox is made from the Admin page.

## Writing (2c)

- Two passes: Bills, Expenses, Invoices and Deposits first; then BillPayments and Payments, so the records they link to already exist.
- 30 rows per batch request, paced to 40 batch requests a minute: about 5 minutes for 4,700 rows.

| Template type | QuickBooks record |
| --- | --- |
| Bill | Bill |
| BillPayment | BillPayment (Check, or Credit Card when paid by card) |
| Expense | Purchase (Cash, Check or Credit Card) |
| Invoice | Invoice |
| Payment | Payment (ReceivePayment) |
| Deposit | Deposit |

- Every record carries `TxnDate`, `DocNumber` (from `ref_no`), `DueDate`, the memo and the private note `TXN_ID: KL-000101 | ENTERED_BY: Luis Ortega | APPROVED_BY: Adaeze Okafor`.
- If QuickBooks rejects a bill payment whose `linked_ref` matches no bill, the row is written as a check (Purchase) with the memo "Payment for <ref>".
- Event checks are paused while an upload job is running (the webhooks arrive in Phase 6).

## What the database holds

| Table | Contents |
| --- | --- |
| `jobs` | One row per confirmed upload: file name, size, fingerprint, who, when, status, progress, final counts, up to 50 failure messages |
| `qbo_connection` | Company ID and encrypted refresh token (2b) |
| `labels` | The answer key, which by design lives only in the app (2d) |
