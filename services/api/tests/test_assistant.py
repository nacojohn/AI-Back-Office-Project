"""Answers from the SOPs (docs/assistant.md, "Answers (4c)"), against the fake Gemini.
Nothing here reaches Google."""

import json

import httpx
import pytest

from app.config import get_settings
from app.db.models import AiUsage, AppSetting
from app.llm import encoders
from app.main import app
from app.rag.answer import Ask, CitationFilter, Turn, is_refusal, search_text
from app.rag.sections import chunk
from tests.fake_google import too_many
from tests.fake_intuit import SETTINGS, headers
from tests.test_sop import FIN_01, folder, resync, sop

ONB_02 = sop(
    "ONB-02",
    "Team, Roles and Responsibilities",
    "This document lists the people in key roles.",
    "| Name | Job title |\n| --- | --- |\n| Grace Kim | HR and Office Manager |",
)
# The exact text FIN-01, Section 4 is embedded with: as a question it is the closest.
SEPARATION = chunk(FIN_01, "FIN-01 Approval Policy")[2][2].embed_text  # the Drive name


def use(settings) -> None:
    app.dependency_overrides[get_settings] = lambda: settings


NEAR = SETTINGS.model_copy(update={"sop_refuse_distance": 2.0})  # never too far
FAR = SETTINGS.model_copy(update={"sop_refuse_distance": -1.0})  # always too far


@pytest.fixture
def indexed(api, sessions, google, ghttp):
    folder(google)
    google.put("ONB-02 Team, Roles and Responsibilities", ONB_02)
    assert resync(sessions, ghttp).status == "done"
    google.requests.clear()
    with sessions() as db:
        db.query(AiUsage).delete()  # the resync's embeddings
        db.commit()
    use(NEAR)
    return api


def ask(api, question: str, history=(), access="admin") -> list[dict]:
    resp = api.post(
        "/assistant/ask",
        headers=headers(access),
        json={"question": question, "history": list(history)},
    )
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"].startswith("application/x-ndjson")
    return [json.loads(line) for line in resp.text.splitlines()]


def text_of(events: list[dict]) -> str:
    return "".join(e["text"] for e in events if e["type"] == "text")


def usage(sessions) -> dict[str, int]:
    with sessions() as db:
        return {u.kind: u.requests for u in db.query(AiUsage)}


# Checked citations


def feed_all(check: CitationFilter, pieces: list[str]) -> str:
    return "".join(check.feed(p) for p in pieces) + check.finish()


def test_citations_to_sections_sent_are_kept_and_others_removed():
    check = CitationFilter({"FIN-01 §2", "ONB-02 §5"})
    out = feed_all(
        check,
        [
            "Two approvals [FIN-01 ",
            "§2]. Not [FIN-99 §1]. Both [FIN-01 §2; FIN-02 §5] and ",
            "[ONB-02, Section 5][FIN-01 § 2].",
        ],
    )
    assert out == "Two approvals [FIN-01 §2]. Not . Both [FIN-01 §2] and [ONB-02 §5][FIN-01 §2]."
    assert check.cited == ["FIN-01 §2", "ONB-02 §5"] and check.removed == 2


def test_ordinary_brackets_pass_through():
    check = CitationFilter({"FIN-01 §2"})
    assert feed_all(check, ["Fill in [Full Name] and [", "the amount]. [never closed"]) == (
        "Fill in [Full Name] and [the amount]. [never closed"
    )
    assert check.removed == 0
    long = "[" + "x" * 200 + "] end"
    assert feed_all(CitationFilter(set()), [long[:100], long[100:]]) == long


def test_a_source_without_code_or_number_is_cited_by_title():
    check = CitationFilter({"Kitchen rules"})
    assert feed_all(check, ["Clean up [Kitchen rules]."]) == "Clean up [Kitchen rules]."
    assert check.cited == ["Kitchen rules"]


def test_a_follow_up_is_searched_with_the_previous_question():
    first = Ask(question="Who approves $3,200?")
    assert search_text(first) == "Who approves $3,200?"
    follow = Ask(
        question="And over $5,000?",
        history=[Turn(role="user", text="Who approves $3,200?"), Turn(role="assistant", text="X")],
    )
    assert search_text(follow) == "Who approves $3,200?\nAnd over $5,000?"


def test_a_refusal_is_recognised():
    assert is_refusal("The SOPs don’t cover this. Ask Grace Kim.")
    assert not is_refusal("Two approvals are needed.")


# The endpoint


