"""HTTP adapter for OpenAI-format Chat Completions endpoints (Cloudflare, Groq, Gemini).

`ChatClient.complete` never raises: every failure is reported through `ChatResult.outcome`.
Request and response bodies are never logged, because prompts carry order data.
"""

import re
import time
from dataclasses import dataclass, replace
from enum import StrEnum

import httpx

from app.llm.config import ModelConfig
from app.observability import get_tracer


class Outcome(StrEnum):
    """How one provider call ended. Internal to the gate; not an HTTP error code of this service."""

    OK = "ok"
    TIMEOUT = "timeout"
    RATE_LIMITED = "rate_limited"
    PROVIDER_ERROR = "provider_error"
    BAD_REQUEST = "bad_request"
    INVALID_RESPONSE = "invalid_response"


@dataclass(frozen=True)
class ChatResult:
    outcome: Outcome
    text: str | None
    tokens_in: int
    tokens_out: int
    status_code: int | None
    retry_after_s: float | None
    latency_ms: int
    daily_limit: bool = False  # the provider says the daily quota is spent


# Cloudflare answers 429 with error 3036 when the daily free allocation is used up. Its body
# format is not documented, so the code or the wording is looked up in the raw text.
CLOUDFLARE_DAILY_LIMIT = re.compile(r"\b3036\b|daily free allocation")


def is_daily_limit(response: httpx.Response) -> bool:
    """True for a 429 that means the daily quota is spent: Groq reports zero remaining requests
    (a per-day figure), Cloudflare sends error 3036.
    """
    if response.status_code != 429:
        return False
    if response.headers.get("x-ratelimit-remaining-requests") == "0":
        return True
    return bool(CLOUDFLARE_DAILY_LIMIT.search(response.text))


def failure(
    outcome: Outcome,
    latency_ms: int,
    status_code: int | None = None,
    retry_after_s: float | None = None,
    tokens_in: int = 0,
    tokens_out: int = 0,
) -> ChatResult:
    """ChatResult for a call that produced no usable reply."""
    return ChatResult(
        outcome=outcome, text=None, tokens_in=tokens_in, tokens_out=tokens_out,
        status_code=status_code, retry_after_s=retry_after_s, latency_ms=latency_ms,
    )


def parse_response(response: httpx.Response, latency_ms: int) -> ChatResult:
    """Translates an HTTP response from a Chat Completions endpoint into a ChatResult.

    429 is "rate_limited", with retry_after_s from the `retry-after` header when it is a number.
    5xx is "provider_error". Any other 4xx is "bad_request". 200 is "ok" when
    choices[0].message.content holds non-blank text (returned stripped), otherwise
    "invalid_response" (broken JSON, missing or null content, blank text). Tokens come from
    usage.prompt_tokens and usage.completion_tokens, 0 when absent, and are kept for
    "invalid_response" too because the call still used quota.
    """
    status_code = response.status_code
    retry_after_s = None
    tokens_in = tokens_out = 0
    if status_code == 429:
        outcome = Outcome.RATE_LIMITED
        try:
            retry_after_s = float(response.headers.get("retry-after", ""))
        except ValueError:
            pass
    elif 500 <= status_code < 600:
        outcome = Outcome.PROVIDER_ERROR
    elif 400 <= status_code < 500:
        outcome = Outcome.BAD_REQUEST
    else:
        try:
            data = response.json()
            tokens_in = (data.get("usage") or {}).get("prompt_tokens") or 0
            tokens_out = (data.get("usage") or {}).get("completion_tokens") or 0
            text = data["choices"][0]["message"]["content"].strip()
            if text:
                return ChatResult(
                    outcome=Outcome.OK, text=text, tokens_in=tokens_in, tokens_out=tokens_out,
                    status_code=status_code, retry_after_s=None, latency_ms=latency_ms,
                )
            else:
                outcome = Outcome.INVALID_RESPONSE
        except (ValueError, KeyError, TypeError, IndexError, AttributeError):
            outcome = Outcome.INVALID_RESPONSE
    return failure(
        outcome=outcome, latency_ms=latency_ms, status_code=status_code,
        tokens_in=tokens_in, tokens_out=tokens_out,
        retry_after_s=retry_after_s,
    )


class ChatClient:
    def __init__(self, http: httpx.AsyncClient):
        self._http = http

    async def complete(
        self, model: ModelConfig, system: str, user: str, max_tokens: int, timeout_s: float
    ) -> ChatResult:
        """One provider call, recorded as a Langfuse generation with its usage and outcome."""
        tracer = get_tracer()
        prompt = {**tracer.describe_text("system", system), **tracer.describe_text("user", user)}
        with tracer.generation(
            "llm.call", model=model.model, input=prompt,
            model_parameters={"max_tokens": max_tokens, "temperature": 0},
            metadata={"provider": model.provider},
        ) as generation:
            result = await self._post(model, system, user, max_tokens, timeout_s)
            generation.update(
                output={"outcome": result.outcome, "status_code": result.status_code,
                        **tracer.describe_text("reply", result.text or "")},
                usage_details={"input": result.tokens_in, "output": result.tokens_out},
                level=None if result.outcome == Outcome.OK else "WARNING",
                status_message=None if result.outcome == Outcome.OK else str(result.outcome),
            )
        return result

    async def _post(
        self, model: ModelConfig, system: str, user: str, max_tokens: int, timeout_s: float
    ) -> ChatResult:
        """One POST to `{base_url}/chat/completions` with temperature 0 and `model.extra_body`."""
        body = {
            "model": model.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "max_tokens": max_tokens,
            "temperature": 0,
            **model.extra_body,
        }
        start = time.perf_counter()
        try:
            response = await self._http.post(
                f"{model.base_url.rstrip('/')}/chat/completions",
                headers={"Authorization": f"Bearer {model.api_key}"},
                json=body,
                timeout=httpx.Timeout(timeout_s),
            )
        except httpx.TimeoutException:
            return failure(Outcome.TIMEOUT, _elapsed_ms(start))
        except (httpx.HTTPError, httpx.InvalidURL):
            return failure(Outcome.PROVIDER_ERROR, _elapsed_ms(start))
        result = parse_response(response, _elapsed_ms(start))
        return replace(result, daily_limit=True) if is_daily_limit(response) else result


def _elapsed_ms(start: float) -> int:
    return int((time.perf_counter() - start) * 1000)
