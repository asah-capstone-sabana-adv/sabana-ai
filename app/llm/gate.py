"""Shared LLM gate: the only path from the AI service to LLM providers (implements LlmGate).

Part A (ASST-10a): first configured model only, timeout, metering, None on any failure.
Part B (ASST-10b): quota buckets, retry within the deadline, ordered fallback models,
a concurrency limit, and quota counters rebuilt from metering on start.
"""

from collections.abc import Callable
from datetime import datetime

from app.config import Settings
from app.llm.client import ChatClient
from app.llm.config import ModelConfig
from app.llm.metering import MeteringLog, utcnow
from app.schemas.assistant_internal import LlmReply


class Gate:
    """Single entry point to LLM providers; returns None instead of raising."""

    def __init__(
        self,
        models: list[ModelConfig],
        client: ChatClient,
        metering: MeteringLog,
        now: Callable[[], datetime] = utcnow,
    ):
        self._models = models
        self._client = client
        self._metering = metering
        self._now = now

    async def generate(
        self, feature: str, system: str, user: str, max_tokens: int, timeout_s: float
    ) -> LlmReply | None:
        raise NotImplementedError


def build_gate(settings: Settings) -> Gate:
    """Gate wired with a shared httpx.AsyncClient, the model list, and the metering file."""
    raise NotImplementedError
