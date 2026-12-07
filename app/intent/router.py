"""Loader and runtime use of the locked intent router (ASST-05b).

Mirrors `app/matching/ranker.py`: the artifact and its configuration are read once from
`app/model/`, checked against each other, and cached per process. `route` turns model
probabilities into a decision with the routing policy in `app.intent.policy.decide`.
"""

import hashlib
import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import joblib
import numpy as np
import sklearn

from app import config
from app.intent.features import INTENTS, OFF_SCOPE, ORDER_CODE, WRITE
from app.intent.policy import decide
from app.logger import logger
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
        raw = self.model.predict_proba([question])[0]
        proba = np.zeros(len(INTENTS))
        proba[[INTENTS.index(c) for c in self.model.classes_]] = raw

        top_intents = sorted(
                    ((name, float(p)) for name, p in zip (INTENTS, proba) if name!="tidak_dikenal"),
                    key=lambda pair: pair[1], reverse=True
                    )[:2]
        kind, intent = decide(question, proba, self.t_clarify)

        by_rule =bool(WRITE.search(question) or OFF_SCOPE.search(question) or ORDER_CODE.search(question))
        confidence = None if by_rule else float(proba.max())

        return RouteResult(
            decision=kind,
            intent=AssistantFunction(intent) if intent else None,
            confidence=confidence,
            top_intents=top_intents,
        )


def load_router(model_dir: Path) -> IntentRouter:
    """Reads router.joblib and router_config.json, checks the artifact hash and sklearn version.

    Raises FileNotFoundError when a file is missing and ValueError when the artifact does not
    match the hash in the configuration. A different sklearn version only logs a warning.
    """
    settings = json.loads((model_dir / "router_config.json").read_text(encoding="utf-8"))
    artifact = model_dir / settings["artifact"]
    digest = hashlib.sha256(artifact.read_bytes()).hexdigest()
    if digest != settings["artifact_sha256"]:
        raise ValueError(f"{artifact.name} does not match artifact_sha256 in router_config.json")
    if sklearn.__version__ != settings["sklearn_version"]:
        logger.warning(
            f"Router trained with scikit-learn {settings['sklearn_version']}, running {sklearn.__version__}"
        )
    return IntentRouter(
        model=joblib.load(artifact),
        t_clarify=settings["t_clarify"],
        version=f"{settings['variant_name'].split()[0]}-{settings['train_rows']}-{digest[:8]}",
    )


@lru_cache
def get_router() -> IntentRouter:
    """Router loaded once per process."""
    return load_router(config.get_settings().model_dir)


def router_loaded() -> bool:
    """True when the router has been loaded successfully."""
    return get_router.cache_info().currsize > 0
