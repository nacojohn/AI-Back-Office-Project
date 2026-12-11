"""Which model embeds the SOPs (docs/assistant.md, "Encoder setting (4e)"). The Admin
chooses Gemini (free tier, the default) or OpenAI `text-embedding-3-small` (paid, only
when OPENAI_API_KEY is set). Vectors from two encoders can't be mixed, so there is no
automatic fallback: a change of encoder rebuilds the whole index, and questions use
the encoder that built the active index until the new one is swapped in."""

from collections.abc import Callable
from dataclasses import dataclass

import httpx
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.db.models import AppSetting
from app.llm import usage
from app.llm.errors import EncoderError
from app.llm.gemini import GeminiEncoder
from app.llm.openai_api import OpenAIEncoder

SETTING = "sop_encoder"
GEMINI = "gemini"
OPENAI = "openai"
NAMES = (GEMINI, OPENAI)
OPENAI_MODEL = "text-embedding-3-small"
PROVIDERS = {GEMINI: "gemini", OPENAI: "openai"}  # ai_usage.provider

Encoder = GeminiEncoder | OpenAIEncoder


@dataclass(frozen=True)
class Option:
    name: str  # gemini | openai
    label: str
    model: str
    available: bool  # its key is set
    detail: str

    def view(self) -> dict:
        return self.__dict__.copy()


def options(settings: Settings) -> list[Option]:
    return [
        Option(
            GEMINI,
            "Gemini",
            settings.gemini_embed_model,
            bool(settings.gemini_api_key and settings.gemini_embed_model),
            "Free tier, 1,000 texts a day. Inputs may be used to improve Google's products.",
        ),
        Option(
            OPENAI,
            "OpenAI",
            OPENAI_MODEL,
            bool(settings.openai_api_key),
            "Paid per token, under $0.01 a full resync. Set a monthly spend limit."
            if settings.openai_api_key
            else "Set OPENAI_API_KEY on the server to use it.",
        ),
    ]


def chosen(db: Session) -> str:
    row = db.get(AppSetting, SETTING)
    name = (row.value or {}).get("name") if row else None
    return name if name in NAMES else GEMINI


def choose(db: Session, name: str, commit: bool = True) -> None:
    """`commit=False` leaves it in the caller's transaction, so the choice and the
    resync it starts are saved together or not at all."""
    row = db.get(AppSetting, SETTING)
    if row is None:
        db.add(AppSetting(key=SETTING, value={"name": name}))
    else:
        row.value = {"name": name}
    if commit:
        db.commit()


def model_of(name: str, settings: Settings) -> str:
    return OPENAI_MODEL if name == OPENAI else settings.gemini_embed_model


def chosen_model(db: Session, settings: Settings) -> str:
    """The model new indexes are built with."""
    return model_of(chosen(db), settings)


def kind_of(model: str) -> str:
    """Which encoder a model (as an index records it) belongs to."""
    return OPENAI if model.startswith("text-embedding") else GEMINI


def refuse_distance(model: str, settings: Settings) -> float:
    """Beyond this cosine distance a question is refused without asking a model. Each
    encoder has its own scale, so each has its own threshold."""
    if kind_of(model) == OPENAI:
        return settings.openai_refuse_distance
    return settings.sop_refuse_distance


def make(
    model: str,
    settings: Settings,
    http: httpx.Client,
    sessions: sessionmaker,
    on_request: Callable[[int], None] = lambda texts: None,
) -> Encoder:
    """An encoder for this model that counts its texts in ai_usage under its provider,
    then calls `on_request`."""
    name = kind_of(model)
    count = usage.recorder(sessions, PROVIDERS[name], "embed")

    def counted(texts: int) -> None:
        count(texts)
        on_request(texts)

    if name == OPENAI:
        return OpenAIEncoder(http, settings.openai_api_key, model, counted)
    if model.startswith("gemini"):
        return GeminiEncoder(http, settings.gemini_api_key, model, counted)
    raise EncoderError(f"The encoder {model} is not available.")
