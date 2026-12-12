# Infrastructure

How the app is deployed (Phase 6). Deployed Dec 11 to 12, 2026, by hand; there
is no CI/CD for deploys (it's a demo). CI in `.github/workflows/ci.yml` only
tests.

| Part | Where | Address |
| --- | --- | --- |
| Web | Vercel project `ai-back-office-project`, root `apps/web`, production branch `main`, functions in `iad1` | https://ai-back-office-project.vercel.app |
| API | Cloud Run service `back-office-api`, project `ai-back-office-517504`, region `us-east4` | https://back-office-api-1059280260556.us-east4.run.app |
| Database | Neon project `weathered-dawn-56655481`, branch **`dev`** (shared with local work) | |

## Choices

- **One database for local and deployed.** The deployed app uses the Neon `dev`
  branch, so the Admin, SOP index, QuickBooks connection and flags carry over.
  Anything run locally (upload, reset, scan, the web DB tests) shows up in the
  deployed app. Never reset the `dev` branch in Neon.
- **Same `QBO_TOKEN_KEY` everywhere.** The QuickBooks tokens are stored encrypted
  in the shared database; a different key on Cloud Run couldn't read them.
- **No Cloud Run jobs yet.** Uploads, resets, syncs, scans and resyncs run as
  background tasks in the service (`app/jobs` is still a stub).
- **$0 when idle:** `min-instances 0` (a cold start of a few seconds),
  `max-instances 2`, 1 GiB, request-based CPU.
- **Secret Manager holds 8 secrets.** The free tier covers 6, so about $0.12 a
  month.

## Cloud Run settings

Service account `back-office-api@ai-back-office-517504.iam.gserviceaccount.com`,
which can only read its own secrets.

Secrets (Secret Manager, `latest` version):

| Env var | Secret |
| --- | --- |
| `DATABASE_URL` | `DATABASE_URL` (the `dev` direct URL with `postgresql+psycopg://`) |
| `INTERNAL_SECRET` | `INTERNAL_SECRET` (same value in Vercel) |
| `QBO_CLIENT_SECRET`, `QBO_TOKEN_KEY` | same names |
| `GEMINI_API_KEY`, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` | same names |
| file `/secrets/drive/key.json` | `DRIVE_SERVICE_ACCOUNT_JSON` |

Plain env vars: `ENVIRONMENT=production`,
`GOOGLE_SERVICE_ACCOUNT_FILE=/secrets/drive/key.json`,
`QBO_REDIRECT_URI=https://ai-back-office-project.vercel.app/api/qbo/callback`
(also registered on the Intuit app), and `QBO_CLIENT_ID`, `QBO_ENVIRONMENT`,
`GEMINI_MODEL`, `GEMINI_EMBED_MODEL`, `SOP_FOLDER_ID`, `ANTHROPIC_MODEL`,
`ANTHROPIC_EFFORT` copied from `services/api/.env`.

Images go to Artifact Registry `cloud-run-source-deploy` (us-east4), with a
cleanup policy that keeps the 2 newest.

## Vercel settings

Env vars: `BACKEND_URL` (the Cloud Run address), `INTERNAL_SECRET` (as above),
`DATABASE_URL` (the `dev` pooled URL, as in `apps/web/.env`). Every push to
`main` deploys production; other branches get preview deployments that use the
same backend and database.

## Releasing a change

1. Migrations first, if any: in `services/api`, `uv run alembic upgrade head`
   (local `.env` already points at the same `dev` branch).
2. Web: fast-forward `main` to `dev` and push; Vercel deploys it.
3. API, from `services/api` in PowerShell (gcloud keeps the existing env vars,
   secrets and settings):

   ```powershell
   gcloud run deploy back-office-api --source . --region us-east4 --project ai-back-office-517504
   ```

   `.gcloudignore` keeps `.env`, `secrets/` and tests out of the upload.
4. Check: `/health` is public; `/health/db` needs the `X-Internal-Secret` header
   and answers `{"status":"ok","database":"reachable"}`.

Changing a secret: `gcloud secrets versions add <NAME> --data-file <file>`,
then `gcloud run services update back-office-api --region us-east4` so a new
revision reads it. Changing a plain setting:
`gcloud run services update back-office-api --region us-east4 --update-env-vars KEY=value`.

## Still to do in Phase 6

- One upload on Cloud Run to settle docs/upload.md's open question.
- QuickBooks webhooks and in-app alerts; the cold-start decision (ROADMAP.md,
  open item 6) belongs with them.
