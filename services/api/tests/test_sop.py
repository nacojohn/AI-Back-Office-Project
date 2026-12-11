"""The SOP index and resync (docs/assistant.md, "Index (4b)"), against the fake Drive
and Gemini. Nothing here reaches Google."""

import math
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.db.models import AiUsage, AppSetting, Job, SopChunk, SopIndex
from app.llm import encoders
from app.llm.gemini import GeminiEncoder, TextPacer
from app.rag.drive import (
    DOCX,
    PDF,
    DriveClient,
    DriveError,
    ServiceAccountToken,
    docx_to_markdown,
    pdf_to_markdown,
)
from app.rag.index import run_resync
from app.rag.sections import MAX_CHARS, chunk, parse, split
from tests.fake_google import FOLDER, docx_bytes, pdf_bytes, too_many
from tests.fake_intuit import SETTINGS, Clock, headers

# As Drive exports a Google Doc: bold headings, escapes, lists as block quotes.
FIN_01 = r"""# **FIN-01 Expense and Payment Approval Policy**

**Company:** Kestrel Lane Supply Co.
**Document owner:** Adaeze Okafor, Controller

## **Section 1: Purpose and scope**

This policy sets who may approve money leaving the company.

## **Section 2: Approval limits**

| Payment amount | Approver | Approvals required |
| :---- | :---- | :---- |
| Up to \$1,000.00 | The department manager or the Controller. | One |
| Over \$5,000.00 | The Controller and the CEO | Two |

The limit applies to the full amount owed for one purchase.

## **Section 4: Separation of duties**

> * The person who enters a transaction in QuickBooks can never approve it.
> * When two approvals are required, they must come from two different people.

## **Section 5: Recording approvals**

ENTERED\_BY: Full Name \| APPROVED\_BY: Full Name

## **Related SOPs**

ONB-02 Team, Roles and Responsibilities; FIN-02 Bills and Weekly Payment Run.
"""


def sop(code: str, title: str, *sections: str) -> str:
    body = "\n\n".join(
        f"## **Section {n}: Part {n}**\n\n{text}" for n, text in enumerate(sections, 1)
    )
    return f"# **{code} {title}**\n\n**Document owner:** Grace Kim\n\n{body}\n"


# Sections


def test_each_numbered_section_is_one_chunk():
    code, title, chunks = chunk(FIN_01, "FIN-01 Expense and Payment Approval Policy")
    assert code == "FIN-01" and title == "FIN-01 Expense and Payment Approval Policy"
    assert [c.section for c in chunks] == [
        "Section 1: Purpose and scope",
        "Section 2: Approval limits",
        "Section 4: Separation of duties",
        "Section 5: Recording approvals",
    ]  # the preamble and "Related SOPs" are left out
    limits, duties, notes = chunks[1].text, chunks[2].text, chunks[3].text
    assert "| Up to $1,000.00 | The department manager" in limits  # table kept, unescaped
    assert "full amount owed" in limits
    assert duties.startswith("* The person who enters")  # no block quote marks
    assert notes == "ENTERED_BY: Full Name | APPROVED_BY: Full Name"
    assert chunks[1].embed_text.startswith(
        "FIN-01 Expense and Payment Approval Policy\nSection 2: Approval limits\n\n|"
    )


def test_a_file_without_numbered_sections_is_cut_at_headings_or_kept_whole():
    _, sections = parse(
        "# Travel\n\nIntro.\n\n## Booking\n\nUse the portal.\n\n"
        "### Hotels\n\nCap $200.\n\n## Claims\n\nWithin 30 days."
    )
    assert [(s.heading, s.text) for s in sections] == [
        ("Booking", "Use the portal.\n\n### Hotels\n\nCap $200."),
        ("Claims", "Within 30 days."),
    ]
    title, sections = parse("# Notes\n\nJust some text.")
    assert title == "Notes" and [(s.heading, s.text) for s in sections] == [
        (None, "Just some text.")
    ]
    assert chunk("Plain text, no headings.", "Kitchen rules")[1] == "Kitchen rules"


def test_a_long_section_is_split_with_overlap():
    paragraphs = [f"Paragraph {i}. " + "word " * 60 for i in range(12)]  # ~320 chars each
    parts = split("\n\n".join(paragraphs))
    assert len(parts) > 1 and all(len(p) <= MAX_CHARS for p in parts)
    assert all(p in "\n\n".join(parts) for p in paragraphs)
    # A short paragraph at the end of one part starts the next.
    short = [f"Short note {i}." + " x" * 100 for i in range(10)]  # ~215 chars
    parts = split("\n\n".join(short))
    assert parts[1].split("\n\n")[0] == parts[0].split("\n\n")[-1]


