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

import asyncio
import logging
import re
import time
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum
from urllib.parse import quote
from zoneinfo import ZoneInfo

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError

from app.logger import logger
from app.schemas.assistant_internal import (
    AnomalyData,
    CollateralStatus,
    CollateralType,
    ItemStock,
    OrderLine,
    OrderResult,
    OrderSearchResult,
    OrderStatus,
    RecapResult,
    StockOnDate,
    StockResult,
)

# httpx logs full request URLs at INFO level, and `q` may hold a customer name.
logging.getLogger("httpx").setLevel(logging.WARNING)

WIB = ZoneInfo("Asia/Jakarta")
TIMEOUT_S = 3.0
PAGE_LIMIT = 100
MAX_PAGES = 5
# Orders created on a day: FS cannot filter on the creation date, so the whole list is read.
CREATED_ON_MAX_PAGES = 20
MAX_ITEMS = 5
SHOWN_ORDERS = 5
PENDING_WINDOW_DAYS = 14  # DIAJUKAN and DISIAPKAN orders older than this are not read
CODE_SEQUENCE_DIGITS = 4

# Statuses that still need work: every page is read so the most urgent orders can be picked.
ACTIVE_STATUSES = frozenset({OrderStatus.DIAJUKAN, OrderStatus.DISIAPKAN, OrderStatus.DIAMBIL})

_CODE_CHARS_RE = re.compile(r"[A-Z0-9-]+")


class FsErrorKind(StrEnum):
    AUTH = "auth"                # 401, 403: expired, wrong, or out-of-scope token
    INVALID = "invalid"          # 400, 422: our parameters are wrong
    UNAVAILABLE = "unavailable"  # timeout, connection error, 429, 5xx, unreadable response
    INCOMPLETE = "incomplete"    # more order pages than MAX_PAGES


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
    created_at: datetime | None = None


# Response envelopes.
class _FsPagination(_FsModel):
    total_items: int
    total_pages: int


class _FsItemBody(_FsModel):
    data: _FsItem


class _FsOrderBody(_FsModel):
    data: _FsOrder


class _FsOrderPage(_FsModel):
    data: list[_FsOrder]
    pagination: _FsPagination


class _FsItemPage(_FsModel):
    data: list[_FsItem]
    pagination: _FsPagination


class _FsRecapSummary(_FsModel):
    total_disiapkan: int
    total_diambil: int
    total_dikembalikan: int
    total_terlambat: int


class _FsRecapGroups(_FsModel):
    disiapkan: list[_FsOrder]
    diambil: list[_FsOrder]
    dikembalikan: list[_FsOrder]
    terlambat: list[_FsOrder]


class _FsRecap(_FsModel):
    summary: _FsRecapSummary
    groups: _FsRecapGroups


class _FsRecapBody(_FsModel):
    data: _FsRecap


# Pure functions: FS records to internal shapes.
def compute_ready(stok_tersedia: int, disewa: int, disiapkan: int) -> int:
    """Units that can be rented now: stock on hand minus units in DIAMBIL and DISIAPKAN orders,
    never below zero. Formula agreed with FS on 2026-12-04."""
    return max(0, stok_tersedia - disewa - disiapkan)


def shorten_name(full_name: str) -> str:
    """First word plus the initial of the last word ("Rani Saputri" -> "Rani S."); one word
    stays as is, extra spaces are removed, a blank name gives ""."""
    parsed = full_name.strip().split()
    if not parsed:
        return ""
    if len(parsed) == 1:
        return parsed[0]
    return f"{parsed[0]} {parsed[-1][0]}."


def to_item_stock(item: _FsItem) -> ItemStock:
    """FS item -> the stock counts per condition, before any rental arithmetic."""
    return ItemStock(
        item_id=item.item_id,
        name=item.name,
        total=item.total_stok,
        kotor=item.stok_kotor,
        dicuci=item.stok_dicuci,
        rusak=item.stok_rusak,
        diperbaiki=item.stok_diperbaiki,
    )


def _as_utc(moment: datetime) -> datetime:
    """`moment` with UTC set when FS sent it without a time zone."""
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)


def _wib_date(moment: datetime) -> date:
    """The WIB calendar date of an FS timestamp."""
    return _as_utc(moment).astimezone(WIB).date()


