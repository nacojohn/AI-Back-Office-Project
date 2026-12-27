"""Settings for the MCP server (docs/mcp.md): the API's own settings (Gemini and OpenAI
keys, embedding model, refuse distances) plus the read-only database URL. Everything
comes from environment variables, or `services/api/.env` when started from there."""

from functools import lru_cache

from app.config import Settings


class McpSettings(Settings):
    # A Postgres role that can only SELECT (docs/mcp.md, "Read-only role"). The API's
    # DATABASE_URL is never used, even when it is set.
    database_url_readonly: str = ""


@lru_cache
def get_mcp_settings() -> McpSettings:
    return McpSettings()
