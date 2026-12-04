"""Argument policy for the assistant: validates and normalizes the arguments extracted for the
function chosen by the router. Routing rules (write guard, off-scope guard, order-code rule,
confidence threshold) live in `app/intent/policy.py`.

`check_arguments` is a pure function: it calls neither the FS backend nor the LLM. Rules run
in order per function; the first rule that does not pass decides the result. A rule that only
normalizes (trimming items to five, filling today's date) passes the updated arguments on.
"""

from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum

from app.schemas.assistant import AssistantFunction, Option
from app.schemas.assistant_internal import AssistantArgs

MAX_ITEM_IDS = 5
MAX_RANGE_DAYS = 31
ORDER_CODE_PATTERN = r"^ORD-\d{6}-\d{1,4}$"


class PolicyOutcome(StrEnum):
    PROCEED = "proceed"
    CLARIFY = "clarify"
    REJECT = "reject"


class PolicyReason(StrEnum):
    OK = "ok"
    NO_ITEMS = "no_items"
    ITEM_NOT_FOUND = "item_not_found"
    ITEM_UNCLEAR = "item_unclear"
    NO_ORDER_KEY = "no_order_key"
    BAD_ORDER_CODE = "bad_order_code"
    DATE_RANGE_TOO_WIDE = "date_range_too_wide"
    DATE_RANGE_MULTI_DAY = "date_range_multi_day"
    UNKNOWN_FUNCTION = "unknown_function"


@dataclass(frozen=True)
class PolicyResult:
    outcome: PolicyOutcome
    reason: PolicyReason
    args: AssistantArgs
    unchecked_items: list[str] = field(default_factory=list)
    options: list[Option] = field(default_factory=list)


def check_arguments(function: AssistantFunction, args: AssistantArgs, today: date) -> PolicyResult:
    """Validates and normalizes `args` for `function`; never mutates the caller's `args`."""
    raise NotImplementedError


def normalize_order_code(raw: str) -> str:
    """Upper-cases and joins spaced codes: "ord 202612 7" -> "ORD-202612-7"."""
    raise NotImplementedError