def to_order_result(order: _FsOrder, today: date) -> OrderResult:
    """Whitelisted FS order -> OrderResult with a short name.

    days_late is the number of days from return_date to today for a DIAMBIL order that is past
    its return date, otherwise None. The FS field `is_overdue` is not used because FS bases it
    on the UTC date.
    """
    return OrderResult(
        order_id=order.id,
        status=order.status,
        pickup_date=order.pickup_date,
        return_date=order.return_date,
        customer_short=shorten_name(order.customer_name),
        lines=[OrderLine(item_id=line.item_id, item_name=line.item_name, quantity=line.quantity) for line in order.items],
        collateral_type=order.collateral.type if order.collateral else None,
        collateral_status=order.collateral.status if order.collateral else None,
        days_late=(today - order.return_date).days if order.status == OrderStatus.DIAMBIL and today > order.return_date else None,
    )


def filter_by_name(orders: list[_FsOrder], query: str) -> list[_FsOrder]:
    """Orders whose customer name matches `query`, in the given order; case is ignored.

    FS also matches `q` against order codes and phone numbers, so names are matched again here.
    First pass: every word of `query` starts a word of the name. If no order passes, second
    pass: every word of `query` appears anywhere in the name.
    """
    query_words = query.lower().split()
    if not query_words:
        return []
    
    def matches(order: _FsOrder, start: bool) -> bool:
        name_words = order.customer_name.strip().split()
        name_lower = [word.lower() for word in name_words]
        if start:
            return all(any(name_word.startswith(query_word) for name_word in name_lower) for query_word in query_words)
        else:
            return all(any(query_word in name_word for name_word in name_lower) for query_word in query_words)

    filtered = [order for order in orders if matches(order, start=True)]
    if filtered:
        return filtered
    return [order for order in orders if matches(order, start=False)]


    
def urgency_key(order: OrderResult) -> tuple[bool, int, date]:
    """Sort key: what needs action soonest comes first.

    Active orders come before archived ones (DIKEMBALIKAN, BATAL). Among active orders the
    longest overdue is first, then the nearest next action date: return_date for a DIAMBIL
    order, pickup_date otherwise. Archived orders get equal keys, so they keep the FS order.
    """
    is_archived = order.status not in ACTIVE_STATUSES
    if is_archived:
        return (True, 0, date.min)
    days_late = order.days_late or 0
    next_action_date = order.return_date if order.status == OrderStatus.DIAMBIL else order.pickup_date
    return (False, -days_late, next_action_date)


def _code_candidates(code: str) -> list[str]:
    """The code in upper case, then with its sequence zero-padded to 4 digits.

    Text with anything other than letters, digits, and hyphens gives no candidate, so typed
    text can never change the request path.
    """
    code = code.strip().upper()
    if not _CODE_CHARS_RE.fullmatch(code):
        return []
    head, hyphen, sequence = code.rpartition("-")
    if hyphen and sequence.isdigit() and len(sequence) < CODE_SEQUENCE_DIGITS:
        return [code, f"{head}-{sequence.zfill(CODE_SEQUENCE_DIGITS)}"]
    return [code]


def _units_of(orders: list[_FsOrder], item_id: str) -> int:
    return sum(Orderline.quantity for order in orders for Orderline in order.items if Orderline.item_id == item_id)


def booked_on(orders: list[_FsOrder], item_id: str, day: date, today: date) -> int:
    """Units of `item_id` that `orders` keep off the shelf on `day`, which is `today` or later.

    `orders` are the DIAMBIL and DISIAPKAN orders. An order counts when its rental period covers
    `day`, both ends included, or when it is DIAMBIL and overdue (`return_date` before `today`):
    those units are still with the customer. A DISIAPKAN order whose period has passed does not count.
    """
    orders = [order for order in orders if any(line.item_id == item_id for line in order.items)]
    return sum(
        line.quantity
        for order in orders
        for line in order.items
        if line.item_id == item_id
        and (
            order.pickup_date <= day <= order.return_date
            or (order.status == OrderStatus.DIAMBIL and order.return_date < today)
        )
    )


def _parse[Body: _FsModel](model: type[Body], payload: object) -> Body:
    """Validates a response body; a changed FS shape is reported by field name only."""
    try:
        return model.model_validate(payload)
    except ValidationError as error:
        fields = sorted({".".join(str(part) for part in item["loc"]) for item in error.errors()})
        logger.warning("fs response shape changed: model={} fields={}", model.__name__, fields)
        raise FsError(FsErrorKind.UNAVAILABLE) from None


