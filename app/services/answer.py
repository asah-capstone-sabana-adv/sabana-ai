"""Template answers for the assistant (ASST-09).

Turns the filtered results from `fs_client` (shapes in `app/schemas/assistant_internal.py`)
into the `answer` sentence(s) and the `DataCard` of `AskResponse`. No backend or LLM calls.

Rules (design `docs/assistant/agentic_ai_brainstorm.md`, sections 8.2-8.5):
- `cari_stok` and `info_alat`: one sentence per item, at most `MAX_ITEMS` items. When more items
  were asked, the first five are answered and one extra sentence names the unchecked ones.
  An ambiguous mention shows every candidate (at most 3) as rows. An all-items `cari_stok`
  question (`answer_stock_all`) names up to `MAX_LISTED` items; more are only counted, and a
  menu hint points to the stock menu.
- `rekap_harian` and `cari_pesanan`: two or three sentences with the totals. A recap focused on
  pickup or on preparing, and the unfocused recap after its totals, also name the orders to
  prepare by status: DIAJUKAN ones "telah diajukan dan perlu disiapkan", DISIAPKAN ones "sudah
  disiapkan" (K1/K3). Orders created on a day (K5) are counted by `answer_orders_created`.
- `daftar_anomali`: one sentence counting the anomalies per kind, one row per anomaly.
- `briefing`: the recap totals sentence plus the anomaly sentence; the card lists the anomalies
  first, then the recap orders that are not already anomalies.
- Orders keep the order in which `fs_client` returns them (late first, then nearest action,
  history last); nothing is sorted again here. The only reordering is the recap, which merges
  its four lists as late, to prepare, picked up, returned, and drops repeated order ids. That
  choice (which orders and counts) is made by `app/services/selection.py`; this module only
  phrases it.
- Late orders in the recap are counted by FS relative to the recap date. They are announced (as
  a warning) and listed only when the recap date is today in WIB; for any other date they are
  left out, because orders due today would wrongly look late for tomorrow.
- Cards hold at most `MAX_ROWS` rows; `total_rows` counts before truncation, `truncated` is set
  when rows were cut. Totals are computed here, never by an LLM.
- Customer names arrive already shortened (`OrderResult.customer_short`).
- `OrderSearchResult.active_only`: the answer says the history is not shown and suggests a
  fuller name.
"""

from collections.abc import Collection
from datetime import date, datetime, timedelta, timezone
from enum import StrEnum

from app.schemas.assistant import AssistantFunction, DataCard, DataRow, Option
from app.schemas.assistant_internal import (
    Anomaly,
    AnomalyKind,
    CollateralStatus,
    CollateralType,
    ItemKind,
    ItemMatch,
    ItemStock,
    OrderResult,
    OrderSearchResult,
    OrderStatus,
    RecapFocus,
    RecapResult,
    StockCondition,
    StockFilter,
    StockOnDate,
    StockResult,
    StockScope,
)
from app.schemas.extract import CatalogItem
from app.services.alternatives import Alternative
from app.services.order_chain import ItemReadiness, ReadinessKind
from app.services.selection import RecapSelection, select_recap

MAX_ITEMS = 5
MAX_ROWS = 5
MAX_LISTED = MAX_ROWS  # all-items stock: more results than this are counted, then a menu hint
LOW_STOCK_UNITS = 3  # running low: ready below this many units ...
LOW_STOCK_SHARE = 0.10  # ... or at most this share of the total
# Menu hint: text only, the last paragraph of the answer (added by the assistant as `Reply.extra`).
STOCK_MENU_HINT = "Untuk melihat rincian lengkap, buka menu Stok Alat."

WIB = timezone(timedelta(hours=7))
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des")

_STATUS_WORDS = {
    OrderStatus.DIAJUKAN: "diajukan",
    OrderStatus.DISIAPKAN: "disiapkan",
    OrderStatus.DIAMBIL: "sudah diambil",
    OrderStatus.DIKEMBALIKAN: "sudah dikembalikan",
    OrderStatus.BATAL: "dibatalkan",
}
_BEFORE_PICKUP = (OrderStatus.DIAJUKAN, OrderStatus.DISIAPKAN, OrderStatus.BATAL)
_COLLATERAL_TYPES = {
    CollateralType.KTP: "KTP",
    CollateralType.SIM: "SIM",
    CollateralType.KTM: "KTM",
    CollateralType.KARTU_PELAJAR: "kartu pelajar",
}
_COLLATERAL_STATUSES = {
    CollateralStatus.DITAHAN: "ditahan",
    CollateralStatus.DIKEMBALIKAN: "sudah dikembalikan",
}
_ACTIVE_ONLY_NOTE = "Riwayat tidak ditampilkan; tulis nama yang lebih lengkap."


class ClarifyReason(StrEnum):
    """Why the assistant asks back; each reason has its own sentence."""

    FUNGSI_RAGU = "fungsi_ragu"
    ALAT_TIDAK_DITEMUKAN = "alat_tidak_ditemukan"
    ALAT_SANGAT_RAGU = "alat_sangat_ragu"
    ALAT_KOSONG = "alat_kosong"
    KODE_PESANAN_SALAH = "kode_pesanan_salah"
    TANGGAL_TIDAK_JELAS = "tanggal_tidak_jelas"
    BUKAN_BAHASA_INDONESIA = "bukan_bahasa_indonesia"


