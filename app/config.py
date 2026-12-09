from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

env_file=Path(__file__).resolve().parents[1] / ".env"
APP_DIR = Path(__file__).resolve().parent
# or maybe Path(__file__).resolve().parents[1] / "model"  # sabana-ai/app/model

class Settings(BaseSettings):
    """Settings for the application."""
    model_config = SettingsConfigDict(env_file=env_file, env_file_encoding="utf-8", extra="ignore")
    ai_api_key: SecretStr = Field(min_length=32, validation_alias="AI_API_KEY")
    model_dir: Path = Field(default=APP_DIR / "model", validation_alias="MODEL_DIR")
    enable_docs : bool = Field(default=False, validation_alias="ENABLE_DOCS")
    # LLM providers; all optional, so the service starts without them and answers from templates.
    cloudflare_account_id: str | None = Field(default=None, repr=False, validation_alias="CLOUDFLARE_ACCOUNT_ID")
    cloudflare_api_token: SecretStr | None = Field(default=None, validation_alias="CLOUDFLARE_API_TOKEN")
    groq_api_key: SecretStr | None = Field(default=None, validation_alias="GROQ_API_KEY")
    llm_metering_path: Path = Field(default=Path("logs/llm_metering.jsonl"), validation_alias="LLM_METERING_PATH")
    # FS backend read by the assistant, e.g. https://<backend-fs>/api/v1; optional at startup.
    fs_base_url: str | None = Field(default=None, validation_alias="FS_BASE_URL")
    # LLM phrasing of recap and order answers; off unless switched on, templates answer either way.
    assistant_llm_enabled: bool = Field(default=False, validation_alias="ASSISTANT_LLM_ENABLED")
    assistant_deadline_s: float = Field(default=9.0, gt=0, validation_alias="ASSISTANT_DEADLINE_S")
    # LLM reading of free-form chats in /v1/extract-order (POST-09); off unless switched on.
    extraction_llm_enabled: bool = Field(default=False, validation_alias="EXTRACTION_LLM_ENABLED")

@lru_cache
def get_settings() -> Settings:
    return Settings()
