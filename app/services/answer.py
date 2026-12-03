"""Template answers for the assistant (ASST-09).

Turns the filtered results from `fs_client` (shapes in `app/schemas/assistant_internal.py`)
into the `answer` sentence(s) and the `DataCard` of `AskResponse`. No backend or LLM calls.

Rules (design `docs/assistant/agentic_ai_brainstorm.md`, sections 8.2-8.5):
- `cari_stok` and `info_alat`: one sentence per item, at most `MAX_ITEMS` items. When more items
  were asked, the first five are answered and one extra sentence names the unchecked ones.
  An ambiguous mention shows every candidate (at most 3) as rows.
- `rekap_harian` and `cari_pesanan`: two or three sentences with the totals; rows sorted by
  urgency (late first, then nearest pickup).
- Cards hold at most `MAX_ROWS` rows; `total_rows` counts before truncation, `truncated` is set
  when rows were cut. Totals are computed here, never by an LLM.
- Customer names arrive already shortened (`OrderResult.customer_short`).
"""

from datetime import date, datetime

from app.schemas.assistant import DataCard, Option
from app.schemas.assistant_internal import (
    ItemMatch,
    OrderSearchResult,
    RecapResult,
    StockResult,
)
from app.schemas.extract import CatalogItem

MAX_ITEMS = 5
MAX_ROWS = 5


def answer_stock(
    mentions: list[ItemMatch], stocks: dict[str, StockResult], as_of: datetime
) -> tuple[str, DataCard]:
    """Answer and card for `cari_stok`; `stocks` maps item_id to its stock."""
    raise NotImplementedError


def answer_item_info(
    mentions: list[ItemMatch], catalog: dict[str, CatalogItem], as_of: datetime
) -> tuple[str, DataCard]:
    """Answer and card for `info_alat` (price per day, 3-day price, capacity, category)."""
    raise NotImplementedError


def answer_recap(recap: RecapResult, as_of: datetime) -> tuple[str, DataCard]:
    """Answer and card for `rekap_harian`."""
    raise NotImplementedError


def answer_orders(result: OrderSearchResult, as_of: datetime) -> tuple[str, DataCard]:
    """Answer and card for `cari_pesanan`, including collateral status; an empty result is a valid answer."""
    raise NotImplementedError


def answer_clarify(options: list[Option]) -> str:
    """One sentence asking the employee to pick one of `options`."""
    raise NotImplementedError


def answer_rejected() -> str:
    """One sentence for questions outside the assistant's functions."""
    raise NotImplementedError


def answer_error() -> str:
    """One sentence for when backend data could not be read."""
    raise NotImplementedError


def format_rupiah(amount: int) -> str:
    """Rupiah with thousand dots, e.g. 50000 -> "Rp50.000"."""
    raise NotImplementedError


def format_date(day: date) -> str:
    """Short Indonesian date, e.g. 2026-12-05 -> "5 Des"."""
    raise NotImplementedError
