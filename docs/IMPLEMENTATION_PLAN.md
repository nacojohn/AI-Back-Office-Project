# Implementation plan

How the product in [ROADMAP.md](ROADMAP.md) gets built: phase by phase, with the
decisions behind the structure. ROADMAP.md says *what* the product is; this file
says *in what order* it is built and *where things stand*.

Last updated: Dec 11, 2026

## Status

| Phase | Status | Branch / commit |
| --- | --- | --- |
| 0. Skeleton | Done | `main` · 59cda60 |
| UI flow (static screens from the design) | Done | `dev` · b47cfec |
| 1. Accounts | Done | `dev` · 81327bc |
| 2. Data in | Done: generator, upload checks, QuickBooks connection, writing, labels upload, reset (not yet run on the sandbox) and reading back through change data capture ([upload.md](upload.md)) | `dev` |
| 3. Module 1: detection | Done ([detection.md](detection.md)): rule checks and the scan, statistics (z-score, Isolation Forest), flags inbox (confirm, dismiss, reopen; SOP sections quoted from the index; Overview on real data), accuracy report on the Upload page. Months 13 to 18 on dev: recall 44 of 44, precision 97.8% (one spike on an overrun row), 13 of 13 decoys left alone | `dev` |
| 4. Module 2: assistant | Done ([assistant.md](assistant.md)): test set, index (19 SOPs, 112 sections on dev), cited answers with Gemini Flash or Claude Haiku, onboarding checklist, encoder setting (Gemini or OpenAI), scoring: on the Gemini index 31 of 31 sections found and cited, 9 of 9 unanswerable refused, 28 of 31 answers correct | `dev` |
| 5. SOPs linked to flags | Done ([sop-links.md](sop-links.md)): explanation and "What should I do?" written on first opening and cached, with streamed progress; follow-up email to copy or open in the email app, never sent; `flageval` checks one flag of each type: 11 of 11 explanations cite their SOP section, with emails | `dev` |
| MCP server | Done ([mcp.md](mcp.md)): read-only tools (open flags, one flag, SOP search, vendor history), SOP and flag-summary resources, monthly review prompt; stdio for Claude Desktop. Remote deploy later | `dev` |
| 6. Event checks and deploy | In progress: deployed by hand ([infra/README.md](../infra/README.md)), web on Vercel, API on Cloud Run (us-east4) with Secret Manager, on the Neon `dev` branch. Still to do: the upload test on Cloud Run, webhooks, in-app alerts, cold-start decision | `main` · 9ecfdf7 |

## Phases

| Phase | Delivers | Done when |
| --- | --- | --- |
| **0. Skeleton** | Repo layout; Next.js and FastAPI each run locally; first migration (users, sessions, flags, labels, SOP index and chunks with pgvector, job progress); env examples, lint, format, test runner, CI, `git init` | Both apps start with one command each |
| **UI flow** | The seven screens from the design as static pages with sample data, linked in the order of the design's user flow. No features | Every screen opens and links to the next |
| **1. Accounts** | Sign up with invite code, sign in, argon2 password hashes, http-only cookie session, rate limiting, Admin and Staff guards, hand-seeded Admin, Admin password reset; Next.js proxy to FastAPI with the shared secret and the signed-in user | Staff can't reach Admin pages or endpoints |
| **2. Data in** | Transaction template (open item 1 in ROADMAP.md), upload checks and preview, upload job using the QuickBooks batch endpoint with a progress bar, reset job ("CLEAR"), seeded test-data generator with decoys and answer key ([generator.md](generator.md)), labels upload, database cache sync through change data capture and the Transactions page on real data | Generated data lands in the QuickBooks sandbox and can be read back through change data capture |
| **3. Module 1: detection** | The 11 checks on the cached copy (synced first), `flags` table, skipping repeat flags, flags inbox with related records side by side, confirm or dismiss | Accuracy report on months 13 to 18 |
| **4. Module 2: assistant** | The 19 SOPs in Drive checked against the detector's limits, Drive loader for Docs, PDF and DOCX, index that rereads only changed files and is swapped in only when complete, encoder setting, streamed answers with checked citations and refusals, onboarding checklist ([assistant.md](assistant.md)) | Section, citation, refusal and correctness scores on the 40-question test set meet the targets in assistant.md |
| **5. SOPs linked to flags** | Flag explanations cite the SOP section they break (cached); "What should I do?"; draft follow-up email | Every flag type has an SOP citation |
| **6. Event checks and deploy** | QuickBooks webhooks with signature checks, paused during uploads; in-app alerts; Cloud Run and Vercel deploys; Secret Manager; $5 budget alert; cold-start decision (open item 6 in ROADMAP.md) | Running in production at $0 a month |

