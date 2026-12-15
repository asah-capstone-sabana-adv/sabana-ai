"""Quota bookkeeping of the LLM gate: rate buckets per model, daily call counters per quota group
and per feature, daily token counters per model, and daily neuron counters per quota group and per
feature, rebuilt from the metering log on start.

Models that share a daily quota name the same group in `models.json`: `rpd_group` for calls and
`npd_group` for neurons (the Cloudflare models share one account allowance of neurons per day).
A model without a `tpd` limit has no daily token budget; a model without an `npd` limit has no
daily neuron budget. Neurons are Cloudflare's billing unit; a model's `neurons_per_m_in` and
`neurons_per_m_out` limits price its tokens.
"""

import json
from collections.abc import Callable
from datetime import datetime
from functools import partial
from math import ceil

from app.llm.buckets import DailyCounter, TokenBucket
from app.llm.client import ChatResult, settled_neurons
from app.llm.config import ModelConfig
from app.llm.metering import MeteringLog
from app.logger import logger

FEATURE_SHARES = {"assistant": 0.4, "extraction": 0.4}  # part of a daily quota that a feature may use
ASSUMED_USED = 0.4  # part of each daily quota treated as spent when there is no metering log
DAY_START_UTC_HOUR = 0
CHARS_PER_TOKEN = 3.5  # rough, and on the generous side for Indonesian


def estimate_prompt_tokens(system: str, user: str, tools: list[dict] | None = None) -> int:
    """Estimated input tokens of a call.

    The serialized `tools` schema is sent with the prompt, so its length counts as prompt text.
    """
    schema = json.dumps(tools, ensure_ascii=False) if tools else ""
    return ceil(len(system + user + schema) / CHARS_PER_TOKEN)


def estimate_tokens(system: str, user: str, max_tokens: int, tools: list[dict] | None = None) -> int:
    """Tokens reserved before a call: the prompt estimate plus the whole reply allowance."""
    return estimate_prompt_tokens(system, user, tools) + max_tokens


def estimate_neurons(model: ModelConfig, prompt_tokens: int, max_tokens: int) -> float:
    """Neurons reserved before a call: the estimated input tokens and the whole reply allowance
    at the model's neuron rates, rounded up. 0 for a model without neuron rates.
    """
    return float(ceil(model.neuron_cost(prompt_tokens, max_tokens)))


def group_of(model: ModelConfig) -> str:
    """The quota group of a model: its `npd_group` or `rpd_group`, else the model itself."""
    return model.limits.get("npd_group") or model.limits.get("rpd_group") or f"{model.provider}:{model.model}"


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


def settle_npd(counter: DailyCounter, estimate: float, model: ModelConfig, result: ChatResult) -> None:
    """Replaces the reserved `estimate` on a daily neuron counter with the neurons the call used.

    The used neurons are `usage.neurons` when the response had it, otherwise the reported tokens
    priced at the model's rates (`settled_neurons`). When neither is available the estimate stays
    reserved and nothing changes, as for `settle_tpd`.
    """
    used = settled_neurons(model, result)
    if used is not None:
        counter.add_used(used - estimate)

def row_neurons(row: dict, model: ModelConfig) -> float:
    """Neurons of one metering row written for `model`: its `neurons` field when it is a number,
    otherwise its tokens priced at the model's rates. Rows from before the field existed, and
    rows of calls that reported no neurons, take the second way. A missing token field counts as 0.
    """
    neurons = row.get("neurons")
    if isinstance(neurons, int | float) and not isinstance(neurons, bool):
        return float(neurons)
    return model.neuron_cost(row.get("tokens_in") or 0, row.get("tokens_out") or 0)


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
        self._npd: dict[tuple[str, str | None], DailyCounter] = {}  # neurons per day, (group, feature or None)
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
            if model.limits.get("npd"):
                for feature, share in ((None, 1.0), *FEATURE_SHARES.items()):
                    key = (group_of(model), feature)
                    if key not in self._npd:
                        limit = int(model.limits["npd"] * share)
                        self._npd[key] = DailyCounter(limit, DAY_START_UTC_HOUR, now)
        self._restore(models, metering)

    def try_take(self, model: ModelConfig, feature: str, tokens: int, neurons: float = 0.0) -> bool:
        """Reserves one call, `tokens` and `neurons` for `model`, or reserves nothing and returns False.

        The tokens are reserved on the per-minute bucket and on the daily token counter. The
        neurons (`estimate_neurons`) are reserved on the group's daily neuron counters, the
        whole-group one and the one of `feature`.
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
            if counter := self._npd.get(key):
                claims.append((partial(counter.try_take, neurons), partial(counter.give_back, neurons)))
        taken = []
        for take, undo in claims:
            if not take():
                for give_back in taken:
                    give_back()
                return False
            taken.append(undo)
        return True

    def settle(
        self, model: ModelConfig, feature: str, estimate: int, result: ChatResult, neurons_estimate: float = 0.0
    ) -> None:
        """Replaces the token and neuron estimates with the provider's usage; keeps each when there is none."""
        used = result.tokens_in + result.tokens_out
        if used and (bucket := self._tpm.get(model.model)):
            bucket.give_back(estimate - used)
        if counter := self._tpd.get(model.model):
            settle_tpd(counter, estimate, result)
        group = group_of(model)
        for key in ((group, None), (group, feature)):
            if counter := self._npd.get(key):
                settle_npd(counter, neurons_estimate, model, result)

    def close_day(self, model: ModelConfig) -> None:
        """Stops calls to the model's quota group and its token budget until the provider's next day."""
        if counter := self._daily.get((group_of(model), None)):
            counter.close_until_reset()
        if counter := self._npd.get((group_of(model), None)):
            counter.close_until_reset()
        if counter := self._tpd.get(model.model):
            counter.close_until_reset()

    def _restore(self, models: list[ModelConfig], metering: MeteringLog) -> None:
        """Counts today's calls, tokens, and neurons from the metering log, so a restart does not hand
        quota back. Without a readable log, 40% of each daily quota is treated as spent.
        """
        if not self._daily and not self._tpd and not self._npd:
            return
        groups = {(model.provider, model.model): group_of(model) for model in models}
        by_key = {(model.provider, model.model): model for model in models}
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
        for (group, feature), counter in self._npd.items():
            rows = self._read_today(metering, counter)
            if rows is None:
                counter.add_used(int(counter.limit * ASSUMED_USED))
                continue
            counter.add_used(sum(
                row_neurons(row, by_key[key])
                for row in rows
                if (key := (row.get("provider"), row.get("model"))) in by_key
                and groups[key] == group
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
