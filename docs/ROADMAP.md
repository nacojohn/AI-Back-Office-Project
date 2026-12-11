# AI Back Office: Project Plan v1

Dec 10, 2026 · @Nnanna

## Overview

An AI back office for a fictional US small business: it reviews QuickBooks transactions against the company's own SOPs and onboards new staff from those same SOPs, for about $0 a month.

- **Module 1, Review and anomaly detection:** rules and statistics flag problems; the LLM explains each flag, cites the SOP it breaks and drafts the follow-up.
- **Module 2, SOP and onboarding assistant:** answers questions from a Google Drive folder of SOPs and walks new staff through onboarding.
- **Positioning:** QuickBooks records what happened. This app checks whether it was allowed at this company and says what to do next.
- **Purpose:** a portfolio project showing integration with a system of record, policy-aware AI and measured accuracy (precision and recall on planted anomalies).

## Architecture

The app is Next.js on Vercel in front of a Cloud Run backend, with Neon, QuickBooks, Gemini and Google Drive behind it.

&#91;embedded content: architecture · 4 layers, 8 parts\]

Next.js checks the session and forwards each request to the Cloud Run service, which starts jobs for long tasks. QuickBooks webhooks (dashed) are the only calls that reach Cloud Run without going through Next.js.

## Accounts and access

Login is a simple email and password system built in-house, with two access levels: Admin and Staff.

| Access level | Who | Can do |
| --- | --- | --- |
| Admin | Project owner, account seeded by hand | Everything Staff can do, plus upload, reset QuickBooks and resync SOPs |
| Staff | Anyone who signs up with the invite code | View transactions and flags, run a full scan, confirm or dismiss flags, use the assistant |

- **Users table in Neon:** email, password hash (argon2 or bcrypt), access level, created date.
- **Session:** a secure, http-only cookie set by Next.js.
- **Protection:** invite code required to sign up; login attempts are rate-limited.
- **Password reset:** no reset emails in v1. The admin resets passwords.
- **Shared data:** every user sees the same QuickBooks sandbox company.

## Data in

Transactions enter by Excel or CSV upload, are written into the QuickBooks sandbox, and the review layer then reads them only from QuickBooks.

**Upload flow (Admin)**

1. Download the fixed template and fill it in.
2. Upload it. The app checks for missing columns, bad dates, empty amounts and rows repeated inside the file.
3. Preview the result, for example "4,012 valid rows, 3 errors (row 118: date missing)". Fix or skip the errors.
4. Confirm. A Cloud Run job writes the rows to QuickBooks through the batch endpoint (up to 30 operations per request), with a progress bar. Event checks are paused during the upload.
5. Finish with "4,012 transactions added. Run full scan?"

**How rows land in QuickBooks**

- Record types: bills, bill payments, direct expenses (checks and card charges), invoices, customer payments and deposits. Vendors and customers are created as needed.
- People fields are stored in each transaction's private note in a fixed format: `ENTERED_BY: J. Okafor | APPROVED_BY: M. Bello`. The reviewer parses this note for policy checks.
- Answer key: an optional labels file (Admin only) for planted test anomalies. It is stored in Neon keyed by QuickBooks transaction ID, never in QuickBooks.

**Reset (Admin)**

Typing "CLEAR" starts a Cloud Run job that deletes every transaction in QuickBooks, plus the app's cached copy, flags and labels. It shows a progress bar and takes several minutes because of QuickBooks rate limits.

**Test data**

A generator script produces 12 to 18 months of realistic activity (about 3,000 to 5,000 transactions) with a fixed random seed. It plants 2 to 3% labeled anomalies plus legitimate decoys, such as an annual insurance payment and identical monthly subscriptions, and writes the answer key separately.

## Module 1: Review and anomaly detection

Rules and statistics do the detecting, so results are repeatable and measurable; the LLM only explains flags and drafts follow-ups.

**Triggers**

| Trigger | When it fires | What it checks |
| --- | --- | --- |
| Run full scan | A user clicks the button | All transactions |
| Event check | QuickBooks webhook when a bill, bill payment or direct expense is created | The new transaction against a lookback window and vendor history |

Event checks pause during bulk uploads. Checking a bill when it is entered, before it is paid, means a duplicate can be stopped rather than only reported.

**Checks**