# formatting
def format_rupiah(amount: int) -> str:
    """Rupiah with thousand dots, e.g. 50000 -> "Rp50.000"."""
    return "Rp" + f"{amount:,}".replace(",", ".")


def format_date(day: date) -> str:
    """Short Indonesian date, e.g. 2026-12-05 -> "5 Des"."""
    return f"{day.day} {_MONTHS[day.month - 1]}"


def _local_date(as_of: datetime) -> date:
    """The date of `as_of` for the staff member: converted to WIB when it carries a timezone."""
    return (as_of.astimezone(WIB) if as_of.tzinfo else as_of).date()


def _is_today(day: date, as_of: datetime) -> bool:
    """True when `day` is today for the staff member: `as_of` converted to WIB."""
    return day == _local_date(as_of)


def _date_label(day: date, as_of: datetime) -> str:
    """"hari ini" when `day` is today in WIB, otherwise the short date."""
    return "hari ini" if _is_today(day, as_of) else format_date(day)


def _join_names(names: list[str]) -> str:
    if len(names) <= 1:
        return "".join(names)
    if len(names) == 2:
        return f"{names[0]} dan {names[1]}"
    return ", ".join(names[:-1]) + f", dan {names[-1]}"


# shared pieces
def _card(
    function: AssistantFunction,
    as_of: datetime,
    rows: list[DataRow],
    total_rows: int | None = None,
) -> DataCard:
    """Card with at most `MAX_ROWS` rows; `total_rows` counts before truncation."""
    shown = rows[:MAX_ROWS]
    total = max(len(rows) if total_rows is None else total_rows, len(shown))
    return DataCard(
        function=function,
        as_of=as_of,
        rows=shown,
        total_rows=total,
        truncated=total > len(shown),
    )


def _select_items(
    mentions: list[ItemMatch], available: Collection[str]
) -> tuple[list[str], list[str], list[str]]:
    """Pick the items to answer.

    Returns (item ids to answer, mentions left unchecked, mentions not found). At most
    `MAX_ITEMS` ids are answered, counting every candidate of an ambiguous mention; an id
    without data in `available` counts as unchecked.
    """
    chosen: list[str] = []
    unchecked: list[str] = []
    not_found: list[str] = []
    for mention in mentions:
        if mention.jenis != ItemKind.KATALOG:
            if mention.jenis == ItemKind.TIDAK_DIKENAL and mention.raw_name not in not_found:
                not_found.append(mention.raw_name)
            continue
        for item_id in mention.item_ids:
            if item_id in chosen:
                continue
            if len(chosen) < MAX_ITEMS and item_id in available:
                chosen.append(item_id)
            elif mention.raw_name not in unchecked:
                unchecked.append(mention.raw_name)
    return chosen, unchecked, not_found


def _item_tail(sentences: list[str], unchecked: list[str], not_found: list[str]) -> list[str]:
    if not_found:
        sentences.append(f"Tidak ditemukan: {_join_names(not_found)}.")
    if unchecked:
        sentences.append(f"Belum dicek: {_join_names(unchecked)}.")
    if not sentences:
        sentences.append("Tidak ada alat yang dicek.")
    return sentences


# cari_stok
def _stock_value(stock: StockResult) -> str:
    parts = [f"ready {stock.ready}"]
    for label, count in (
        ("kotor", stock.kotor),
        ("dicuci", stock.dicuci),
        ("rusak", stock.rusak),
        ("diperbaiki", stock.diperbaiki),
    ):
        if count > 0:
            parts.append(f"{label} {count}")
    parts.append(f"total {stock.total}")
    return " · ".join(parts)


def answer_stock(
    mentions: list[ItemMatch], stocks: dict[str, StockResult], as_of: datetime
) -> tuple[str, DataCard]:
    """Answer and card for `cari_stok`; `stocks` maps item_id to its stock."""
    chosen, unchecked, not_found = _select_items(mentions, stocks)
    sentences = [f"{stocks[i].name}: {stocks[i].ready} unit ready." for i in chosen]
    rows = [DataRow(label=stocks[i].name, value=_stock_value(stocks[i])) for i in chosen]
    answer = " ".join(_item_tail(sentences, unchecked, not_found))
    return answer, _card(AssistantFunction.CARI_STOK, as_of, rows)


# cari_stok over every item (or one group of items)
def is_running_low(stock: StockResult) -> bool:
    """Ready above zero and below LOW_STOCK_UNITS, or at most LOW_STOCK_SHARE of the total (S05)."""
    return stock.ready > 0 and (stock.ready < LOW_STOCK_UNITS or stock.ready <= LOW_STOCK_SHARE * stock.total)


_FILTERS = {
    StockFilter.SEMUA: lambda stock: True,
    StockFilter.TERSEDIA: lambda stock: stock.ready > 0,
    StockFilter.HABIS: lambda stock: stock.ready == 0,
    StockFilter.MENIPIS: is_running_low,
}
_FILTER_WORDS = {
    StockFilter.SEMUA: "tercatat",
    StockFilter.TERSEDIA: "tersedia",
    StockFilter.HABIS: "habis",
    StockFilter.MENIPIS: "stoknya menipis",
}


