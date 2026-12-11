# SOP and onboarding assistant

Phase 4: the assistant answers questions from the company's SOPs in Google Drive, cites the document and section for every fact, and says so when the SOPs don't cover a question. Every new account gets a day-1 and week-1 checklist built from the SOPs. Phase 5 reuses the same search and answers for flag explanations and "What should I do?".

## Sources

| What | Where | Used by |
| --- | --- | --- |
| The SOPs | Drive folder "AI Project Demo Docs / SOPs" (`SOP_FOLDER_ID`): 19 Google Docs, ONB-01 to ONB-03, IT-01 to IT-03, FIN-01 to FIN-10, VEN-01, HR-01 and HR-02 | The index (4b) |
| The test set | Google Sheet "SOP Assistant Test Set" (`SOP_TEST_SET_ID`), tab "Test Set", in "AI Project Demo Docs" next to the SOPs folder: 40 questions, 31 answerable and 9 not | Scoring (4f) only, never indexed |

The SOPs were checked against the test data's rules (docs/generator.md) before this phase: people, approval limits, splitting, separation of duties, budgets, payroll, the March insurance premium and the payment run match. Three SOP edits made them agree: the annual bonus is paid with the December 15 payroll (FIN-07, Section 5); bill payments are never released at weekends but card purchases from vendors open at weekends are allowed (FIN-02, Section 5); and FIN-10, Section 3 lists round amounts (FIN-02, Section 3) and card charges from vendors that send bills (FIN-08, Section 3 and FIN-02, Section 5), so every flag type has an SOP section to cite. Test-set questions Q13 and Q26 were updated to match.

## Access to Google

- **Drive:** one service account, read only (`drive.readonly`), through `google-auth`. Its JSON key is always used, including on Cloud Run, so the app can move to another Google account by swapping the key. It never falls back to Cloud Run's own identity; a missing key fails the resync with a plain message.
  - Locally: `GOOGLE_SERVICE_ACCOUNT_FILE=secrets/drive-service-account.json`; `services/api/secrets/` is git-ignored.
  - Cloud Run: the key is stored in Secret Manager and mounted as a file; the variable points at the mount path.
  - The "AI Project Demo Docs" folder is shared with the service account as Viewer, which covers the SOPs folder and the test set. Resync reads only `SOP_FOLDER_ID`.
- **Gemini:** `GEMINI_API_KEY` from Google AI Studio. Free tier: inputs may be used to improve Google's products, so only synthetic company data is sent.

## Batches

| Batch | Delivers |
| --- | --- |
| 4a. Test set | The 40 questions in the Drive sheet, checked against the SOPs (Q13 and Q26 updated). No code |
| 4b. Index | Drive loader, sections, embeddings, resync that reads only changed files, swap when complete, Admin "Resync SOPs" and status |
| 4c. Answers | Search, streamed answers with checked citations, refusals, the assistant panel as a real chat, daily usage counts |
| 4d. Onboarding | First-sign-in welcome, the role question, a cited day-1 and week-1 checklist saved per user |
| 4e. Encoder setting | The Admin encoder choice, and OpenAI `text-embedding-3-small` as the backup when `OPENAI_API_KEY` is set |
| 4f. Scoring | `tools/eval` runs the test set against the live index and Gemini and writes a report |

## Index (4b)

