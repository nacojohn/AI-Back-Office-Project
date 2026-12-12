"""A flag's follow-up email (docs/sop-links.md, 5b), against the fake Gemini and a fake
Anthropic client. Nothing here reaches Google or Anthropic, and nothing is sent."""

import json

import pytest
from sqlalchemy import select

from app import google_api
from app.db.models import SopIndex
from app.main import app
from app.rag.follow_up import Draft, check
from app.rag.search import Hit
from app.routers.assistant import get_claude_client
from tests.fake_google import too_many
from tests.fake_intuit import headers
from tests.test_assistant import use
from tests.test_explain import GOOD, flag_of, flags  # noqa: F401  (fixtures)
from tests.test_explain import explain as explain_flag
from tests.test_flags import inbox  # noqa: F401  (fixture)
from tests.test_onboarding import WITH_CLAUDE, FakeClaude

TO_VENDOR = {
    "to": "Midwest Paper",
    "to_kind": "vendor",
    "subject": "Bill MPP-88412-A: same amount as MPP-88412",
    "body": "Hello,\n\n\n\nWe received two bills for $4,250.00.   \nCould you confirm?\n\nThanks",
    "cites": ["FIN-03 §2"],
}


def stream(api, fid: str, again=False, status=200) -> list[dict]:
    resp = api.post(f"/flags/{fid}/follow-up", params={"again": again}, headers=headers("staff"))
    assert resp.status_code == status, resp.text
    if status != 200:
        return [resp.json()]
    return [json.loads(line) for line in resp.text.splitlines() if line]


def draft(api, fid: str, again=False) -> dict:
    last = stream(api, fid, again)[-1]
    if last["type"] == "error":
        return {"detail": last["message"]}
    assert last["type"] == "done", last
    return last["follow_up"]


def sent_prompt(google) -> str:
    return json.loads(google.calls("structured")[-1].content)["contents"][-1]["parts"][0]["text"]


def test_drafted_streamed_and_cached(flags, sessions, google):  # noqa: F811
    fid = flag_of(sessions, "duplicate_payment")
    google.structured_queue += [GOOD, TO_VENDOR]
    explain_flag(flags, fid)  # the email is told the explanation

    events = stream(flags, fid)
    assert [e["type"] for e in events] == ["sections", "writing", "done"]
    email = events[-1]["follow_up"]
    assert (email["to"], email["to_kind"]) == ("Midwest Paper", "vendor")
    assert email["subject"] == "Bill MPP-88412-A: same amount as MPP-88412"
    assert email["body"] == (
        "Hello,\n\nWe received two bills for $4,250.00.\nCould you confirm?\n\nThanks"
    )
    assert [s["tag"] for s in email["sources"]] == ["FIN-03 §2"]
    assert email["current"] is True and email["written_at"] and "index" not in email

    told = json.loads(sent_prompt(google).split("The flag:\n", 1)[1])
    assert told["explanation"] == GOOD["explanation"]
    assert told["flagged"]["ref_no"] == "MPP-88412-A"
    assert "reviewer" in told

    # Saved on the flag: shown with it, and asked again without a model.
    google.requests.clear()
    assert [e["type"] for e in stream(flags, fid)] == ["done"]
    assert google.requests == []
    detail = flags.get(f"/flags/{fid}", headers=headers()).json()
    assert detail["follow_up"]["subject"] == email["subject"]

    # Drafted again on request.
    google.structured_queue.append({**TO_VENDOR, "subject": "Second draft"})
    assert draft(flags, fid, again=True)["subject"] == "Second draft"


def test_drafted_without_an_explanation(flags, sessions, google):  # noqa: F811
    google.structured_queue.append(
        {
            **TO_VENDOR,
            "to": "Adaeze Okafor",
            "to_kind": "colleague",
            "body": "Per FIN-03, Section 2.",
        }
    )
    email = draft(flags, flag_of(sessions, "duplicate_payment"))
    assert email["to_kind"] == "colleague" and "FIN-03" in email["body"]
    told = json.loads(sent_prompt(google).split("The flag:\n", 1)[1])
    assert told["explanation"] is None


@pytest.mark.parametrize(
    "reply",
    [
        {**TO_VENDOR, "body": "Under FIN-03 we must ask for a credit memo."},  # internal code
        {**TO_VENDOR, "subject": "FIN-02 duplicate"},
        {**TO_VENDOR, "cites": ["FIN-99 §1"]},  # not a section sent
        {**TO_VENDOR, "body": "   "},
        {**TO_VENDOR, "to_kind": "customer"},
    ],
)
def test_an_unusable_draft_is_not_saved(flags, sessions, google, reply):  # noqa: F811
    fid = flag_of(sessions, "duplicate_payment")
    google.structured_queue.append(reply)
    body = draft(flags, fid)
    assert body["detail"] == "The assistant couldn't draft the email. Try again in a minute."
    assert flags.get(f"/flags/{fid}", headers=headers()).json()["follow_up"] is None


def test_claude_drafts_it_when_gemini_is_busy(flags, sessions, google):  # noqa: F811
    fake = FakeClaude(TO_VENDOR)
    app.dependency_overrides[get_claude_client] = lambda: fake
    use(WITH_CLAUDE)
    google.structured_queue += [too_many()] * google_api.ATTEMPTS
    events = stream(flags, flag_of(sessions, "duplicate_payment"))
    assert [e["type"] for e in events] == ["sections", "writing", "failed", "writing", "done"]
    assert events[-1]["follow_up"]["model"] == WITH_CLAUDE.anthropic_model
    (call,) = fake.calls
    assert call["output_config"]["format"]["schema"]["required"][:2] == ["to", "to_kind"]


def test_no_index_or_no_flag(api, inbox, sessions):  # noqa: F811
    fid = flag_of(sessions, "duplicate_payment")
    with sessions() as db:
        for index in db.scalars(select(SopIndex)):
            index.status = "retired"
        db.commit()
    assert stream(api, fid, status=409)[0]["detail"].startswith("The SOPs haven't been indexed")
    stream(api, "00000000-0000-0000-0000-000000000000", status=404)


# The check, directly


def hit(code: str, number: int) -> Hit:
    return Hit(code, f"{code} Title", f"Section {number}: Part", "text", None, 0)


def test_a_colleague_email_may_name_its_section_and_cites_are_read_loosely():
    email = check(
        Draft(
            to="  Marcus   Bello ",
            to_kind="colleague",
            subject="Repairs over budget",
            body="Under FIN-04, Section 3, please send a reason.",
            cites=["[FIN-04, Section 3]", "FIN-04 §3", "FIN-77 §1"],
        ),
        [hit("FIN-04", 3)],
        "m",
    )
    assert email.to == "Marcus Bello" and [s["tag"] for s in email.sources] == ["FIN-04 §3"]