def answer_stock_all(
    stocks: list[StockResult], scope: StockScope, day_label: str, as_of: datetime
) -> tuple[str, DataCard, str]:
    """Answer, card, and menu hint ("" when none) for an all-items `cari_stok` question.

    `stocks` are every active item; the scope keeps its group and filter. Up to MAX_LISTED items
    are named in the answer; more are only counted and the hint points to the stock menu. The card
    lists the scarcest items first. `day_label` is "hari ini" or the date of the question.
    """
    group = [s for s in stocks if scope.item_ids is None or s.item_id in scope.item_ids]
    chosen = sorted((s for s in group if _FILTERS[scope.filter](s)), key=lambda s: s.ready)
    subject = f"alat {scope.group}" if scope.group else "alat"
    units = sum(s.ready for s in chosen)
    count = len(chosen)
    if scope.filter == StockFilter.SEMUA:
        head = f"Ada {count} jenis {subject} di toko, total {units} unit ready {day_label}"
    elif scope.filter == StockFilter.TERSEDIA:
        head = f"Ada {count} jenis {subject} yang tersedia {day_label}, total {units} unit ready"
    elif scope.filter == StockFilter.HABIS:
        head = f"Ada {count} jenis {subject} yang habis {day_label}"
    else:
        head = (
            f"Ada {count} jenis {subject} yang stoknya menipis {day_label} "
            f"(ready kurang dari {LOW_STOCK_UNITS} unit atau paling banyak {LOW_STOCK_SHARE:.0%} dari total)"
        )
    if not chosen:
        text = f"Tidak ada {subject} yang {_FILTER_WORDS[scope.filter]} {day_label}."
    elif count <= MAX_LISTED and scope.filter == StockFilter.HABIS:
        text = f"{head}: " + ", ".join(s.name for s in chosen) + "."
    elif count <= MAX_LISTED:
        text = f"{head}: " + ", ".join(f"{s.name} ({s.ready} unit)" for s in chosen) + "."
    else:
        text = f"{head}."
    rows = [DataRow(label=s.name, value=_stock_value(s)) for s in chosen]
    hint = STOCK_MENU_HINT if count > MAX_LISTED else ""
    return text, _card(AssistantFunction.CARI_STOK, as_of, rows), hint


def _range_label(first: date, last: date) -> str:
    """"12 Des" for one day, "12-14 Des" within a month, "30 Des - 2 Jan" across months."""
    if first == last:
        return format_date(first)
    if (first.year, first.month) == (last.year, last.month):
        return f"{first.day}-{last.day} {_MONTHS[first.month - 1]}"
    return f"{format_date(first)} - {format_date(last)}"


_UNCONFIRMED_NOTE = "Belum termasuk pesanan yang belum dikonfirmasi."


def answer_stock_on_date(
    mentions: list[ItemMatch], stocks: dict[str, StockOnDate], as_of: datetime
) -> tuple[str, DataCard]:
    """Answer and card for `cari_stok` on a date or a range; `stocks` maps item_id to its availability.

    Over a range the number is the lowest on any day, so it is what can be rented for all of it.
    """
    chosen, unchecked, not_found = _select_items(mentions, stocks)
    sentences = []
    for item_id in chosen:
        stock = stocks[item_id]
        span = "sepanjang " if stock.date_from != stock.date_to else ""
        label = _range_label(stock.date_from, stock.date_to)
        sentences.append(f"{stock.name}: {stock.available} unit tersedia {span}{label}.")
    if chosen:
        sentences.append(_UNCONFIRMED_NOTE)
    rows = [
        DataRow(label=stocks[i].name, value=f"tersedia {stocks[i].available} · terpesan {stocks[i].booked}")
        for i in chosen
    ]
    answer = " ".join(_item_tail(sentences, unchecked, not_found))
    return answer, _card(AssistantFunction.CARI_STOK, as_of, rows)


# info_alat
def _price_parts(item: CatalogItem) -> list[str]:
    parts = []
    if item.price_per_day is not None:
        parts.append(f"{format_rupiah(item.price_per_day)} per hari")
    if item.price_3day is not None:
        parts.append(f"{format_rupiah(item.price_3day)} untuk 3 hari")
    if not parts:
        parts.append("harga belum tersedia")
    if item.capacity:
        parts.append(f"kapasitas {item.capacity}")
    return parts


def answer_item_info(
    mentions: list[ItemMatch], catalog: dict[str, CatalogItem], as_of: datetime
) -> tuple[str, DataCard]:
    """Answer and card for `info_alat` (price per day, 3-day price, capacity, category)."""
    chosen, unchecked, not_found = _select_items(mentions, catalog)
    sentences = []
    rows = []
    for item_id in chosen:
        item = catalog[item_id]
        parts = _price_parts(item)
        sentences.append(f"{item.name}: {', '.join(parts)}.")
        rows.append(DataRow(label=item.name, value=" · ".join([*parts, item.category])))
    answer = " ".join(_item_tail(sentences, unchecked, not_found))
    return answer, _card(AssistantFunction.INFO_ALAT, as_of, rows)


# orders (recap and cari_pesanan)
def _order_label(order: OrderResult) -> str:
    return f"{order.customer_short} · {order.order_id}"


