# MCP server

An MCP (Model Context Protocol) server that lets Claude answer questions from the app's live data, such as "What High flags are open, and which SOP applies?" For now it runs locally over stdio for Claude Desktop. A remote (streamable HTTP) deploy comes later.

## Shape

- Package `services/api/mcp_server/`, beside `app/`. It shares the API's uv project and venv, so it calls the API's own query code (`app.routers.flags`, `app.rag.search`) rather than copying it. Later it can ship in the API image, as the Cloud Run jobs do.
- SDK: the official MCP Python SDK v2 (`mcp[cli]>=2.3,<3`), `from mcp.server import MCPServer`. Not FastMCP (`mcp.server.fastmcp`, removed in v2).
- Read-only, in three layers: its own Postgres role that can only `SELECT` four tables; every transaction opened `READ ONLY`; and no code path that writes. It never calls QuickBooks. It never writes a flag explanation; it only shows the cached one.
- stdout carries the protocol, so nothing may `print()`. Logs go to stderr.

| File | Purpose |
| --- | --- |
| `mcp_server/config.py` | `McpSettings`: the API's `Settings` plus `DATABASE_URL_READONLY`. Environment variables only (or `services/api/.env` when started from `services/api`) |
| `mcp_server/db.py` | Read-only engine and sessions. Never falls back to `DATABASE_URL` |
| `mcp_server/embed.py` | Embeds a question with the encoder that built the active index, without the usage counter (which writes to `ai_usage`) |
| `mcp_server/queries.py` | The reads, as plain functions of a session: open flags, one flag, SOP search, one SOP, SOP list, vendor history, flag counts, a month's flags. Results trimmed |
| `mcp_server/server.py` | The `MCPServer`: tools, resources, prompt |
| `mcp_server/__main__.py` | `python -m mcp_server` runs it over stdio |
| `tests/test_mcp_server.py` | Every tool, resource and the prompt, through an in-process `mcp.Client` (the real protocol layer), on the SQLite test database with a fake encoder |

Errors: a missing `DATABASE_URL_READONLY`, an unreachable database, a refused query and a failed embedding are raised as `ToolError`, whose message reaches Claude. Any other exception reaches it only as "Error executing tool …", with the traceback on stderr. A prompt can't pass an error message on at all (the client sees "Error rendering prompt"), so `monthly_review` answers a bad month with a message asking for YYYY-MM.

## What it offers

Tools (all marked read-only):

| Tool | Reuses | Returns |
| --- | --- | --- |
| `list_open_flags(severity: "high" \| "medium" \| "low" \| None, limit=20)` (the app's own `Severity` type, so Claude sends the values it reads back) | `Severity`, `summary`, `inbox_order` from `app.routers.flags` | Open flags, High first then newest, with the reason and SOP citation; the total open. `limit` 1 to 50 |
| `get_flag(flag_id)` | `detail` from `app.routers.flags` | The flag, why it was raised, the flagged and related transactions, the cited SOP sections quoted from the active index, the cached explanation and next steps if any |
| `search_sops(question, top_k=5)` | `active_index`, `search`, `refuse_distance` | The closest SOP sections (code, section, cite tag, text, link, distance) and `weak_match` when even the closest is past the refuse distance. `top_k` 1 to 10 |
| `vendor_history(vendor, months=6)` | `QboTransaction`, `like_pattern` and `open_flags_of` from `app.routers.transactions` | Transactions whose party name contains `vendor` in the last `months` months, newest first (at most 50), totals by vendor and type, open flags on each |

Resources:

- `sop://{code}` (template): the whole SOP from the active index, section by section.
- One fixed resource per SOP in the active index (`sop://FIN-01` and so on), named after its title, registered when the server starts. An SOP added later is still readable through the template.
- `flags://summary`: open flags by severity and by type (JSON).

Prompt: `monthly_review(month: "YYYY-MM")`. It loads that month's open flags (by transaction date) into the message and asks Claude to review them for the Controller: open `get_flag` for the High ones, cite only the SOP sections the tools return, and suggest next steps.

Limits on size: SOP section text cut at 1,500 characters, a whole SOP at 12,000, lists at 50 rows. An empty result says so in a `message` field.

## Read-only role (Neon, `dev` branch)

Run in the Neon SQL Editor on branch `dev`, as the owner role. Use your database's name (`neondb` by default):

```sql
CREATE ROLE mcp_readonly WITH LOGIN PASSWORD 'a-long-random-password';
GRANT CONNECT ON DATABASE neondb TO mcp_readonly;
GRANT USAGE ON SCHEMA public TO mcp_readonly;
-- Only what the server reads: no users, sessions or QuickBooks tokens.
GRANT SELECT ON flags, sop_indexes, sop_chunks, qbo_transactions TO mcp_readonly;
ALTER ROLE mcp_readonly SET default_transaction_read_only = on;
ALTER ROLE mcp_readonly SET statement_timeout = '15s';
```

A table added by a later migration isn't readable until it is granted. Then set
`DATABASE_URL_READONLY=postgresql+pg8000://mcp_readonly:<password>@<direct host>/neondb?sslmode=require` (pg8000 locally, as for the API).

## Environment

| Variable | Needed for |
| --- | --- |
| `DATABASE_URL_READONLY` | Everything |
| `GEMINI_API_KEY`, `GEMINI_EMBED_MODEL` | `search_sops` when the active index was built with Gemini |
| `OPENAI_API_KEY` | `search_sops` when it was built with OpenAI |
| `SOP_REFUSE_DISTANCE`, `OPENAI_REFUSE_DISTANCE` | Optional; the API's defaults |

## Running

From `services/api` (PowerShell):

- Inspector: `uv run mcp dev mcp_server/server.py`
- Directly: `uv run python -m mcp_server`
- Tests: `uv run pytest tests/test_mcp_server.py`

Started from `services/api`, the server also reads `services/api/.env`; variables set in the environment (such as Claude Desktop's `env` below) win over it.

Claude Desktop (`%APPDATA%\Claude\claude_desktop_config.json`), then quit and reopen Claude Desktop. Its logs are in `%APPDATA%\Claude\logs\mcp-server-back-office.log`:

```json
{
  "mcpServers": {
    "back-office": {
      "command": "C:\\Users\\<you>\\.local\\bin\\uv.exe",
      "args": ["--directory", "C:\\path\\to\\back-office\\services\\api", "run", "python", "-m", "mcp_server"],
      "env": {
        "DATABASE_URL_READONLY": "postgresql+pg8000://mcp_readonly:<password>@<host>/neondb?sslmode=require",
        "GEMINI_API_KEY": "<key>",
        "GEMINI_EMBED_MODEL": "gemini-embedding-001"
      }
    }
  }
}
```
