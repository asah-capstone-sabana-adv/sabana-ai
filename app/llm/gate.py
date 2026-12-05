"""Shared LLM gate: the only path from the AI service to LLM providers (implements LlmGate).

Part A (ASST-10a): first configured model only, timeout, metering, None on any failure.
Part B (ASST-10b): quota buckets, retry within the deadline, ordered fallback models,
a concurrency limit, and quota counters rebuilt from metering on start.
"""

from collections.abc import Callable
from datetime import datetime

import httpx

from app.config import Settings
from app.llm.client import ChatClient, Outcome
from app.llm.config import ModelConfig, load_models
from app.llm.metering import MeteringLog, utcnow
from app.request_context import request_id_var
from app.schemas.assistant_internal import LlmReply
from app.logger import logger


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
        """Calls the first configured model once and records the call.

        Returns None without calling when no model is configured or `timeout_s` is not
        positive, and after the call when its outcome is not "ok". Every call that was made is
        recorded with the request id from `app.request_context`, whatever the outcome.
        """
        if not self._models or timeout_s <= 0:
            return None
        model = self._models[0]
        result = await self._client.complete(model, system, user, max_tokens, timeout_s)
        try:
            self._metering.record(
                    request_id=request_id_var.get(), feature=feature, model=model, result=result
                )
        except Exception as e:
            logger.error(f"Failed to record metering data: {e}")
        if result.outcome == Outcome.OK:
            return LlmReply(text=result.text, model=model.model, tokens_in=result.tokens_in, tokens_out=result.tokens_out)
        return None


def build_gate(settings: Settings, http: httpx.AsyncClient) -> Gate:
    """Gate wired with the shared HTTP client, the model list, and the metering file.

    The caller owns `http` and closes it when the application or script ends.
    """
    return Gate(load_models(settings), ChatClient(http), MeteringLog(settings.llm_metering_path))
