"""A flag's explanation and next steps (docs/sop-links.md, 5a), against the fake Gemini
and a fake Anthropic client. Nothing here reaches Google or Anthropic."""

import json
from uuid import UUID

import pytest
from sqlalchemy import select

from app import google_api
from app.db.models import AiUsage, Flag, SopChunk, SopIndex
from app.detection.catalog import CHECKS, PROCEDURES, REVIEWING
from app.llm import writers
from app.main import app
from app.rag.explain import MAX_STEPS, Draft, DraftStep, ExplainError, check, cited
from app.rag.search import Hit
from app.routers.assistant import get_claude_client
from tests.fake_google import too_many
from tests.fake_intuit import headers
from tests.test_assistant import use
from tests.test_flags import inbox  # noqa: F401  (fixture)
from tests.test_onboarding import WITH_CLAUDE, FakeClaude

EXTRA = {
    ("FIN-03", 2): "Compare the two bills. Remove the later bill from the payment list.",
    ("FIN-03", 3): "Tell the Controller the same day. Ask the vendor for a credit memo.",
    ("FIN-10", 5): "Confirm when the flag is a real problem; dismiss with a reason.",
    ("FIN-10", 6): "A bill with an open High flag is removed from the payment run.",
    ("ONB-02", 2): "| Adaeze Okafor | Controller |",
    ("ONB-02", 4): "The person who enters a transaction never approves it.",
}

GOOD = {
    "explanation": "Bill MPP-88412-A repeats bill MPP-88412 from Midwest Paper [FIN-02 §2]. "
    "It is unpaid, so it can still be kept out of the payment run [FIN-10 §6].",
    "steps": [
        {"text": "Compare the two bills.", "cite": "FIN-03 §2"},
        {"text": "Remove the later bill from the payment list.", "cite": "[FIN-03, Section 2]"},
        {"text": "Confirm the flag with a note.", "cite": "FIN-10 §5"},
    ],
}


def add_sections(db, sections: dict) -> None:
    index = db.scalars(select(SopIndex).where(SopIndex.status == "active")).one()
    for (code, number), body in sections.items():
        db.add(
            SopChunk(
                index_id=index.id,
                doc_id=code,
                doc_title=f"{code} Policy",
                sop_code=code,
                doc_link=f"https://docs.example/{code}",
                section=f"Section {number}: Heading",
                content=body,
                embedding=[0.0] * 768,
            )
        )


@pytest.fixture
def flags(api, inbox, sessions):  # noqa: F811
    with sessions() as db:
        add_sections(db, EXTRA)
        db.query(AiUsage).delete()
        db.commit()
    return api


def flag_of(sessions, rule_id: str) -> str:
    with sessions() as db:
        return str(db.scalars(select(Flag).where(Flag.rule_id == rule_id)).first().id)


def events(api, fid: str, again=False, status=200, access="staff") -> list[dict]:
    resp = api.post(f"/flags/{fid}/explanation", params={"again": again}, headers=headers(access))
    assert resp.status_code == status, resp.text
    if status != 200:
        return [resp.json()]
    assert resp.headers["content-type"].startswith("application/x-ndjson")
    return [json.loads(line) for line in resp.text.splitlines() if line]


def explain(api, fid: str, again=False, status=200, access="staff") -> dict:
    """The explanation from the "done" event; an "error" event as {"detail": message};
    or an ordinary error's body."""
    last = events(api, fid, again, status, access)[-1]
    if status != 200:
        return last
    if last["type"] == "error":
        return {"detail": last["message"]}
    assert last["type"] == "done", last
    return last["explanation"]


def sent_prompt(google) -> str:
    return json.loads(google.calls("structured")[-1].content)["contents"][-1]["parts"][0]["text"]


def test_every_check_has_procedure_sections_and_a_citation():
    assert set(PROCEDURES) == set(CHECKS)
    for rule, check_ in CHECKS.items():
        assert cited(check_.sop), rule
        assert PROCEDURES[rule], rule
    assert cited("FIN-01, Sections 2 and 5") == [("FIN-01", 2), ("FIN-01", 5)]
    assert ("FIN-10", 5) in REVIEWING and ("ONB-02", 2) in REVIEWING


