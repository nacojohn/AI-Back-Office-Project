"""The onboarding checklist (docs/assistant.md, "Onboarding (4d)"), against the fake
Gemini and a fake Anthropic client. Nothing here reaches Google or Anthropic."""

import json
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app import google_api
from app.db.models import AiUsage, Onboarding
from app.llm import writers
from app.main import app
from app.rag.onboarding import MAX_ITEMS, Draft, DraftItem, check
from app.rag.search import Hit
from app.routers.assistant import get_claude_client
from tests.fake_google import too_many
from tests.test_assistant import NEAR, ONB_02, use
from tests.test_sop import folder, resync, sop

ONB_03 = sop(
    "ONB-03",
    "New Hire Checklists by Role",
    "This document gives each new employee a checklist for their role.",
    "1. Meet Grace Kim for HR paperwork.\n2. Read ONB-01 and ONB-02.",
    "Applies to the Senior Bookkeeper and the Accounts Payable Clerk.\n**Day 1**\n\n"
    "1. Complete Section 2.\n2. Read FIN-01.\n\n**Week 1**\n\n1. Shadow Priya Raman.",
)
WITH_CLAUDE = NEAR.model_copy(update={"anthropic_api_key": "claude-key"})


@pytest.fixture
def onboard(api, sessions, google, ghttp):
    folder(google)
    google.put("ONB-02 Team, Roles and Responsibilities", ONB_02)
    google.put("ONB-03 New Hire Checklists by Role", ONB_03)
    assert resync(sessions, ghttp).status == "done"
    google.requests.clear()
    with sessions() as db:
        db.query(AiUsage).delete()  # the resync's embeddings
        db.commit()
    use(NEAR)
    return api


def person(sessions, access="staff") -> dict:
    """The headers the Next.js proxy sends for one signed-in person. (The tests' users
    table is a stub, so no row is needed.)"""
    return {"X-Internal-Secret": "test-secret", "X-User-Id": str(uuid4()), "X-User-Access": access}


def build(api, who: dict, answer="Bills and payments", status=200) -> dict:
    resp = api.post("/assistant/onboarding", headers=who, json={"answer": answer})
    assert resp.status_code == status, resp.text
    return resp.json()


def tick(api, who: dict, item: str, done=True, status=200) -> dict:
    resp = api.put(f"/assistant/onboarding/items/{item}", headers=who, json={"done": done})
    assert resp.status_code == status, resp.text
    return resp.json()


def sent_prompt(google) -> str:
    return json.loads(google.calls("structured")[-1].content)["contents"][-1]["parts"][0]["text"]


def test_before_answering_there_is_no_checklist(onboard, sessions):
    body = onboard.get("/assistant/onboarding", headers=person(sessions)).json()
    assert body == {"question": "What will you be working on?", "onboarding": None}


def test_the_answer_is_searched_and_the_checklist_saved_with_its_sources(onboard, sessions, google):
    who = person(sessions)
    body = build(onboard, who, "Bills and payments")["onboarding"]

    embedded = google.embedded_texts()
    assert len(embedded) == 1 and "working on: Bills and payments" in embedded[0]
    prompt = sent_prompt(google)
    # Everyone's day 1 and the key roles are always sent.
    assert 'cite="ONB-03 §2"' in prompt and 'cite="ONB-02 §2"' in prompt
    assert prompt.endswith("the new employee said: Bills and payments")

    assert body["answer"] == "Bills and payments"
    assert body["intro"] == "Here is your first week."
    assert body["checked"] == [] and body["model"] == NEAR.gemini_model
    day1 = [i for i in body["items"] if i["when"] == "day1"]
    week1 = [i for i in body["items"] if i["when"] == "week1"]
    assert [i["id"] for i in day1] == [f"d{n}" for n in range(1, len(day1) + 1)]
    assert [i["id"] for i in week1] == ["w1"]
    cited = list(dict.fromkeys(i["cite"] for i in body["items"]))
    assert [s["tag"] for s in body["sources"]] == cited
    assert all(s["link"].startswith("https://docs.google.com/") for s in body["sources"])

    # Saved: the next visit reads it without asking Gemini again.
    google.requests.clear()
    again = onboard.get("/assistant/onboarding", headers=who).json()["onboarding"]
    assert again == body and google.requests == []
    with sessions() as db:
        usage = {u.kind: u.requests for u in db.query(AiUsage)}
    assert usage == {"embed": 1, "generate": 1}