| Check | Example | Method |
| --- | --- | --- |
| Duplicate payment | Same vendor and amount within 7 days, reference slightly different | Rule |
| Split under approval limit | Two payments of $4,900 on one day when the limit is $5,000 | Rule (SOP) |
| Missing approval | Payment over $5,000 with one approver in the private note | Rule (SOP) |
| Same person entered and approved | ENTERED\_BY equals APPROVED\_BY | Rule (SOP) |
| New vendor, large first payment | First payment in the top 5% of amounts | Rule |
| Amount spike | 3 to 6 times the vendor's usual amount | Statistics (z-score) |
| Unusual combination | Odd mix of amount, timing and vendor | Statistics (Isolation Forest) |
| Weekend payment | Weekday-only vendor paid on a Saturday | Rule |
| Round amount | $5,000.00 from a vendor that never bills round numbers | Rule |
| Payment with no bill | Payment with no matching bill | Rule |
| Budget overrun | Category over its monthly budget | Rule (SOP) |

**One run, step by step**

1. Pull new or changed data from QuickBooks (change data capture) into the Neon cache.
2. Load the lookback window and vendor history.
3. Run the checks. Each hit becomes a row in the `flags` table with rule ID, severity and transaction ID.
4. Skip anything already flagged or dismissed.
5. Generate the LLM explanation for new flags only, and cache it.
6. Show flags in the inbox; high-severity event flags also raise an in-app alert.

**Flags inbox**

Each flag card shows the transaction, the reason, severity, a plain-English explanation with its SOP citation, and related records side by side (for example, the original bill next to its suspected duplicate). Actions: Confirm, Dismiss (with a reason), Draft follow-up email, and What should I do? (asks the SOP assistant).

**Measuring accuracy**

Thresholds are tuned on months 1 to 12 of the test data and results are reported on months 13 to 18 only. Precision and recall are reported by anomaly type, plus how many decoys were correctly ignored.

## Linking SOPs to Module 1

Company policy is the product's edge: QuickBooks' own AI spots what is unusual, while this app knows what is allowed at this company.

| Level | What it does | Version |
| --- | --- | --- |
| 1. Explain with policy | Every flag cites the SOP section it breaks, for example "SOP-FIN-03, section 2: payments over $5,000 need two approvals" | v1 |
| 2. Next steps from policy | "What should I do?" returns the procedure from the SOPs, such as contacting the vendor and requesting a credit memo | v1 |
| 3. Rules from policy | On resync, the LLM proposes detector rules from the SOPs; the Admin approves them before they take effect | v2 |

In v1 the limits are set by hand, and each one records the SOP section it comes from. The SOPs are written to match the detector, for example:

- Payments over $5,000 need two approvers.
- A new vendor needs a W-9 on file before the first payment.
- The person who enters a bill cannot approve it.
- Each spending category has a monthly budget.

## Module 2: SOP and onboarding assistant

The assistant answers from one Google Drive folder of SOPs, cites its sources, and greets every new account with an onboarding checklist.

**SOP source and resync**

- One Drive folder, read through a service account the folder is shared with.
- File types: Google Docs, PDF and DOCX.
- Resync (Admin): a Cloud Run job rebuilds the whole index from scratch and swaps it in only when it is complete, so the assistant never goes blank.
- The index (text chunks and their vectors) lives in Neon with pgvector.

**Models**

RAG uses two models: an encoder that turns text into vectors for search, and a generator that writes the answer from the retrieved SOP sections. OpenAI is the encoder backup.

| Role | Primary (free) | Backup (optional) |
| --- | --- | --- |
| Encoder: SOP chunks and questions into vectors | gemini-embedding-001 at 768 dimensions, Gemini API free tier | OpenAI text-embedding-3-small, shortened to 768 dimensions, paid per token |
| Generator: SOP answers, flag explanations, follow-up drafts | Gemini Flash, Gemini API free tier | None in v1 |

- The same encoder must index the SOPs and embed every question. Gemini and OpenAI vectors can't be mixed, even at the same size, so the index records which encoder built it.
- Switching encoders is a config setting used by the Admin, for example when Gemini's daily limit is hit. It triggers a full resync.
- Gemini encoder free limits: 100 requests a minute and 1,000 a day, enough for about 250 SOP chunks per resync.
- OpenAI charges $0.02 per million tokens. A resync of 25 SOPs is roughly 100,000 tokens, well under one cent. The OpenAI account gets a monthly spend limit.

