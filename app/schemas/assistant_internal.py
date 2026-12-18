"""Internal data shapes passed between assistant modules.

Flow of one question:
    router_intent -> arguments (AssistantArgs) -> policy -> fs_client (results below)
    -> answer (template) or answer_llm (through the LLM gate)

These shapes never leave the AI service; the public response is `AskResponse` in
`app/schemas/assistant.py`.
"""

from datetime import date
from enum import StrEnum
from typing import Any, Protocol

from pydantic import BaseModel, Field, model_validator


# enums
class OrderStatus(StrEnum):
    DIAJUKAN = "DIAJUKAN"
    DISIAPKAN = "DISIAPKAN"
    DIAMBIL = "DIAMBIL"
    DIKEMBALIKAN = "DIKEMBALIKAN"
    BATAL = "BATAL"


class RecapFocus(StrEnum):
    """Part of the daily recap a question asks about; see `answer.answer_recap` for the groups."""

    TERLAMBAT = "terlambat"
    AMBIL = "ambil"
    KEMBALI = "kembali"
    DISIAPKAN = "disiapkan"
    MASUK = "masuk"  # orders created on the date (K5); not a group of the FS recap


class StockFilter(StrEnum):
    """Which items an all-items stock question asks about (`StockScope`)."""

    SEMUA = "semua"  # every item
    TERSEDIA = "tersedia"  # ready > 0
    HABIS = "habis"  # ready = 0
    MENIPIS = "menipis"  # ready > 0 and (ready < 3 units or ready <= 10% of the total)


class StockScope(BaseModel):
    """An all-items stock question ("barang apa yang habis?", "tenda yang tersedia apa saja"):
    every item, or one group of items, filtered by `filter`."""

    filter: StockFilter
    group: str | None = Field(default=None, description="How the group is named in the answer, e.g. 'kategori Tenda'.")
    item_ids: list[str] | None = Field(default=None, description="Ids of the group; None for every item.")


class StockCondition(StrEnum):
    """Unit condition a `kondisi_stok` question asks about; declaration order is the order of the answer."""

    KOTOR = "kotor"
    DICUCI = "dicuci"
    RUSAK = "rusak"
    DIPERBAIKI = "diperbaiki"


class CollateralType(StrEnum):
    KTP = "KTP"
    SIM = "SIM"
    KTM = "KTM"
    KARTU_PELAJAR = "KARTU_PELAJAR"


class CollateralStatus(StrEnum):
    DITAHAN = "DITAHAN"
    DIKEMBALIKAN = "DIKEMBALIKAN"


# Arguments: arguments -> policy -> fs_client
class ItemKind(StrEnum):
    """ 
    What an item mention in the question names. Decided once, where mentions are made
    (`arguments._match_segment`); later steps read this label instead of guessing from the text
    or from empty `item_ids`
    """
    KATALOG = "katalog" # represents catalog items that are recognized and matched to the catalog, one or more catalog items
    UMUM = "umum" # represents common, generic terms or filler words ("alat", "barang", "barangnya", "alatnya")
    TIDAK_DIKENAL = "tidak_dikenal" # represents unrecognized words that are not in the catalog

class ItemMatch(BaseModel):
    """One item mention in the question and the catalog items it may refer to."""

    raw_name: str = Field(description="Text as typed by the staff member, e.g. 'sb'.")
    jenis: ItemKind = Field(
        description="Kind of mention, read by later steps (e.g stock question naming no item next to" \
        "an order question asks about that order's items only when all its mentions are generic)"
    )
    item_ids: list[str] = Field(
        default_factory=list,
        max_length=3,
        description="One id when the match is sure, two or three when ambiguous, empty when not found.",
    )
    weak_candidates: list[str] = Field(
        default_factory=list,
        max_length=3,
        description="Closest ids when item_ids is empty but some catalog items scored below the review threshold.",
    )

    @model_validator(mode="after")
    def _ids_match_kind(self) -> "ItemMatch":
        """A catalog mention has item ids and nothing else has: a generic word nerver carries the ids
        of a false match ("alat" scores high on alat kukus). Weak candidates may come with any kind
        """
        if (self.jenis == ItemKind.KATALOG) != bool(self.item_ids):
            raise ValueError(
                f"jenis = {self.jenis.value} does not fit item_ids = {self.item_ids}"
            )
        return self


class AssistantArgs(BaseModel):
    """Arguments extracted from the question; which fields are used depends on the function."""

    items: list[ItemMatch] = Field(
        default_factory=list, description="cari_stok and info_alat; kondisi_stok when an item is named."
    )
    stock_scope: StockScope | None = Field(
        default=None, description="cari_stok and kondisi_stok: an all-items or group question; `items` is then empty."
    )
    date_from: date | None = Field(default=None, description="rekap_harian.")
    date_to: date | None = None
    date_unclear: bool = Field(
        default=False, description="A date range was mentioned but could not be read (e.g. 'dari Oktober sampai sekarang')."
    )
    date_missing: bool = Field(
        default=False, description="rekap_harian: a pickup question named no day at all, so the day is asked (K4)."
    )
    recap_focuses: list[RecapFocus] = Field(default_factory=list, description="rekap_harian; empty shows every group.")
    order_code: str | None = Field(default=None, description="cari_pesanan, as typed.")
    order_status: OrderStatus | None = None
    customer_name: str | None = Field(default=None, description="Search text only; never shown in an answer.")
    conditions: list[StockCondition] = Field(
        default_factory=list, description="kondisi_stok; the conditions asked about, in `StockCondition` order."
    )