def _collateral_text(order: OrderResult) -> str | None:
    if order.collateral_type is None:
        return None
    text = _COLLATERAL_TYPES[order.collateral_type]
    if order.collateral_status is not None:
        text += f" {_COLLATERAL_STATUSES[order.collateral_status]}"
    return text


def _order_value(order: OrderResult, with_collateral: bool = False) -> str:
    parts = [_STATUS_WORDS[order.status]]
    if order.days_late:
        parts.append(f"terlambat {order.days_late} hari")
    if order.status in _BEFORE_PICKUP:
        parts.append(f"ambil {format_date(order.pickup_date)}")
    else:
        parts.append(f"kembali {format_date(order.return_date)}")
    collateral = _collateral_text(order) if with_collateral else None
    if collateral:
        parts.append(f"jaminan {collateral}")
    return " · ".join(parts)


def _late_warning(count: int) -> str:
    """Warning sentence for `count` late orders."""
    return f"PERINGATAN: {count} pesanan terlambat dikembalikan, segera hubungi pelanggannya."


def _focused_sentences(selection: RecapSelection, label: str) -> list[str]:
    """Sentences for the group that `selection.focus` names; the groups follow the FS daily recap.

    The late warning only follows the KEMBALI sentence: TERLAMBAT already is the late group, so it
    never adds a warning.
    """
    focus, late = selection.focus, selection.late_count
    if focus == RecapFocus.TERLAMBAT:
        found, empty = f"Terlambat dikembalikan per {label}: {late} pesanan.", f"Tidak ada pesanan terlambat per {label}."
    elif focus == RecapFocus.AMBIL:
        count = selection.disiapkan + selection.diambil
        found = (
            f"Pengambilan {label}: {count} pesanan, {selection.disiapkan} belum diambil "
            f"dan {selection.diambil} sudah diambil."
        )
        empty = f"Tidak ada pengambilan untuk {label}."
    elif focus == RecapFocus.KEMBALI:
        found = f"Dijadwalkan kembali {label}: {selection.dikembalikan} pesanan."
        empty = f"Tidak ada pesanan yang dijadwalkan kembali {label}."
        sentences = [empty if selection.is_empty else found]
        if selection.late_warning:
            sentences.append(_late_warning(late))
        return sentences
    else:
        found = f"Perlu disiapkan {label}: {selection.disiapkan} pesanan."
        empty = f"Tidak ada pesanan yang perlu disiapkan {label}."
    return [empty if selection.is_empty else found]


def _names_tail(orders: Collection[OrderResult]) -> str:
    """": Rani S., Budi K." for up to MAX_ROWS orders; empty for none or more (counted only)."""
    if not orders or len(orders) > MAX_ROWS:
        return ""
    return ": " + ", ".join(order.customer_short for order in orders)


def _names_with_status_tail(orders: Collection[OrderResult]) -> str:
    """": Rudi H. (disiapkan), Nanda P. (diajukan)" for up to MAX_ROWS orders; empty for more."""
    if not orders or len(orders) > MAX_ROWS:
        return ""
    return ": " + ", ".join(f"{order.customer_short} ({_STATUS_WORDS[order.status]})" for order in orders)


def _sentence(text: str) -> str:
    """`text` closed by one period; a short name ("Rudi H.") already ends with one."""
    return text if text.endswith(".") else f"{text}."


def _prepare_sentences(recap: RecapResult) -> list[str]:
    """The recap group to prepare, split by status (K1, revised): DIAJUKAN orders first, phrased
    "telah diajukan dan perlu disiapkan", then the DISIAPKAN ones. Each sentence names up to
    MAX_ROWS customers; a larger group is only counted. Empty when the group lists no order.
    """
    submitted = [order for order in recap.disiapkan if order.status == OrderStatus.DIAJUKAN]
    prepared = [order for order in recap.disiapkan if order.status == OrderStatus.DISIAPKAN]
    sentences = []
    if submitted:
        sentences.append(
            _sentence(f"{len(submitted)} pesanan telah diajukan dan perlu disiapkan{_names_tail(submitted)}")
        )
    if prepared:
        sentences.append(_sentence(f"{len(prepared)} pesanan sudah disiapkan{_names_tail(prepared)}"))
    return sentences


def _return_sentence(selection: RecapSelection, recap: RecapResult, label: str) -> str:
    """The KEMBALI sentence of a recap with several focuses, naming the customers (S31):
    "Dijadwalkan kembali hari ini: 1 pesanan (Siti R.)."; names are left out above MAX_ROWS."""
    if selection.is_empty:
        return f"Tidak ada pesanan yang dijadwalkan kembali {label}."
    names = _names_tail(recap.dikembalikan).removeprefix(": ")
    tail = f" ({names})" if names else ""
    return f"Dijadwalkan kembali {label}: {selection.dikembalikan} pesanan{tail}."


def _recap_summary(selection: RecapSelection, label: str) -> str:
    """The totals sentence of an unfocused recap, e.g. "Rekap hari ini: 2 pesanan perlu disiapkan, ..."."""
    return (
        f"Rekap {label}: {selection.disiapkan} pesanan perlu disiapkan, "
        f"{selection.diambil} sudah diambil, {selection.dikembalikan} dijadwalkan kembali."
    )


