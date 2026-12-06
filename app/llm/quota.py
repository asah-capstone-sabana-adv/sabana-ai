"""Quota bookkeeping of the LLM gate: rate buckets per model and daily counters per quota group
and per feature, rebuilt from the metering log on start.

Models that share a daily quota (the Cloudflare models share one account allowance) name the
same `rpd_group` in `models.json`.
"""

from collections.abc import Callable
from datetime import datetime
from functools import partial
from math import ceil

from app.llm.buckets import DailyCounter, TokenBucket
from app.llm.client import ChatResult
from app.llm.config import ModelConfig
from app.llm.metering import MeteringLog
from app.logger import logger

FEATURE_SHARES = {"assistant": 0.4}  # part of a daily quota that a feature may use
ASSUMED_USED = 0.4  # part of each daily quota treated as spent when there is no metering log
DAY_START_UTC_HOUR = 0
CHARS_PER_TOKEN = 3.5  # rough, and on the generous side for Indonesian


def estimate_tokens(system: str, user: str, max_tokens: int) -> int:
    """Tokens reserved before a call: the prompt estimate plus the whole reply allowance."""
    return ceil(len(system + user) / CHARS_PER_TOKEN) + max_tokens


def group_of(model: ModelConfig) -> str:
    return model.limits.get("rpd_group") or f"{model.provider}:{model.model}"


class Quota:
    def __init__(
        self,
        models: list[ModelConfig],
        metering: MeteringLog,
        now: Callable[[], datetime],
        clock: Callable[[], float],
    ):
        self._rpm: dict[str, TokenBucket] = {}
        self._tpm: dict[str, TokenBucket] = {}
        self._daily: dict[tuple[str, str | None], DailyCounter] = {}  # (group, feature or None)
        for model in models:
            if model.limits.get("rpm"):
                self._rpm[model.model] = TokenBucket(model.limits["rpm"], 60, clock)
            if model.limits.get("tpm"):
                self._tpm[model.model] = TokenBucket(model.limits["tpm"], 60, clock)
            if model.limits.get("rpd"):
                for feature, share in ((None, 1.0), *FEATURE_SHARES.items()):
                    key = (group_of(model), feature)
                    if key not in self._daily:
                        limit = int(model.limits["rpd"] * share)
                        self._daily[key] = DailyCounter(limit, DAY_START_UTC_HOUR, now)
        self._restore(models, metering)

    def try_take(self, model: ModelConfig, feature: str, tokens: int) -> bool:
        """Reserves one call and `tokens` for `model`, or reserves nothing and returns False."""
        claims = []
        if bucket := self._rpm.get(model.model):
            claims.append((partial(bucket.try_take, 1), partial(bucket.give_back, 1)))
        if bucket := self._tpm.get(model.model):
            claims.append((partial(bucket.try_take, tokens), partial(bucket.give_back, tokens)))
        group = group_of(model)
        for key in ((group, None), (group, feature)):
            if counter := self._daily.get(key):
                claims.append((counter.try_take, counter.give_back))
        taken = []
        for take, undo in claims:
            if not take():
                for give_back in taken:
                    give_back()
                return False
            taken.append(undo)
        return True

    def settle(self, model: ModelConfig, estimate: int, result: ChatResult) -> None:
        """Replaces the token estimate with the provider's usage; keeps it when there is none."""
        used = result.tokens_in + result.tokens_out
        if used and (bucket := self._tpm.get(model.model)):
            bucket.give_back(estimate - used)

    def close_day(self, model: ModelConfig) -> None:
        """Stops calls to the model's quota group until the provider's next day."""
        if counter := self._daily.get((group_of(model), None)):
            counter.close_until_reset()

    def _restore(self, models: list[ModelConfig], metering: MeteringLog) -> None:
        """Counts today's calls from the metering log, so a restart does not hand quota back."""
        if not self._daily:
            return
        groups = {(model.provider, model.model): group_of(model) for model in models}
        had_log = metering.exists()
        for (group, feature), counter in self._daily.items():
            rows = None
            if had_log:
                try:
                    rows = metering.read_since(counter.day_start())
                except OSError as error:
                    logger.warning(f"Metering log unreadable: {type(error).__name__}")
            if rows is None:
                counter.add_used(int(counter.limit * ASSUMED_USED))
                continue
            counter.add_used(sum(
                1 for row in rows
                if groups.get((row.get("provider"), row.get("model"))) == group
                and feature in (None, row.get("feature"))
            ))