def test_explained_once_then_cached(flags, sessions, google):
    fid = flag_of(sessions, "duplicate_payment")
    assert flags.get(f"/flags/{fid}", headers=headers()).json()["explanation"] is None
    google.structured_queue.append(GOOD)

    body = explain(flags, fid)
    assert body["text"] == GOOD["explanation"]
    assert body["steps"] == [
        {"text": "Compare the two bills.", "cite": "FIN-03 §2"},
        {"text": "Remove the later bill from the payment list.", "cite": "FIN-03 §2"},
        {"text": "Confirm the flag with a note.", "cite": "FIN-10 §5"},
    ]
    assert [s["tag"] for s in body["sources"]] == [
        "FIN-02 §2",
        "FIN-10 §6",
        "FIN-03 §2",
        "FIN-10 §5",
    ]
    assert body["sources"][0]["link"] == "https://docs.example/FIN-02"
    assert body["current"] is True and body["written_at"]

    # What the model was told: the flag's own section first, its procedures, the review
    # sections and the key roles; the flagged bill and the original beside it.
    prompt = sent_prompt(google)
    tags = ("FIN-02 §2", "FIN-03 §2", "FIN-03 §3", "FIN-10 §5", "FIN-10 §6", "ONB-02 §2")
    assert [prompt.index(f'cite="{t}"') for t in tags] == sorted(
        prompt.index(f'cite="{t}"') for t in tags
    )
    assert 'cite="ONB-02 §4"' not in prompt  # another check's procedure
    told = json.loads(prompt.split("The flag:\n", 1)[1])
    assert told["check"] == "Possible duplicate payment" and told["severity"] == "high"
    assert told["flagged"]["ref_no"] == "MPP-88412-A"
    assert told["flagged"]["state"].startswith("Unpaid")
    assert told["related"][0]["ref_no"] == "MPP-88412"
    assert "qbo_id" not in told["flagged"]

    # Cached: the flag carries it, and asking again doesn't call the model.
    google.requests.clear()
    assert explain(flags, fid) == body
    assert google.requests == []
    assert flags.get(f"/flags/{fid}", headers=headers()).json()["explanation"] == body
    with sessions() as db:
        assert {u.kind: u.requests for u in db.query(AiUsage)} == {"generate": 1}


def test_written_again_on_request_or_after_the_index_changed(flags, sessions, google):
    fid = flag_of(sessions, "duplicate_payment")
    google.structured_queue.append(GOOD)
    explain(flags, fid)
    again = {**GOOD, "explanation": "Written again [FIN-02 §2]."}
    google.structured_queue.append(again)
    assert explain(flags, fid, again=True)["text"] == "Written again [FIN-02 §2]."

    # A new index: the cached one is no longer current, and opening writes it again.
    with sessions() as db:
        old = db.scalars(select(SopIndex).where(SopIndex.status == "active")).one()
        old.status = "retired"
        db.flush()
        new = SopIndex(encoder="gemini-embedding-001", status="active", documents=[])
        db.add(new)
        db.flush()
        for chunk in db.scalars(select(SopChunk).where(SopChunk.index_id == old.id)).all():
            chunk.index_id = new.id
        db.commit()
    assert flags.get(f"/flags/{fid}", headers=headers()).json()["explanation"]["current"] is False
    google.structured_queue.append({**GOOD, "explanation": "From the new index [FIN-02 §2]."})
    body = explain(flags, fid)
    assert body["text"] == "From the new index [FIN-02 §2]." and body["current"] is True


def test_citations_not_sent_are_removed_and_steps_dropped(flags, sessions, google):
    google.structured_queue.append(
        {
            "explanation": "Same bill twice [FIN-02 §2; FIN-99 §1]. See also [FIN-77 §4].",
            "steps": [
                {"text": "Invented step.", "cite": "FIN-99 §1"},
                {"text": "  Compare   the bills. ", "cite": "FIN-03 § 2"},
                {"text": "  ", "cite": "FIN-03 §2"},
            ],
        }
    )
    body = explain(flags, flag_of(sessions, "duplicate_payment"))
    assert body["text"] == "Same bill twice [FIN-02 §2]. See also."
    assert body["steps"] == [{"text": "Compare the bills.", "cite": "FIN-03 §2"}]


@pytest.mark.parametrize(
    "reply",
    [
        {**GOOD, "explanation": "No citation at all."},
        {**GOOD, "explanation": "Cites only the payment run [FIN-10 §6]."},  # not its own
        {**GOOD, "steps": [{"text": "Invented.", "cite": "FIN-99 §1"}]},
        "not json",
    ],
)
def test_an_unusable_reply_is_not_saved(flags, sessions, google, reply):
    fid = flag_of(sessions, "duplicate_payment")
    google.structured_queue.append(reply)
    body = explain(flags, fid)
    assert body["detail"].startswith("The assistant couldn't") or "JSON" in body["detail"]
    assert flags.get(f"/flags/{fid}", headers=headers()).json()["explanation"] is None


