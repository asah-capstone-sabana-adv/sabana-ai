"""Retry rule of the LLM gate: whether one more attempt against the same model is worth it."""

from app.llm.client import ChatResult, Outcome

RETRYABLE = frozenset({Outcome.RATE_LIMITED, Outcome.PROVIDER_ERROR, Outcome.TIMEOUT})
DEFAULT_WAIT_S = 0.5
MIN_CALL_S = 1.5  # time a second call needs to be worth starting


def retry_wait(result: ChatResult, remaining_s: float) -> float | None:
    """Seconds to wait before one retry of the same model, or None when it should not be retried.

    Only rate limits, provider errors, and timeouts are retried. The wait is `retry_after_s`
    when the provider sent it, otherwise DEFAULT_WAIT_S. A retry needs at least the wait plus
    MIN_CALL_S of remaining time.
    """
    if result.outcome not in RETRYABLE:
        return None
    wait_s = result.retry_after_s if result.retry_after_s is not None else DEFAULT_WAIT_S
    if remaining_s < wait_s + MIN_CALL_S:
        return None  # no time left for another call
    return wait_s
