"""Read-only client for the FS backend: the anti-corruption layer between FS JSON and the
assistant's internal shapes (`app/schemas/assistant_internal.py`).

Responsibilities:
- call existing FS read routes with the per-question assistant token (3 s timeout per call);
- keep only whitelisted fields, right after parsing (pydantic models with extra="ignore");
- translate to internal shapes: compute `ready`, shorten customer names, compute `days_late`.

The token is an argument of every call and is never stored, logged, or sent elsewhere.
Request query strings are not logged either, because `q` may hold a customer name.
Errors raise `FsError`; a valid empty result (no order found) is not an error.
"""

from datetime import date
from enum import StrEnum

import httpx
from pydantic import BaseModel, ConfigDict

from app.schemas.assistant_internal import (
    CollateralStatus,
    CollateralType,
    OrderResult,
    OrderSearchResult,
    OrderStatus,
    RecapResult,
    StockResult,
)

TIMEOUT_S = 3.0
PAGE_LIMIT = 100
MAX_PAGES = 5
MAX_ITEMS = 5
SHOWN_ORDERS = 5


class FsErrorKind(StrEnum):
    AUTH = "auth"
    INVALID = "invalid"
    UNAVAILABLE = "unavailable"
    INCOMPLETE = "incomplete"


class FsError(Exception):
    def __init__(self, kind: FsErrorKind, status_code: int | None = None):
        super().__init__(kind.value)
        self.kind = kind
        self.status_code = status_code


# Whitelist models: fields not declared here are dropped while parsing.
class _FsModel(BaseModel):
    model_config = ConfigDict(extra="ignore")


class _FsItem(_FsModel):
    item_id: str
    name: str
    total_stok: int
    stok_tersedia: int
    stok_kotor: int = 0
    stok_dicuci: int = 0
    stok_rusak: int = 0
    stok_diperbaiki: int = 0


class _FsOrderLine(_FsModel):
    item_id: str
    item_name: str
    quantity: int


class _FsCollateral(_FsModel):
    type: CollateralType
    status: CollateralStatus


class _FsOrder(_FsModel):
    id: str
    status: OrderStatus
    customer_name: str
    pickup_date: date
    return_date: date
    items: list[_FsOrderLine] = []
    collateral: _FsCollateral | None = None


def compute_ready(stok_tersedia: int, disewa: int, disiapkan: int) -> int:
    """Units that can be rented now; agreed with FS on 2026-12-04."""
    raise NotImplementedError


def shorten_name(full_name: str) -> str:
    """First word plus the initial of the last word ("Rani Saputri" -> "Rani S."); one word stays as is."""
    raise NotImplementedError


def to_order_result(order: _FsOrder, today: date) -> OrderResult:
    """Whitelisted FS order -> OrderResult with a short name and days_late."""
    raise NotImplementedError


class FsClient:
    def __init__(self, http: httpx.AsyncClient, base_url: str):
        self._http = http
        self._base_url = base_url.rstrip("/")

    async def get_stock(self, item_ids: list[str], token: str) -> dict[str, StockResult]:
        """Stock per found item; items that FS answers with 404 are left out."""
        raise NotImplementedError

    async def get_order(self, code: str, token: str, today: date) -> OrderSearchResult:
        """One order by code, retrying with the sequence zero-padded to 4 digits on 404."""
        raise NotImplementedError

    async def search_orders(
        self,
        token: str,
        today: date,
        *,
        status: OrderStatus | None = None,
        customer_name: str | None = None,
    ) -> OrderSearchResult:
        """Orders by customer name (re-matched on word starts) or by status; at most five shown."""
        raise NotImplementedError

    async def get_recap(self, day: date, token: str, today: date) -> RecapResult:
        """Daily recap for one date; late orders first."""
        raise NotImplementedError