def test_claude_writes_it_when_gemini_is_busy(flags, sessions, google):
    fake = FakeClaude(GOOD)
    app.dependency_overrides[get_claude_client] = lambda: fake
    use(WITH_CLAUDE)
    google.structured_queue += [too_many()] * google_api.ATTEMPTS
    body = explain(flags, flag_of(sessions, "duplicate_payment"))
    assert body["model"] == WITH_CLAUDE.anthropic_model
    (call,) = fake.calls
    assert call["output_config"]["format"]["schema"]["required"] == ["explanation", "steps"]


def test_gemini_answers_when_claude_gives_an_unusable_reply(flags, sessions, google):
    fake = FakeClaude({**GOOD, "explanation": "No citation."})
    app.dependency_overrides[get_claude_client] = lambda: fake
    use(WITH_CLAUDE)
    with sessions() as db:
        writers.choose(db, writers.CLAUDE)
    google.structured_queue.append(GOOD)
    body = explain(flags, flag_of(sessions, "duplicate_payment"))
    assert len(fake.calls) == 1 and body["model"] == WITH_CLAUDE.gemini_model


def test_a_section_missing_from_the_index_is_a_conflict(flags, sessions, google):
    # The inbox's index has no VEN-01; mark the duplicate flag as citing it.
    fid = flag_of(sessions, "duplicate_payment")
    with sessions() as db:
        db.get(Flag, UUID(fid)).sop_citation = "VEN-01, Section 4"
        db.commit()
    body = explain(flags, fid, status=409)
    assert "doesn't have VEN-01, Section 4" in body["detail"]
    assert google.calls("structured") == []


def test_no_index_or_no_flag(api, inbox, sessions):  # noqa: F811
    fid = flag_of(sessions, "duplicate_payment")
    with sessions() as db:
        for index in db.scalars(select(SopIndex)):
            index.status = "retired"
        db.commit()
    assert explain(api, fid, status=409)["detail"].startswith("The SOPs haven't been indexed")
    explain(api, "00000000-0000-0000-0000-000000000000", status=404)


# The check, directly


def hit(code: str, number: int) -> Hit:
    return Hit(code, f"{code} Title", f"Section {number}: Part", "text", f"https://x/{code}", 0)


def test_steps_are_capped():
    steps = [DraftStep(text=f"Step {n}", cite="FIN-03 §2") for n in range(MAX_STEPS + 3)]
    draft = Draft(explanation="Found [FIN-02 §2].", steps=steps)
    guidance = check(draft, [hit("FIN-02", 2), hit("FIN-03", 2)], {"FIN-02 §2"}, "m")
    assert len(guidance.steps) == MAX_STEPS
    with pytest.raises(ExplainError):
        check(
            Draft(explanation="Found [FIN-03 §2].", steps=steps),
            [hit("FIN-03", 2)],
            {"FIN-02 §2"},
            "m",
        )


def test_progress_is_streamed_while_it_is_written(flags, sessions, google):
    """The page shows each step: the sections sent, the model writing, a model that
    failed and the next one taking over, then the explanation."""
    fake = FakeClaude(GOOD)
    app.dependency_overrides[get_claude_client] = lambda: fake
    use(WITH_CLAUDE)
    google.structured_queue += [too_many()] * google_api.ATTEMPTS
    fid = flag_of(sessions, "duplicate_payment")
    got = events(flags, fid)
    assert [e["type"] for e in got] == ["sections", "writing", "failed", "writing", "done"]
    tags = [s["tag"] for s in got[0]["sources"]]
    assert tags == ["FIN-02 §2", "FIN-03 §2", "FIN-03 §3", "FIN-10 §5", "FIN-10 §6", "ONB-02 §2"]
    assert got[1]["model"] == WITH_CLAUDE.gemini_model
    assert got[2]["model"] == WITH_CLAUDE.gemini_model and "free tier" in got[2]["message"]
    assert got[3]["model"] == WITH_CLAUDE.anthropic_model
    assert got[4]["explanation"]["model"] == WITH_CLAUDE.anthropic_model

    # Cached: one "done", no model.
    assert [e["type"] for e in events(flags, fid)] == ["done"]


def test_an_unusable_reply_says_so_before_the_next_model(flags, sessions, google):
    fake = FakeClaude(GOOD)
    app.dependency_overrides[get_claude_client] = lambda: fake
    use(WITH_CLAUDE)
    google.structured_queue.append({**GOOD, "explanation": "No citation."})
    got = events(flags, flag_of(sessions, "duplicate_payment"))
    failed = next(e for e in got if e["type"] == "failed")
    assert failed["message"] == "Its reply didn't pass the citation check."
    assert got[-1]["type"] == "done"