def test_each_person_has_their_own_checklist(onboard, sessions):
    alice, bola = person(sessions), person(sessions, "admin")
    first = build(onboard, alice)["onboarding"]
    assert onboard.get("/assistant/onboarding", headers=bola).json()["onboarding"] is None
    tick(onboard, bola, first["items"][0]["id"], status=404)  # not hers to tick
    tick(onboard, alice, first["items"][0]["id"])
    build(onboard, bola, "Managing a team")
    with sessions() as db:
        rows = {str(r.user_id): r for r in db.query(Onboarding)}
    assert rows[alice["X-User-Id"]].answer == "Bills and payments"
    assert rows[alice["X-User-Id"]].checked == [first["items"][0]["id"]]
    assert rows[bola["X-User-Id"]].answer == "Managing a team"
    assert rows[bola["X-User-Id"]].checked == []


def test_ticks_are_saved_in_list_order_and_can_be_undone(onboard, sessions):
    who = person(sessions)
    items = [i["id"] for i in build(onboard, who)["onboarding"]["items"]]
    tick(onboard, who, items[2])
    tick(onboard, who, items[0])
    tick(onboard, who, items[0])  # twice is still once
    assert tick(onboard, who, "w1")["onboarding"]["checked"] == [items[0], items[2], "w1"]
    assert tick(onboard, who, items[2], done=False)["onboarding"]["checked"] == [items[0], "w1"]
    tick(onboard, who, "d99", status=404)
    body = onboard.get("/assistant/onboarding", headers=who).json()["onboarding"]
    assert body["checked"] == [items[0], "w1"]


def test_ticking_without_a_checklist_is_not_found(onboard, sessions):
    tick(onboard, person(sessions), "d1", status=404)


def test_a_new_answer_replaces_the_checklist_and_its_ticks(onboard, sessions, google):
    who = person(sessions)
    build(onboard, who)
    tick(onboard, who, "d1")
    google.structured_queue.append(
        {"intro": "Managers.", "day1": [{"text": "Read FIN-01.", "cite": "ONB-02 §2"}], "week1": []}
    )
    body = build(onboard, who, "Managing a team")["onboarding"]
    assert body["answer"] == "Managing a team" and body["intro"] == "Managers."
    assert body["items"] == [
        {"id": "d1", "when": "day1", "text": "Read FIN-01.", "cite": "ONB-02 §2"}
    ]
    assert body["checked"] == []


def test_items_citing_sections_not_sent_are_dropped(onboard, sessions, google):
    google.structured_queue.append(
        {
            "intro": "  Here   it is. ",
            "day1": [
                {"text": "Meet Grace Kim.", "cite": "[ONB-03, Section 2]"},
                {"text": "Invented step.", "cite": "ONB-09 §1"},
                {"text": "   ", "cite": "ONB-03 §2"},
            ],
            "week1": [{"text": "Meet Daniel Whitaker.", "cite": "ONB-02 § 2"}],
        }
    )
    body = build(onboard, person(sessions))["onboarding"]
    assert body["intro"] == "Here it is."
    assert [(i["id"], i["text"], i["cite"]) for i in body["items"]] == [
        ("d1", "Meet Grace Kim.", "ONB-03 §2"),
        ("w1", "Meet Daniel Whitaker.", "ONB-02 §2"),
    ]
    assert [s["tag"] for s in body["sources"]] == ["ONB-03 §2", "ONB-02 §2"]


