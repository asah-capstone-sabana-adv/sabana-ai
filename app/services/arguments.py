"""Argument extraction for the assistant: reads the slots of the function chosen by the router.

One pure extractor per slot (items, dates, order code, order status, customer name);
`extract_args` calls only those relevant to the function. Extraction reports what it can read
and leaves the rest empty; whether the arguments are enough is decided by the argument policy
(`app/services/policy.py`). Item names are matched with any object that has `rank` and
`decide` (the Model B ranker in production, a fake in tests).
"""

from datetime import date
from typing import Literal, Protocol

from app.schemas.assistant import AssistantFunction
from app.schemas.assistant_internal import AssistantArgs, ItemMatch, OrderStatus
from app.schemas.extract import CatalogItem

AMBIGUOUS_MIN = 0.10
MAX_CANDIDATES = 3
CONNECTORS = ("sama", "dan", "dengan", "serta", "plus", ",", "&", "+", "/")


class ItemMatcher(Protocol):
    def rank(self, raw_name: str, catalog: list[dict]) -> list[tuple[str, float]]: ...

    def decide(self, top_score: float) -> Literal["auto", "review", "not_found"]: ...


def extract_args(
    question: str,
    function: AssistantFunction,
    catalog: list[CatalogItem],
    today: date,
    matcher: ItemMatcher,
) -> AssistantArgs:
    """Arguments for `function` read from `question`; slots that cannot be read stay empty."""
    raise NotImplementedError


def extract_items(question: str, catalog: list[dict], matcher: ItemMatcher) -> list[ItemMatch]:
    """Item mentions in order of appearance, split on connectors and, when needed, by greedy longest match."""
    raise NotImplementedError


def extract_dates(question: str, today: date) -> tuple[date | None, date | None]:
    """(date_from, date_to); both None when no date is mentioned or the range cannot be read."""
    raise NotImplementedError


def extract_order_code(question: str) -> str | None:
    """Normalized order code (e.g. "ORD-202612-0007"), or None."""
    raise NotImplementedError


def extract_order_status(question: str) -> OrderStatus | None:
    """Status asked about; None when the question asks for a date ("kapan ...")."""
    raise NotImplementedError


def extract_customer_name(question: str, catalog: list[dict]) -> str | None:
    """Customer name as written, without leading words such as "atas nama" or "pesanan"."""
    raise NotImplementedError