def test_a_long_table_is_split_with_its_header_repeated():
    rows = "\n".join(f"| Vendor {i} | {'notes ' * 10} |" for i in range(60))
    parts = split(f"| Vendor | Notes |\n| --- | --- |\n{rows}")
    assert len(parts) > 1
    assert all(p.startswith("| Vendor | Notes |\n| --- | --- |\n") for p in parts)
    assert all(len(p) <= MAX_CHARS for p in parts)


def test_word_and_pdf_files_become_sections():
    docx = docx_bytes(
        "HR-09 Remote Work",
        [
            ("Section 1: Who may work remotely", "Staff with manager approval."),
            ("Section 2: Equipment", "The company provides a laptop."),
        ],
        table=[["Role", "Days"], ["Bookkeeper", "2"]],
    )

    code, _, chunks = chunk(docx_to_markdown(docx), "HR-09 Remote Work")
    assert code == "HR-09"
    assert [c.section for c in chunks] == [
        "Section 1: Who may work remotely",
        "Section 2: Equipment",
    ]
    assert "| Role | Days |" in chunks[0].text and "| Bookkeeper | 2 |" in chunks[0].text

    pdf = pdf_bytes(
        [
            "IT-09 Printers",
            "Owner: Grace Kim",
            "Section 1: Scope",
            "All printers.",
            "Section 2: Toner",
            "Order toner from Staples.",
        ]
    )
    code, _, chunks = chunk(pdf_to_markdown(pdf, "IT-09 Printers"), "IT-09 Printers")
    assert code == "IT-09"
    assert [(c.section, c.text) for c in chunks] == [
        ("Section 1: Scope", "All printers."),
        ("Section 2: Toner", "Order toner from Staples."),
    ]


# Google


def test_the_folder_is_listed_page_by_page(google, ghttp):
    google.page_size = 2
    for n in range(5):
        google.put(f"FIN-0{n} Doc", sop(f"FIN-0{n}", "Doc", "Text."))
    google.put("Elsewhere", "x", folder="other")
    files = DriveClient(ghttp, lambda: "test-token").list_folder(FOLDER)
    assert [f.name for f in files] == [f"FIN-0{n} Doc" for n in range(5)]
    assert len(google.calls("list")) == 3


def test_drive_refusing_the_folder_says_to_share_it(google, ghttp):
    google.queue.append(httpx.Response(404, json={"error": {"message": "File not found"}}))
    with pytest.raises(DriveError, match="shared with the service account as Viewer"):
        DriveClient(ghttp, lambda: "test-token").list_folder(FOLDER)


def test_a_missing_key_fails_with_a_plain_message(tmp_path):
    with pytest.raises(DriveError, match="GOOGLE_SERVICE_ACCOUNT_FILE is not set"):
        ServiceAccountToken("")()
    with pytest.raises(DriveError, match="key was not found"):
        ServiceAccountToken(str(tmp_path / "missing.json"))()


def test_vectors_are_normalised_and_batched_by_90(google, ghttp):
    counted = []
    encoder = GeminiEncoder(ghttp, "gemini-key", "gemini-embedding-001", counted.append)
    vectors = encoder.embed([f"text {i}" for i in range(150)], "RETRIEVAL_DOCUMENT")
    assert len(vectors) == 150 and encoder.requests == 2 and encoder.texts == 150
    assert counted == [90, 60]  # the free tier counts texts, not HTTP requests
    assert all(len(v) == 768 and math.isclose(math.hypot(*v), 1.0) for v in vectors)


def test_gemini_429_is_retried_after_the_delay_it_asks_for(google, ghttp, monkeypatch):
    from app import google_api

    waits = []
    monkeypatch.setattr(google_api, "SLEEP", waits.append)
    google.embed_queue += [too_many(), too_many("17s")]
    encoder = GeminiEncoder(ghttp, "gemini-key", "gemini-embedding-001")
    assert len(encoder.embed(["a"], "RETRIEVAL_QUERY")) == 1
    assert len(google.calls("embed")) == 3 and encoder.requests == 1
    assert waits == [1.0, 18.0]  # backoff, then Gemini's retryDelay plus a second


