"""Quota buckets for the LLM gate (ASST-10b).

`TokenBucket` limits calls or tokens per minute and refills continuously; an empty bucket
refuses without waiting. `DailyCounter` counts calls per provider day, which starts at the
provider's reset hour in UTC rather than at midnight WIB.
"""

from collections.abc import Callable
from datetime import datetime


class TokenBucket:
    """Capacity `capacity`, refilled at `capacity` per `period_s` seconds."""

    def __init__(self, capacity: float, period_s: float, now: Callable[[], float]):
        self._capacity = capacity
        self._period_s = period_s
        self._now = now

    def try_take(self, amount: float) -> bool:
        raise NotImplementedError

    def give_back(self, amount: float) -> None:
        raise NotImplementedError


class DailyCounter:
    """Calls per provider day, with a limit; can be closed until the next reset."""

    def __init__(self, limit: int, day_start_utc_hour: int, now: Callable[[], datetime]):
        self._limit = limit
        self._day_start_utc_hour = day_start_utc_hour
        self._now = now

    def try_take(self) -> bool:
        raise NotImplementedError

    def close_until_reset(self) -> None:
        raise NotImplementedError