Phases 3 and 4 don't depend on each other once Phase 2 is done, so their order
can switch. Phase 4 goes first: the SOPs are where each check's reason comes
from, so Phase 3's checks can record real SOP sections from the start.

### Tests by phase

Each finished phase or batch has automated tests for its "done when" condition.

| Phase | Tests |
| --- | --- |
| 0. Skeleton | `services/api/tests/test_health.py`: `/health` is public; the DB check needs the secret |
| UI flow | None by design: static pages with sample data, replaced phase by phase. `npm run build:web` and lint cover them |
| 1. Accounts | `apps/web/tests/crypto.test.ts` (hashing, tokens); `accounts.db.test.ts` (sign-in, lockout, invites, sessions, reset; Neon dev branch); `access.test.ts` (Staff refused by Admin pages and Admin actions); `proxy.test.ts` (proxy adds the secret and user, ignores browser-sent identity, stays on the backend host); `services/api/tests/test_security.py` and `test_access.py` (`require_admin` refuses Staff; every route except `/health` rejects a wrong secret) |
| 2, batch 1: generator | `tools/generator/tests/test_generator.py`: format, rules, budgets, payroll, answer key, repeatability |
| 2a. Upload checks | `services/api/tests/test_uploads.py`: every Column Guide rule, warnings, repeats, file problems, the generator's file passes, endpoint is Admin-only with a 4 MB cap; `apps/web/tests/upload.test.ts`: precheck, request, error messages, template download |
| 2b. QuickBooks connection | `services/api/tests/test_qbo.py` (fake Intuit, SQLite): pacing, 429/503 retries, one refresh on 401, no retry of failed writes, paging, OAuth requests, tokens stored encrypted and rotated, revoked or re-keyed connections, setup creates once and reuses, refuses a wrong account type, endpoints Admin-only; `apps/web/tests/qbo.test.ts`: state cookie, state mismatch refused, Staff refused, redirect only to Intuit, code sent to FastAPI |
| 2c. Write | `services/api/tests/test_upload_write.py` (fake Intuit, SQLite): each type's record, payments after what they pay, rows already in QuickBooks skipped, interrupted upload resumed, links to older bills, unlinked bill payments as purchases, unapplied customer payments, repeated bills paid one each, refused rows and failed batches listed, job progress and counts, endpoint refuses a changed file, no connection or a second upload, stale jobs released, Admin only; `apps/web/tests/upload.test.ts`: write request, refusal messages, job polling, progress |
| 2d. Labels upload | `services/api/tests/test_labels.py` (fake Intuit, SQLite): every key rule, the generator's key passes, rows found by private note and saved with QuickBooks type and Id, related rows, rows not found listed, a new key replaces the old, a key with errors saves nothing, file problems, no connection or a running upload, Admin only, QuickBooks only read; `apps/web/tests/labels.test.ts`: precheck, request, refusal list, messages, summary |
| 2e. Reset | `services/api/tests/test_reset.py` (fake Intuit, SQLite): every transaction type deleted and lists kept, payments before what they pay, a refused delete retried in the next pass, what can't be deleted listed, a failed batch, flags and labels cleared, nothing cleared when not connected, CLEAR required, never alongside an upload, stale resets released, Admin only; `apps/web/tests/reset.test.ts`: confirmation word, request, refusal messages, progress |
| 2f. Reading back | `services/api/tests/test_sync.py` (fake Intuit with change data capture, SQLite): private note fields, first sync is a full load of every type with names, links and amounts, second sync is changes only and changes nothing, records added, changed and deleted (marked, kept), over 29 days and 1,000 changes fall back to a full load, a full load marks what QuickBooks no longer has, only reads QuickBooks, reset and connecting another company clear the cache, job outcome and failure, Staff can sync, one sync at a time, never during a reset (and reset never during a sync), stale syncs released, an upload is followed by a sync; `test_transactions.py`: newest first without deleted rows, payments show what they pay, open flags, filters, pages, bad parameters; `apps/web/tests/transactions.test.ts`: filters from the URL, date ranges, backend request, page links, labels, sync request, refusal messages, progress |
| 3a. Rule checks and scan | `services/api/tests/test_detection.py` (made-up rows; fake Intuit, SQLite): each rule check finds its case and leaves alone the near misses (8 days apart, under the split band, a payment beside its bill, a standing order, weekend fuel, round rent, a thin history, the insurance contract, payroll in budgets), a vendor planted twice still counts as weekday-only, the charge that crosses a budget and over 125% High, flags saved once per check and transaction with their details, a repeat or dismissed finding not raised again, Ids shared across types, deleted rows skipped, the scan syncs first, Staff can scan, refused without a connection or beside a scan, sync, upload or reset, sync and reset refused during a scan, a stale scan released |
| 3b. Statistics | `services/api/tests/test_detection_stats.py` (made-up rows): all 11 checks run; a charge 3 times the usual amount is a spike and 2.4 times is not, the payroll bonus's high z-score alone is not, amounts that never vary, fewer than 6 other charges; a card expense from a vendor that sends bills is the one unusual combination, with its reason and the same score every time, ordinary charges and fewer than 50 charges give none; a scan runs statistics and rules together |
| 3c. Flags inbox | `services/api/tests/test_flags.py` (SQLite): open flags High first then newest, counts by status, filters and pages, one flag beside its related records with where each stands (paid, unpaid and due, the bill a payment pays, paid by card), the cited SOP sections quoted from the index (two sections, one missing, no index), other flags on the same transaction, a related record no longer cached, confirm, dismiss and reopen with the reviewer's name, a reason needed to dismiss, only an Admin dismisses a High flag (Staff confirm it, and dismiss a Medium one), a dismissed flag stays dismissed after a scan, unknown flags, the summary and bills held; `apps/web/tests/flags.test.ts`: the inbox URL, backend paths, record cards, severity counts, review requests and refusal messages, who may dismiss, scan start and polling |
| 3d. Accuracy report | `services/api/tests/test_accuracy.py` (SQLite): months 1 to 12 apart from 13 on, from the cache's first month; recall and precision by type, a catch on a related row, a missed anomaly listed, a flag on an anomaly of another type, on a decoy and on a normal row, a dismissed flag still counted, flagged decoys and those left alone, a label on a deleted row not scored, the last finished scan, nothing to score without a cache or an answer key, Admin only; `apps/web/tests/accuracy.test.ts`: the backend request, refusal messages, percents, where wrong flags landed, month ranges |
| 4d. Onboarding | `services/api/tests/test_onboarding.py` (fake Gemini and fake Anthropic client, SQLite): no checklist before the answer, the answer searched with ONB-03 §2 and ONB-02 §2 always sent, items and links saved and read back without another model call, each person sees and ticks only their own, ticks in list order and undone, a new answer replaces the checklist and its ticks, items citing sections not sent dropped, no day-1 item left saves nothing, a reply that isn't JSON, no index, empty answers, Claude writes it when Gemini is busy and Gemini when Claude declines, lists capped; `apps/web/tests/onboarding.test.ts`: backend calls and messages, tick order and count, loading once, one build at a time, a failed build shows the question again, a tick undone when saving fails, sign-out drops a checklist still being built |
| 4e. Encoder setting | `services/api/tests/test_encoder.py` (fake Drive, Gemini and OpenAI, SQLite): OpenAI vectors 768 long, normalised, put back in order and batched by 256, plain errors for a missing key, a refusal and a spent limit; choosing OpenAI rebuilds every file with it and counts its texts, questions then embedded by OpenAI, and back to Gemini; the encoder already in use starts nothing; choosing before any index builds one; OpenAI refused without its key; a failed rebuild keeps the old index answering with its own encoder; each encoder's own refusal threshold; an OpenAI index without the key is a plain 503; Admin only and never during a resync; `apps/web/tests/sop.test.ts`: the request, the resync it returns, refusal messages, each encoder's count today |
| 4f. Scoring | `tools/eval/tests/test_eval.py` (fake API, Drive, Gemini and Anthropic): sources read as sections ("Sections 3 and 4"), the sheet's columns checked, settings from the API's .env, a run scores every question and writes the Markdown, JSON and test-set copy, only answerable answered questions judged, a refusal of an answerable question wrong without a judge, `--only`, no index or no API stops plainly, a failed answer or a timeout recorded while the run goes on, Gemini 429 waits for its retryDelay, Claude judges when Gemini can't, a reply without a verdict, the chosen judge needs its key, the targets; `services/api/tests/test_assistant.py`: search gives the 6 sections with distances and asks no model, Admin only; `test_encoder.py`: the encoder choice isn't saved when its resync can't start |
| 5a. Explanation and next steps | `services/api/tests/test_explain.py` (fake Gemini and fake Anthropic client, SQLite): every check has a citation and procedure sections; written once then cached, with what the model was told (its own section first, its procedures, the review sections and key roles, the flagged and related records); written again on request or after the index changed; citations not sent removed and steps dropped; a reply that doesn't cite the flag's own section, has no step left or isn't JSON is not saved; Claude when Gemini is busy, Gemini when Claude's reply is unusable; a cited section missing from the index, no index, unknown flags; progress streamed as events (sections, writing, failed, done), a cached one as a single done; `test_flags.py` and `test_sync.py`: a bill paid by `BillPaymentCheck` reads as paid and isn't held; `test_sop.py`: a quota used up until tomorrow is not retried; `apps/web/tests/flags.test.ts`: the explanation request, each step reported as it streams (a line split across chunks), refusal messages and a stream cut off, the writer's name |
| 5b. Follow-up email | `services/api/tests/test_follow_up.py` (fake Gemini and fake Anthropic client, SQLite): drafted with progress events, told the explanation and the flagged records, saved and shown with the flag, read back without a model, drafted again on request or without an explanation; a vendor email naming an SOP code, a section not sent, an empty body or an unknown recipient kind is not saved; Claude when Gemini is busy; no index, unknown flags; `apps/web/tests/flags.test.ts`: the streamed draft, an error event, the `mailto:` link and the copied text |
| 5c. Every flag type | `tools/eval/tests/test_flageval.py` (fake API): one flag of each type, open before reviewed; an explanation that doesn't cite its own section, a failed writing and a vendor email with an SOP code fail; `--again` and `--email` sent as asked; `--only`; the Markdown and JSON report; no flags or no API stops plainly |
| MCP server | `services/api/tests/test_mcp_server.py` (in-process MCP client, SQLite, fake encoder): every tool marked read-only; open flags High first, by severity, limited, values outside the schema refused; one flag with its transactions, cited sections (one missing from the index) and no explanation yet; unknown and malformed ids; SOP search with cite tags and distances using the index's encoder, long sections trimmed, a weak match, no index, an encoder failure as a plain tool error; vendor history by part of the name with totals by type and open flags, the months window, a wildcard matched literally; the flags summary; an SOP by code in section order, an unknown code; each SOP listed as a resource; the monthly prompt for a month, an empty month and a bad month; DATABASE_URL never used and Claude told what to set; sessions rolled back |

