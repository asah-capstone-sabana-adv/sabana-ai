"""LLM model list: which provider and model to call, in priority order.

`models.json` holds non-secret settings (provider, model id, base URL, extra request fields,
quota limits). API keys come from `app.config.Settings`. A model whose provider key is missing
is skipped, so the service starts without any LLM key and the gate then always returns None.
"""

from dataclasses import dataclass
from pathlib import Path

from app.config import Settings

DEFAULT_PATH = Path(__file__).resolve().parent / "models.json"


@dataclass(frozen=True)
class ModelConfig:
    provider: str
    model: str
    base_url: str
    api_key: str
    extra_body: dict
    limits: dict


def load_models(settings: Settings, path: Path = DEFAULT_PATH) -> list[ModelConfig]:
    """Models in priority order; models whose provider key is missing are skipped."""
    raise NotImplementedError
