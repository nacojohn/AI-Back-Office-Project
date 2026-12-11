# SOPs linked to flags

Phase 5: each flag explains, in plain English, what was found and which SOP section it breaks; says what to do next, step by step from the SOPs; and drafts the follow-up email. Rules and statistics still decide what is flagged (docs/detection.md); the model only explains. It reuses the assistant's answer models, citation checks and Admin model choice (docs/assistant.md). Nothing is ever sent or written to QuickBooks.

## Batches

| Batch | Delivers |
| --- | --- |
| 5a. Explanation and next steps | On first opening a flag, the answer model writes the explanation, citing the flag's SOP section, and "What should I do?", 2 to 6 steps each citing its section. Checked, then cached on the flag |
| 5b. Follow-up email | "Draft follow-up email" on the flag: recipient, subject and body from the flag and the SOPs, to copy. Never sent |
| 5c. Every flag type | One flag of each of the 11 types explained on dev, every explanation citing its type's section; the results here |

## Sections sent

Each check has a hand-set list of SOP sections for its next steps in `app/detection/catalog.py`, as the limits are, so the same flag always gets the same sections and no question embedding is needed. The model gets:

- the sections the flag cites (FIN-10, Section 3, as in detection.md);
- the check's procedure sections (below);
- FIN-10, Section 5 (reviewing a flag) and Section 6 (flags and the payment run), and ONB-02, Section 2 (key roles: who to tell, by name).

| Check | Cites | Procedure sections |
| --- | --- | --- |
| `duplicate_payment` | FIN-02 §2 | FIN-03 §2 (found before payment), FIN-03 §3 (already sent) |
| `split_under_limit` | FIN-01 §3 | FIN-01 §2 (approval limits) |
| `missing_approval` | FIN-01 §2, §5 | FIN-02 §4 (payment run) |
| `same_person` | FIN-01 §4 | ONB-02 §4 (separation of duties) |
| `new_vendor_large` | VEN-01 §4 | VEN-01 §3 (checks before approval) |
| `amount_spike` | FIN-10 §3 | FIN-02 §3 (matching), FIN-03 §4 (wrong amount) |
| `unusual_combination` | FIN-08 §3 | FIN-02 §5 (payment timing and methods) |
| `weekend_payment` | FIN-02 §5 | FIN-01 §6 (urgent payments), FIN-08 §3 (cards) |
| `round_amount` | FIN-02 §3 | FIN-03 §4 (wrong amount) |
| `payment_no_bill` | FIN-02 §4 | FIN-01 §7 (recurring exceptions), FIN-03 §3 |
| `budget_overrun` | FIN-04 §3 | FIN-04 §2 (the budgets) |

## Explanation and next steps (5a)

- **When:** the first time anyone opens a flag, the Flags page asks for it (`POST /flags/{id}/explanation`, any signed-in user) and shows the check's own reason meanwhile. It is saved on the flag, so it is written once per flag, not at scan time: a scan of 115 flags would spend most of a free-tier day, and most flags may never be opened. `GET /flags/{id}` includes it once written.
- **Written again** when the active SOP index has changed since (its sections may have), or when a reviewer asks ("Write again"), for example after the bill was paid.
- **What the model sees:** the check's title, severity, reason and numbers; the flagged record and the related ones as the flag card shows them (dates, amounts, vendor, category, memo, who entered and approved, where each stands); and the sections above, each with its cite label. Never the answer key.
- **What it returns** (structured output, JSON schema): `explanation`, 2 to 4 sentences that say what was found and why it matters, citing the section it breaks as `[FIN-02 §2]`; and `steps`, each one short action with the cite label of its section.
- **Checked:** citations in the explanation that weren't sent are removed, as in answers; an explanation that no longer cites one of the flag's own sections is refused. A step citing a section that wasn't sent is dropped; at most 6 are kept, and at least 1 must be left. A refused reply is tried again with the backup model; if both fail, nothing is saved and the page says so, with "Try again".
- **Saved** on the flag (migration 0010): the explanation, the steps, the model that wrote them, when, and the SOP index used.
- **Progress while it is written:** the endpoint answers with newline-delimited JSON events, like the assistant: `sections` (the sections chosen), `writing` (a model has started, with its name), `failed` (it failed or its reply didn't pass the check, and the next one tries), then `done` with the explanation, or `error`. A cached explanation is a single `done`. The card shows the check's own reason, then the steps so far with a spinner and the seconds elapsed (after 15 seconds of Gemini, a note that the free tier can take a minute), and grey lines where "What should I do?" will appear, so nothing pops in from a blank card. The models' own reasoning isn't shown: neither API returns it from a structured reply.
- **The page:** the explanation takes the place of the reason under the flag's title, its citations linked to the SOP in Drive; "What should I do?" lists the steps, each with its section. Both name the model that wrote them.
- **Code:** `app/rag/explain.py` (sections, prompt, schema, check), `PROCEDURES` and `REVIEWING` in `app/detection/catalog.py`, `POST /flags/{id}/explanation` and `facts` in `app/routers/flags.py`; tests in `tests/test_explain.py`. Web: `components/flag-guidance.tsx`, `explainFlag` in `lib/flags.ts`, and `components/citations.tsx` (citation links, shared with the assistant panel).

**Found on the first real runs (dev, 2026-12-11):**

- Claude cited only the procedure sections at first, never the section the flag breaks, so every reply was refused. The flag's facts now name that section (`sop_section`) and the prompt says to cite it.
- Claude applied High-flag rules (kept out of the payment run, only the Controller dismisses) to a Medium flag. The prompt now says severity rules apply only to their severity, and orders the steps: check, act, record the outcome.
- **Every bill read as unpaid.** QuickBooks names a bill's payment link `BillPaymentCheck` or `BillPaymentCreditCard`, not `BillPayment`, so the flag cards, the Overview's "bills held" (17 on dev, really 0) and the explanations treated paid bills as unpaid (a 3c bug). Sync now stores those links as `BillPayment`, and the flags code reads either name, since already-cached rows keep the old name until a full load.
- **Gemini's free tier allows 20 generations a day** for `gemini-3.6-flash`, and that day's were used up. Retries waited up to 60 seconds 4 times even when Gemini asked for a wait of 9 hours, so a request hung for 4 minutes before the backup answered. Google calls now give up at once when the wait asked for is over the 60-second cap. With 20 a day, caching each explanation matters, and Claude Haiku is the practical writer.

**Status:** 5a is done. One flag of each of the 11 types was explained on dev by Claude Haiku, in 4 to 9 seconds each, and every explanation cites its type's section. The panel builds and its tests pass, but has not yet been clicked through in a browser.