def test_a_quota_used_up_until_tomorrow_is_not_retried(google, ghttp, monkeypatch):
    """Gemini's free-tier daily limit asks for a wait of hours: give up at once rather
    than spend minutes retrying (found in Phase 5, on dev)."""
    from app import google_api

    waits = []
    monkeypatch.setattr(google_api, "SLEEP", waits.append)
    google.embed_queue += [too_many("34729.06s")]
    encoder = GeminiEncoder(ghttp, "gemini-key", "gemini-embedding-001")
    with pytest.raises(google_api.GoogleApiError, match="free-tier limit"):
        encoder.embed(["a"], "RETRIEVAL_QUERY")
    assert len(google.calls("embed")) == 1 and waits == []


def test_embeddings_are_paced_by_texts_per_minute():
    clock = Clock()
    pacer = TextPacer(90, clock, clock.sleep)
    pacer.wait(90)
    pacer.wait(60)  # the minute's 90 are used: wait for them to age out
    assert clock.slept == [60.0]
    clock.now += 30
    pacer.wait(30)  # 60 + 30 in the last minute is allowed
    assert clock.slept == [60.0]
    pacer.wait(1)
    assert clock.slept == [60.0, 30.0]


# The resync job


def folder(google) -> dict[str, str]:
    """Three SOPs (a Google Doc, a Word file, a PDF) and an image."""
    return {
        "fin": google.put("FIN-01 Approval Policy", FIN_01),
        "hr": google.put(
            "HR-09 Remote Work.docx",
            docx_bytes("HR-09 Remote Work", [("Section 1: Scope", "Staff only.")]),
            DOCX,
        ),
        "it": google.put(
            "IT-09 Printers.pdf",
            pdf_bytes(["IT-09 Printers", "Section 1: Scope", "All printers."]),
            PDF,
        ),
        "img": google.put("org-chart.png", b"\x89PNG", "image/png"),
    }


def resync(sessions, ghttp, full=False, settings=SETTINGS) -> Job:
    with sessions() as db:
        job = Job(kind="resync", status="queued", result={})
        db.add(job)
        db.commit()
        job_id = job.id
    run_resync(job_id, sessions, settings, ghttp, lambda: "test-token", full)
    with sessions() as db:
        return db.get(Job, job_id)


def indexes(sessions) -> list[SopIndex]:
    with sessions() as db:
        return list(db.scalars(select(SopIndex).order_by(SopIndex.created_at)))


def chunks(sessions, index_id=None) -> list[SopChunk]:
    with sessions() as db:
        q = select(SopChunk)
        if index_id is not None:
            q = q.where(SopChunk.index_id == index_id)
        return list(db.scalars(q))


def test_first_resync_reads_every_file_and_activates_the_index(sessions, google, ghttp):
    ids = folder(google)
    job = resync(sessions, ghttp)
    assert job.status == "done", job.message
    assert job.message == (
        "Full resync (no index yet): 3 files read. 6 sections indexed. "
        "1 file skipped: not a Google Doc, PDF or Word file."
    )
    assert job.result["skipped"] == ["org-chart.png"] and job.result["embed_requests"] == 1

    [index] = indexes(sessions)
    assert index.status == "active" and index.encoder == "gemini-embedding-001"
    assert index.chunk_count == 6 and index.finished_at is not None
    assert [(d["code"], d["chunks"]) for d in index.documents] == [
        ("FIN-01", 4),
        ("HR-09", 1),
        ("IT-09", 1),
    ]
    rows = chunks(sessions, index.id)
    fin = [c for c in rows if c.doc_id == ids["fin"]]
    assert {c.sop_code for c in fin} == {"FIN-01"}
    assert fin[0].doc_link == f"https://docs.google.com/document/d/{ids['fin']}/edit"
    assert all(math.isclose(math.hypot(*c.embedding), 1.0, rel_tol=1e-5) for c in rows)
    assert google.embedded_texts()[0].startswith("FIN-01 Approval Policy\nSection 1:")
    assert len(google.calls("export")) == 1 and len(google.calls("media")) == 2

    with sessions() as db:
        usage = db.scalars(select(AiUsage)).one()
        assert (usage.provider, usage.kind, usage.requests) == ("gemini", "embed", 6)


def test_unchanged_files_are_copied_without_drive_or_gemini(sessions, google, ghttp):
    folder(google)
    first = resync(sessions, ghttp)
    before = {(c.doc_id, c.section, c.content, tuple(c.embedding)) for c in chunks(sessions)}
    google.requests.clear()

    job = resync(sessions, ghttp)
    assert job.status == "done", job.message
    assert job.message.startswith("0 changed, 0 new, 3 unchanged, 0 removed. 6 sections")
    assert google.calls("export") == [] and google.calls("media") == []
    assert google.calls("embed") == []
    old, new = indexes(sessions)
    assert (str(old.id), old.status) == (first.result["index_id"], "retired")
    assert new.status == "active" and new.chunk_count == 6
    # The old index's chunks are dropped; the copies are the same.
    assert chunks(sessions, old.id) == []
    after = {(c.doc_id, c.section, c.content, tuple(c.embedding)) for c in chunks(sessions)}
    assert after == before


