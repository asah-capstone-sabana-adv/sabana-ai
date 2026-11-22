from functools import lru_cache
from pydantic import SecretStr, Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from pathlib import Path

env_file=Path(__file__).resolve().parents[1] / ".env"

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=env_file, env_file_encoding="utf-8", extra="ignore")
    ai_api_key: SecretStr = Field(min_length=32, validation_alias="AI_API_KEY")

@lru_cache()
def get_settings() -> Settings:
    return Settings()
