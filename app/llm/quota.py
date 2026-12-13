"""Quota bookkeeping of the LLM gate: rate buckets per model, daily call counters per quota group
and per feature, and daily token counters per model, rebuilt from the metering log on start.

Models that share a daily quota (the Cloudflare models share one account allowance) name the
same `rpd_group` in `models.json`. A model without a `tpd` limit has no daily token budget.
"""

import json
from collections.abc import Callable
from datetime import datetime
from functools import partial
from math import ceil

from app.llm.buckets import DailyCounter, TokenBucket
from app.llm.client import ChatResult
from app.llm.config import ModelConfig
from app.llm.metering import MeteringLog
from app.logger import logger

FEATURE_SHARES = {"assistant": 0.4, "extraction": 0.4}  # part of a daily quota that a feature may use
ASSUMED_USED = 0.4  # part of each daily quota treated as spent when there is no metering log
DAY_START_UTC_HOUR = 0
CHARS_PER_TOKEN = 3.5  # rough, and on the generous side for Indonesian


def estimate_tokens(system: str, user: str, max_tokens: int, tools: list[dict] | None = None) -> int:
    """Tokens reserved before a call: the prompt estimate plus the whole reply allowance.

    The serialized `tools` schema is sent with the prompt, so its length counts as prompt text.
    """
    schema = json.dumps(tools, ensure_ascii=False) if tools else ""
    return ceil(len(system + user + schema) / CHARS_PER_TOKEN) + max_tokens


def group_of(model: ModelConfig) -> str:
    return model.limits.get("rpd_group") or f"{model.provider}:{model.model}"


def tpd_claim(counter: DailyCounter, tokens: int) -> tuple[Callable[[], bool], Callable[[], None]]:
    """The (take, undo) pair that reserves `tokens` on a model's daily token counter.

    `take()` reserves `tokens` and returns True, or reserves nothing and returns False when
    fewer are left. `undo()` returns that reservation. `tokens` is the same estimate that the
    per-minute token bucket is charged (`estimate_tokens`). The pair has the same shape as the
    other claims built in `Quota.try_take`.
    """
    return (partial(counter.try_take, tokens), partial(counter.give_back, tokens))


def settle_tpd(counter: DailyCounter, estimate: int, result: ChatResult) -> None:
    """Replaces the reserved `estimate` on the daily token counter with the provider's usage.

    When `result.tokens_in + result.tokens_out` is nonzero the counter is adjusted by
    `used - estimate` (up when the call used more than reserved, down when it used less).
    When the provider reported no usage the estimate stays reserved and nothing changes.
    """
    used = result.tokens_in + result.tokens_out
    if used:
        counter.add_used(used - estimate)



def tokens_used(rows: list[dict], model: ModelConfig) -> int:
    """Total `tokens_in + tokens_out` of the metering rows written for `model`.

    A row belongs to the model when its `provider` and `model` fields equal the model's; rows
    of other models are ignored. A missing or null token field counts as 0. `rows` are the log
    lines since the start of the provider day (`MeteringLog.read_since`).
    """
    return sum(
        (row.get("tokens_in") or 0) + (row.get("tokens_out") or 0)
        for row in rows
        if row.get("provider") == model.provider and row.get("model") == model.model
    )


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
        self._tpd: dict[str, DailyCounter] = {}  # tokens per day, by model
        for model in models:
            if model.limits.get("rpm"):
                self._rpm[model.model] = TokenBucket(model.limits["rpm"], 60, clock)
            if model.limits.get("tpm"):
                self._tpm[model.model] = TokenBucket(model.limits["tpm"], 60, clock)
            if model.limits.get("tpd"):
                self._tpd[model.model] = DailyCounter(model.limits["tpd"], DAY_START_UTC_HOUR, now)
            if model.limits.get("rpd"):
                for feature, share in ((None, 1.0), *FEATURE_SHARES.items()):
                    key = (group_of(model), feature)
                    if key not in self._daily:
                        limit = int(model.limits["rpd"] * share)
                        self._daily[key] = DailyCounter(limit, DAY_START_UTC_HOUR, now)
        self._restore(models, metering)

    def try_take(self, model: ModelConfig, feature: str, tokens: int) -> bool:
        """Reserves one call and `tokens` for `model`, or reserves nothing and returns False.

        The tokens are reserved on the per-minute bucket and on the daily token counter.
        """
        claims = []
        if bucket := self._rpm.get(model.model):
            claims.append((partial(bucket.try_take, 1), partial(bucket.give_back, 1)))
        if bucket := self._tpm.get(model.model):
            claims.append((partial(bucket.try_take, tokens), partial(bucket.give_back, tokens)))
        if counter := self._tpd.get(model.model):
            claims.append(tpd_claim(counter, tokens))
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
        if counter := self._tpd.get(model.model):
            settle_tpd(counter, estimate, result)

    def close_day(self, model: ModelConfig) -> None:
        """Stops calls to the model's quota group and its token budget until the provider's next day."""
        if counter := self._daily.get((group_of(model), None)):
            counter.close_until_reset()
        if counter := self._tpd.get(model.model):
            counter.close_until_reset()

    def _restore(self, models: list[ModelConfig], metering: MeteringLog) -> None:
        """Counts today's calls and tokens from the metering log, so a restart does not hand
        quota back. Without a readable log, 40% of each daily quota is treated as spent.
        """
        if not self._daily and not self._tpd:
            return
        groups = {(model.provider, model.model): group_of(model) for model in models}
        for (group, feature), counter in self._daily.items():
            rows = self._read_today(metering, counter)
            if rows is None:
                counter.add_used(int(counter.limit * ASSUMED_USED))
                continue
            counter.add_used(sum(
                1 for row in rows
                if groups.get((row.get("provider"), row.get("model"))) == group
                and feature in (None, row.get("feature"))
            ))
        for model in models:
            if counter := self._tpd.get(model.model):
                rows = self._read_today(metering, counter)
                if rows is None:
                    counter.add_used(int(counter.limit * ASSUMED_USED))
                else:
                    counter.add_used(tokens_used(rows, model))

    @staticmethod
    def _read_today(metering: MeteringLog, counter: DailyCounter) -> list[dict] | None:
        """The metering rows since the counter's day began, or None when there is no readable log."""
        if not metering.exists():
            return None
        try:
            return metering.read_since(counter.day_start())
        except OSError as error:
            logger.warning(f"Metering log unreadable: {type(error).__name__}")
            return None