### Needed before each phase

| Phase | Needs |
| --- | --- |
| 2 | A QuickBooks developer account and sandbox app (client ID, secret, redirect URI) |
| 4 | A Gemini API key (Google AI Studio); a Google Cloud service account with the Drive API on and a JSON key; the "AI Project Demo Docs" folder shared with it as Viewer. Optional: an OpenAI API key with a spend limit |
| 6 | A Google Cloud project with billing, a Vercel project |

## Decisions

| Decision | Choice | Why |
| --- | --- | --- |
| Backend language | Python 3.13, FastAPI, managed with uv | Isolation Forest and z-scores (scikit-learn), Excel and CSV parsing, the test-data generator and accuracy scoring all fit Python |
| Repo shape | One repo: `apps/web` (npm workspace) and `services/api` | One place for the schema, CI and docs |
| Schema owner | Alembic in `services/api`; Next.js never runs migrations | Two tools must not fight over the database |
| Cloud Run jobs | Same image as the service, `python -m app.jobs <kind>` | One Dockerfile for the service and every job |
| Databases | Neon project `weathered-dawn-56655481`: branch `dev` for local work and for the deployed app; `production` unused | No local Postgres needed; pgvector included. The demo keeps one copy of its data, QuickBooks connection and SOP index; the cost is that local runs change what the deployed app shows, and `dev` must not be reset |
| Deploys | By hand: `gcloud run deploy --source` for the API, Vercel's GitHub integration (`main`) for the web; no CI/CD for the API | A demo with one person releasing; steps in [infra/README.md](../infra/README.md) |
| Login | Built in Next.js; Neon over HTTP (`@neondatabase/serverless`); argon2id (`@node-rs/argon2`) | ROADMAP.md puts sessions in Next.js; both libraries run on Vercel and on this Windows machine |
| QuickBooks tokens | Fernet-encrypted in one `qbo_connection` row (`QBO_TOKEN_KEY`); OAuth state in a Next.js cookie | The refresh token rotates and must be saved by whichever process refreshes; Next.js owns the browser, FastAPI owns Intuit |
| Upload on Cloud Run | Background task in the service; upload again if it stops. Test one upload in Phase 6; if it crawls, upload from a local server or turn on CPU always allocated for demo days ([upload.md](upload.md)) | Demo with one Admin; uploads are rare and safe to repeat (rows already in QuickBooks are skipped); keeps $0 and the file unstored |
| Local Python driver | `postgresql+pg8000://` in `services/api/.env`; Cloud Run keeps psycopg | Windows Smart App Control blocks psycopg's compiled library on this machine |
| Redirects after streaming | Accept a 200 with a client-side redirect when a session check fails mid-render | Next.js `cacheComponents` streams pages; no protected content is sent |

