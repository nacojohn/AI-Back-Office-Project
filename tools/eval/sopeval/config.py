"""Settings, read from the API's .env so keys are kept in one place."""

from dataclasses import dataclass
from pathlib import Path


def read_env(path: Path) -> dict[str, str]:
    """KEY=VALUE lines; blank lines, comments and surrounding quotes are ignored."""
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        values[key.strip()] = value
    return values


@dataclass(frozen=True)
class Config:
    api_url: str
    internal_secret: str
    test_set_id: str
    service_account_file: str
    gemini_api_key: str
    gemini_model: str
    anthropic_api_key: str
    anthropic_model: str

    @classmethod
    def load(cls, env_file: Path, api_url: str) -> "Config":
        env = read_env(env_file)
        key_file = env.get("GOOGLE_SERVICE_ACCOUNT_FILE", "")
        if key_file and not Path(key_file).is_absolute():
            key_file = str(env_file.parent / key_file)  # relative to services/api
        return cls(
            api_url=api_url.rstrip("/"),
            internal_secret=env.get("INTERNAL_SECRET", ""),
            test_set_id=env.get("SOP_TEST_SET_ID", ""),
            service_account_file=key_file,
            gemini_api_key=env.get("GEMINI_API_KEY", ""),
            gemini_model=env.get("GEMINI_MODEL", "gemini-3.5-flash"),
            anthropic_api_key=env.get("ANTHROPIC_API_KEY", ""),
            anthropic_model=env.get("ANTHROPIC_MODEL", "claude-haiku-5-5"),
        )