- **Reading Drive:** list the files in the folder (not trashed). Google Docs are exported as Markdown, which keeps headings and tables; PDF text is read with `pypdf`, DOCX with `python-docx`. Other file types are skipped and listed.
- **Sections:** each "Section N" of an SOP is one chunk, tables included; a section over about 1,500 characters is split with a small overlap. Each chunk keeps the SOP code (FIN-01, from the title), the title, the section heading ("Section 3: No splitting"), the text and the Drive link. The text that is embedded starts with the title and section, so a short section still says what it belongs to. 19 SOPs give about 150 chunks.
- **Encoder:** `gemini-embedding-001` (`GEMINI_EMBED_MODEL`) at 768 dimensions, with task type `RETRIEVAL_DOCUMENT` for sections and `RETRIEVAL_QUERY` for questions. Vectors are normalised, as Google recommends below the full 3,072 dimensions. Up to 100 texts go in one batch request, so a full build is 2 requests (free tier: 100 requests a minute, 1,000 a day).
- **Only what changed is read.** Each index records every file's Drive ID, modified time and, for PDF and DOCX, its checksum. A resync:
  - copies the chunks and vectors of unchanged files from the active index into the new one, inside the database: no Drive export and no Gemini request;
  - reads and embeds new and changed files;
  - leaves out files no longer in the folder.
  - It reports, for example, "2 changed, 1 new, 16 unchanged, 0 removed".
  - Everything is read again when the encoder changes (vectors from two encoders can't be mixed) or when the Admin chooses "Full resync".
- **Swap when complete:** the new index is built as `building` while the active one keeps answering. When it is complete, one transaction retires the old index and activates the new one (the database allows only one active index). A failed build is marked failed and the old index stays active.
- **Job:** `POST /sop/resync` (Admin) starts a `jobs` row (`kind` resync) as a background task, like upload and reset; `GET /sop/resync/jobs/{id}` and `/latest` report progress; `GET /sop/status` gives the active index (encoder, documents, sections, when built) for the Admin page's "SOP source" panel. One resync at a time; a stale one is released after 10 minutes.
- **Migration 0006:** `sop_indexes` gains the file list (`documents`: id, title, code, modified time, checksum, link, chunk count), chunk count, finish time and error; `sop_chunks` gains the SOP code and Drive link; new `app_settings` (key and value; the encoder choice) and `ai_usage` (day, provider, kind, request count).

## Answers (4c)

- `POST /assistant/ask` (any signed-in user) takes the question and the last few turns of the conversation, which the browser keeps.
- **Search:** the question is embedded with the encoder that built the active index, never the setting, so a question asked during an encoder switch still matches. The 6 closest sections are taken by cosine distance.
- **Refusal without a request:** if even the closest section is too far from the question (a threshold tuned on the test set), the answer is a refusal and Gemini is not called.
- **Generation:** Gemini Flash (`GEMINI_MODEL`; the current model name is checked against Gemini's model list when this batch is built) gets the sections and is told to answer only from them, cite each fact as `[FIN-01 §3]`, and say plainly when the SOPs don't cover the question, naming who to ask from ONB-02 when the SOPs say who owns the topic.
- **Checked citations:** the server keeps only citations that match a section that was sent; any other is removed. The answer's sources are those sections, with their Drive links.
- **Streaming:** the reply is a stream of events: the sources first, then the text as it is written, then the end. The Next.js `/api/backend` proxy already passes a streamed body through.
- **The panel:** the assistant panel on each page becomes a real chat, with the sources as links. Phase 5's "What should I do?" uses the same endpoint.
- **Limits:** a 429 from Gemini is retried with backoff, then answered with a plain message. Each request is counted in `ai_usage`, and the Admin page shows today's counts in place of the sample "312 of 1,000".

## Onboarding (4d)

- New table `onboarding` (one row per user, written by FastAPI): the person's answer to "What will you be working on?", the checklist, which items are ticked, and when it was made.
- On first sign-in the panel opens with a welcome by name and the question. There is no job-role field at sign-up.
- The answer is searched like a question, mostly finding ONB-03's checklists by role. Gemini returns the day-1 and week-1 items as structured output, each with the SOP section it comes from.
- Ticked items are saved. The panel stays docked and can be collapsed; the person can ask for the checklist again with a new answer.

## Encoder setting (4e)

- The Admin "Models" panel's encoder choice is saved in `app_settings`. Changing it starts a full resync; questions keep using the old index until the new one is active.
- OpenAI `text-embedding-3-small` with `dimensions: 768` is offered only when `OPENAI_API_KEY` is set; otherwise the option is shown disabled. The account should have a monthly spend limit.

## Scoring (4f)

`tools/eval` exports the test set from the sheet as CSV through the service account, asks every question against the live index and Gemini, and writes a report to `tools/eval/reports/` (git-ignored) with the copy of the test set it used.

| Measure | How | Gemini requests | Target |
| --- | --- | --- | --- |
| Right section found | "Source (SOP, section)" against the 6 sections found | None | 90% or more |
| Right section cited | "Source" against the answer's checked citations | None | 85% or more |
| Refusals | "Answerable from SOPs" against whether the assistant refused | None | 8 of the 9 unanswerable refused; 2 or fewer answerable wrongly refused |
| Correct answers | Gemini, as judge, compares each answer with "Expected answer": correct, partly correct or wrong | 31 | 85% correct |

A run is about 110 Gemini requests (40 embeddings, up to 40 answers, 31 judgments), inside the free tier. Every miss is listed in the report with the question, the sections found and the answer.

**Done when** the scores meet the targets above.

## Tests

Each batch is tested against a fake Gemini and a fake Drive, as upload is tested against a fake Intuit: reading each file type, sections and splitting, unchanged files copied without a Drive or Gemini request, changed and removed files, the swap never leaving the assistant without an index, a failed build keeping the old index, the question's encoder taken from the active index, citations checked, refusal below the threshold, the stream's events, 429 retries, onboarding saved per user, resync Admin only and asking open to Staff.

## Settings (services/api)

| Variable | Value |
| --- | --- |
| `GEMINI_API_KEY` | From Google AI Studio |
| `GEMINI_MODEL` | Gemini Flash model name |
| `GEMINI_EMBED_MODEL` | `gemini-embedding-001` |
| `GOOGLE_SERVICE_ACCOUNT_FILE` | Path to the service account's JSON key |
| `SOP_FOLDER_ID` | The SOPs folder |
| `SOP_TEST_SET_ID` | The test-set sheet (scoring only) |
| `OPENAI_API_KEY` | Optional: the backup encoder |
