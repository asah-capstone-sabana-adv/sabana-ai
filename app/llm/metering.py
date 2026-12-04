"""Metering log: one JSON line per provider call, without prompt text, reply text, or keys.

Fields: ts, request_id, feature, provider, model, outcome, status_code, latency_ms,
tokens_in, tokens_out. The gate rebuilds daily quota counters from this file on start.
"""

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from app.llm.client import ChatResult
from app.llm.config import ModelConfig


def utcnow() -> datetime:
    return datetime.now(UTC)


class MeteringLog:
    def __init__(self, path: Path, now: Callable[[], datetime] = utcnow):
        self._path = path
        self._now = now

    def record(
        self, *, request_id: str | None, feature: str, model: ModelConfig, result: ChatResult
    ) -> None:
        """Appends one line for this call."""
        raise NotImplementedError

    def read_since(self, since: datetime) -> list[dict]:
        """Lines written at or after `since`; empty when the file does not exist."""
        raise NotImplementedError
