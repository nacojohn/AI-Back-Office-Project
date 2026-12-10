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
# frontend
npm install
npm run dev:web                 # http://localhost:3000

# backend
cd services/api
cp .env.example .env            # fill in DATABASE_URL and INTERNAL_SECRET
uv sync
uv run alembic upgrade head     # create tables in Neon
uv run uvicorn app.main:app --reload --port 8080
uv run pytest
```
