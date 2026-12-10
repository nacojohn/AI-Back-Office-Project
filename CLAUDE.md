## Project Specifications & Roadmap
- Product features, architecture, and roadmap milestones are documented in `docs/ROADMAP.md`
- Screen designs: Claude Design artifact "AI Back Office screens and flows" (slug 1e8828a3-8e9b-4efe-91b9-c4be54892253), screens 1-7 plus a user flow

## Layout
- `apps/web`: Next.js (App Router, TypeScript, Tailwind), npm workspace `@back-office/web`
- `services/api`: FastAPI on Python 3.13, managed with uv. Run uv from PowerShell (Git Bash gets "permission denied")
- Alembic in `services/api/migrations` owns the whole schema. Next.js only reads and writes `users` and `sessions`, and never runs migrations

## Commands
- Web: `npm run dev:web`, `npm run lint:web`, `npm run build:web` (from repo root)
- API (in `services/api`): `uv run uvicorn app.main:app --reload --port 8080`, `uv run pytest`, `uv run ruff check .`, `uv run ruff format .`, `uv run alembic upgrade head`

## Rules
- Every API router except `/health` and QuickBooks webhooks depends on `require_internal_secret`
- Only the upload and reset jobs write to QuickBooks. Everything else is read-only
- Cloud Run jobs reuse the API image: `python -m app.jobs <kind>`
