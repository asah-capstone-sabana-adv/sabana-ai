"""HTTP adapter for OpenAI-format Chat Completions endpoints (Cloudflare, Groq, Gemini).

`ChatClient.complete` never raises: every failure is reported through `ChatResult.outcome`.
Request and response bodies are never logged, because prompts carry order data.
"""

import json
import re
import time
from dataclasses import dataclass, replace
from enum import StrEnum

import httpx

from app.llm.config import ModelConfig
from app.observability import get_tracer
from app.schemas.assistant_internal import LlmToolCall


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
    tool_calls: tuple[LlmToolCall, ...] = ()  # only for requests that offered tools
    neurons: float | None = None  # usage.neurons, which Cloudflare reports and other providers do not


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
    neurons: float | None = None,
) -> ChatResult:
    """ChatResult for a call that produced no usable reply."""
    return ChatResult(
        outcome=outcome, text=None, tokens_in=tokens_in, tokens_out=tokens_out,
        status_code=status_code, retry_after_s=retry_after_s, latency_ms=latency_ms, neurons=neurons,
    )


def parse_neurons(usage: object) -> float | None:
    """`neurons` of a response's usage object, or None when it is absent or not a number."""
    neurons = usage.get("neurons") if isinstance(usage, dict) else None
    if isinstance(neurons, bool) or not isinstance(neurons, int | float):
        return None
    return float(neurons)


def settled_neurons(model: ModelConfig, result: ChatResult) -> float | None:
    """Neurons that a finished call used: `usage.neurons` when the response had it, otherwise the
    reported token counts priced at the model's neuron rates. None when neither is available:
    the model has no neuron rates, or the response reported no usage.
    """
    if result.neurons:
        return result.neurons
    if model.bills_neurons and (result.tokens_in or result.tokens_out):
        return model.neuron_cost(result.tokens_in, result.tokens_out)
    return None


def parse_tool_calls(raw: object) -> tuple[LlmToolCall, ...]:
    """Tool calls of a response message (`message.tool_calls`), with `function.arguments` decoded.

    None or an empty list gives no calls. Raises ValueError, TypeError, or KeyError for anything unreadable: a call that
    is not an object, a missing or blank function name, or arguments that are not a JSON object.
    """
    if not raw:
        return ()
    if not isinstance(raw, list):
        raise TypeError("tool_calls is not a list")
    calls = []
    for item in raw:
        function = item["function"]
        name = function["name"]
        arguments = function.get("arguments")
        if isinstance(arguments, str):
            arguments = json.loads(arguments)
        if not isinstance(name, str) or not name.strip() or not isinstance(arguments, dict):
            raise ValueError("unreadable tool call")
        calls.append(LlmToolCall(name=name.strip(), arguments=arguments))
    return tuple(calls)


def parse_response(response: httpx.Response, latency_ms: int, with_tools: bool = False) -> ChatResult:
    """Translates an HTTP response from a Chat Completions endpoint into a ChatResult.

    429 is "rate_limited", with retry_after_s from the `retry-after` header when it is a number.
    5xx is "provider_error". Any other 4xx is "bad_request". 200 is "ok" when
    choices[0].message.content holds non-blank text (returned stripped), otherwise
    "invalid_response" (broken JSON, missing or null content, blank text). Tokens come from
    usage.prompt_tokens and usage.completion_tokens, 0 when absent, and are kept for
    "invalid_response" too because the call still used quota. `neurons` comes from usage.neurons,
    None when absent or not a number.

    With `with_tools` (the request offered tools) the content may be null or blank, and 200 is
    "ok" when the message holds at least one tool call or non-blank text. A message with neither,
    or with a tool call whose arguments are not a JSON object, is "invalid_response". An "ok" result
    with no tool call carries `text` and an empty `tool_calls`; with calls, `text` may be "".
    """
    status_code = response.status_code
    retry_after_s = None
    tokens_in = tokens_out = 0
    neurons = None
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
            neurons = parse_neurons(data.get("usage"))
            message = data["choices"][0]["message"]
            tool_calls = parse_tool_calls(message.get("tool_calls")) if with_tools else ()
            text = ((message.get("content") or "") if with_tools else message["content"]).strip()
            if text or tool_calls:
                return ChatResult(
                    outcome=Outcome.OK, text=text, tokens_in=tokens_in, tokens_out=tokens_out,
                    status_code=status_code, retry_after_s=None, latency_ms=latency_ms,
                    tool_calls=tool_calls, neurons=neurons,
                )
            else:
                outcome = Outcome.INVALID_RESPONSE
        except (ValueError, KeyError, TypeError, IndexError, AttributeError):
            outcome = Outcome.INVALID_RESPONSE
    return failure(
        outcome=outcome, latency_ms=latency_ms, status_code=status_code,
        tokens_in=tokens_in, tokens_out=tokens_out, neurons=neurons,
        retry_after_s=retry_after_s,
    )


