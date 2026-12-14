"""Metering log: one JSON line per provider call, without prompt text, reply text, or keys.

Fields: ts, request_id, feature, provider, model, outcome, status_code, latency_ms,
tokens_in, tokens_out, neurons (null for a provider that has no neuron rates or reported no usage;
lines written before the field existed lack it). The gate rebuilds daily quota counters from this file on start.
"""

import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from app.llm.client import ChatResult, settled_neurons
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
        """Appends one JSON line for this call and creates the folder when missing.

        Keys: ts (self._now() in ISO 8601), request_id, feature, provider, model, outcome,
        status_code, latency_ms, tokens_in, tokens_out, neurons (`settled_neurons`).
        """
        dict = {
            "ts": self._now().isoformat(),
            "request_id": request_id,
            "feature": feature,
            "provider": model.provider,
            "model": model.model,
            "outcome": result.outcome.value,
            "status_code": result.status_code,
            "latency_ms": result.latency_ms,
            "tokens_in": result.tokens_in,
            "tokens_out": result.tokens_out,
            "neurons": settled_neurons(model, result),
        }
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self._path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(dict, ensure_ascii=False) + "\n")

    def exists(self) -> bool:
        return self._path.exists()

    def read_since(self, since: datetime) -> list[dict]:
        """Lines written at or after `since`; empty when the file does not exist.

        Lines that are not valid JSON or lack a readable `ts` are skipped.
        """
        if not self._path.exists():
            return []
        rows = []
        for line in self._path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
                if datetime.fromisoformat(row["ts"]) >= since:
                    rows.append(row)
            except (ValueError, KeyError, TypeError):
                continue
        return rows
