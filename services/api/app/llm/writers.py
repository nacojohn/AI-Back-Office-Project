"""Which model writes answers (docs/assistant.md, "Answer model"). The Admin chooses
Gemini Flash or Claude Haiku; the other, when its key is set, is the backup for an
answer the chosen one can't start (busy, out of quota, down)."""

from collections.abc import Callable
from dataclasses import dataclass

import httpx
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.db.models import AppSetting
from app.llm import usage
from app.llm.claude import ClaudeGenerator
from app.llm.gemini import GeminiGenerator

SETTING = "answer_model"
GEMINI = "gemini"
CLAUDE = "claude"
NAMES = (GEMINI, CLAUDE)


@dataclass(frozen=True)
class Option:
    name: str  # gemini | claude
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
            "Gemini Flash",
            settings.gemini_model,
            bool(settings.gemini_api_key and settings.gemini_model),
            "Free tier. Inputs may be used to improve Google's products.",
        ),
        Option(
            CLAUDE,
            "Claude Haiku",
            settings.anthropic_model,
            bool(settings.anthropic_api_key and settings.anthropic_model),
            "Paid per token, about $0.0005 an answer."
            if settings.anthropic_api_key
            else "Set ANTHROPIC_API_KEY on the server to use it.",
        ),
    ]


def chosen(db: Session) -> str:
    row = db.get(AppSetting, SETTING)
    name = (row.value or {}).get("name") if row else None
    return name if name in NAMES else GEMINI


def choose(db: Session, name: str) -> None:
    row = db.get(AppSetting, SETTING)
    if row is None:
        db.add(AppSetting(key=SETTING, value={"name": name}))
    else:
        row.value = {"name": name}
    db.commit()


def order(db: Session, settings: Settings) -> list[str]:
    """The chosen model first, then the backup; only those whose key is set. The
    chosen one stays first even without its key, so the person sees why it failed."""
    first = chosen(db)
    backups = [o.name for o in options(settings) if o.available and o.name != first]
    return [first, *backups]


Factory = Callable[[], GeminiGenerator | ClaudeGenerator]


def factories(
    names: list[str],
    settings: Settings,
    http: httpx.Client,
    sessions: sessionmaker,
    claude_client=None,
) -> list[Factory]:
    """Builders for each writer, in order; each counts its answers in ai_usage."""

    def gemini() -> GeminiGenerator:
        count = usage.recorder(sessions, "gemini", "generate")
        return GeminiGenerator(
            http,
            settings.gemini_api_key,
            settings.gemini_model,
            settings.gemini_thinking,
            lambda: count(1),
        )

    def claude() -> ClaudeGenerator:
        count = usage.recorder(sessions, "anthropic", "generate")
        return ClaudeGenerator(
            settings.anthropic_api_key,
            settings.anthropic_model,
            settings.anthropic_effort,
            lambda: count(1),
            claude_client,
        )

    return [{GEMINI: gemini, CLAUDE: claude}[n] for n in names]
