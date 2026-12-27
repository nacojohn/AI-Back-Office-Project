## Project Specifications & Roadmap
- Product features, architecture, and roadmap milestones are documented in `docs/ROADMAP.md`
- Build phases, current status and technical decisions: `docs/IMPLEMENTATION_PLAN.md`. Update its Status table when a phase is finished
- Detection (Phase 3): `docs/detection.md`
- SOPs linked to flags (Phase 5): `docs/sop-links.md`
- Test-data generator (Phase 2): `docs/generator.md`. Its people, approval, budget and payroll rules must match the SOPs in Drive ("AI Project Demo Docs / SOPs")
- SOP and onboarding assistant (Phase 4): `docs/assistant.md`. Test set: Google Sheet "SOP Assistant Test Set"
- MCP server (read-only, for Claude Desktop): `docs/mcp.md`, code in `services/api/mcp_server/`
- Screen designs: Claude Design artifact "AI Back Office screens and flows" (slug 1e8828a3-8e9b-4efe-91b9-c4be54892253), screens 1-7 plus a user flow

## Layout
- `apps/web`: Next.js (App Router, TypeScript, Tailwind), npm workspace `@back-office/web`
- `services/api`: FastAPI on Python 3.13, managed with uv. Run uv from PowerShell (Git Bash gets "permission denied")
- Alembic in `services/api/migrations` owns the whole schema. Next.js only reads and writes `users` and `sessions`, and never runs migrations

## Commands
- Web: `npm run dev:web`, `npm run lint:web`, `npm run build:web` (from repo root); `npm run test -w @back-office/web` (vitest; DB tests use apps/web/.env and clean up after themselves)
- Seed or reset the Admin: `npm run seed:admin -w @back-office/web -- --email ... --name "..."`
- API (in `services/api`): `uv run uvicorn app.main:app --reload --port 8080`, `uv run pytest`, `uv run ruff check .`, `uv run ruff format .`, `uv run alembic upgrade head`
- Test data (in `tools/generator`, its own uv project): `uv run python -m generator [--seed 42] [--out output]`, `uv run pytest` (`GENERATOR_SEED` picks another seed), `uv run ruff check .`
- Assistant scoring (in `tools/eval`, its own uv project; needs the API running on port 8080, reads keys from `services/api/.env`): `uv run python -m sopeval [--judge gemini|claude] [--only Q01,Q05]`, `uv run pytest`. Reports go to `tools/eval/reports/` (git-ignored)
- MCP server (in `services/api`): `uv run python -m mcp_server` (stdio), `uv run mcp dev mcp_server/server.py` (Inspector); needs `DATABASE_URL_READONLY` (read-only role, docs/mcp.md)
- Flag explanation check (in `tools/eval`, same needs): `uv run python -m flageval [--again] [--email] [--only duplicate_payment,...]`; exits 1 if any flag type fails (docs/sop-links.md, 5c)

## Databases
- Neon project `weathered-dawn-56655481`: branch `dev` for local work **and the deployed app** (shared; never reset it). `production` is unused
- Deployed (infra/README.md): web https://ai-back-office-project.vercel.app (Vercel, from `main`); API Cloud Run `back-office-api` in `us-east4`, project `ai-back-office-517504`, deployed by hand with `gcloud run deploy --source`
- `apps/web/.env` uses the pooled URL; `services/api/.env` uses the direct URL with `postgresql+pg8000://` locally (psycopg is blocked by Windows Smart App Control on this machine)

## Auth
- Next.js owns sign-in: `lib/auth/core.ts` (logic, no Next imports), `lib/auth/session.ts` (cookie `bo_session`), Server Actions in `app/actions/`
- With `cacheComponents` on, `redirect()` after streaming starts returns 200 plus a client-side NEXT_REDIRECT; protected content is never sent
- Browser calls to the backend go through `/api/backend/[...path]`, which adds `X-Internal-Secret`, `X-User-Id`, `X-User-Access`; FastAPI reads them with `get_caller` / `require_admin`

## Rules
- Every API router except `/health` and QuickBooks webhooks depends on `require_internal_secret`
- Only the upload and reset jobs write to QuickBooks. Everything else is read-only
- Cloud Run jobs reuse the API image: `python -m app.jobs <kind>`
