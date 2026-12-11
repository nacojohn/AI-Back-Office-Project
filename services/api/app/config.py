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
    gemini_model: str = ""
    gemini_embed_model: str = "gemini-embedding-001"
    google_service_account_file: str = ""  # JSON key of the read-only Drive account
    sop_folder_id: str = ""
    sop_test_set_id: str = ""  # scoring only (tools/eval)
    openai_api_key: str = ""  # optional backup encoder (batch 4e)


@lru_cache
def get_settings() -> Settings:
    return Settings()
