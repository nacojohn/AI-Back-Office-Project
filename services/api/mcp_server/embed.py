"""Embeds a question for SOP search, the way the assistant does (app.routers.assistant.
find), with one difference: no usage counter. `encoders.make` counts each request in
ai_usage, which is a write, and this server's role can't write."""

from collections.abc import Callable

from app.google_api import get_google_http
from app.llm import encoders
from app.llm.gemini import GeminiEncoder
from app.llm.openai_api import OpenAIEncoder
from mcp_server.config import get_mcp_settings

# (model that built the index, question) -> vector
Embed = Callable[[str, str], list[float]]


def embed_question(model: str, question: str) -> list[float]:
    """Uses the encoder that built the active index, never the Admin's current choice:
    vectors from two encoders can't be compared."""
    settings = get_mcp_settings()
    http = get_google_http()
    if encoders.kind_of(model) == encoders.OPENAI:
        encoder = OpenAIEncoder(http, settings.openai_api_key, model)
    else:
        encoder = GeminiEncoder(http, settings.gemini_api_key, model)
    return encoder.embed([question], "RETRIEVAL_QUERY", pace=False)[0]
