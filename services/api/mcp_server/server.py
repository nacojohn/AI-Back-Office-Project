"""The back office's MCP server (docs/mcp.md): read-only tools, resources and a prompt
over the app's flags, SOPs and cached QuickBooks transactions.

Run over stdio with `uv run python -m mcp_server`, or in the Inspector with
`uv run mcp dev mcp_server/server.py` (both from services/api). stdout carries the
protocol, so nothing here may print: logs go to stderr."""

import sys
from pathlib import Path

# `mcp dev` and `mcp run` load this file by its path, with only mcp_server/ on the
# import path. Add services/api so `app` and `mcp_server` import as packages.
_API_DIR = str(Path(__file__).resolve().parent.parent)
if _API_DIR not in sys.path:
    sys.path.insert(0, _API_DIR)

import json
import logging
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from datetime import date
from typing import Annotated, Any
from uuid import UUID

import anyio.to_thread
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ResourceError, ToolError
from mcp.server.mcpserver.resources import FunctionResource
from mcp.types import ToolAnnotations
from pydantic import Field
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.orm import Session

from app.google_api import GoogleApiError
from app.llm.errors import EncoderError, GeneratorError
from app.routers.flags import Severity
from mcp_server import db, queries
from mcp_server.embed import embed_question

logging.basicConfig(
    stream=sys.stderr, level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
)
log = logging.getLogger("mcp_server")

INSTRUCTIONS = """\
Read-only access to a small company's AI back office: anomaly flags raised on its \
QuickBooks transactions, the company's standard operating procedures (SOPs, codes such \
as FIN-01), and a cached copy of its transactions.

- Flags have a severity (high, medium, low) and cite the SOP section they relate to, \
such as "FIN-02, Section 2". Cite SOP sections as the tools give them, e.g. [FIN-02 §2].
- Answer policy questions only from SOP text returned by search_sops or an sop:// \
resource. Never invent policy, limits or names.
- Nothing here can confirm, dismiss, pay or change anything. Those happen in the app."""

READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True)


@contextmanager
def _session() -> Iterator[Session]:
    """A read-only session whose setup and database errors reach Claude with a message
    it can pass on. Any other exception reaches it only as "Error executing tool"."""
    try:
        with db.session() as s:
            yield s
    except db.ConfigError as e:
        raise ToolError(str(e)) from e
    except OperationalError as e:
        log.exception("Database unreachable")
        raise ToolError(
            "The database couldn't be reached. Try again in a minute: Neon may be waking up."
        ) from e
    except DBAPIError as e:
        log.exception("Database error")
        first_line = str(e.orig).splitlines()[0] if e.orig else type(e).__name__
        raise ToolError(f"The database refused the query: {first_line}") from e


@asynccontextmanager
async def lifespan(app: MCPServer) -> AsyncIterator[dict]:
    """On start, list each SOP in the active index as its own resource. If the
    database can't be reached the server still starts: sop://{code} works later."""
    try:
        count = await anyio.to_thread.run_sync(register_sop_resources, app)
        log.info("Listed %d SOPs as resources", count)
    except Exception:
        log.exception("Couldn't list the SOPs as resources; sop://{code} still works")
    yield {}


server = MCPServer(
    name="back-office",
    title="AI Back Office",
    instructions=INSTRUCTIONS,
    version="0.1.0",
    lifespan=lifespan,
)


# Tools


@server.tool(title="List open flags", annotations=READ_ONLY)
def list_open_flags(
    severity: Annotated[
        Severity | None, Field(description="Only flags of this severity; omit for all.")
    ] = None,
    limit: Annotated[int, Field(ge=1, le=50, description="How many flags to show.")] = 20,
) -> dict[str, Any]:
    """List the open (not yet confirmed or dismissed) anomaly flags, High first, then the
    newest transaction.

    Use it for questions such as "What High flags are open?" or "What needs review?",
    and to find a flag's id for get_flag. Each flag gives its id, title, severity, the
    flagged transaction (type, txn_id, date, party, amount), the reason it was raised
    and the SOP section it cites (sop). `total_open` counts every match, even past
    `limit`. For counts alone, the flags://summary resource is cheaper."""
    with _session() as s:
        return queries.open_flags(s, severity, limit)


@server.tool(title="Get one flag", annotations=READ_ONLY)
def get_flag(
    flag_id: Annotated[UUID, Field(description="The flag's id, from list_open_flags.")],
) -> dict[str, Any]:
    """Get everything about one flag: why it was raised and the check's numbers, the
    flagged transaction (amount, dates, who entered and approved it, paid or not),
    related transactions (such as the original of a duplicate), the text of the SOP
    sections it cites, the cached explanation with next steps if one was written in the
    app, and other flags on the same transaction.

    Use it after list_open_flags when asked about a specific flag, why something was
    flagged, or which SOP applies and what to do. It never writes an explanation."""
    with _session() as s:
        return queries.flag(s, flag_id)


