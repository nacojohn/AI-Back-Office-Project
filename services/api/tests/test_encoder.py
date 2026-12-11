"""The encoder setting (docs/assistant.md, "Encoder setting (4e)"), against the fake
Drive, Gemini and OpenAI. Nothing here reaches Google or OpenAI."""

import json
import math
from uuid import UUID

import httpx
import pytest
from sqlalchemy import select

from app.config import get_settings
from app.db.models import AiUsage, Job, SopIndex
from app.llm import encoders
from app.llm.openai_api import OpenAIEncoder, OpenAIError
from app.main import app
from tests.fake_intuit import SETTINGS, headers
from tests.test_sop import folder, indexes, resync

WITH_OPENAI = SETTINGS.model_copy(update={"openai_api_key": "openai-key"})


@pytest.fixture
def admin(api):
    """The app with OPENAI_API_KEY set."""
    app.dependency_overrides[get_settings] = lambda: WITH_OPENAI
    return api


def usage(sessions) -> dict[tuple[str, str], int]:
    with sessions() as db:
        return {(u.provider, u.kind): u.requests for u in db.scalars(select(AiUsage))}


def choose(api, sessions, name: str) -> Job | None:
    """Chooses the encoder; returns the resync it started (the test client has run it
    to the end), or None."""
    resp = api.put("/sop/encoder", headers=headers(), json={"name": name})
    assert resp.status_code == 200, resp.text
    assert resp.json()["chosen"] == name
    started = resp.json()["job"]
    if started is None:
        return None
    assert started["status"] == "queued"
    with sessions() as db:
        return db.get(Job, UUID(started["id"]))


# The OpenAI encoder


def test_openai_vectors_are_768_long_normalised_in_order_and_batched(google, ghttp):
    counted = []
    encoder = OpenAIEncoder(ghttp, "openai-key", "text-embedding-3-small", counted.append)
    texts = [f"text {n}" for n in range(300)]
    vectors = encoder.embed(texts, "RETRIEVAL_DOCUMENT")
    assert [len(json.loads(r.content)["input"]) for r in google.calls("openai")] == [256, 44]
    assert counted == [256, 44] and (encoder.requests, encoder.texts) == (2, 300)
    assert all(len(v) == 768 and math.isclose(math.hypot(*v), 1.0) for v in vectors)
    # Put back in order: the fake answers in reverse.
    again = encoder.embed(["text 5"], "RETRIEVAL_QUERY")
    assert again[0] == vectors[5]
    assert google.calls("openai")[0].headers["authorization"] == "Bearer openai-key"


def test_openai_errors_are_plain(google, ghttp):
    with pytest.raises(OpenAIError, match="OPENAI_API_KEY is not set"):
        OpenAIEncoder(ghttp, "", "text-embedding-3-small")
    with pytest.raises(OpenAIError, match=r"refused the request \(401\): Incorrect API key"):
        OpenAIEncoder(ghttp, "wrong", "text-embedding-3-small").embed(["a"], "RETRIEVAL_QUERY")
    google.openai_queue += [httpx.Response(429, json={"error": {"message": "quota"}})] * 5
    encoder = OpenAIEncoder(ghttp, "openai-key", "text-embedding-3-small")
    with pytest.raises(OpenAIError, match="rate or spend limit"):
        encoder.embed(["a"], "RETRIEVAL_QUERY")
    assert len(google.calls("openai")) == 6  # the 401, then 5 tries of the 429


def test_the_encoder_follows_the_model_an_index_records():
    assert encoders.kind_of("text-embedding-3-small") == "openai"
    assert encoders.kind_of("gemini-embedding-001") == "gemini"
    with pytest.raises(Exception, match="not available"):
        encoders.make("mystery-model", SETTINGS, None, None)


# Choosing the encoder


def test_choosing_openai_rebuilds_the_index_and_questions_follow(admin, sessions, google, ghttp):
    folder(google)
    assert resync(sessions, ghttp).status == "done"
    google.requests.clear()

    job = choose(admin, sessions, "openai")
    assert job.status == "done", job.message
    assert job.result["full_reason"] == "the encoder changed to text-embedding-3-small"
    assert google.calls("embed") == [] and len(google.openai_texts()) == 6
    assert google.calls("export") and google.calls("media")  # every file read again
    old, new = indexes(sessions)
    assert (old.status, old.encoder) == ("retired", "gemini-embedding-001")
    assert (new.status, new.encoder) == ("active", "text-embedding-3-small")
    assert usage(sessions)[("openai", "embed")] == 6

    status = admin.get("/sop/status", headers=headers()).json()
    assert status["encoder"] == "text-embedding-3-small"
    assert status["encoders"]["chosen"] == "openai"
    assert [o["available"] for o in status["encoders"]["options"]] == [True, True]
    assert status["active"]["encoder"] == "text-embedding-3-small"

    # A question is embedded by OpenAI too, and counted under it.
    google.requests.clear()
    resp = admin.post("/assistant/ask", headers=headers("staff"), json={"question": "Approvals?"})
    assert resp.status_code == 200, resp.text
    assert google.openai_texts() == ["Approvals?"] and google.calls("embed") == []
    assert usage(sessions)[("openai", "embed")] == 7

    # Back to Gemini: another full rebuild.
    google.requests.clear()
    assert choose(admin, sessions, "gemini").status == "done"
    assert len(google.embedded_texts()) == 6 and google.calls("openai") == []
    assert [i.encoder for i in indexes(sessions) if i.status == "active"] == [
        "gemini-embedding-001"
    ]


