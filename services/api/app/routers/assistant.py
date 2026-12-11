"""The SOP assistant (docs/assistant.md, "Answers (4c)", "Answer model" and
"Onboarding (4d)"). Asking and onboarding are open to any signed-in user, each person
seeing only their own checklist; choosing the answer model is Admin only."""

from datetime import UTC, datetime
from typing import Literal

import anthropic
import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings, get_settings
from app.db.models import Onboarding, SopIndex
from app.db.session import get_db, get_sessions
from app.google_api import GoogleApiError, get_google_http
from app.llm import encoders, writers
from app.llm.errors import EncoderError
from app.rag import onboarding
from app.rag.answer import ROLES, Ask, Prepared, search_text, stream_answer
from app.rag.index import active_index
from app.rag.search import Hit, search, sections_of
from app.security import Caller, get_caller, require_admin, require_internal_secret

router = APIRouter(
    prefix="/assistant", tags=["assistant"], dependencies=[Depends(require_internal_secret)]
)

NO_INDEX = "The SOPs haven't been indexed yet. An Admin can resync them on the Admin page."
KEYS = {writers.GEMINI: "GEMINI_API_KEY", writers.CLAUDE: "ANTHROPIC_API_KEY"}


def get_claude_client() -> anthropic.Anthropic | None:
    """None: ClaudeGenerator builds its own from ANTHROPIC_API_KEY. Tests put a fake here."""
    return None


def find(
    db: Session, settings: Settings, http: httpx.Client, sessions: sessionmaker, text: str
) -> tuple[SopIndex, list[Hit]]:
    """The active index and its sections closest to `text`. No index is a 409, a
    failed embedding a 503."""
    index = active_index(db)
    if index is None:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=NO_INDEX)
    try:
        # The encoder that built the index, never the setting: during an encoder switch
        # the old index answers until the new one is active.
        encoder = encoders.make(index.encoder, settings, http, sessions)
        vector = encoder.embed([text], "RETRIEVAL_QUERY", pace=False)[0]
    except (GoogleApiError, EncoderError) as e:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(e)) from e
    return index, search(db, index, vector)


def with_sections(db: Session, index: SopIndex, hits: list[Hit], *wanted) -> list[Hit]:
    """The hits, then each wanted (code, number) section that isn't among them."""
    sent = {(h.tag, h.text) for h in hits}
    extra = [h for code, number in wanted for h in sections_of(db, index, code, number)]
    return [*hits, *[h for h in extra if (h.tag, h.text) not in sent]]


@router.post("/ask")
def ask(
    body: Ask,
    _: Caller = Depends(get_caller),
    db: Session = Depends(get_db),
    sessions: sessionmaker = Depends(get_sessions),
    settings: Settings = Depends(get_settings),
    http: httpx.Client = Depends(get_google_http),
    claude: anthropic.Anthropic | None = Depends(get_claude_client),
) -> StreamingResponse:
    """Searches before the answer starts, so a missing index or a failed search is an
    ordinary error; the answer itself streams as newline-delimited JSON."""
    index, hits = find(db, settings, http, sessions, search_text(body))
    far = not hits or hits[0].distance > encoders.refuse_distance(index.encoder, settings)
    sections = hits if far else with_sections(db, index, hits, ROLES)
    order = writers.factories(writers.order(db, settings), settings, http, sessions, claude)

    return StreamingResponse(
        stream_answer(body, Prepared(sections, far), order),
        media_type="application/x-ndjson",
        headers={"cache-control": "no-store", "x-accel-buffering": "no"},
    )


class Query(BaseModel):
    question: str = Field(min_length=1, max_length=1000)