def test_a_checklist_with_no_day_one_left_is_not_saved(onboard, sessions, google):
    google.structured_queue.append(
        {"intro": "x", "day1": [{"text": "Invented.", "cite": "ONB-09 §1"}], "week1": []}
    )
    who = person(sessions)
    body = build(onboard, who, status=503)
    assert body["detail"].startswith("The assistant couldn't build your checklist")
    assert onboard.get("/assistant/onboarding", headers=who).json()["onboarding"] is None


def test_a_reply_that_isnt_json_is_a_plain_error(onboard, sessions, google):
    google.structured_queue.append("not json")
    assert "wasn't valid JSON" in build(onboard, person(sessions), status=503)["detail"]


def test_no_index_is_a_conflict(api, sessions):
    body = build(api, person(sessions), status=409)
    assert body["detail"].startswith("The SOPs haven't been indexed yet")


def test_the_answer_must_say_something(onboard, sessions):
    who = person(sessions)
    build(onboard, who, "", status=422)
    build(onboard, who, "   ", status=422)
    build(onboard, who, "x" * 301, status=422)


def test_onboarding_needs_the_internal_secret(onboard):
    assert onboard.get("/assistant/onboarding").status_code == 401


# Claude as the other writer


class FakeClaude:
    """Stands in for anthropic.Anthropic: messages.create(...) with structured output."""

    def __init__(self, reply: dict | None = None):
        self.calls: list[dict] = []
        self.reply = reply
        self.messages = self

    def create(self, **kwargs):
        self.calls.append(kwargs)
        reply = self.reply or {
            "intro": "From Claude.",
            "day1": [{"text": "Meet Grace Kim.", "cite": "ONB-03 §2"}],
            "week1": [],
        }
        text = SimpleNamespace(type="text", text=json.dumps(reply))
        return SimpleNamespace(stop_reason="end_turn", content=[text])


def test_claude_writes_the_checklist_when_gemini_is_busy(onboard, sessions, google):
    fake = FakeClaude()
    app.dependency_overrides[get_claude_client] = lambda: fake
    use(WITH_CLAUDE)
    google.structured_queue += [too_many()] * google_api.ATTEMPTS

    body = build(onboard, person(sessions))["onboarding"]
    assert body["intro"] == "From Claude." and body["model"] == WITH_CLAUDE.anthropic_model
    (call,) = fake.calls
    assert call["output_config"]["format"]["type"] == "json_schema"
    assert call["output_config"]["format"]["schema"]["required"] == ["intro", "day1", "week1"]
    assert call["output_config"]["effort"] == "low"
    assert "the new employee said: Bills and payments" in call["messages"][-1]["content"]


def test_claude_declining_falls_back_to_gemini(onboard, sessions, google):
    class Declines(FakeClaude):
        def create(self, **kwargs):
            self.calls.append(kwargs)
            return SimpleNamespace(stop_reason="refusal", content=[])

    fake = Declines()
    app.dependency_overrides[get_claude_client] = lambda: fake
    use(WITH_CLAUDE)
    with sessions() as db:
        writers.choose(db, writers.CLAUDE)
    body = build(onboard, person(sessions))["onboarding"]
    assert len(fake.calls) == 1 and body["model"] == NEAR.gemini_model


# The check, directly


def hit(code: str, number: int) -> Hit:
    return Hit(code, f"{code} Title", f"Section {number}: Part", "text", f"https://x/{code}", 0.1)


def test_each_list_is_capped():
    items = [DraftItem(text=f"Step {n}", cite="ONB-03 §2") for n in range(MAX_ITEMS + 5)]
    checklist = check(Draft(intro="", day1=items, week1=items), [hit("ONB-03", 2)], "m")
    assert len(checklist.items) == 2 * MAX_ITEMS
    assert checklist.items[-1]["id"] == f"w{MAX_ITEMS}"
