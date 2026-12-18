"""Chain from an order to the stock of its items (rantai pesanan -> stok alat, decisions R1-R3).

The question "pesanan Rudi alatnya ready semua ga?" first finds the order, then checks whether its items are
available for the rental dates. Pure functions here; fetching and wording live in the assistant.

What "ready" means depends on the order status (R3), consistent with the stock rule agreed with
FS (ready = stock on hand minus units in DIAMBIL and DISIAPKAN orders; DIAJUKAN not counted):
- DIAJUKAN: its units are not counted yet, so the stock over pickup_date..return_date is compared
  with the quantity of each item;
- DISIAPKAN: its units are already set aside; checking stock would count them twice;
- DIAMBIL, DIKEMBALIKAN, BATAL: the question no longer applies; the status answers it.
"""

from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from app.intent.features import READINESS_CUE
from app.schemas.assistant_internal import (
    OrderResult,
    OrderSearchResult,
    OrderStatus,
    StockOnDate,
)
from app.services.fs_client import FsClient
from app.services.multi_request import STOCK_CUE

MAX_ORDERS_SHOWN = 2
MAX_NAME_RETRIES = 2
ACTIVE = frozenset({OrderStatus.DIAJUKAN, OrderStatus.DISIAPKAN, OrderStatus.DIAMBIL})

class ReadinessKind(StrEnum):
    CHECK = "check"        # DIAJUKAN: compare stock with the quantities
    PREPARED = "prepared"  # DISIAPKAN: already set aside
    TAKEN = "taken"        # DIAMBIL: already with the customer
    CLOSED = "closed"      # DIKEMBALIKAN or BATAL


@dataclass(frozen=True)
class ItemReadiness:
    """One item of the order: units needed, units available over the rental dates, and whether
    that is enough. `available` is None when the stock of the item could not be read. `item_id` is
    None for an order line without one; it is kept so a short item can be looked up in the catalog."""

    item_name: str
    needed: int
    available: int | None
    item_id: str | None = None

    @property
    def enough(self) -> bool:
        return self.available is not None and self.available >= self.needed


@dataclass(frozen=True)
class OrderPick:
    """The order whose readiness is answered, and the other active orders with the same name that
    are only mentioned (at most MAX_ORDERS_SHOWN - 1)."""

    main: OrderResult | None
    others: list[OrderResult]

def wants_readiness(question: str) -> bool:
    """True when an order question asks whether its item are ready"""
    return bool(READINESS_CUE.search(question) or STOCK_CUE.search(question))

def readiness_kind(order: OrderResult) -> ReadinessKind:
    """What "ready" means for `order`, from its status (R3)."""
    kind = {
            OrderStatus.DIAJUKAN: ReadinessKind.CHECK,
            OrderStatus.DISIAPKAN: ReadinessKind.PREPARED,
            OrderStatus.DIAMBIL: ReadinessKind.TAKEN,
            OrderStatus.DIKEMBALIKAN: ReadinessKind.CLOSED,
        }
    return kind.get(order.status, ReadinessKind.CLOSED)


def order_readiness(order: OrderResult, stocks: dict[str, StockOnDate]) -> list[ItemReadiness]:
    """Readiness of each item of a DIAJUKAN `order` over its rental dates.

    `stocks` maps item_id to the availability over pickup_date..return_date. Lines of the same
    item_id are added up first (an order can list one item twice). A line without item_id, or
    whose item is missing from `stocks`, gets available=None. Items keep the order of their first
    line in the order.
    """
    # sum first the row with the same item_id, because an order can list one item twice
    needed: dict[str, int] = {}
    for line in order.lines:
        if line.item_id is not None:
            needed[line.item_id] = needed.get(line.item_id, 0) + line.quantity
    
    # then check the availability of each item
    readiness: list[ItemReadiness] = []
    seen: set[str] = set() # to list item id that is already added to readiness
    for line in order.lines:
        if line.item_id is None:
            readiness.append(ItemReadiness(item_name=line.item_name,
                                       needed=line.quantity,
                                       available=None))
            continue
        if line.item_id in seen:
            continue
        seen.add(line.item_id)
        available = stocks[line.item_id].available if line.item_id in stocks else None
        readiness.append(ItemReadiness(item_name=line.item_name,
                                       needed=needed[line.item_id],
                                       available=available,
                                       item_id=line.item_id))
    return readiness

def pick_orders(result: OrderSearchResult) -> OrderPick:
    """The order to answer (R2): the first active order in the result (already sorted by urgency),
    plus the next active orders, cut so that at most MAX_ORDERS_SHOWN orders are shown in total.
    No active order gives OrderPick(main=None, others=[])."""
    active = [o for o in result.orders if o.status in ACTIVE]
    if not active:
        return OrderPick(main=None, others=[])
    main_order = active[0]
    other_orders = active[1:MAX_ORDERS_SHOWN]
    return OrderPick(main=main_order, others=other_orders)


async def search_with_shorter_name(
    fs: FsClient, token: str, today: date, *, status: OrderStatus | None, customer_name: str
) -> tuple[OrderSearchResult, str]:
    """Orders by customer name, and the name that found them.

    When nothing matches and no status is given, the last word is dropped and the search is
    repeated, at most MAX_NAME_RETRIES times. With a status an empty result is kept: it usually
    means there is no such order, not that the name was misread. When nothing is found at all,
    the asked name is returned.
    """
    result = await fs.search_orders(token, today, status=status, customer_name=customer_name)
    if status is not None:
        return result, customer_name
    words = customer_name.split()
    for _ in range(MAX_NAME_RETRIES):
        if result.orders or len(words) == 1:
            break
        words.pop()
        result = await fs.search_orders(token, today, customer_name=" ".join(words))
    if not result.orders:
        return result, customer_name
    return result, " ".join(words)
