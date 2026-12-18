"""Quota buckets for the LLM gate.

`TokenBucket` limits calls or tokens per minute and refills continuously; an empty bucket
refuses without waiting. `DailyCounter` counts calls, tokens, or neurons per provider day, which starts at
the provider's reset hour in UTC rather than at midnight WIB.
"""

from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta


class TokenBucket:
    """Capacity `capacity`, refilled at `capacity` per `period_s` seconds. Starts full."""

    def __init__(self, capacity: float, period_s: float, now: Callable[[], float]):
        self._capacity = capacity
        self._period_s = period_s
        self._now = now
        self._level = capacity
        self._updated = now()

    def _refill(self) -> None:
        """Adds what has refilled since the last update, up to the capacity."""
        now = self._now()
        past_time = now - self._updated
        self._level = min(self._capacity, self._level + past_time * self._capacity / self._period_s)
        self._updated = now

    def try_take(self, amount: float) -> bool:
        """Takes `amount` and returns True, or returns False and takes nothing when less is left."""
        self._refill()
        if self._level < amount:
            return False
        self._level -= amount
        return True

    def give_back(self, amount: float) -> None:
        """Returns `amount` to the bucket, never above the capacity. A negative amount charges
        more and may leave the bucket in debt.
        """
        self._refill()
        self._level = min(self._capacity, self._level + amount)


class DailyCounter:
    """Units (calls, tokens, or neurons) per provider day, with a limit; can be closed until the next reset."""

    def __init__(self, limit: int, day_start_utc_hour: int, now: Callable[[], datetime]):
        self.limit = limit
        self._day_start_utc_hour = day_start_utc_hour
        self._now = now
        self._used = 0
        self._closed = False
        self._day = self._today()

    def try_take(self, amount: float = 1) -> bool:
        """Counts `amount` units and returns True, or returns False and counts nothing when the
        counter is closed or fewer than `amount` units are left.
        """
        self._roll_over()
        if self._closed or self._used + amount > self.limit:
            return False
        self._used += amount
        return True

    def close_until_reset(self) -> None:
        """Refuses every call until the next provider day."""
        self._roll_over()
        self._closed = True

    def give_back(self, amount: float = 1) -> None:
        """Undoes `amount` units of try_take for a call that was not made; never goes below zero."""
        self.add_used(-amount)

    def add_used(self, amount: float) -> None:
        """Adds `amount` units to today's use; a negative amount lowers it, down to zero at most."""
        self._used = max(0, self._used + amount)

    def day_start(self) -> datetime:
        """The moment the current provider day began."""
        today = self._today()
        return datetime(today.year, today.month, today.day, self._day_start_utc_hour, tzinfo=UTC)

    def _today(self) -> date:
        """The provider day, which changes at the reset hour in UTC."""
        return (self._now().astimezone(UTC) - timedelta(hours=self._day_start_utc_hour)).date()

    def _roll_over(self) -> None:
        """Starts from zero and reopens when the provider day has changed."""
        today = self._today()
        if today != self._day:
            self._day, self._used, self._closed = today, 0, False
