"""LLM model list: which provider and model to call, in priority order.

`models.json` holds non-secret settings (provider, model id, base URL, extra request fields,
quota limits, whether tool calling is allowed). API keys come from `app.config.Settings`. A model whose provider key is missing
is skipped, so the service starts without any LLM key and the gate then always returns None.
"""

import json
from dataclasses import dataclass, field
from pathlib import Path

from app.config import Settings

DEFAULT_PATH = Path(__file__).resolve().parent / "models.json"


@dataclass(frozen=True)
class ModelConfig:
    provider: str
    model: str
    base_url: str
    api_key: str = field(repr=False)
    extra_body: dict
    limits: dict
    tools: bool = False  # reliable enough for tool calling (`Gate.generate_with_tools` uses only these)


def load_models(settings: Settings, path: Path = DEFAULT_PATH) -> list[ModelConfig]:
    """Models in priority order; models whose provider key is missing are skipped."""
    secrets = {"cloudflare": settings.cloudflare_api_token, "groq": settings.groq_api_key}
    models = []
    for entry in json.loads(path.read_text(encoding="utf-8"))["models"]:
        secret = secrets.get(entry["provider"])
        api_key = secret.get_secret_value() if secret else ""
        base_url = entry["base_url"]
        if "{account_id}" in base_url:
            if not settings.cloudflare_account_id:
                continue
            base_url = base_url.replace("{account_id}", settings.cloudflare_account_id)
        if api_key:
            models.append(ModelConfig(
                provider=entry["provider"], model=entry["model"], base_url=base_url, api_key=api_key,
                extra_body=entry.get("extra_body", {}), limits=entry.get("limits", {}),
                tools=entry.get("tools", False),
            ))
    return models