def test_choosing_the_encoder_already_in_use_starts_nothing(admin, sessions, google, ghttp):
    folder(google)
    resync(sessions, ghttp)
    assert choose(admin, sessions, "gemini") is None
    assert len(indexes(sessions)) == 1


def test_choosing_before_any_index_builds_one(admin, sessions, google):
    folder(google)
    assert choose(admin, sessions, "openai").status == "done"
    [index] = indexes(sessions)
    assert (index.status, index.encoder) == ("active", "text-embedding-3-small")


def test_openai_needs_its_key(api, sessions):
    resp = api.put("/sop/encoder", headers=headers(), json={"name": "openai"})
    assert resp.status_code == 409
    assert (
        resp.json()["detail"] == "OpenAI can't be chosen: OPENAI_API_KEY is not set on the server."
    )
    with sessions() as db:
        assert encoders.chosen(db) == "gemini"


def test_a_failed_rebuild_keeps_the_old_index_answering(admin, sessions, google, ghttp):
    folder(google)
    resync(sessions, ghttp)
    google.openai_queue += [httpx.Response(429, json={"error": {"message": "quota"}})] * 5
    job = choose(admin, sessions, "openai")
    assert job.status == "failed" and "rate or spend limit" in job.message
    with sessions() as db:
        active = db.scalars(select(SopIndex).where(SopIndex.status == "active")).one()
    assert active.encoder == "gemini-embedding-001"
    status = admin.get("/sop/status", headers=headers()).json()
    assert status["encoders"]["chosen"] == "openai"
    assert status["active"]["encoder"] == "gemini-embedding-001"
    # Questions still use Gemini, the encoder that built the active index.
    google.requests.clear()
    resp = admin.post("/assistant/ask", headers=headers(), json={"question": "Approvals?"})
    assert resp.status_code == 200 and len(google.calls("embed")) == 1


def test_each_encoder_has_its_own_refusal_threshold(admin, sessions, google):
    folder(google)
    assert choose(admin, sessions, "openai").status == "done"
    # Gemini's threshold would refuse everything; the OpenAI index uses its own.
    scales = {"sop_refuse_distance": -1.0, "openai_refuse_distance": 2.0}
    app.dependency_overrides[get_settings] = lambda: WITH_OPENAI.model_copy(update=scales)
    google.requests.clear()
    resp = admin.post("/assistant/ask", headers=headers(), json={"question": "Approvals?"})
    end = json.loads(resp.text.splitlines()[-1])
    assert end["type"] == "end" and end["refused"] is False
    assert len(google.calls("generate")) == 1

    scales = {"sop_refuse_distance": 2.0, "openai_refuse_distance": -1.0}
    app.dependency_overrides[get_settings] = lambda: WITH_OPENAI.model_copy(update=scales)
    google.requests.clear()
    resp = admin.post("/assistant/ask", headers=headers(), json={"question": "Approvals?"})
    assert json.loads(resp.text.splitlines()[-1])["refused"] is True
    assert google.calls("generate") == []


def test_an_openai_index_without_the_key_is_a_plain_503(admin, sessions, google, ghttp):
    folder(google)
    assert choose(admin, sessions, "openai").status == "done"
    app.dependency_overrides[get_settings] = lambda: SETTINGS  # the key removed
    resp = admin.post("/assistant/ask", headers=headers(), json={"question": "Approvals?"})
    assert resp.status_code == 503 and "OPENAI_API_KEY is not set" in resp.json()["detail"]


def test_the_encoder_is_admin_only_and_one_resync_at_a_time(admin, sessions):
    assert (
        admin.put("/sop/encoder", headers=headers("staff"), json={"name": "openai"}).status_code
        == 403
    )
    assert admin.put("/sop/encoder", json={"name": "openai"}).status_code == 401
    assert admin.put("/sop/encoder", headers=headers(), json={"name": "cohere"}).status_code == 422
    staff = admin.get("/sop/status", headers=headers("staff")).json()
    assert "encoders" not in staff

    with sessions() as db:
        db.add(Job(kind="resync", status="running", result={}))
        db.commit()
    resp = admin.put("/sop/encoder", headers=headers(), json={"name": "openai"})
    assert resp.status_code == 409 and "already running" in resp.json()["detail"]
    with sessions() as db:
        assert encoders.chosen(db) == "gemini"


def test_the_choice_is_not_saved_when_its_resync_cant_be_started(admin, sessions, monkeypatch):
    from app.routers import sop

    def broken(db, caller, full):
        db.flush()  # what the choice has written so far goes to the database
        raise RuntimeError("the job row was refused")

    monkeypatch.setattr(sop, "queue_resync", broken)
    with pytest.raises(RuntimeError):
        admin.put("/sop/encoder", headers=headers(), json={"name": "openai"})
    with sessions() as db:
        assert encoders.chosen(db) == "gemini"
