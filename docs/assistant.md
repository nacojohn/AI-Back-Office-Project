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
| 4c. Answers | Search, streamed answers with checked citations, refusals, the assistant panel as a real chat, daily usage counts; Claude Haiku as the other answer model, chosen on the Admin page |
| 4d. Onboarding | First-sign-in welcome, the role question, a cited day-1 and week-1 checklist saved per user |
| 4e. Encoder setting | The Admin encoder choice, and OpenAI `text-embedding-3-small` as the backup when `OPENAI_API_KEY` is set |
| 4f. Scoring | `tools/eval` runs the test set against the live index and Gemini and writes a report |

## Index (4b)

- **Reading Drive:** list the files in the folder (not trashed). Google Docs are exported as Markdown, which keeps headings and tables; PDF text is read with `pypdf`, DOCX with `python-docx`. Other file types are skipped and listed.
- **Sections:** each "Section N" of an SOP is one chunk, tables included; a section over about 1,500 characters is split with a small overlap. Each chunk keeps the SOP code (FIN-01, from the title), the title, the section heading ("Section 3: No splitting"), the text and the Drive link. The text that is embedded starts with the title and section, so a short section still says what it belongs to. The metadata preamble (owner, effective date) and "Related SOPs" are not indexed: every test-set source is a numbered section, and a list of SOP names would loosely match many questions. A file with no "Section N" headings is cut at its headings, or kept whole. The 19 SOPs give 112 chunks (75 to 1,440 characters, so none is split today).
- **Encoder:** `gemini-embedding-001` (`GEMINI_EMBED_MODEL`) at 768 dimensions, with task type `RETRIEVAL_DOCUMENT` for sections and `RETRIEVAL_QUERY` for questions. Vectors are normalised, as Google recommends below the full 3,072 dimensions.
- **Free-tier quota counts texts, not HTTP requests.** Every text in a batch counts as one of the free tier's 100 a minute and 1,000 a day (found in the first real build). Batches are 90 texts, and one pacer per process keeps embeddings at 90 texts in any minute, leaving room for questions. A full build (112 sections) is 2 HTTP requests over about a minute and uses 112 of the day's 1,000; `ai_usage` counts texts for embeddings. A 429 is retried after Gemini's own `retryDelay` (plus a second), with backoff, up to 5 tries.
- **Only what changed is read.** Each index records every file's Drive ID, modified time and, for PDF and DOCX, its checksum. A resync:
  - copies the chunks and vectors of unchanged files from the active index into the new one, inside the database: no Drive export and no Gemini request;
  - reads and embeds new and changed files;
  - leaves out files no longer in the folder.
  - It reports, for example, "2 changed, 1 new, 16 unchanged, 0 removed".
  - Everything is read again when the encoder changes (vectors from two encoders can't be mixed) or when the Admin chooses "Full resync".
- **Swap when complete:** the new index is built as `building` while the active one keeps answering. When it is complete, one transaction retires the old index and activates the new one (the database allows only one active index). A failed build is marked failed and the old index stays active. Chunks of retired and failed indexes are deleted (their rows stay as history), and a build left `building` by a crashed process is marked failed at the next resync. An empty folder fails the build rather than swapping in an empty index.
- **Job:** `POST /sop/resync` (Admin) starts a `jobs` row (`kind` resync) as a background task, like upload and reset; `GET /sop/resync/jobs/{id}` and `/latest` report progress; `GET /sop/status` (any signed-in user) gives the active index (encoder, documents, sections, when built, each file with its code, link and chunk count), plus the latest resync for an Admin, for the Admin page's "SOP source" panel. `?full=true` asks for a full resync. One resync at a time; a stale one is released after 10 minutes.
- **Code:** `app/rag/drive.py` (service account, listing, reading), `app/rag/sections.py`, `app/llm/gemini.py` (encoder and pacer), `app/llm/usage.py`, `app/rag/index.py` (the job), `app/routers/sop.py`; tests in `tests/test_sop.py` against `tests/fake_google.py`. Web: `lib/sop.ts`, `components/sop-panel.tsx`.
- **First real build (dev, 2026-12-11):** 19 files, 112 sections, 2 HTTP requests; a second resync copied all 112 with no Drive export and no Gemini request. Test-set Q01 found FIN-01, Section 2 first.
- **Migration 0006:** `sop_indexes` gains the file list (`documents`: id, title, code, modified time, checksum, link, chunk count), chunk count, finish time and error; `sop_chunks` gains the SOP code and Drive link; new `app_settings` (key and value; the encoder choice) and `ai_usage` (day, provider, kind, request count).

## Answers (4c)

- `POST /assistant/ask` (any signed-in user) takes the question (up to 1,000 characters) and the conversation so far, which the browser keeps; the last 6 turns are used.
- **Search:** the question is embedded with the encoder that built the active index, never the setting, so a question asked during an encoder switch still matches. A follow-up is embedded after the previous question ("Who approves $3,200?" then "And over $5,000?"). Question embeddings skip the resync pacer, which keeps resyncs to 90 of the free tier's 100 texts a minute. The 6 closest sections are taken by cosine distance (pgvector's HNSW index; the tests' SQLite compares in Python). No index, or a failed embedding, is an ordinary error (409 or 503) before the answer starts.
- **Refusal without a request:** if even the closest section is further than `SOP_REFUSE_DISTANCE` (0.45), the answer is a refusal and Gemini is not called. Measured on the dev index (2026-12-11): the 31 answerable questions' closest section is 0.20 to 0.30 away, the 9 unanswerable ones 0.36 to 0.42, off-topic questions ("Write me a poem about cats") 0.46 and up. The unanswerable test-set questions are on-topic (dress code, parental leave), so they go to Gemini, which can name who to ask; the threshold only stops questions that have nothing to do with the SOPs.
- **Generation:** `gemini-3.5-flash` (`GEMINI_MODEL`), with `thinkingLevel` low (`GEMINI_THINKING`) and temperature 0.2. Checked against Gemini's model list on 2026-12-11: 3.7 and 3.8 Flash were listed but answered 503 "high demand" that day, and 2.5 Flash is closed to new users. Gemini gets the 6 sections plus ONB-02, Section 2 (key roles, always sent), each labelled with its citation, and is told to answer only from them, cite each fact as `[FIN-01 §3]`, and begin with "The SOPs don't cover this." when they don't, naming who to ask from ONB-02. A reply that begins that way is marked refused.
- **Checked citations:** as the text streams, the server holds back any `[...]` until it closes and keeps only citations that match a section that was sent; any other is removed (`[FIN-01, Section 3]` is read as `[FIN-01 §3]`, and brackets that aren't citations, such as `[Full Name]`, pass through). A section without a code or number is cited by its title.
- **Streaming:** the reply is newline-delimited JSON (`application/x-ndjson`): `sources` (the sections sent, with their Drive links), then `text` pieces, then `end` (`refused`, `cited`, `removed`, and `model`, the model that wrote it), or `error` with a plain message. The Next.js `/api/backend` proxy passes the streamed body through.
- **The panel:** the assistant panel on each page is a real chat. Citations show as links to the SOP in Drive, and the sections an answer cites are listed under it. The conversation is kept in the browser tab (sessionStorage), so it follows the person between pages and an answer keeps streaming after they move on; Sign out clears it. The onboarding checklist (4d) sits above the chat. Phase 5's "What should I do?" uses the same endpoint.
- **Limits:** a 429 or 503 from Gemini is retried with backoff (up to 5 tries, honouring `retryDelay`), then answered with a plain message. Each question embedding and each answer Gemini starts is counted in `ai_usage` (`embed` counts texts, `generate` answers); `GET /sop/status` gives an Admin today's counts and the model, which the Admin "Models" panel shows in place of the sample "312 of 1,000".
- **Latency:** on 2026-12-11 Gemini was under heavy load: the first text came after 4 to 127 seconds, at either thinking level, with the same answers. The panel says "Searching the SOPs…" then "Writing the answer…". Scoring (4f) decides whether `minimal` thinking is good enough.
- **Code:** `app/rag/search.py`, `app/rag/answer.py` (prompt, citation filter, events), `app/llm/gemini.py` (`GeminiGenerator`), `app/google_api.py` (`open_stream`), `app/routers/assistant.py`; tests in `tests/test_assistant.py`. Web: `lib/assistant.ts`, `lib/chat-store.ts`, `components/assistant-panel.tsx`.

## Answer model

- The Admin "Models" panel chooses which model writes assistant answers: **Gemini Flash** (`GEMINI_MODEL`, free tier, the default) or **Claude Haiku** (`claude-haiku-5-5`, `ANTHROPIC_MODEL`). `PUT /assistant/answer-model` (Admin) saves the choice in `app_settings` (`answer_model`). A model whose API key isn't set can't be chosen and is shown disabled.
- **Backup:** the other model, when its key is set, writes the answer if the chosen one fails before showing any text (busy, out of quota, down, or Claude declining). Text already shown can't be taken back, so a failure mid-answer is an error, not a switch. The `end` event names the model that wrote the answer.
- **Claude:** the Anthropic Python SDK (`app/llm/claude.py`), streamed with `messages.stream` at effort `low` (`ANTHROPIC_EFFORT`; Haiku 5.5 defaults to `medium`), with no sampling parameters (Haiku 5.5 rejects them) and at most 8,000 output tokens. The SDK retries 429, 529 and 5xx 4 times before the answer starts. A `refusal` stop reason counts as a failure, so Gemini answers instead.
- **Cost:** Claude Haiku 5.5 is $0.10 per million input tokens and $0.50 per million output tokens: about $0.0005 for an answer from 7 sections. Set a monthly spend limit on the Anthropic account.
- **Same prompt, same checks:** both models get the same system prompt, sections and conversation (`turns_for`), and their text goes through the same citation check.
- **Usage:** `ai_usage` counts answers per provider (`gemini` or `anthropic`, kind `generate`); the Admin panel shows today's count under each model.
- **Key:** `ANTHROPIC_API_KEY` in `services/api/.env` locally; on Cloud Run, a Secret Manager secret, like `GEMINI_API_KEY`.
- **Code:** `app/llm/claude.py`, `app/llm/writers.py` (options, choice, order), `app/llm/errors.py`; tests in `tests/test_answer_model.py` against a fake Anthropic client. Web: `components/answer-model.tsx`, `setAnswerModel` in `lib/sop.ts`.

## Onboarding (4d)

- **Table `onboarding`** (migration 0007): one row per user, written only by FastAPI. It holds:
  - the person's answer to "What will you be working on?";
  - the intro line and the items (`id`, `when` day1 or week1, `text`, `cite`);
  - the cited sections with their Drive links;
  - the ticked item ids;
  - the model that wrote it, and when it was made.
  A new answer replaces the row, and its ticks start again.
- **First sign-in:** sign-in lands on the Overview, where the panel is open. It shows the welcome by name and the question, with one quick answer for each role checklist in ONB-03 ("Bills and payments", "Managing a team", "Warehouse and delivery") or the person's own words (up to 300 characters). There is no job-role field at sign-up.
- **Building:** `POST /assistant/onboarding` (any signed-in user, for themselves) searches the answer like a question, framed as "New hire day 1 and week 1 checklist for someone working on: …", which finds ONB-03's role checklists first.
  - Besides the 6 closest sections, it always sends ONB-03 §2 ("Everyone, day 1") and ONB-02 §2 (key roles).
  - The chosen answer model, with the other as backup, returns the intro and the day-1 and week-1 items as structured output (JSON schema), each item with the cite label of its section. Gemini uses `generateContent` with `responseJsonSchema` and a 180-second timeout. Claude uses `output_config.format` at the same effort as its answers.
  - The prompt says: day 1 is the "Everyone, day 1" items then the role's own; "Complete Section 2" is replaced by those items; a step for one job title only ("Senior Bookkeeper only") is included only when the answer clearly matches that title. When no role checklist matches, only "Everyone, day 1" is given, and the intro says who to ask.
  - **Checked items:** an item whose cite isn't a section that was sent is dropped, and each list is capped at 15 items. A checklist with no day-1 item left is refused, and the backup model tries instead. The refusal threshold for questions doesn't apply: an answer no checklist matches still gets day 1.
  - Each build counts one embedding and one `generate` in `ai_usage`.
- **Reading and ticking:** `GET /assistant/onboarding` returns the caller's checklist, or null before they answer. `PUT /assistant/onboarding/items/{id}` ticks or unticks one item of the caller's own checklist; an unknown item is a 404.
- **The panel:** the checklist sits above the chat on every page, with its sections linked to Drive, "n of m done", and "New checklist", which asks the question again (with "Keep my current checklist"). A tick shows at once and is undone if saving fails. The browser tab keeps one copy, so a checklist still being built survives moving between pages. Sign out clears it.
- **First build on dev (2026-12-11, Claude Haiku):** each of the three quick answers gave its ONB-03 role checklist with "Everyone, day 1" first, in 2 to 6 seconds, with no items dropped. "Software development" gave only "Everyone, day 1" and an intro naming Grace Kim. Gemini Flash gave the same "Bills and payments" checklist after one 429 and a retry, in 65 seconds: with Gemini as the answer model, the panel's "Building your checklist…" can last a minute or more.
- **Code:** `app/rag/onboarding.py` (prompt, schema, check), `structured` in `app/llm/gemini.py` and `app/llm/claude.py`, the endpoints in `app/routers/assistant.py`; tests in `tests/test_onboarding.py`. Web: `lib/onboarding.ts` (calls and the tab's copy), `components/assistant-panel.tsx`; tests in `tests/onboarding.test.ts`.

## Encoder setting (4e)

- **The choice:** the Admin "Models" panel offers **Gemini** (`GEMINI_EMBED_MODEL`, free tier, the default) or **OpenAI** `text-embedding-3-small` (paid, offered only when `OPENAI_API_KEY` is set; otherwise shown disabled). `PUT /sop/encoder` (Admin) saves it in `app_settings` (`sop_encoder`: `gemini` or `openai`).
- **A switch rebuilds the index.** Vectors from two encoders can't be mixed, so there is no automatic fallback between them. When the active index was built with another encoder, the endpoint starts a resync, which reads every file again ("the encoder changed to …"), and returns that job; the "SOP source" panel follows it. Choosing the encoder already in use starts nothing. The choice is refused while a resync runs, since that one was started with the old encoder.
- **Questions follow the active index**, never the setting, so the assistant keeps answering with the old index during a switch, and after a failed one. The panel then says "The assistant searches with … until a resync with … completes."
- **OpenAI:** `POST /v1/embeddings` with `dimensions: 768` (the same column as Gemini's) and up to 256 texts a request, through the shared HTTP client and its retries. No pacer: it is paid per token, under $0.01 for a full build. Its texts are counted in `ai_usage` under `openai`, and the panel shows today's count under each encoder. Set a monthly spend limit on the OpenAI account.
- **Each encoder has its own refusal threshold.** OpenAI's distances run higher: on dev (2026-12-11), "Who needs to approve a $3,200 payment?" was 0.32 from FIN-01 §2 with OpenAI and 0.23 with Gemini; the dress code 0.60 and 0.40; a poem about cats 0.87 and 0.46. `OPENAI_REFUSE_DISTANCE` is 0.75, checked on the whole test set in 4f: answerable 0.28 to 0.51, unanswerable 0.56 to 0.67.
- **The choice is saved with its resync**, in one transaction: if the job can't be created, the setting is unchanged (found in 4f, when a job naming a user who doesn't exist was refused after the choice had been saved).
- **First switch on dev (2026-12-11):** to OpenAI, 19 files and 112 sections in one request, 26 seconds; back to Gemini, 2 requests, 76 seconds (the pacer). The three on-topic probe questions found the same top section with both.
- **Code:** `app/llm/encoders.py` (options, choice, threshold, factory), `app/llm/openai_api.py`, `PUT /sop/encoder` in `app/routers/sop.py`; tests in `tests/test_encoder.py`, with OpenAI in `tests/fake_google.py`. Web: `components/encoder-choice.tsx`, `setEncoder` in `lib/sop.ts`.

## Scoring (4f)

`tools/eval` (its own uv project, package `sopeval`) exports the test set from the sheet as CSV through the service account and asks every question of the running API, as a signed-in Admin, against the live index and the Admin's chosen answer model. It writes a report to `tools/eval/reports/` (git-ignored): Markdown for people, JSON for comparing runs, and the copy of the test set it used.

- **Run:** start the API, then in `tools/eval`: `uv run python -m sopeval [--api-url http://localhost:8080] [--judge gemini|claude] [--only Q01,Q05]`. Keys and ids come from `services/api/.env` (`--env` for another file).
- **Per question:** `POST /assistant/search` (Admin only, added for scoring) gives the 6 sections found with their distances and whether the question is past the encoder's refusal threshold; `POST /assistant/ask` gives the answer, its checked citations, whether it refused and the model that wrote it. The ask stream alone isn't enough: a question refused for distance sends no sections.
- **The judge** sees the question, the expected answer and the answer, and returns `correct`, `partly` or `wrong` with a reason (structured output). Gemini by default, Claude with `--judge claude`; the other judges when the first fails. A refused answerable question is wrong without a judge; unanswerable questions aren't judged.
- **One question failing** (a timeout, a dropped connection) is recorded as an error in the report and the run goes on.

| Measure | How | Target |
| --- | --- | --- |
| Right section found | Any section of "Source (SOP, section)" among the 6 found (the JSON also has whether all were) | 90% or more |
| Right section cited | Any section of "Source" among the answer's checked citations | 85% or more |
| Refusals | "Answerable from SOPs" against whether the assistant refused | 8 of the 9 unanswerable refused; 2 or fewer answerable wrongly refused |
| Correct answers | The judge compares each answer with "Expected answer" | 85% correct |

The report also gives the distance from each question to its closest section, answerable against not, with the threshold, and lists every miss with the question, the sections found, the citations, the verdict and the answer.

**First runs (dev, 2026-12-11, Claude Haiku answering, Claude Haiku judging):**

| Measure | Gemini index | OpenAI index |
| --- | --- | --- |
| Right section found | 31 of 31 | 30 of 31 |
| Right section cited | 31 of 31 | 30 of 31 |
| Unanswerable refused | 9 of 9 | 9 of 9 |
| Answerable wrongly refused | 0 | 1 (Q08: ONB-02 §5 not found) |
| Correct answers | 28 of 31 (90%) | 25 of 31 (81%) |
| Closest section, answerable / not | 0.20 to 0.30 / 0.36 to 0.42 | 0.28 to 0.51 / 0.56 to 0.67 |

- **Gemini meets every target** and stays the default encoder. OpenAI meets all but correct answers: it is a working backup, not an equal.
- **Misses on the Gemini index:** Q23 opens "the Controller can approve it" before naming the CEO; Q30 and Q31 leave out a second fact the question didn't ask for directly (who may dismiss a High flag, the PTO carry-over), judged partly correct.
- **Refusals** all begin "The SOPs don't cover this." and name someone to ask. Three name a different person from the test set (Q32 and Q37 Grace Kim, not the Controller; Q40 the CEO, not the Controller); this isn't a measure.
- **The judge:** Gemini was planned, but on 2026-12-11 it took about 5 minutes for some judgments (free-tier 429 waits), so a full run would have taken hours; Claude judged both runs in about 2 minutes each. Claude Haiku also wrote the answers, so it graded its own model's work against the expected answers; a Gemini-judged run on a quieter day is the cross-check.
- **Not measured yet:** Gemini Flash as the answer model, and `minimal` thinking (4c). Choose Gemini on the Admin page, set `GEMINI_THINKING`, restart the API and run again.

**Done:** the scores on the Gemini index meet the targets above.

## Tests

Each batch is tested against a fake Gemini and a fake Drive, as upload is tested against a fake Intuit: reading each file type, sections and splitting, unchanged files copied without a Drive or Gemini request, changed and removed files, the swap never leaving the assistant without an index, a failed build keeping the old index, the question's encoder taken from the active index, citations checked, refusal below the threshold, the stream's events, 429 retries, onboarding saved per user, resync Admin only and asking open to Staff.

## Settings (services/api)

| Variable | Value |
| --- | --- |
| `GEMINI_API_KEY` | From Google AI Studio |
| `GEMINI_MODEL` | Gemini Flash model name (`gemini-3.5-flash`) |
| `GEMINI_THINKING` | `minimal`, `low` (default), `medium` or `high` |
| `SOP_REFUSE_DISTANCE` | Refuse without a model beyond this cosine distance, for an index built with Gemini (0.45) |
| `GEMINI_EMBED_MODEL` | `gemini-embedding-001` |
| `GOOGLE_SERVICE_ACCOUNT_FILE` | Path to the service account's JSON key |
| `SOP_FOLDER_ID` | The SOPs folder |
| `SOP_TEST_SET_ID` | The test-set sheet (scoring only; the service account needs read access to it) |
| `OPENAI_API_KEY` | Optional: the backup encoder |
| `OPENAI_REFUSE_DISTANCE` | The refusal threshold for an index built with OpenAI (0.75) |
| `ANTHROPIC_API_KEY` | Optional: Claude as the other answer model |
| `ANTHROPIC_MODEL` | `claude-haiku-5-5` |
| `ANTHROPIC_EFFORT` | `low` (default), `medium` or `high` |
