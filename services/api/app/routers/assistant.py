"""The SOP assistant (docs/assistant.md, "Answers (4c)"). Open to any signed-in user."""

import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings, get_settings
from app.db.session import get_db, get_sessions
from app.google_api import GoogleApiError, get_google_http
from app.llm import usage
from app.llm.gemini import GeminiGenerator
from app.rag.answer import ROLES, Ask, Prepared, search_text, stream_answer
from app.rag.index import ResyncError, active_index, make_encoder
from app.rag.search import search, sections_of
from app.security import Caller, get_caller, require_internal_secret

router = APIRouter(
    prefix="/assistant", tags=["assistant"], dependencies=[Depends(require_internal_secret)]
)

NO_INDEX = "The SOPs haven't been indexed yet. An Admin can resync them on the Admin page."


@router.post("/ask")
def ask(
    body: Ask,
    _: Caller = Depends(get_caller),
    db: Session = Depends(get_db),
    sessions: sessionmaker = Depends(get_sessions),
    settings: Settings = Depends(get_settings),
    http: httpx.Client = Depends(get_google_http),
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
    count = usage.recorder(sessions, "gemini", "generate")

    def generator() -> GeminiGenerator:
        return GeminiGenerator(
            http,
            settings.gemini_api_key,
            settings.gemini_model,
            settings.gemini_thinking,
            lambda: count(1),
        )

    return StreamingResponse(
        stream_answer(body, Prepared(sections, far), generator),
        media_type="application/x-ndjson",
        headers={"cache-control": "no-store", "x-accel-buffering": "no"},
    )
