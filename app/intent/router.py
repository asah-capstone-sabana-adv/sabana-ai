"""Loader and runtime use of the locked intent router (ASST-05b).

Mirrors `app/matching/ranker.py`: the artifact and its configuration are read once from
`app/model/`, checked against each other, and cached per process. `route` turns model
probabilities into a decision with the routing policy in `app.intent.policy.decide`.
"""

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from app.schemas.assistant import AssistantFunction


@dataclass(frozen=True)
class RouteResult:
    decision: Literal["dijawab", "clarify", "ditolak"]
    intent: AssistantFunction | None
    confidence: float | None
    top_intents: list[tuple[str, float]]


@dataclass(frozen=True)
class IntentRouter:
    model: Any
    t_clarify: float
    version: str

    def route(self, question: str) -> RouteResult:
        """Model probabilities, then the routing policy; confidence is None when a rule decided."""
        raise NotImplementedError


def load_router(model_dir: Path) -> IntentRouter:
    """Reads router.joblib and router_config.json, checks the artifact hash and sklearn version."""
    raise NotImplementedError


@lru_cache
def get_router() -> IntentRouter:
    """Router loaded once per process."""
    raise NotImplementedError


def router_loaded() -> bool:
    """True when the router has been loaded successfully."""
    return get_router.cache_info().currsize > 0
