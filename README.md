# AI Back Office

Reviews QuickBooks transactions against the company's own SOPs and onboards new
staff from those same SOPs. Spec and roadmap: [docs/ROADMAP.md](docs/ROADMAP.md).

## Layout

| Path | What |
| --- | --- |
| `apps/web` | Next.js frontend (Vercel). Session checks and proxy to the API. |
| `services/api` | FastAPI backend (Cloud Run service + jobs). Owns the database schema (Alembic). |
| `tools/generator` | Seeded test-data generator and answer key |
| `tools/eval` | Precision/recall and RAG grounding evaluation |
| `content/sops` | Source SOPs, synced to the Google Drive folder |
| `templates` | Transaction upload template |
| `infra` | Deploy notes and scripts |

## Local development

Prerequisites: Node 24, Python 3.13, [uv](https://docs.astral.sh/uv/), and a Neon
dev branch with its connection string.

```sh
# backend (owns the database schema, so run it first)
cd services/api
cp .env.example .env            # DATABASE_URL (direct, not pooled) and INTERNAL_SECRET
uv sync
uv run alembic upgrade head     # create or update tables in Neon
uv run uvicorn app.main:app --reload --port 8080
uv run pytest

# frontend
cp apps/web/.env.example apps/web/.env   # same INTERNAL_SECRET, pooled DATABASE_URL
npm install
npm run seed:admin -w @back-office/web -- --email you@example.com --name "Your Name"
npm run dev:web                 # http://localhost:3000
npm run test -w @back-office/web
```

On Windows with Smart App Control, psycopg's compiled library can be blocked:
use `postgresql+pg8000://` in `services/api/.env` (pg8000 is pure Python).

## Accounts

- The Admin is created by hand with `seed:admin`. It prints a generated password
  once, or uses `ADMIN_PASSWORD` if set. Running it again resets that account.
- Staff sign up at `/signup` with a single-use invite code from Admin settings.
- Admins reset passwords from Admin settings; the new password is shown once.
- Sessions are 7-day http-only cookies backed by the `sessions` table.
  Failed sign-ins are limited to 5 per email and 20 per IP in 15 minutes.