class FsClient:
    def __init__(self, http: httpx.AsyncClient, base_url: str):
        self._http = http
        self._base_url = base_url.rstrip("/")

    async def _stock_inputs(
        self, item_ids: list[str], token: str
    ) -> tuple[list[_FsItem | None], list[_FsOrder], list[_FsOrder]]:
        """The items, the DIAMBIL orders, and the DISIAPKAN orders, fetched together: the calls one
        after another could exceed the answer deadline.
        """
        if len(item_ids) > MAX_ITEMS:
            raise ValueError(f"stock takes at most {MAX_ITEMS} items")
        items, taken, preparing = await asyncio.gather(
            asyncio.gather(*(self._get_item(item_id, token) for item_id in item_ids)),
            self._get_all_orders({"status": OrderStatus.DIAMBIL.value, "include_details": "true"}, token),
            self._get_all_orders({"status": OrderStatus.DISIAPKAN.value, "include_details": "true"}, token),
        )
        return list(items), taken, preparing

    async def get_stock_on(
        self, item_ids: list[str], date_from: date, date_to: date, token: str, today: date
    ) -> dict[str, StockOnDate]:
        """Availability per found item over `date_from` to `date_to`, both `today` or later.

        Units kept away on a day come from `booked_on` over the DIAMBIL and DISIAPKAN orders;
        DIAJUKAN orders are not counted, like in `ready`. Items that FS answers with 404 are left out.
        """
        if not item_ids:
            return {}
        items, taken, preparing = await self._stock_inputs(item_ids, token)
        orders = taken + preparing
        days = [date_from + timedelta(days=offset) for offset in range((date_to - date_from).days + 1)]
        results = {}
        for item in items:
            if item is None:
                continue
            peak = max(booked_on(orders, item.item_id, day, today) for day in days)
            results[item.item_id] = StockOnDate(
                item_id=item.item_id,
                name=item.name,
                date_from=date_from,
                date_to=date_to,
                available=max(0, item.stok_tersedia - peak),
                booked=peak,
                stock_now=item.stok_tersedia,
            )
        return results

    async def get_stock(self, item_ids: list[str], token: str) -> dict[str, StockResult]:
        """Stock per found item; items that FS answers with 404 are left out."""
        if not item_ids:
            return {}
        items, taken, preparing = await self._stock_inputs(item_ids, token)
        results = {}
        for item in items:
            if item is None:
                continue
            disewa = _units_of(taken, item.item_id)
            disiapkan = _units_of(preparing, item.item_id)
            results[item.item_id] = StockResult(
                item_id=item.item_id,
                name=item.name,
                ready=compute_ready(item.stok_tersedia, disewa, disiapkan),
                disiapkan=disiapkan,
                disewa=disewa,
                kotor=item.stok_kotor,
                dicuci=item.stok_dicuci,
                rusak=item.stok_rusak,
                diperbaiki=item.stok_diperbaiki,
                total=item.total_stok,
            )
        return results

    async def get_order(self, code: str, token: str, today: date) -> OrderSearchResult:
        """One order by code, retrying with the sequence zero-padded to 4 digits on 404."""
        for candidate in _code_candidates(code):
            payload = await self._get(f"/orders/{candidate}", "/orders/{id}", token)
            if payload is not None:
                order = _parse(_FsOrderBody, payload).data
                return OrderSearchResult(orders=[to_order_result(order, today)], total=1)
        return OrderSearchResult(orders=[], total=0)

    async def search_orders(
        self,
        token: str,
        today: date,
        *,
        status: OrderStatus | None = None,
        customer_name: str | None = None,
    ) -> OrderSearchResult:
        """Orders by customer name or by status; at most five shown.

        A name search and an active status read every page and sort by urgency. An archive
        status (DIKEMBALIKAN, BATAL) reads one page in FS order and takes the total from FS.
        A name without a status that matches more orders than can be read is searched again in
        the active statuses only, and the result is marked `active_only`.
        """
        name = (customer_name or "").strip()
        if status is None and not name:
            raise ValueError("search_orders needs a status or a customer name")
        params = {"include_details": "true"}
        if status is not None:
            params["status"] = status.value

        active_only = False
        if name:
            try:
                found = await self._get_all_orders({**params, "q": name}, token)
            except FsError as error:
                if error.kind != FsErrorKind.INCOMPLETE or status is not None:
                    raise
                found = await self._get_active_orders({**params, "q": name}, token)
                active_only = True
            found = filter_by_name(found, name)
        elif status in ACTIVE_STATUSES:
            found = await self._get_all_orders(params, token)
        else:
            page = await self._get_order_page({**params, "page": 1, "limit": SHOWN_ORDERS}, token)
            shown = [to_order_result(order, today) for order in page.data[:SHOWN_ORDERS]]
            return OrderSearchResult(orders=shown, total=page.pagination.total_items)

        results = sorted((to_order_result(order, today) for order in found), key=urgency_key)
        return OrderSearchResult(orders=results[:SHOWN_ORDERS], total=len(results), active_only=active_only)

    async def get_recap(self, day: date, token: str, today: date) -> RecapResult:
        """Daily recap for one date; late orders sorted by urgency."""
        payload = await self._get("/recaps/daily", "/recaps/daily", token, {"date": day.isoformat()})
        if payload is None:
            raise FsError(FsErrorKind.UNAVAILABLE, 404)
        recap = _parse(_FsRecapBody, payload).data

        def convert(orders: list[_FsOrder]) -> list[OrderResult]:
            return [to_order_result(order, today) for order in orders]

        return RecapResult(
            recap_date=day,
            **recap.summary.model_dump(),
            disiapkan=convert(recap.groups.disiapkan),
            diambil=convert(recap.groups.diambil),
            dikembalikan=convert(recap.groups.dikembalikan),
            terlambat=sorted(convert(recap.groups.terlambat), key=urgency_key),
        )

    async def get_anomaly_data(self, token: str, today: date) -> AnomalyData:
        """The four FS sources behind the anomaly rules, read together.

        Late orders come from the daily recap of `today`. Pending orders are the DIAJUKAN and
        DISIAPKAN ones picked up in the last PENDING_WINDOW_DAYS days or later, so stale requests
        do not pile up. Items are every active catalog item. Any failing source raises its
        FsError: a partial list would hide anomalies.
        """
        _, data = await self.get_briefing_data(token, today)
        return data

    async def get_briefing_data(self, token: str, today: date) -> tuple[RecapResult, AnomalyData]:
        """The recap of `today` and the `AnomalyData` built on it, from the same four FS reads.

        The anomaly rules already need today's recap (its late group), so the briefing takes it
        from here instead of reading `/recaps/daily` a second time. Errors as `get_anomaly_data`.
        """
        window_start = (today - timedelta(days=PENDING_WINDOW_DAYS)).isoformat()
        recap, submitted, prepared, items = await asyncio.gather(
            self.get_recap(today, token, today),
            self._get_all_orders(
                {"status": OrderStatus.DIAJUKAN.value, "include_details": "true", "start_date": window_start},
                token,
            ),
            self._get_all_orders(
                {"status": OrderStatus.DISIAPKAN.value, "include_details": "true", "start_date": window_start},
                token,
            ),
            self._get_all_pages("/items", _FsItemPage, {"is_active": "true"}, token),
        )
        data = AnomalyData(
            late_orders=recap.terlambat,
            pending_orders=[to_order_result(order, today) for order in [*submitted, *prepared]],
            items=[to_item_stock(item) for item in items],
        )
        return recap, data

    async def get_item_stocks(self, token: str) -> list[ItemStock]:
        """Stock counts of every active catalog item: the item list of `get_anomaly_data`, read
        without the order and recap sources. Used by `kondisi_stok`, which needs no orders.
        """
        items = await self._get_all_pages("/items", _FsItemPage, {"is_active": "true"}, token)
        return [to_item_stock(item) for item in items]

    async def get_all_stock(
        self, token: str, today: date, date_from: date | None = None, date_to: date | None = None
    ) -> list[StockResult]:
        """Stock of every active catalog item, for all-items questions ("barang apa yang habis?").

        Reads the item list and the DIAMBIL and DISIAPKAN orders together. Without dates `ready` is
        the usual `compute_ready`; with a range (both `today` or later) `ready` is the lowest number
        of units free on any day of it, as in `get_stock_on`.
        """
        items, taken, preparing = await asyncio.gather(
            self._get_all_pages("/items", _FsItemPage, {"is_active": "true"}, token),
            self._get_all_orders({"status": OrderStatus.DIAMBIL.value, "include_details": "true"}, token),
            self._get_all_orders({"status": OrderStatus.DISIAPKAN.value, "include_details": "true"}, token),
        )
        days = []
        if date_from is not None and date_to is not None:
            days = [date_from + timedelta(days=offset) for offset in range((date_to - date_from).days + 1)]
        results = []
        for item in items:
            disewa = _units_of(taken, item.item_id)
            disiapkan = _units_of(preparing, item.item_id)
            ready = compute_ready(item.stok_tersedia, disewa, disiapkan)
            if days:
                peak = max(booked_on(taken + preparing, item.item_id, day, today) for day in days)
                ready = max(0, item.stok_tersedia - peak)
            results.append(StockResult(
                item_id=item.item_id, name=item.name, ready=ready, disiapkan=disiapkan, disewa=disewa,
                kotor=item.stok_kotor, dicuci=item.stok_dicuci, rusak=item.stok_rusak,
                diperbaiki=item.stok_diperbaiki, total=item.total_stok,
            ))
        return results

    async def get_orders_created_on(self, day: date, token: str, today: date) -> list[OrderResult]:
        """Orders whose `created_at` falls on `day` in WIB, oldest first (K5).

        FS cannot filter on the creation date, so every page of GET /orders is read and filtered
        here; more than CREATED_ON_MAX_PAGES pages raises FsError(INCOMPLETE). Orders without `created_at`
        are left out. A `created_at` without a time zone is read as UTC, like the FS timestamps.
        """
        orders = await self._get_all_orders({"include_details": "true"}, token, max_pages=CREATED_ON_MAX_PAGES)
        created = [order for order in orders if order.created_at is not None and _wib_date(order.created_at) == day]
        created.sort(key=lambda order: _as_utc(order.created_at))
        return [to_order_result(order, today) for order in created]

    async def _get_item(self, item_id: str, token: str) -> _FsItem | None:
        payload = await self._get(f"/items/{quote(item_id, safe='')}", "/items/{id}", token)
        return None if payload is None else _parse(_FsItemBody, payload).data

    async def _get_order_page(self, params: dict, token: str) -> _FsOrderPage:
        return await self._get_page("/orders", _FsOrderPage, params, token)

    async def _get_page[Page: (_FsOrderPage, _FsItemPage)](
        self, path: str, model: type[Page], params: dict, token: str
    ) -> Page:
        payload = await self._get(path, path, token, params)
        if payload is None:
            # A list route never answers 404 when the base URL is right.
            raise FsError(FsErrorKind.UNAVAILABLE, 404)
        return _parse(model, payload)

    async def _get_all_pages[Page: (_FsOrderPage, _FsItemPage)](
        self, path: str, model: type[Page], params: dict, token: str, max_pages: int = MAX_PAGES
    ) -> list:
        """Every page of one FS list route; a partial list is never returned.

        A list longer than `max_pages` raises FsError(INCOMPLETE) as soon as FS reports its size;
        the route and the page count are logged.
        """
        rows: list = []
        for number in range(1, max_pages + 1):
            page = await self._get_page(path, model, {**params, "page": number, "limit": PAGE_LIMIT}, token)
            if page.pagination.total_pages > max_pages:
                logger.warning("fs list too long: route={} total_pages={} max_pages={}",
                               path, page.pagination.total_pages, max_pages)
                break
            rows.extend(page.data)
            if number >= page.pagination.total_pages:
                return rows
        raise FsError(FsErrorKind.INCOMPLETE)

    async def _get_all_orders(self, params: dict, token: str, max_pages: int = MAX_PAGES) -> list[_FsOrder]:
        """Every page of GET /orders."""
        return await self._get_all_pages("/orders", _FsOrderPage, params, token, max_pages)

    async def _get_active_orders(self, params: dict, token: str) -> list[_FsOrder]:
        """Every active order matching `params`; FS takes one status per call."""
        groups = await asyncio.gather(
            *(
                self._get_all_orders({**params, "status": status.value}, token)
                for status in OrderStatus
                if status in ACTIVE_STATUSES
            )
        )
        return [order for group in groups for order in group]

    async def _get(self, path: str, route: str, token: str, params: dict | None = None) -> object | None:
        """GET one FS route. Returns the decoded JSON body, or None on 404.

        Only `route` (the path pattern), the status, and the latency are logged.
        """
        start = time.perf_counter()
        try:
            response = await self._http.get(
                f"{self._base_url}{path}",
                params=params,
                headers={"Authorization": f"Bearer {token}"},
                timeout=httpx.Timeout(TIMEOUT_S),
            )
        except (httpx.HTTPError, httpx.InvalidURL) as error:
            logger.warning("fs GET {} failed: {}", route, type(error).__name__)
            raise FsError(FsErrorKind.UNAVAILABLE) from None

        status = response.status_code
        logger.info("fs GET {} status={} {}ms", route, status, int((time.perf_counter() - start) * 1000))
        if status == 404:
            return None
        if status in (401, 403):
            raise FsError(FsErrorKind.AUTH, status)
        if status in (400, 422):
            raise FsError(FsErrorKind.INVALID, status)
        if status != 200:
            raise FsError(FsErrorKind.UNAVAILABLE, status)
        try:
            return response.json()
        except ValueError:
            raise FsError(FsErrorKind.UNAVAILABLE, status) from None