def answer_recap(
    recap: RecapResult, as_of: datetime, focuses: list[RecapFocus] | None = None
) -> tuple[str, DataCard]:
    """Answer and card for `rekap_harian`.

    What is shown is decided by `select_recap` (`app/services/selection.py`); this function only
    phrases the selection. Without `focus` every group is counted and listed (late orders first).
    With `focus` only its group is: TERLAMBAT `terlambat`, AMBIL `disiapkan` and `diambil`
    (pickup on the recap date), KEMBALI `dikembalikan` (plus the late orders when warned),
    DISIAPKAN `disiapkan`.

    Late orders are announced with a warning, and listed, only when the recap date is today in
    WIB: FS counts them relative to the recap date, so for another date they would be wrong.
    Counts in sentences are always the full counts; the card keeps at most `MAX_ROWS` rows.
    """
    focuses = focuses or []
    label = _date_label(recap.recap_date, as_of)
    if len(focuses) > 1:
        return _answer_recap_focuses(recap, focuses, as_of, label)
    focus = focuses[0] if focuses else None
    selection = select_recap(recap, focus, _local_date(as_of))
    if focus is not None:
        sentences = _focused_sentences(selection, label)
        if focus in (RecapFocus.AMBIL, RecapFocus.DISIAPKAN):
            sentences[1:1] = _prepare_sentences(recap)
    else:
        if selection.is_empty:
            return f"Tidak ada pesanan untuk {label}.", _card(AssistantFunction.REKAP_HARIAN, as_of, [])
        sentences = [_recap_summary(selection, label), *_prepare_sentences(recap)]
        if selection.late_warning:
            sentences.append(_late_warning(selection.late_count))
        elif selection.is_today:
            sentences.append("Tidak ada pesanan yang terlambat.")
    rows = [DataRow(label=_order_label(o), value=_order_value(o)) for o in selection.orders]
    card = _card(AssistantFunction.REKAP_HARIAN, as_of, rows)
    if card.truncated:
        sentences.append(f"Menampilkan {len(card.rows)} dari {card.total_rows} pesanan.")
    return " ".join(sentences), card

def _answer_recap_focuses(recap, focuses, as_of, label) -> tuple[str, DataCard]:
    """
    several focuses: one sentence per focus, in the order focuses
    late orders are only counted in the warning, never listed
    AMBIL and DISIAPKAN are followed by the orders to prepare by status (`_prepare_sentences`);
    KEMBALI names its customers (`_return_sentence`)
    """
    today = _local_date(as_of)
    late_ids = {order.order_id for order in recap.terlambat}
    sentences: list[str] = []
    orders: list[OrderResult] = []
    late_warning, late_count = False, 0
    for focus in focuses:
        selection = select_recap(recap, focus, today)
        if focus == RecapFocus.KEMBALI:
            sentences.append(_return_sentence(selection, recap, label))
        else:
            sentences.append(_focused_sentences(selection, label)[0])
        if focus in (RecapFocus.AMBIL, RecapFocus.DISIAPKAN):
            sentences += _prepare_sentences(recap)
        orders += [order for order in selection.orders if order.order_id not in late_ids]
        late_warning, late_count = selection.late_warning, selection.late_count
    if late_warning:
        sentences.append(_late_warning(late_count))
    rows = [DataRow(label=_order_label(o), value=_order_value(o)) for o in orders]
    card = _card(AssistantFunction.REKAP_HARIAN, as_of, rows)
    if card.truncated:
        sentences.append(f"Menampilkan {len(card.rows)} dari {card.total_rows} pesanan.")
    return " ".join(sentences), card

def answer_orders_created(orders: list[OrderResult], day: date, as_of: datetime) -> tuple[str, DataCard]:
    """Answer and card for the orders created on `day` (K5): "2 pesanan masuk hari ini: Rudi H.
    (disiapkan), Nanda P. (diajukan)."; names with their status up to MAX_ROWS orders, otherwise
    only the count. One card row per order, in the order given (oldest first), at most MAX_ROWS.
    """
    label = _date_label(day, as_of)
    if not orders:
        text = f"Tidak ada pesanan yang masuk {label}."
    else:
        text = _sentence(f"{len(orders)} pesanan masuk {label}{_names_with_status_tail(orders)}")
    rows = [DataRow(label=_order_label(order), value=_order_value(order)) for order in orders]
    card = _card(AssistantFunction.REKAP_HARIAN, as_of, rows)
    if card.truncated:
        text += f" Menampilkan {len(card.rows)} dari {card.total_rows} pesanan."
    return text, card


def _single_order(order: OrderResult, as_of: datetime, active_only: bool) -> tuple[str, DataCard]:
    status = [_STATUS_WORDS[order.status]]
    if order.days_late:
        status.append(f"terlambat {order.days_late} hari")
    status.append(f"ambil {format_date(order.pickup_date)}")
    status.append(f"kembali {format_date(order.return_date)}")
    collateral = _collateral_text(order)

    sentences = [
        f"Pesanan {order.order_id} atas nama {order.customer_short}: {', '.join(status)}.",
        f"Jaminan {collateral}." if collateral else "Jaminan belum tercatat.",
    ]
    if active_only:
        sentences.append(_ACTIVE_ONLY_NOTE)

    # collateral first, so a long item list never pushes it off the card
    rows = [DataRow(label="Jaminan", value=collateral or "belum tercatat")]
    rows += [DataRow(label=ln.item_name, value=f"{ln.quantity} unit") for ln in order.lines]
    return " ".join(sentences), _card(AssistantFunction.CARI_PESANAN, as_of, rows)