## Changes from the first version of this plan

- The browser-to-backend health check moved from Phase 0 to Phase 1, because
  Phase 0 kept the Next.js app free of code.
- A UI-flow step was added between Phase 0 and Phase 1: the design's screens as
  static pages, so later phases replace sample data rather than build layouts.
- Local development uses the Neon `dev` branch with the pg8000 driver, instead
  of the psycopg driver (blocked on this machine).
- Phase 4 comes before Phase 3. The SOPs already existed in Drive, so Phase 4
  checks them against the test data instead of writing them; three were edited
  to match (assistant.md).
- The database cache sync moved from Phase 3 into Phase 2 (batch 2f).
- The deployed app uses the Neon `dev` branch, not `production`, so the demo's
  data and connections exist once (Phase 6).

## Repo layout

```
back-office/
├─ apps/web/                 Next.js (App Router, TypeScript, Tailwind)
│  ├─ app/(auth)/            sign in, sign up
│  ├─ app/(app)/             overview, transactions, flags, upload, admin
│  ├─ app/actions/           Server Actions (auth, admin)
│  ├─ app/api/backend/       proxy to FastAPI (shared secret + signed-in user)
│  ├─ components/            sidebar, assistant panel, forms, badges
│  ├─ lib/auth/              account logic, session cookie, hashing
│  ├─ lib/mock-data.ts       sample data until each phase replaces it
│  ├─ scripts/seed-admin.ts  create or reset the Admin
│  └─ tests/                 vitest (unit + Neon dev-branch integration)
├─ services/api/             FastAPI on Cloud Run
│  ├─ app/routers/           one router per feature area
│  ├─ app/qbo/               QuickBooks client (Phase 2)
│  ├─ app/detection/         rules/ and stats/ (Phase 3)
│  ├─ app/rag/, app/llm/     SOP index and Gemini (Phases 4 and 5)
│  ├─ app/jobs/              Cloud Run job entry point
│  ├─ app/db/                models and engine
│  ├─ migrations/            Alembic
│  └─ tests/                 pytest
├─ tools/generator/          seeded test data and answer key (Phase 2)
├─ tools/eval/               accuracy and RAG evaluation (Phases 3 and 4)
├─ content/sops/             source SOPs (Phase 4)
├─ templates/                transaction upload template (Phase 2)
├─ infra/                    deploy notes and scripts (Phase 6)
└─ docs/                     ROADMAP.md, this plan
```
