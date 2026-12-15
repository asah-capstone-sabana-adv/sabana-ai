"""Shared LLM gate: the only path from the AI service to LLM providers (implements LlmGate).

One question tries the configured models in order, always starting with the first; tool-calling
questions try only the models marked `tools` in `models.json`. Around each call: quota buckets
and daily counters of calls, tokens, and neurons (`app/llm/quota.py`), a limit of concurrent
calls, one retry within the caller's deadline (`app/llm/retry.py`), and a metering line.
"""

import asyncio
import time
from collections.abc import Awaitable, Callable
from datetime import datetime

import httpx

from app.config import Settings
from app.llm.client import ChatClient, ChatResult, Outcome
from app.llm.config import ModelConfig, load_models
from app.llm.metering import MeteringLog, utcnow
from app.llm.quota import Quota, estimate_neurons, estimate_prompt_tokens
from app.llm.retry import retry_wait
from app.logger import logger
from app.request_context import request_id_var
from app.schemas.assistant_internal import LlmReply, LlmToolReply

MAX_CONCURRENT = 3
MAX_ATTEMPTS = 2  # the call and one retry, per model


class Gate:
    """Single entry point to LLM providers; returns None instead of raising."""

    def __init__(
        self,
        models: list[ModelConfig],
        client: ChatClient,
        metering: MeteringLog,
        now: Callable[[], datetime] = utcnow,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ):
        self._models = models
        self._client = client
        self._metering = metering
        self._clock = clock
        self._sleep = sleep
        self._quota = Quota(models, metering, now, clock)
        self._slots = asyncio.Semaphore(MAX_CONCURRENT)

    async def generate(
        self, feature: str, system: str, user: str, max_tokens: int, timeout_s: float
    ) -> LlmReply | None:
        """The reply of the first model that answers within `timeout_s`.

        Returns None when no model is configured, no time or quota is left, or every attempt
        fails. Every call that was made is recorded with the request id from
        `app.request_context`, whatever its outcome.
        """
        picked = await self._run(feature, system, user, None, max_tokens, timeout_s)
        if picked is None:
            return None
        model, result = picked
        return LlmReply(
            text=result.text, model=model.model, tokens_in=result.tokens_in, tokens_out=result.tokens_out,
        )

    async def generate_with_tools(
        self, feature: str, system: str, user: str, tools: list[dict], max_tokens: int, timeout_s: float
    ) -> LlmToolReply | None:
        """Like `generate`, offering `tools` (OpenAI function definitions) to the model.

        Quota, deadline, and metering are the same. Only models with `tools=True` are tried, in the
        configured order; the other models are never called, even when those fail. Returns None
        when no model has `tools=True`, so the caller falls back to the normal pipeline. The reply
        may hold no tool call (the model chose none and answered in text); that is a valid reply,
        not None. The reserved tokens include the serialized `tools`.
        """
        picked = await self._run(feature, system, user, tools, max_tokens, timeout_s)
        if picked is None:
            return None
        model, result = picked
        return LlmToolReply(
            text=result.text, model=model.model, tokens_in=result.tokens_in, tokens_out=result.tokens_out,
            tool_calls=list(result.tool_calls),
        )

    async def _run(
        self, feature: str, system: str, user: str, tools: list[dict] | None, max_tokens: int, timeout_s: float
    ) -> tuple[ModelConfig, ChatResult] | None:
        """The model that answered and its result, trying the models in order; None when none did.

        A tool-calling request (`tools` given) skips models without `tools=True`.
        """
        if timeout_s <= 0:
            return None
        deadline = self._clock() + timeout_s
        for model in self._models:
            if tools and not model.tools:
                continue
            result = await self._ask(model, feature, system, user, tools, max_tokens, deadline)
            if result is not None:
                return model, result
        return None

    async def _ask(
        self, model: ModelConfig, feature: str, system: str, user: str, tools: list[dict] | None,
        max_tokens: int, deadline: float,
    ) -> ChatResult | None:
        """The successful result of `model`, retried at most once, or None."""
        for attempt in range(1, MAX_ATTEMPTS + 1):
            result = await self._call(model, feature, system, user, tools, max_tokens, deadline)
            if result is None:
                return None
            if result.outcome == Outcome.OK:
                return result
            if result.daily_limit:
                self._quota.close_day(model)
                return None
            if attempt == MAX_ATTEMPTS:
                return None
            wait = retry_wait(result, deadline - self._clock())
            if wait is None:
                return None
            await self._sleep(wait)
        return None

    async def _call(
        self, model: ModelConfig, feature: str, system: str, user: str, tools: list[dict] | None,
        max_tokens: int, deadline: float,
    ) -> ChatResult | None:
        """One recorded provider call, or None when no slot, time, or quota is left."""
        try:
            await asyncio.wait_for(self._slots.acquire(), max(0.0, deadline - self._clock()))
        except TimeoutError:
            return None
        try:
            remaining = deadline - self._clock()
            prompt_tokens = estimate_prompt_tokens(system, user, tools)
            estimate = prompt_tokens + max_tokens
            neurons = estimate_neurons(model, prompt_tokens, max_tokens)
            if remaining <= 0 or not self._quota.try_take(model, feature, estimate, neurons):
                return None
            if tools:
                result = await self._client.complete_with_tools(model, system, user, tools, max_tokens, remaining)
            else:
                result = await self._client.complete(model, system, user, max_tokens, remaining)
        finally:
            self._slots.release()
        self._quota.settle(model, feature, estimate, result, neurons)
        self._record(feature, model, result)
        return result

    def _record(self, feature: str, model: ModelConfig, result: ChatResult) -> None:
        try:
            self._metering.record(request_id=request_id_var.get(), feature=feature, model=model, result=result)
        except OSError as error:
            logger.error(f"Failed to record metering data: {error}")


def build_gate(settings: Settings, http: httpx.AsyncClient) -> Gate:
    """Gate wired with the shared HTTP client, the model list, and the metering file.

    The caller owns `http` and closes it when the application or script ends.
    """
    return Gate(load_models(settings), ChatClient(http), MeteringLog(settings.llm_metering_path))