def answer_orders(result: OrderSearchResult, as_of: datetime) -> tuple[str, DataCard]:
    """Answer and card for `cari_pesanan`, including collateral status.

    An empty result is a valid answer.
    """
    function = AssistantFunction.CARI_PESANAN
    if not result.orders:
        kind = "pesanan aktif" if result.active_only else "pesanan"
        sentence = f"Tidak ada {kind} yang cocok."
        if result.active_only:
            sentence += " " + _ACTIVE_ONLY_NOTE
        return sentence, _card(function, as_of, [])

    if result.total == 1 and len(result.orders) == 1:
        return _single_order(result.orders[0], as_of, result.active_only)

    kind = "pesanan aktif" if result.active_only else "pesanan"
    sentences = [f"Ditemukan {result.total} {kind}."]
    if result.total > len(result.orders):
        sentences.append(f"Menampilkan {len(result.orders)} dari {result.total} pesanan.")
    if result.active_only:
        sentences.append(_ACTIVE_ONLY_NOTE)
    rows = [
        DataRow(label=_order_label(o), value=_order_value(o, with_collateral=True))
        for o in result.orders
    ]
    return " ".join(sentences), _card(function, as_of, rows, total_rows=result.total)

# readiness of an order's items (rantai pesanan -> stok alat)
_CLOSED_WORDS = {
    OrderStatus.DIKEMBALIKAN: "sudah dikembalikan",
    OrderStatus.BATAL: "dibatalkan",
}

def answer_readiness(order: OrderResult, kind: ReadinessKind, items: list[ItemReadiness], others: list[OrderResult]) -> str:
    """One paragraph on whether the items of `order` are ready (decisions R2, R3).

    CHECK compares each item with the stock over the rental dates; the other kinds answer from the
    status. `others` are active orders with the same name, mentioned so the staff can ask for them.
    """
    head = f"pesanan {order.order_id} atas nama {order.customer_short}"
    sentences = {
        ReadinessKind.PREPARED: lambda: f"Alat {head} sudah disiapkan.",
        ReadinessKind.TAKEN: lambda:f"Alat {head} sudah diambil oleh pelanggan.",
        ReadinessKind.CHECK: lambda: _readiness_check(head, order, items),
        ReadinessKind.CLOSED: lambda: f"{head[0].upper()}{head[1:]} {_CLOSED_WORDS.get(order.status, 'sudah selesai')}, tidak perlu cek kesiapan alat.",
    }
    sentence = sentences[kind]()    
    if others:
        codes = ", ".join(o.order_id for o in others)
        sentence += f" Ada juga pesanan aktif lain atas nama {order.customer_short} ({codes}); pilih untuk cek kesiapannya."
    return sentence

def _readiness_check(head: str, order: OrderResult, items: list[ItemReadiness]) -> str:
    """Sentence for a DIAJUKAN order: enough, short by N, or not checkable, per item."""
    if not items:
        return f"{head[0].upper()}{head[1:]} tidak punya daftar alat untuk dicek."
    span = _range_label(order.pickup_date, order.return_date)
    short = [i for i in items if i.available is not None and not i.enough]
    unknown = [i for i in items if i.available is None]
    if not short and not unknown:
        return f"Alat {head} cukup untuk {span}."
    parts = [f"{i.item_name} kurang {i.needed - i.available} (butuh {i.needed}, tersedia {i.available})" for i in short]
    parts += [f"stok {i.item_name} belum bisa dicek" for i in unknown]
    return f"Alat {head} untuk {span} belum semua aman: " + "; ".join(parts) + "."

# anomalies
_ANOMALY_WORDS = {
    AnomalyKind.LATE_RETURN: "terlambat kembali",
    AnomalyKind.NOT_PICKED_UP: "belum diambil",
    AnomalyKind.NOT_PREPARED: "belum disiapkan",
    AnomalyKind.INCONSISTENT_STOCK: "stok tidak konsisten",
}


def _anomaly_summary(anomalies: list[Anomaly]) -> str:
    """"Ada 3 hal yang perlu dicek: 2 terlambat kembali, 1 belum diambil." with the counts per kind
    in the order of `AnomalyKind`, or the no-anomaly sentence for an empty list.
    """
    if not anomalies:
        return "Tidak ada yang perlu dicek hari ini."
    counts = [
        f"{sum(1 for a in anomalies if a.kind == kind)} {words}"
        for kind, words in _ANOMALY_WORDS.items()
        if any(a.kind == kind for a in anomalies)
    ]
    return f"Ada {len(anomalies)} hal yang perlu dicek: {', '.join(counts)}."


