"""HTTP adapter for OpenAI-format Chat Completions endpoints (Cloudflare, Groq, Gemini).

`ChatClient.complete` never raises: every failure is reported through `ChatResult.outcome`.
Request and response bodies are never logged, because prompts carry order data.
"""

from dataclasses import dataclass

import httpx

from app.llm.config import ModelConfig

OUTCOMES = ("ok", "timeout", "rate_limited", "provider_error", "bad_request", "invalid_response")


@dataclass(frozen=True)
class ChatResult:
    outcome: str
    text: str | None
    tokens_in: int
    tokens_out: int
    status_code: int | None
    retry_after_s: float | None
    latency_ms: int


class ChatClient:
    def __init__(self, http: httpx.AsyncClient):
        self._http = http

    async def complete(
        self, model: ModelConfig, system: str, user: str, max_tokens: int, timeout_s: float
    ) -> ChatResult:
        """One POST to `{base_url}/chat/completions` with temperature 0 and `model.extra_body`."""
        raise NotImplementedError