def test_only_changed_and_new_files_are_read_and_removed_ones_left_out(sessions, google, ghttp):
    ids = folder(google)
    resync(sessions, ghttp)
    google.requests.clear()
    google.put(
        "FIN-01 Approval Policy", FIN_01.replace("can never", "may never"), file_id=ids["fin"]
    )
    google.put("VEN-01 Vendor Onboarding", sop("VEN-01", "Vendor Onboarding", "Get a W-9."))
    google.remove(ids["it"])

    job = resync(sessions, ghttp)
    assert job.message.startswith("1 changed, 1 new, 1 unchanged, 1 removed. 6 sections")
    assert job.result["changed"] == ["FIN-01 Approval Policy"]
    assert job.result["new"] == ["VEN-01 Vendor Onboarding"]
    assert job.result["removed"] == ["IT-09 Printers.pdf"]
    assert len(google.calls("export")) == 2 and google.calls("media") == []
    assert len(google.embedded_texts()) == 5  # FIN-01's 4 sections and VEN-01's one

    [active] = [i for i in indexes(sessions) if i.status == "active"]
    assert [d["code"] for d in active.documents] == ["FIN-01", "HR-09", "VEN-01"]
    texts = {c.content for c in chunks(sessions, active.id)}
    assert any("may never approve" in t for t in texts)
    assert not any("can never approve" in t for t in texts)
    assert "All printers." not in texts


def test_full_resync_and_a_new_encoder_read_everything(sessions, google, ghttp):
    folder(google)
    resync(sessions, ghttp)
    google.requests.clear()
    job = resync(sessions, ghttp, full=True)
    assert job.message.startswith("Full resync (full resync asked): 3 files read.")
    assert len(google.embedded_texts()) == 6

    google.requests.clear()
    job = resync(
        sessions, ghttp, settings=SETTINGS.model_copy(update={"gemini_embed_model": "gemini-x"})
    )
    assert job.result["full_reason"] == "the encoder changed to gemini-x"
    assert len(google.embedded_texts()) == 6
    assert "models/gemini-x:" in str(google.calls("embed")[0].url)

    google.requests.clear()
    with sessions() as db:
        db.add(AppSetting(key=encoders.SETTING, value={"name": "openai"}))
        db.commit()
    job = resync(
        sessions, ghttp, settings=SETTINGS.model_copy(update={"openai_api_key": "openai-key"})
    )
    assert job.result["full_reason"] == "the encoder changed to text-embedding-3-small"
    assert google.calls("embed") == [] and len(google.openai_texts()) == 6


def test_a_failed_build_keeps_the_old_index(sessions, google, ghttp):
    ids = folder(google)
    first = resync(sessions, ghttp)
    google.put("FIN-01 Approval Policy", FIN_01 + "\nEdited.", file_id=ids["fin"])
    google.embed_queue += [too_many()] * 5  # every retry of the embedding request

    job = resync(sessions, ghttp)
    assert job.status == "failed" and "free-tier limit" in job.message
    active, failed = indexes(sessions)
    assert (str(active.id), active.status) == (first.result["index_id"], "active")
    assert failed.status == "failed" and "free-tier limit" in failed.error
    assert chunks(sessions, failed.id) == []
    assert len(chunks(sessions, active.id)) == 6


def test_drive_errors_and_an_empty_folder_fail_the_build(sessions, google, ghttp):
    job = resync(sessions, ghttp)  # nothing in the folder
    assert job.status == "failed" and "has no Google Docs, PDF or Word files" in job.message

    folder(google)
    job = resync(sessions, ghttp, settings=SETTINGS.model_copy(update={"sop_folder_id": ""}))
    assert job.status == "failed" and "SOP_FOLDER_ID is not set" in job.message

    run = Job(kind="resync", status="queued", result={})
    with sessions() as db:
        db.add(run)
        db.commit()
        run_id = run.id
    run_resync(run_id, sessions, SETTINGS, ghttp, lambda: "wrong-token")
    with sessions() as db:
        assert "Drive could not list the SOPs folder (401)" in db.get(Job, run_id).message
        assert db.get(Job, run_id).status == "failed"
    assert all(i.status == "failed" for i in indexes(sessions))