def answer_anomalies(
    anomalies: list[Anomaly], as_of: datetime, function: AssistantFunction
) -> tuple[str, DataCard]:
    """Answer and card for the anomaly list; `anomalies` are already sorted by `find_anomalies`.

    The answer counts the anomalies per kind, in the order of `AnomalyKind`. The card lists
    them in the given order. An empty list is a valid answer, not an error. `function` tags the
    card with the assistant function that asked for it.
    """
    if not anomalies:
        return _anomaly_summary(anomalies), _card(function, as_of, [])

    sentences = [_anomaly_summary(anomalies)]
    rows = [DataRow(label=a.label, value=a.detail) for a in anomalies]
    card = _card(function, as_of, rows)
    if card.truncated:
        sentences.append(f"Menampilkan {len(card.rows)} dari {card.total_rows} hal.")
    return " ".join(sentences), card


# briefing
def answer_briefing(
    recap: RecapResult, anomalies: list[Anomaly], as_of: datetime
) -> tuple[str, DataCard]:
    """Answer and card for `briefing`: today's recap and the anomaly list in one answer.

    The answer has the recap totals sentence (or "Tidak ada pesanan untuk hari ini." when the day
    is empty), then the anomaly sentence of `answer_anomalies`. Late orders get no sentence of
    their own because `late_returns` already reports them. The card lists the anomalies first,
    in the given order, then the recap orders that are not already among them, so the late orders
    are not repeated. It keeps at most `MAX_ROWS` rows; `total_rows` counts before truncation and
    a last sentence says how many were shown.
    """
    selection = select_recap(recap, None, _local_date(as_of))
    label = _date_label(recap.recap_date, as_of)
    recap_sentence = (
        f"Tidak ada pesanan untuk {label}." if selection.is_empty else _recap_summary(selection, label)
    )
    sentences = [recap_sentence, _anomaly_summary(anomalies)]

    listed = {a.label for a in anomalies}
    rows = [DataRow(label=a.label, value=a.detail) for a in anomalies]
    rows += [
        DataRow(label=_order_label(o), value=_order_value(o))
        for o in selection.orders
        if o.order_id not in listed
    ]
    card = _card(AssistantFunction.BRIEFING, as_of, rows)
    if card.truncated:
        sentences.append(f"Menampilkan {len(card.rows)} dari {card.total_rows} baris.")
    return " ".join(sentences), card


# kondisi_stok
_CONDITION_STATES = {
    StockCondition.KOTOR: "kotor",
    StockCondition.DICUCI: "sedang dicuci",
    StockCondition.RUSAK: "rusak",
    StockCondition.DIPERBAIKI: "sedang diperbaiki",
}


def _units_in(item: ItemStock, condition: StockCondition) -> int:
    return getattr(item, condition.value)


def _join_or(words: list[str]) -> str:
    if len(words) <= 2:
        return " atau ".join(words)
    return ", ".join(words[:-1]) + f", atau {words[-1]}"


def _condition_sentence(condition: StockCondition, items: list[ItemStock], subject: str = "alat") -> str:
    """"Ada 3 alat sedang dicuci: Tenda Borneo 4 (2 unit), SB Polar (1 unit)." for the items with
    units in `condition`, most units first (equal counts by name). More than `MAX_LISTED` items are
    only counted: "Ada 12 alat sedang dicuci, total 18 unit." `subject` names a group ("alat
    kategori Tenda").
    """
    counted = sorted(
        ((item.name, _units_in(item, condition)) for item in items if _units_in(item, condition) > 0),
        key=lambda pair: (-pair[1], pair[0]),
    )
    head = f"Ada {len(counted)} {subject} {_CONDITION_STATES[condition]}"
    if len(counted) > MAX_LISTED:
        return f"{head}, total {sum(units for _, units in counted)} unit."
    return f"{head}: " + ", ".join(f"{name} ({units} unit)" for name, units in counted) + "."


def _no_condition_sentence(conditions: list[StockCondition], asked: list[str], subject: str = "alat") -> str:
    """"Tidak ada alat yang sedang dicuci." for conditions without units; "Tidak ada unit Tenda Borneo 4
    yang kotor atau rusak." when the question named items.
    """
    if asked:
        subject = f"unit {_join_names(asked)}"
    states = [_CONDITION_STATES[condition] for condition in conditions]
    return f"Tidak ada {subject} yang {_join_or(states)}."


def answer_stock_condition(
    items: list[ItemStock],
    conditions: list[StockCondition],
    as_of: datetime,
    asked: list[str] | None = None,
    group: str | None = None,
) -> tuple[str, DataCard]:
    """Answer and card for `kondisi_stok`: the items with units in `conditions`.

    `items` are the candidates, already filtered to the items the question named (all active items
    when it named none); `asked` holds the names of the items the question named, used only to word
    the empty answer; `group` names the group the question asked about ("kategori Tenda"). The
    answer has one sentence per condition that has units, in the order of `conditions`, then one
    sentence for the conditions without units. A condition with more than `MAX_LISTED` items is
    only counted, and the answer ends with the stock menu hint. The card has one row per item
    with units in any of the conditions, most units first, label the item name and value the units
    per condition ("dicuci 2 unit"); `total_rows` counts every such item. An empty result is a valid
    answer, not an error.
    """
    function = AssistantFunction.KONDISI_STOK
    found = [c for c in conditions if any(_units_in(item, c) > 0 for item in items)]
    missing = [c for c in conditions if c not in found]
    subject = f"alat {group}" if group else "alat"
    sentences = [_condition_sentence(c, items, subject) for c in found]
    if missing:
        sentences.append(_no_condition_sentence(missing, asked or [], subject))
    if any(sum(_units_in(item, c) > 0 for item in items) > MAX_LISTED for c in found):
        sentences.append(STOCK_MENU_HINT)

    listed = sorted(
        ((item, sum(_units_in(item, c) for c in conditions)) for item in items),
        key=lambda pair: (-pair[1], pair[0].name),
    )
    rows = [
        DataRow(
            label=item.name,
            value=" · ".join(f"{c.value} {_units_in(item, c)} unit" for c in conditions if _units_in(item, c) > 0),
        )
        for item, units in listed
        if units > 0
    ]
    return " ".join(sentences), _card(function, as_of, rows)


