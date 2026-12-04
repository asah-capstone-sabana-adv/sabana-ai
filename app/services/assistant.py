"""Assistant orchestrator (ASST-12): routes, extracts, checks, fetches, and phrases one question.

`answer_question` knows nothing about HTTP; `app/routers/assistant.py` reads headers and calls it.
Expensive objects (router, ranker, FS client, LLM gate, one shared httpx client) are built once
in the application lifespan and passed in as `AssistantDeps`, so tests can replace them.
Business outcomes (rejected, clarify, error) are returned as statuses, not raised.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from app.intent.router import IntentRouter
from app.schemas.assistant import AskRequest, AskResponse
from app.schemas.assistant_internal import LlmGate
from app.services.arguments import ItemMatcher
from app.services.fs_client import FsClient


@dataclass(frozen=True)
class AssistantDeps:
    router: IntentRouter
    matcher: ItemMatcher
    fs: FsClient
    gate: LlmGate | None
    llm_enabled: bool
    deadline_s: float
    now: Callable[[], datetime]


async def answer_question(body: AskRequest, token: str, request_id: str, deps: AssistantDeps) -> AskResponse:
    """One answer within deps.deadline_s; FS errors and timeouts become status "error"."""
    raise NotImplementedError