def test_a_build_left_building_is_marked_failed(sessions, google, ghttp):
    folder(google)
    with sessions() as db:
        db.add(SopIndex(encoder="gemini-embedding-001", status="building", documents=[]))
        db.commit()
    assert resync(sessions, ghttp).status == "done"
    statuses = sorted(i.status for i in indexes(sessions))
    assert statuses == ["active", "failed"]


def test_the_database_allows_one_active_index(sessions):
    with sessions() as db:
        db.add(SopIndex(encoder="e", status="active", documents=[]))
        db.commit()
        db.add(SopIndex(encoder="e", status="active", documents=[]))
        with pytest.raises(IntegrityError):
            db.commit()


# Endpoints


def test_resync_endpoint_runs_and_status_reports_the_index(api, sessions, google):
    folder(google)
    resp = api.post("/sop/resync", headers=headers())
    assert resp.status_code == 202, resp.text
    job_id = resp.json()["id"]
    assert api.get(f"/sop/resync/jobs/{job_id}", headers=headers()).json()["status"] == "done"
    assert api.get("/sop/resync/jobs/latest", headers=headers()).json()["id"] == job_id

    status = api.get("/sop/status", headers=headers()).json()
    assert status["encoder"] == "gemini-embedding-001"
    assert status["active"]["documents"] == 3 and status["active"]["sections"] == 6
    assert status["active"]["files"][0] == {
        "title": "FIN-01 Approval Policy",
        "code": "FIN-01",
        "link": status["active"]["files"][0]["link"],
        "chunks": 4,
    }
    assert status["latest"]["id"] == job_id

    staff = api.get("/sop/status", headers=headers("staff")).json()
    assert staff["active"]["sections"] == 6 and "latest" not in staff


def test_full_resync_through_the_endpoint(api, sessions, google):
    folder(google)
    api.post("/sop/resync", headers=headers())
    job = api.post("/sop/resync?full=true", headers=headers()).json()
    got = api.get(f"/sop/resync/jobs/{job['id']}", headers=headers()).json()
    assert got["result"]["full_asked"] is True and got["result"]["full"] is True


def test_status_before_any_index(api):
    assert api.get("/sop/status", headers=headers()).json() == {
        "encoder": "gemini-embedding-001",
        "active": None,
        "latest": None,
        "encoders": {
            "chosen": "gemini",
            "options": [
                {
                    "name": "gemini",
                    "label": "Gemini",
                    "model": "gemini-embedding-001",
                    "available": True,
                    "detail": "Free tier, 1,000 texts a day. Inputs may be used to improve "
                    "Google's products.",
                },
                {
                    "name": "openai",
                    "label": "OpenAI",
                    "model": "text-embedding-3-small",
                    "available": False,
                    "detail": "Set OPENAI_API_KEY on the server to use it.",
                },
            ],
        },
        "answer_models": {
            "chosen": "gemini",
            "options": [
                {
                    "name": "gemini",
                    "label": "Gemini Flash",
                    "model": "gemini-3.5-flash",
                    "available": True,
                    "detail": "Free tier. Inputs may be used to improve Google's products.",
                },
                {
                    "name": "claude",
                    "label": "Claude Haiku",
                    "model": "claude-haiku-5-5",
                    "available": False,
                    "detail": "Set ANTHROPIC_API_KEY on the server to use it.",
                },
            ],
        },
        "usage": {},
    }


def test_one_resync_at_a_time_and_a_stale_one_is_released(api, sessions):
    with sessions() as db:
        job = Job(kind="resync", status="running", result={})
        db.add(job)
        db.commit()
        job_id = job.id
    resp = api.post("/sop/resync", headers=headers())
    assert resp.status_code == 409 and "already running" in resp.json()["detail"]
    with sessions() as db:
        db.get(Job, job_id).updated_at = datetime.now(UTC) - timedelta(minutes=30)
        db.commit()
    assert api.post("/sop/resync", headers=headers()).status_code == 202
    with sessions() as db:
        assert "resync stopped" in db.get(Job, job_id).message


def test_resync_is_admin_only(api, sessions):
    assert api.post("/sop/resync", headers=headers("staff")).status_code == 403
    assert api.get("/sop/resync/jobs/latest", headers=headers("staff")).status_code == 403
    assert api.get(f"/sop/resync/jobs/{uuid4()}", headers=headers("staff")).status_code == 403
    assert api.get(f"/sop/resync/jobs/{uuid4()}", headers=headers()).status_code == 404
    assert api.post("/sop/resync").status_code == 401
    assert api.get("/sop/status").status_code == 401