@server.tool(title="Search the SOPs", annotations=READ_ONLY)
def search_sops(
    question: Annotated[
        str, Field(min_length=1, max_length=1000, description="A question in plain words.")
    ],
    top_k: Annotated[int, Field(ge=1, le=10, description="How many sections to return.")] = 5,
) -> dict[str, Any]:
    """Search the company's SOPs by meaning and return the closest sections: SOP code,
    title, section heading, a cite tag such as "FIN-01 §3", the text and a link.

    Use it for any question about policy or procedure (approval limits, who approves
    what, how to handle a duplicate, vendor setup) and to find the SOP behind a flag
    when get_flag doesn't quote it. If `weak_match` is true the SOPs probably don't
    cover the question: say so instead of answering from the sections. For a whole SOP
    whose code you know, read the sop://{code} resource instead."""
    with _session() as s:
        try:
            return queries.sop_search(s, question, top_k, embed_question)
        except (GoogleApiError, EncoderError, GeneratorError) as e:
            raise ToolError(f"The question couldn't be embedded for search: {e}") from e


@server.tool(title="Vendor history", annotations=READ_ONLY)
def vendor_history(
    vendor: Annotated[
        str,
        Field(min_length=1, max_length=100, description="All or part of the vendor's name."),
    ],
    months: Annotated[int, Field(ge=1, le=24, description="How many months back.")] = 6,
) -> dict[str, Any]:
    """Show a vendor's recent transactions from the cached copy of QuickBooks: bills,
    bill payments and expenses (customers match too), newest first, at most 50, with
    the open flags on each, plus count and total amount by vendor name and type.

    Use it to judge whether a flagged amount is normal for that vendor, to look for
    repeats, or for "what have we paid X lately?". The name match is partial and
    ignores case, so it can match several vendors: the totals are per name. Totals are
    per type because a bill and its payment are the same money twice."""
    with _session() as s:
        return queries.vendor_history(s, vendor, months)


# Resources


def _read_sop(code: str) -> str:
    code = code.strip().upper()
    with _session() as s:
        text = queries.sop_document(s, code)
    if text is None:
        raise ResourceError(f"The active SOP index has no SOP with the code {code}.")
    return text


@server.resource(
    "sop://{code}",
    name="sop",
    title="SOP by code",
    description="The whole text of one SOP from the active index, section by section, "
    "by its code (FIN-01, VEN-01, ONB-02...).",
    mime_type="text/markdown",
)
def sop_by_code(code: str) -> str:
    return _read_sop(code)


def register_sop_resources(app: MCPServer) -> int:
    """One fixed resource per SOP in the active index, so a client can list them."""
    with _session() as s:
        sops = queries.sop_list(s)
    for sop in sops:
        app.add_resource(
            FunctionResource.from_function(
                _reader(sop["code"]),
                uri=f"sop://{sop['code']}",
                name=sop["code"],
                title=sop["title"],
                description=f"{sop['title']}: the whole SOP, {sop['sections']} sections. "
                f"Cite its sections as {sop['code']} §N.",
                mime_type="text/markdown",
            )
        )
    return len(sops)


def _reader(code: str):
    def read() -> str:
        return _read_sop(code)

    return read


@server.resource(
    "flags://summary",
    name="flags_summary",
    title="Open flags summary",
    description="How many flags are open, by severity and by type, with each type's SOP.",
    mime_type="application/json",
)
def flags_summary() -> str:
    with _session() as s:
        return json.dumps(queries.flag_counts(s), indent=2)


# Prompt


def _month(month: str) -> date | None:
    try:
        return date.fromisoformat(f"{month.strip()}-01")
    except ValueError:
        return None


def _line(f: dict) -> str:
    return (
        f"- [{(f['severity'] or '').upper()}] {f['title']} · {f['type']} {f['txn_id']} · "
        f"{f['date']} · {f['party']} · {f['amount']} · SOP: {f['sop']} · flag id {f['id']}\n"
        f"  Reason: {f['reason']}"
    )


@server.prompt(title="Monthly flag review")
def monthly_review(month: Annotated[str, Field(description="The month, as YYYY-MM.")]) -> str:
    """Review one month's open flags for the Controller: what happened, which SOP section
    applies and what to do next."""
    first = _month(month)
    if first is None:
        # An error raised here reaches the client only as "Error rendering prompt".
        return (
            f'"{month}" is not a month. Ask me which month to review, as YYYY-MM '
            "(for example 2026-11)."
        )
    key = f"{first:%Y-%m}"
    with _session() as s:
        flags, total = queries.month_flags(s, key)
    name = f"{first:%B %Y}"
    if not flags:
        return (
            f"There are no open flags on transactions dated {name}. Say so briefly, and read "
            "the flags://summary resource to mention what is open in other months."
        )
    shown = "" if total == len(flags) else f", the first {len(flags)} shown"
    listing = "\n".join(_line(f) for f in flags)
    return f"""Review the open flags on transactions dated {name} and write a short report \
for the Controller.

Open flags ({total}{shown}):
{listing}

How to work:
1. Call get_flag for each High flag to see the transaction, the related records and the \
cited SOP section's text. Do the same for others when the reason alone isn't clear.
2. If a flag's SOP section isn't quoted, find it with search_sops. Use vendor_history \
when it helps to know whether an amount is usual for the vendor.

The report:
- One line: how many flags, by severity.
- High flags first. For each: what happened in a sentence, the SOP section that applies \
cited as [FIN-02 §2], and the next step you suggest to the Controller.
- Then Medium and Low, grouped by type, briefly.
- Patterns across flags, such as one vendor or one person appearing several times.

Rules: cite only SOP sections the tools returned, and never invent policy, amounts or \
names. Suggest next steps; don't say anything was done. This connection is read-only, \
and flags are confirmed or dismissed in the app."""


def main() -> None:
    server.run("stdio")


if __name__ == "__main__":
    main()
