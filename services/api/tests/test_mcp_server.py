"""The MCP server (docs/mcp.md), called the way a client calls it (call_tool,
read_resource, get_prompt), on the SQLite test database with a fake encoder."""

import asyncio
import json
from datetime import date
from uuid import uuid4

import pytest
from mcp import Client

from app.db.models import SopChunk, SopIndex
from app.llm.errors import EncoderError
from mcp_server import db as mcp_db
from mcp_server import queries
from mcp_server import server as mcp
from tests.test_detection import cache, d
from tests.test_flags import inbox  # noqa: F401  (fixture)

DIM = 768


def run(coro):
    return asyncio.run(coro)


def client(action):
    """Connects an MCP client to the server in-process, through the real protocol
    layer (as Claude Desktop would, without the stdio pipes), and runs `action`."""

    async def go():
        async with Client(mcp.server) as c:
            try:
                return await action(c), None
            except Exception as e:  # raised outside, not wrapped in the task group's
                return None, e

    result, error = run(go())
    if error:
        raise error
    return result


def call(name: str, **arguments):
    return client(lambda c: c.call_tool(name, arguments))


def data(name: str, **arguments) -> dict:
    result = call(name, **arguments)
    assert not result.is_error, result.content
    return result.structured_content


def read(uri: str) -> str:
    (content,) = client(lambda c: c.read_resource(uri)).contents
    return content.text


def prompt(name: str, **arguments) -> str:
    result = client(lambda c: c.get_prompt(name, arguments))
    return result.messages[0].content.text


@pytest.fixture(autouse=True)
def readonly_db(sessions):
    """The server's sessions come from the test database."""
    mcp_db.use(sessions)
    yield
    mcp_db.use(None)


@pytest.fixture
def today(monkeypatch):
    monkeypatch.setattr(queries, "_today", lambda: date(2026, 12, 15))


def one_hot(i: int) -> list[float]:
    v = [0.0] * DIM
    v[i] = 1.0
    return v


TOPICS = {"duplicate": 0, "approve": 1, "vendor": 2}  # word in the question -> dimension


@pytest.fixture
def sops(sessions, monkeypatch):
    """An index whose sections point in different directions, and an encoder that
    points a question at the section its keyword names."""
    with sessions() as s:
        index = SopIndex(encoder="gemini-embedding-001", status="active", documents=[])
        s.add(index)
        s.flush()
        for code, number, body, dim in [
            ("FIN-02", 2, "Search for the same vendor and amount in the last 60 days.", 0),
            ("FIN-01", 4, "The person who enters a transaction can never approve it.", 1),
            (
                "VEN-01",
                4,
                "A new vendor's first payment over $2,500 needs the Controller. " * 40,
                2,
            ),
        ]:
            s.add(
                SopChunk(
                    index_id=index.id,
                    doc_id=code,
                    doc_title=f"{code} Policy",
                    sop_code=code,
                    doc_link=f"https://docs.example/{code}",
                    section=f"Section {number}: Heading",
                    content=body,
                    embedding=one_hot(dim),
                )
            )
        s.commit()
    asked = []

    def embed(model: str, question: str) -> list[float]:
        asked.append(model)
        dim = next((i for word, i in TOPICS.items() if word in question.lower()), DIM - 1)
        return one_hot(dim)

    monkeypatch.setattr(mcp, "embed_question", embed)
    return asked


def flag_of(rule_id: str) -> dict:
    return next(f for f in data("list_open_flags")["flags"] if f["rule_id"] == rule_id)


# Tools


def test_every_tool_is_marked_read_only():
    tools = client(lambda c: c.list_tools()).tools
    assert {t.name for t in tools} == {
        "list_open_flags",
        "get_flag",
        "search_sops",
        "vendor_history",
    }
    assert all(t.annotations.read_only_hint and not t.annotations.destructive_hint for t in tools)


def test_open_flags_high_first_then_newest(inbox):  # noqa: F811
    out = data("list_open_flags")
    assert out["total_open"] == 3 and out["shown"] == 3
    assert [f["rule_id"] for f in out["flags"]] == [
        "duplicate_payment",
        "same_person",
        "missing_approval",
    ]
    dup = out["flags"][0]
    assert dup["severity"] == "high" and dup["party"] == "Midwest Paper"
    assert dup["amount"] == "4250.00" and dup["sop"] == "FIN-02, Section 2"
    assert "3 days after MPP-88412" in dup["reason"]