# Results: fs_client -> answer and answer_llm
class StockResult(BaseModel):
    """Stock of one item. `ready` = max(0, stok_tersedia - disewa - disiapkan), computed in fs_client."""

    item_id: str
    name: str
    ready: int
    disiapkan: int = Field(description="Units in orders with status DISIAPKAN.")
    disewa: int = Field(description="Units in orders with status DIAMBIL.")
    kotor: int
    dicuci: int
    rusak: int
    diperbaiki: int
    total: int


class StockOnDate(BaseModel):
    """Availability of one item over `date_from` to `date_to` (one day when they are equal).

    `available` is the lowest number of units free on any day of the range, so it is what can be
    rented for the whole range. `booked` is the highest number of units kept away on one day, and
    `stock_now` the units that are not dirty, being washed, broken, or in repair today.
    """

    item_id: str
    name: str
    date_from: date
    date_to: date
    available: int
    booked: int
    stock_now: int


class OrderLine(BaseModel):
    item_name: str
    quantity: int
    item_id: str | None = Field(
        default=None, exclude=True, description="Catalog id, used only to check the stock of an order's items; not serialised."
    )


class OrderResult(BaseModel):
    """One order after the field whitelist. The full customer name and phone number never reach this shape."""

    order_id: str
    status: OrderStatus
    customer_short: str = Field(description="First name and initial, e.g. 'Rani S.'.")
    pickup_date: date
    return_date: date
    days_late: int | None = Field(default=None, description="Set when the order is DIAMBIL and past return_date.")
    lines: list[OrderLine] = Field(default_factory=list)
    collateral_type: CollateralType | None = None
    collateral_status: CollateralStatus | None = None


class OrderSearchResult(BaseModel):
    orders: list[OrderResult] = Field(max_length=5, description="Already sorted; at most five.")
    total: int = Field(ge=0, description="Number of matching orders before truncation.")
    active_only: bool = Field(
        default=False,
        description="A name matched too many orders to read the history: orders and total cover "
        "DIAJUKAN, DISIAPKAN, and DIAMBIL only.",
    )


class RecapResult(BaseModel):
    """Daily recap; totals come from the backend summary, lists from its groups."""

    recap_date: date
    total_disiapkan: int
    total_diambil: int
    total_dikembalikan: int
    total_terlambat: int
    disiapkan: list[OrderResult] = Field(default_factory=list)
    diambil: list[OrderResult] = Field(default_factory=list)
    dikembalikan: list[OrderResult] = Field(default_factory=list)
    terlambat: list[OrderResult] = Field(default_factory=list)


# Anomalies: fs_client -> anomalies -> answer
class ItemStock(BaseModel):
    """Stock counts of one catalog item as listed by FS, before any rental arithmetic."""

    item_id: str
    name: str
    total: int
    kotor: int
    dicuci: int
    rusak: int
    diperbaiki: int

class AnomalyData(BaseModel):
    """Everything the anomaly rules read; each list comes from one FS source."""

    late_orders: list[OrderResult] = Field(
        default_factory=list, description="Late group of the daily recap (DIAMBIL, return_date before today)."
    )
    pending_orders: list[OrderResult] = Field(
        default_factory=list,
        description="DIAJUKAN and DISIAPKAN orders picked up from the start of the pending window on.",
    )
    items: list[ItemStock] = Field(default_factory=list, description="Every active catalog item.")


class AnomalyKind(StrEnum):
    """Declaration order is the order in which kinds are counted in the answer."""

    LATE_RETURN = "late_return"
    NOT_PICKED_UP = "not_picked_up"
    NOT_PREPARED = "not_prepared"
    INCONSISTENT_STOCK = "inconsistent_stock"


class Anomaly(BaseModel):
    kind: AnomalyKind
    label: str = Field(description="Order code or item name.")
    detail: str = Field(description="Why it was flagged, e.g. 'terlambat 2 hari'.")
    severity: int = Field(ge=1, le=3, description="3 high, 2 medium, 1 low; sorts the list.")


# LLM gate: llm -> answer_llm
class LlmReply(BaseModel):
    text: str
    model: str = Field(description="Full model name with version, as sent to the provider.")
    tokens_in: int
    tokens_out: int


class LlmToolCall(BaseModel):
    """One tool call chosen by the model; `arguments` is the decoded JSON object it sent."""

    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class LlmToolReply(LlmReply):
    """Reply to a request that offered tools. `tool_calls` is empty when the model chose no tool;
    `text` is then its plain answer (it may also be empty next to tool calls).
    """

    tool_calls: list[LlmToolCall] = Field(default_factory=list)


class LlmGate(Protocol):
    async def generate(
        self, feature: str, system: str, user: str, max_tokens: int, timeout_s: float
    ) -> LlmReply | None:
        """Returns None when the call is skipped or fails (empty bucket, quota, provider error, timeout)."""
        ...

    async def generate_with_tools(
        self, feature: str, system: str, user: str, tools: list[dict], max_tokens: int, timeout_s: float
    ) -> LlmToolReply | None:
        """Like `generate`, with OpenAI-style `tools` offered to the model (`tool_choice` "auto").

        A reply with no tool call is valid and comes back with an empty `tool_calls`.
        """
        ...