@router.post("/search")
def search_sections(
    body: Query,
    _: Caller = Depends(require_admin),
    db: Session = Depends(get_db),
    sessions: sessionmaker = Depends(get_sessions),
    settings: Settings = Depends(get_settings),
    http: httpx.Client = Depends(get_google_http),
) -> dict:
    """The sections a question finds, with their distances, and whether it would be
    refused without asking a model: for scoring (tools/eval) and tuning the threshold."""
    index, hits = find(db, settings, http, sessions, body.question.strip())
    threshold = encoders.refuse_distance(index.encoder, settings)
    return {
        "encoder": index.encoder,
        "refuse_distance": threshold,
        "far": not hits or hits[0].distance > threshold,
        "hits": [{**h.view(), "distance": round(h.distance, 4)} for h in hits],
    }


class Choice(BaseModel):
    name: Literal["gemini", "claude"]


@router.put("/answer-model")
def set_answer_model(
    body: Choice,
    _: Caller = Depends(require_admin),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    """The Admin's choice of answer writer; the other, when its key is set, is the backup."""
    option = next(o for o in writers.options(settings) if o.name == body.name)
    if not option.available:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=f"{option.label} can't be chosen: {KEYS[body.name]} is not set on the server.",
        )
    writers.choose(db, body.name)
    return {"chosen": body.name}


# Onboarding (docs/assistant.md, "Onboarding (4d)"): each person's own checklist.


def onboarding_view(row: Onboarding | None) -> dict:
    view = None
    if row is not None:
        view = {
            "answer": row.answer,
            "intro": row.intro,
            "items": row.items,
            "sources": row.sources,
            "checked": row.checked,
            "model": row.model,
            "created_at": row.created_at.isoformat() if row.created_at else None,
        }
    return {"question": onboarding.QUESTION, "onboarding": view}


@router.get("/onboarding")
def get_onboarding(caller: Caller = Depends(get_caller), db: Session = Depends(get_db)) -> dict:
    """The caller's checklist, or null before they have answered the question."""
    return onboarding_view(db.get(Onboarding, caller.user_id))


class Answer(BaseModel):
    answer: str = Field(min_length=1, max_length=300)


@router.post("/onboarding")
def build_onboarding(
    body: Answer,
    caller: Caller = Depends(get_caller),
    db: Session = Depends(get_db),
    sessions: sessionmaker = Depends(get_sessions),
    settings: Settings = Depends(get_settings),
    http: httpx.Client = Depends(get_google_http),
    claude: anthropic.Anthropic | None = Depends(get_claude_client),
) -> dict:
    """Builds a checklist from the caller's answer and saves it in place of any
    earlier one; ticks start again."""
    answer = " ".join(body.answer.split())
    if not answer:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Say what you'll work on."
        )
    index, hits = find(db, settings, http, sessions, onboarding.search_text(answer))
    sections = with_sections(db, index, hits, *onboarding.ALWAYS)
    order = writers.factories(writers.order(db, settings), settings, http, sessions, claude)
    db.rollback()  # no transaction held open while the model writes
    try:
        checklist = onboarding.build(answer, sections, order)
    except onboarding.OnboardingError as e:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(e)) from e

    row = db.get(Onboarding, caller.user_id)
    if row is None:
        row = Onboarding(user_id=caller.user_id)
        db.add(row)
    row.answer = answer
    row.intro = checklist.intro
    row.items = checklist.items
    row.sources = checklist.sources
    row.checked = []
    row.model = checklist.model
    row.created_at = datetime.now(UTC)
    db.commit()
    db.refresh(row)
    return onboarding_view(row)


class Tick(BaseModel):
    done: bool


@router.put("/onboarding/items/{item_id}")
def tick_onboarding_item(
    item_id: str,
    body: Tick,
    caller: Caller = Depends(get_caller),
    db: Session = Depends(get_db),
) -> dict:
    """Ticks or unticks one item of the caller's own checklist."""
    row = db.get(Onboarding, caller.user_id, with_for_update=True)
    if row is None or all(item["id"] != item_id for item in row.items):
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail="That checklist item no longer exists."
        )
    checked = [i for i in row.checked if i != item_id]
    if body.done:
        checked.append(item_id)
    row.checked = [item["id"] for item in row.items if item["id"] in checked]  # list order
    db.commit()
    db.refresh(row)
    return onboarding_view(row)