def test_open_flags_filter_and_limit(inbox):  # noqa: F811
    assert data("list_open_flags", severity="high", limit=1)["shown"] == 1
    assert data("list_open_flags", severity="high", limit=1)["total_open"] == 3
    low = data("list_open_flags", severity="low")
    assert low["flags"] == [] and low["message"] == "There are no open low flags."


def test_open_flags_refuse_values_outside_the_schema(inbox):  # noqa: F811
    assert call("list_open_flags", severity="High").is_error  # the app's lowercase values
    assert call("list_open_flags", limit=500).is_error


def test_no_open_flags_says_so():
    assert data("list_open_flags")["message"] == "There are no open flags."


def test_one_flag_with_its_transactions_and_sop_section(inbox):  # noqa: F811
    out = data("get_flag", flag_id=flag_of("duplicate_payment")["id"])
    assert out["found"] and out["title"] == "Possible duplicate payment"
    assert out["transaction"]["ref_no"] == "MPP-88412-A"
    assert out["transaction"]["state"].startswith("Unpaid")
    assert [r["ref_no"] for r in out["related_transactions"]] == ["MPP-88412"]
    (section,) = out["cited_sop_sections"]
    assert section["tag"] == "FIN-02 §2" and section["text"].startswith("Search for the same")
    assert out["explanation"] is None and "Opening the flag" in out["explanation_note"]


def test_a_cited_section_missing_from_the_index_is_noted(inbox):  # noqa: F811
    out = data("get_flag", flag_id=flag_of("missing_approval")["id"])
    by_tag = {c["tag"]: c for c in out["cited_sop_sections"]}
    assert by_tag["FIN-01 §2"]["text"] == "Over $5,000: the Controller and the CEO."
    assert (
        by_tag["FIN-01 §5"]["text"] is None and "not in the active" in by_tag["FIN-01 §5"]["note"]
    )


def test_unknown_and_malformed_flag_ids(inbox):  # noqa: F811
    missing = data("get_flag", flag_id=str(uuid4()))
    assert missing["found"] is False and "list_open_flags" in missing["message"]
    assert call("get_flag", flag_id="not-a-uuid").is_error


def test_search_returns_the_closest_sections_with_cite_tags(sops):
    out = data("search_sops", question="Is this a duplicate bill?", top_k=2)
    assert out["weak_match"] is False and "message" not in out
    first, second = out["sections"]
    assert first["cite"] == "FIN-02 §2" and first["sop_code"] == "FIN-02"
    assert first["distance"] == 0.0 and second["distance"] == 1.0
    assert sops == ["gemini-embedding-001"]  # the encoder that built the index


def test_search_trims_long_sections(sops):
    (section,) = data("search_sops", question="new vendor payment", top_k=1)["sections"]
    assert len(section["text"]) <= queries.SECTION_CHARS + 20
    assert section["text"].endswith("[trimmed]")


def test_a_question_far_from_every_section_is_a_weak_match(sops):
    out = data("search_sops", question="What is the dress code?")
    assert out["weak_match"] is True and "don't cover it" in out["message"]


def test_search_without_an_index_says_to_resync(monkeypatch):
    monkeypatch.setattr(mcp, "embed_question", lambda model, q: pytest.fail("embedded"))
    out = data("search_sops", question="Who approves bills?")
    assert out["sections"] == [] and out["message"] == queries.NO_INDEX


def test_an_encoder_failure_is_a_plain_tool_error(sops, monkeypatch):
    def broken(model, question):
        raise EncoderError("OPENAI_API_KEY is not set")

    monkeypatch.setattr(mcp, "embed_question", broken)
    result = call("search_sops", question="duplicate")
    assert result.is_error and "OPENAI_API_KEY is not set" in result.content[0].text


def test_vendor_history_with_totals_by_type_and_open_flags(inbox, today):  # noqa: F811
    out = data("vendor_history", vendor="midwest")  # any case, part of the name
    assert out["since"] == "2026-06-15" and out["total_transactions"] == 3
    # The payment (Dec 3), then the duplicate (Nov 6), then the original (Nov 3)
    assert [t["ref_no"] for t in out["transactions"]] == [None, "MPP-88412-A", "MPP-88412"]
    assert out["totals"] == [
        {"party": "Midwest Paper", "type": "Bill", "count": 2, "amount": "8500.00"},
        {"party": "Midwest Paper", "type": "BillPayment", "count": 1, "amount": "4250.00"},
    ]
    dup = out["transactions"][1]["open_flags"]
    assert [f["rule_id"] for f in dup] == ["duplicate_payment"]