# alternatives (POST-06)
_SAME_KIND = "jenis sama"
_SMALLER_CAPACITY = "kapasitas lebih kecil"


def answer_alternatives(alternatives: list[Alternative], for_name: str | None = None) -> str:
    """One sentence offering the alternatives, or "" when there are none. With `for_name` the
    sentence says which item they replace ("Alternatif untuk Tenda Kapasitas 4: ..."), for an
    answer that offers alternatives for more than one item.

    "Alternatif: Tenda Borneo 4 tersedia 3 unit, Tenda Monodome 2 tersedia 1 unit (kapasitas
    lebih kecil)." A smaller capacity is said so, because the customer may not fit. The units
    are those passed in `Alternative.ready`: ready now, or available on the asked date.
    """
    if not alternatives:
        return ""
    parts = []
    for alternative in alternatives:
        part = f"{alternative.name} tersedia {alternative.ready} unit"
        if _SMALLER_CAPACITY in alternative.reasons:
            part += f" ({_SMALLER_CAPACITY})"
        parts.append(part)
    head = f"Alternatif untuk {for_name}" if for_name else "Alternatif"
    return f"{head}: " + ", ".join(parts) + "."


def alternative_rows(alternatives: list[Alternative]) -> list[DataRow]:
    """Card rows for the alternatives, to append to the rows of the card they belong to.

    Label "Alternatif: <name>"; value the units and the reasons ("tersedia 3 unit · kapasitas
    sama · lebih murah"), without the always-true "jenis sama".
    """
    rows = []
    for alternative in alternatives:
        reasons = [r for r in alternative.reasons if r != _SAME_KIND]
        value = " · ".join([f"tersedia {alternative.ready} unit", *reasons])
        rows.append(DataRow(label=f"Alternatif: {alternative.name}", value=value))
    return rows


# clarify, rejected, error: one sentence each
def answer_clarify(reason: ClarifyReason, options: list[Option] | None = None) -> str:
    """One sentence asking the employee to clarify.

    With `options` the sentence asks to pick one of the buttons; without them it asks to
    rewrite the question. The buttons themselves are built by the caller.
    """
    pick = bool(options)
    match reason:
        case ClarifyReason.FUNGSI_RAGU:
            return (
                "Pertanyaannya belum jelas, pilih salah satu yang dimaksud."
                if pick
                else "Pertanyaannya belum jelas, coba tulis dengan kalimat lain."
            )
        case ClarifyReason.ALAT_TIDAK_DITEMUKAN:
            return (
                "Alat itu tidak ditemukan, apakah salah satu ini yang dimaksud?"
                if pick
                else "Alat itu tidak ditemukan, coba tulis nama alat yang lebih lengkap."
            )
        case ClarifyReason.ALAT_SANGAT_RAGU:
            return (
                "Nama alatnya belum jelas, pilih salah satu yang dimaksud."
                if pick
                else "Nama alatnya belum jelas, coba tulis nama alat yang lebih lengkap."
            )
        case ClarifyReason.ALAT_KOSONG:
            return "Alat apa yang ingin dicek?"
        case ClarifyReason.KODE_PESANAN_SALAH:
            return "Format kode pesanan belum sesuai, tulis ulang kodenya."
        case ClarifyReason.TANGGAL_TIDAK_JELAS:
            return (
                "Periodenya belum jelas, pilih salah satu periode."
                if pick
                else "Periodenya belum jelas, tulis tanggal awal dan akhirnya (maksimal 31 hari)."
            )
        case ClarifyReason.BUKAN_BAHASA_INDONESIA:
            return "Mohon tulis pertanyaan dalam bahasa Indonesia."


def answer_rejected(write_command: bool = False) -> str:
    """One sentence for questions outside the assistant's functions.

    `write_command=True` is for commands that would change data (the assistant only reads).
    """
    if write_command:
        return "Asisten hanya membaca data, gunakan menu terkait untuk mengubahnya."
    return (
        "Pertanyaan itu di luar kemampuan asisten, "
        "coba tanyakan stok, info alat, rekap harian, atau pesanan."
    )


def answer_error() -> str:
    """One sentence for when backend data could not be read."""
    return "Data belum bisa diambil, coba lagi."

def answer_name_shortened(asked: str, used: str) -> str:
    """Notice that no order matched the asked name and the orders shown are for a shorter one."""
    return f'Tidak ada pesanan atas nama "{asked}"; yang ditampilkan pesanan atas nama "{used}".'