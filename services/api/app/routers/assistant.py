"""The SOP assistant (docs/assistant.md, "Answers (4c)" and "Answer model"). Asking is
open to any signed-in user; choosing the answer model is Admin only."""

from typing import Literal

import anthropic
import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings, get_settings
from app.db.session import get_db, get_sessions
from app.google_api import GoogleApiError, get_google_http
from app.llm import usage, writers
from app.rag.answer import ROLES, Ask, Prepared, search_text, stream_answer
from app.rag.index import ResyncError, active_index, make_encoder
from app.rag.search import search, sections_of
from app.security import Caller, get_caller, require_admin, require_internal_secret

router = APIRouter(
    prefix="/assistant", tags=["assistant"], dependencies=[Depends(require_internal_secret)]
)

NO_INDEX = "The SOPs haven't been indexed yet. An Admin can resync them on the Admin page."
KEYS = {writers.GEMINI: "GEMINI_API_KEY", writers.CLAUDE: "ANTHROPIC_API_KEY"}


def get_claude_client() -> anthropic.Anthropic | None:
    """None: ClaudeGenerator builds its own from ANTHROPIC_API_KEY. Tests put a fake here."""
    return None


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
    index = active_index(db)
    if index is None:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=NO_INDEX)
    try:
        # The encoder that built the index, never the setting: during an encoder switch
        # the old index answers until the new one is active.
        encoder = make_encoder(
            index.encoder, settings, http, usage.recorder(sessions, "gemini", "embed")
        )
        vector = encoder.embed([search_text(body)], "RETRIEVAL_QUERY", pace=False)[0]
    except (GoogleApiError, ResyncError) as e:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(e)) from e

    hits = search(db, index, vector)
    far = not hits or hits[0].distance > settings.sop_refuse_distance
    sections = list(hits)
    if not far:
        sent = {(h.tag, h.text) for h in sections}
        sections += [h for h in sections_of(db, index, *ROLES) if (h.tag, h.text) not in sent]
    order = writers.factories(writers.order(db, settings), settings, http, sessions, claude)

    return StreamingResponse(
        stream_answer(body, Prepared(sections, far), order),
        media_type="application/x-ndjson",
        headers={"cache-control": "no-store", "x-accel-buffering": "no"},
    )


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