def test_vendor_history_window_and_unknown_vendor(inbox, today, sessions):  # noqa: F811
    with sessions() as s:
        cache(s, "Bill", "9", d(1, 5, 2025), "Old Vendor", "10.00")
        s.commit()
    old = data("vendor_history", vendor="old vendor", months=6)
    assert old["transactions"] == [] and "The latest is Old Vendor on 2025-01-05" in old["message"]
    assert data("vendor_history", vendor="old vendor", months=24)["total_transactions"] == 1
    nobody = data("vendor_history", vendor="%")  # a wildcard is matched literally
    assert nobody["transactions"] == [] and "No vendor or customer" in nobody["message"]


def test_months_back_keeps_the_day_in_range():
    assert queries.months_back(date(2026, 8, 31), 6) == date(2026, 2, 28)
    assert queries.months_back(date(2026, 3, 15), 15) == date(2024, 12, 15)


# Resources


def test_flags_summary_counts_open_flags_by_severity_and_type(inbox):  # noqa: F811
    out = json.loads(read("flags://summary"))
    assert out["open_total"] == 3
    assert out["by_severity"] == {"high": 3, "medium": 0, "low": 0}
    assert {t["type"] for t in out["by_type"]} == {
        "duplicate_payment",
        "same_person",
        "missing_approval",
    }
    assert all(t["open"] == 1 and t["sop"] for t in out["by_type"])


def test_an_sop_by_code_in_section_order(inbox):  # noqa: F811
    text = read("sop://fin-01")  # any case
    assert text.startswith("# FIN-01 Policy\n\nSource: https://docs.example/FIN-01")
    assert text.index("Over $5,000") < text.index("can never approve")  # §2 before §4


def test_an_unknown_sop_is_an_error(inbox):  # noqa: F811
    with pytest.raises(Exception, match="no SOP with the code HR-99"):
        read("sop://HR-99")


def test_each_sop_is_listed_as_its_own_resource(inbox):  # noqa: F811
    app = mcp.MCPServer(name="test")
    assert mcp.register_sop_resources(app) == 2

    async def look(c):
        return (await c.list_resources()).resources, await c.read_resource("sop://FIN-02")

    async def go():
        async with Client(app) as c:
            return await look(c)

    resources, read_back = run(go())
    listed = {str(r.uri): r for r in resources}
    assert set(listed) == {"sop://FIN-01", "sop://FIN-02"}
    assert listed["sop://FIN-01"].title == "FIN-01 Policy"
    assert "2 sections" in listed["sop://FIN-01"].description
    assert "Search for the same vendor" in read_back.contents[0].text


def test_no_index_lists_no_sops():
    assert mcp.register_sop_resources(mcp.MCPServer(name="test")) == 0


# Prompt


def test_monthly_review_lists_that_months_flags(inbox):  # noqa: F811
    text = prompt("monthly_review", month="2026-11")
    assert "dated November 2026" in text and "Open flags (2)" in text
    assert "Possible duplicate payment" in text and "Same person entered and approved" in text
    assert "Missing or insufficient approval" not in text  # Oct 29
    assert "get_flag" in text and "cite only SOP sections" in text


def test_monthly_review_with_no_flags_and_a_bad_month(inbox):  # noqa: F811
    assert "no open flags" in prompt("monthly_review", month="2026-07")
    # A raised error reaches the client only as "Error rendering prompt", so the
    # prompt itself says what is wrong.
    bad = prompt("monthly_review", month="2026-13")
    assert '"2026-13" is not a month' in bad and "YYYY-MM" in bad


# Read-only


def test_the_api_database_url_is_never_used_and_claude_is_told_why(monkeypatch):
    from mcp_server.config import get_mcp_settings

    mcp_db.use(None)
    monkeypatch.setenv("DATABASE_URL", "postgresql+pg8000://writer@example/db")
    monkeypatch.setenv("DATABASE_URL_READONLY", "")
    get_mcp_settings.cache_clear()
    try:
        result = call("list_open_flags")
        assert result.is_error
        assert "DATABASE_URL_READONLY is not set" in result.content[0].text
    finally:
        get_mcp_settings.cache_clear()


def test_a_session_is_rolled_back_not_committed(sessions):
    from app.db.models import AppSetting

    with mcp_db.session() as s:
        s.add(AppSetting(key="probe", value={}))
        s.flush()
    with sessions() as s:
        assert s.get(AppSetting, "probe") is None