def test_an_answer_streams_sources_then_text_then_the_end(indexed, google, sessions):
    events = ask(indexed, SEPARATION)
    assert [e["type"] for e in events] == ["sources", "text", "text", "end"]
    tags = [s["tag"] for s in events[0]["sources"]]
    assert tags[0] == "FIN-01 §4"  # the closest first
    assert "ONB-02 §2" in tags  # who owns what, always sent
    assert len(tags) in (6, 7) and len(set(tags)) == len(tags)
    first = events[0]["sources"][0]
    assert first["link"].startswith("https://docs.google.com/document/d/")
    assert first["section"] == "Section 4: Separation of duties"
    assert text_of(events) == "The answer is here [FIN-01 §4]."
    assert events[-1] == {
        "type": "end",
        "refused": False,
        "cited": ["FIN-01 §4"],
        "removed": 0,
        "model": "gemini-3.5-flash",
    }
    # One question embedding, not paced, and one answer.
    (embed,) = google.calls("embed")
    assert json.loads(embed.content)["requests"][0]["taskType"] == "RETRIEVAL_QUERY"
    (generate,) = google.calls("generate")
    body = json.loads(generate.content)
    assert "only its standard operating procedures" in body["systemInstruction"]["parts"][0]["text"]
    assert body["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "low"}
    assert '<section cite="FIN-01 §4">' in body["contents"][-1]["parts"][0]["text"]
    assert usage(sessions) == {"embed": 1, "generate": 1}


def test_made_up_citations_never_reach_the_browser(indexed, google):
    google.generate_queue.append(["Yes [FIN-01 §4] but [FIN-", "07 §9] too."])
    events = ask(indexed, SEPARATION)
    assert text_of(events) == "Yes [FIN-01 §4] but  too."
    assert events[-1]["cited"] == ["FIN-01 §4"] and events[-1]["removed"] == 1


def test_gemini_saying_the_sops_dont_cover_it_is_a_refusal(indexed, google):
    google.generate_queue.append(["The SOPs don't cover this. Ask Grace Kim, ", "[ONB-02 §2]."])
    events = ask(indexed, "What is the dress code?")
    assert events[-1]["refused"] is True and events[-1]["cited"] == ["ONB-02 §2"]


def test_a_question_far_from_every_section_is_refused_without_gemini(indexed, google, sessions):
    use(FAR)
    events = ask(indexed, "Write me a poem about cats.")
    assert events[0] == {"type": "sources", "sources": []}
    assert text_of(events).startswith("The SOPs don't cover this.")
    assert events[-1]["refused"] is True and events[-1]["model"] is None
    assert google.calls("generate") == []
    assert usage(sessions) == {"embed": 1}


def test_the_conversation_is_sent_to_gemini(indexed, google):
    history = [
        {"role": "assistant", "text": "Welcome."},  # dropped: turns start with a question
        {"role": "user", "text": "Who approves $3,200?"},
        {"role": "assistant", "text": "The Controller [FIN-01 §2]."},
    ]
    ask(indexed, "And over $5,000?", history)
    (embed,) = google.calls("embed")
    assert json.loads(embed.content)["requests"][0]["content"]["parts"][0]["text"] == (
        "Who approves $3,200?\nAnd over $5,000?"
    )
    contents = json.loads(google.calls("generate")[0].content)["contents"]
    assert [c["role"] for c in contents] == ["user", "model", "user"]
    assert contents[1]["parts"][0]["text"] == "The Controller [FIN-01 §2]."
    assert contents[2]["parts"][0]["text"].endswith("Question: And over $5,000?")


def test_the_question_uses_the_encoder_that_built_the_index(indexed, google, sessions):
    with sessions() as db:
        db.add(AppSetting(key=encoders.SETTING, value={"name": "openai"}))
        db.commit()
    ask(indexed, SEPARATION)
    (embed,) = google.calls("embed")
    assert embed.url.path.endswith("/models/gemini-embedding-001:batchEmbedContents")


def test_gemini_busy_is_retried_then_answered_plainly(indexed, google, sessions):
    google.generate_queue += [
        too_many("2s"),
        httpx.Response(503, json={"error": {"message": "high demand"}}),
        ["Fine [FIN-01 §4]."],
    ]
    assert text_of(ask(indexed, SEPARATION)) == "Fine [FIN-01 §4]."
    google.generate_queue += [too_many()] * 5
    events = ask(indexed, SEPARATION)
    assert events[-1]["type"] == "error"
    assert "free tier is busy or used up" in events[-1]["message"]
    assert usage(sessions)["generate"] == 1  # only answers Gemini gave are counted


def test_a_failed_search_is_an_ordinary_error(indexed, google):
    google.embed_queue += [too_many()] * 5
    resp = indexed.post("/assistant/ask", headers=headers(), json={"question": "Hi?"})
    assert resp.status_code == 503 and "free-tier limit" in resp.json()["detail"]


def test_asking_before_any_index_says_to_resync(api):
    resp = api.post("/assistant/ask", headers=headers("staff"), json={"question": "Hi?"})
    assert resp.status_code == 409
    assert "haven't been indexed" in resp.json()["detail"]


def test_any_signed_in_user_can_ask(indexed):
    assert ask(indexed, SEPARATION, access="staff")[-1]["type"] == "end"
    assert indexed.post("/assistant/ask", json={"question": "Hi?"}).status_code == 401
    bad = indexed.post("/assistant/ask", headers=headers(), json={"question": ""})
    assert bad.status_code == 422


def test_the_admin_status_shows_todays_usage(indexed):
    ask(indexed, SEPARATION)
    admin = indexed.get("/sop/status", headers=headers()).json()
    assert admin["usage"] == {"gemini": {"embed": 1, "generate": 1}}
    assert admin["answer_models"]["chosen"] == "gemini"
    assert [o["name"] for o in admin["answer_models"]["options"]] == ["gemini", "claude"]
    assert "usage" not in indexed.get("/sop/status", headers=headers("staff")).json()


def test_search_shows_the_sections_found_and_their_distances(indexed, google, sessions):
    resp = indexed.post("/assistant/search", headers=headers(), json={"question": SEPARATION})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["encoder"] == "gemini-embedding-001" and body["refuse_distance"] == 2.0
    assert body["far"] is False and len(body["hits"]) == 6
    first = body["hits"][0]
    assert first["tag"] == "FIN-01 §4" and first["distance"] < 1e-3
    distances = [h["distance"] for h in body["hits"]]
    assert distances == sorted(distances)
    assert google.calls("generate") == []  # searching asks no model
    use(FAR)
    assert indexed.post("/assistant/search", headers=headers(), json={"question": "x"}).json()[
        "far"
    ]


def test_search_is_admin_only(indexed, api):
    assert (
        api.post("/assistant/search", headers=headers("staff"), json={"question": "x"}).status_code
        == 403
    )
    assert (
        api.post("/assistant/search", headers=headers(), json={"question": ""}).status_code == 422
    )
