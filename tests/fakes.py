"""Test doubles shared by several test modules."""

import asyncio

from app.request_context import request_id_var
from app.schemas.assistant_internal import LlmReply, LlmToolCall, LlmToolReply

FAKE_MODEL = "fake/model-1"


def text_reply(text: str, tokens_in: int = 100, tokens_out: int = 50) -> LlmReply:
    return LlmReply(text=text, model=FAKE_MODEL, tokens_in=tokens_in, tokens_out=tokens_out)


def tool_reply(
    *calls: tuple[str, dict], text: str = "", tokens_in: int = 100, tokens_out: int = 50
) -> LlmToolReply:
    """A tool reply from `(name, arguments)` pairs; no pair means the model chose no tool."""
    return LlmToolReply(
        text=text, model=FAKE_MODEL, tokens_in=tokens_in, tokens_out=tokens_out,
        tool_calls=[LlmToolCall(name=name, arguments=arguments) for name, arguments in calls],
    )


class FakeGate:
    """LlmGate double: answers from a script and records every call.

    `script` holds one entry per call, used in order, across `generate` and `generate_with_tools`.
    An entry is a reply object, None (the call fails), or an exception (raised). Once the script is
    used up every further call returns None. A plain `LlmReply` given to `generate_with_tools` is
    returned as a tool reply with no tool call.

    Each entry of `calls` has: method ("generate" or "generate_with_tools"), feature, system, user,
    tools (None for `generate`), max_tokens, timeout_s, request_id.
    """

    def __init__(self, *script: LlmReply | LlmToolReply | Exception | None, delay_s: float = 0.0):
        self.script = list(script)
        self.delay_s = delay_s
        self.calls: list[dict] = []

    async def generate(self, feature, system, user, max_tokens, timeout_s):
        return await self._answer("generate", feature, system, user, None, max_tokens, timeout_s)

    async def generate_with_tools(self, feature, system, user, tools, max_tokens, timeout_s):
        reply = await self._answer("generate_with_tools", feature, system, user, tools, max_tokens, timeout_s)
        if isinstance(reply, LlmReply) and not isinstance(reply, LlmToolReply):
            return LlmToolReply(**reply.model_dump())
        return reply

    async def _answer(self, method, feature, system, user, tools, max_tokens, timeout_s):
        self.calls.append({
            "method": method, "feature": feature, "system": system, "user": user, "tools": tools,
            "max_tokens": max_tokens, "timeout_s": timeout_s, "request_id": request_id_var.get(),
        })
        if self.delay_s:
            await asyncio.sleep(self.delay_s)
        entry = self.script.pop(0) if self.script else None
        if isinstance(entry, Exception):
            raise entry
        return entry