Sources: [Gemini Embedding announcement](https://developers.googleblog.com/en/gemini-embedding-available-gemini-api/), [embedding free-tier limits](https://discuss.ai.google.dev/t/gemini-embedding-free-tier-documentation/112553), [OpenAI text-embedding-3-small](https://developers.openai.com/api/docs/models/text-embedding-3-small).

**Answers**

- Every answer cites the document and section.
- When the SOPs don't cover a question, it says so instead of guessing.
- Replies stream to the browser through Next.js.

**Onboarding**

1. After account creation, the assistant opens in a side panel docked on screen.
2. Its first message welcomes the person and asks what they will be working on. There is no job-role field at sign-up.
3. It builds a day-1 and week-1 checklist from the SOPs that fit that answer.
4. The panel stays visible afterwards, collapsible but always available.

**Content**

- 15 to 25 SOPs for the fictional company: expense approval, vendor onboarding, month-end close, payroll, refunds, IT access, time off and data privacy. Their limits match the detector's rules.
- Public handbooks can add volume, with each license checked and the source credited.
- A test set of about 40 questions with answers, 8 to 10 of them deliberately not covered by the SOPs, measures grounding and refusals.

## Request routing and security

The browser only ever talks to Next.js; Cloud Run accepts calls from Next.js and signed QuickBooks webhooks, nothing else.

- **Every browser request goes through Next.js.** The login cookie belongs to the Vercel address, so Next.js checks it and forwards the request to Cloud Run from the server side, with the user's ID and access level attached.
- **Cloud Run is locked down.** It rejects any call without the shared secret header that only Next.js holds.
- **Two direct paths into Cloud Run:** QuickBooks webhooks (Intuit's signature is verified on each one) and Cloud Run jobs started by the service.
- **Long tasks don't block the browser.** For uploads, resets, resyncs and full scans, Next.js starts the job, returns at once, and the page checks progress every few seconds.
- **Secrets:** the QuickBooks app keys and refresh token sit in Secret Manager. The refresh token rotates, so the newest one is always saved.
- **Read-only review.** QuickBooks' accounting permission covers reading and writing, so read-only is enforced in code: only the upload and reset jobs write; everything else calls read endpoints.
- **Synthetic data only.** The Gemini free tier may use inputs to improve Google's products, so no real client data is ever sent.

## Cost summary

Expected running cost is $0 a month, plus an optional domain at about $10 to $12 a year.

| Component | Service | Cost | Limit to watch |
| --- | --- | --- | --- |
| Frontend | Vercel Hobby | $0 | Personal, non-commercial use only; up to 50 custom domains per project |
| Backend | Cloud Run service and jobs | $0 within free tier | 240,000 vCPU-seconds, 450,000 GiB-seconds and 2 million requests a month; needs a billing account |
| Database and vectors | Neon Free | $0 | 1 GB storage per project; compute sleeps after 5 idle minutes |
| Encoder (embeddings) | gemini-embedding-001, Gemini API free tier | $0 | 100 requests a minute, 1,000 a day |
| Encoder backup (optional) | OpenAI text-embedding-3-small | $0.02 per million tokens, under one cent per resync | Monthly spend limit on the account |
| Generator (LLM) | Gemini Flash, Gemini API free tier | $0 | Rate limits per minute and per day |
| Accounting data | QuickBooks sandbox, Builder tier | $0 | 500,000 read calls a month; writes unlimited; 500 requests a minute per company |
| SOP source | Google Drive API | $0 | None at this scale |
| Domain (optional) | Any registrar | About $10 to $12 a year | Pointed at Vercel only |

Set a $5 budget alert on the Google Cloud billing account on day one. Estimated Cloud Run use is about 45,000 vCPU-seconds a month even with 50 uploads and 100 scans or resyncs.

Sources: [Cloud Run pricing](https://cloud.google.com/run/pricing), [Neon free plan](https://neon.com/faqs/managed-postgres-databases-free-tier), [Vercel Hobby plan](https://vercel.com/docs/plans/hobby), [Intuit App Partner Program FAQ](https://developer.intuit.com/app/developer/qbo/docs/get-started/partner-faq), [QuickBooks API limits](https://developer.intuit.com/app/developer/qbo/docs/learn/rest-api-features), [Gemini API pricing](https://ai.google.dev/gemini-api/docs/pricing).

## Open items

The rest can be settled while building.

- [x] Transaction template: columns, required fields and how each maps into QuickBooks (`templates/Transaction Upload Template.xlsx` and its Column Guide; mapping in docs/upload.md)
- [ ] Keep transaction categorization and the monthly plain-English brief in Module 1, or leave them out of v1
- [ ] Keep the 30/60/90-day cash-flow forecast in Module 1
- [ ] Add a Pre-payment review button that checks only unpaid bills
- [x] Fictional company details: name, industry and size (Kestrel Lane Supply Co., a janitorial and paper supply distributor in South Bend; docs/generator.md)
- [ ] Confirm Cloud Run cold starts are acceptable for webhooks, or keep one instance warm
