from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = ""
    internal_secret: str = ""
    environment: str = "development"

    # QuickBooks Online app (docs/upload.md, batch 2b).
    qbo_client_id: str = ""
    qbo_client_secret: str = ""
    qbo_redirect_uri: str = ""
    qbo_environment: str = "sandbox"  # sandbox | production
    qbo_token_key: str = ""  # Fernet key that encrypts the stored tokens

    # SOP and onboarding assistant (docs/assistant.md, Phase 4).
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash"  # answers; checked against the model list in 4c
    gemini_thinking: str = "low"  # thinkingLevel: minimal | low | medium | high; "" = default
    gemini_embed_model: str = "gemini-embedding-001"
    google_service_account_file: str = ""  # JSON key of the read-only Drive account
    sop_folder_id: str = ""
    sop_test_set_id: str = ""  # scoring only (tools/eval)
    # Refuse without asking Gemini when even the closest section is further than this
    # (cosine distance). Tuned on the test set: answerable questions 0.20 to 0.30,
    # unanswerable 0.36 to 0.42, off-topic ones 0.46 and up.
    sop_refuse_distance: float = 0.45
    openai_api_key: str = ""  # optional backup encoder (batch 4e)
    # OpenAI's distances run higher than Gemini's (dev, 2026-12-11: answerable 0.32 to
    # 0.43, dress code 0.60, a poem about cats 0.87), so it has its own threshold.
    openai_refuse_distance: float = 0.75
    # Claude, the other answer writer (docs/assistant.md, "Answer model"): the cheapest
    # current Claude, at low effort.
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-haiku-5-5"
    anthropic_effort: str = "low"  # low | medium | high


@lru_cache
def get_settings() -> Settings:
    return Settings()