class ChatClient:
    def __init__(self, http: httpx.AsyncClient):
        self._http = http

    async def complete(
        self, model: ModelConfig, system: str, user: str, max_tokens: int, timeout_s: float
    ) -> ChatResult:
        """One provider call, recorded as a Langfuse generation with its usage and outcome."""
        return await self._traced(model, system, user, None, max_tokens, timeout_s)

    async def complete_with_tools(
        self, model: ModelConfig, system: str, user: str, tools: list[dict], max_tokens: int, timeout_s: float
    ) -> ChatResult:
        """Like `complete`, offering `tools` with `tool_choice` "auto"; the calls land in `ChatResult.tool_calls`.

        The generation records only the tool names (never their schemas or the call arguments).
        """
        return await self._traced(model, system, user, tools, max_tokens, timeout_s)

    async def _traced(
        self, model: ModelConfig, system: str, user: str, tools: list[dict] | None,
        max_tokens: int, timeout_s: float,
    ) -> ChatResult:
        tracer = get_tracer()
        prompt = {**tracer.describe_text("system", system), **tracer.describe_text("user", user)}
        if tools:
            prompt["tools"] = [tool_name(tool) for tool in tools]
        with tracer.generation(
            "llm.call", model=model.model, input=prompt,
            model_parameters={"max_tokens": max_tokens, "temperature": 0},
            metadata={"provider": model.provider},
        ) as generation:
            result = await self._post(model, system, user, tools, max_tokens, timeout_s)
            output = {"outcome": result.outcome, "status_code": result.status_code,
                      **tracer.describe_text("reply", result.text or "")}
            if tools:
                output["tool_calls"] = [call.name for call in result.tool_calls]
            generation.update(
                output=output,
                usage_details={"input": result.tokens_in, "output": result.tokens_out},
                level=None if result.outcome == Outcome.OK else "WARNING",
                status_message=None if result.outcome == Outcome.OK else str(result.outcome),
            )
        return result

    async def _post(
        self, model: ModelConfig, system: str, user: str, tools: list[dict] | None,
        max_tokens: int, timeout_s: float,
    ) -> ChatResult:
        """One POST to `{base_url}/chat/completions` with temperature 0 and `model.extra_body`.

        `tools`, when given, goes into the body with `tool_choice` "auto".
        """
        body = {
            "model": model.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "max_tokens": max_tokens,
            "temperature": 0,
            **model.extra_body,
        }
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"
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
        result = parse_response(response, _elapsed_ms(start), with_tools=bool(tools))
        return replace(result, daily_limit=True) if is_daily_limit(response) else result


def tool_name(tool: dict) -> str:
    """Function name of an OpenAI-style tool definition, "?" when it has none."""
    function = tool.get("function")
    name = function.get("name") if isinstance(function, dict) else None
    return name if isinstance(name, str) else "?"


def _elapsed_ms(start: float) -> int:
    return int((time.perf_counter() - start) * 1000)
