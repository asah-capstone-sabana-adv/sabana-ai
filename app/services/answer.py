"""Template answers for the assistant (ASST-09).

Turns the filtered results from `fs_client` (shapes in `app/schemas/assistant_internal.py`)
into the `answer` sentence(s) and the `DataCard` of `AskResponse`. No backend or LLM calls.

Rules (design `docs/assistant/agentic_ai_brainstorm.md`, sections 8.2-8.5):
- `cari_stok` and `info_alat`: one sentence per item, at most `MAX_ITEMS` items. When more items
  were asked, the first five are answered and one extra sentence names the unchecked ones.
  An ambiguous mention shows every candidate (at most 3) as rows.
- `rekap_harian` and `cari_pesanan`: two or three sentences with the totals.
- Orders keep the order in which `fs_client` returns them (late first, then nearest action,
  history last); nothing is sorted again here. The only reordering is the recap, which merges
  its four lists as late, to prepare, picked up, returned, and drops repeated order ids.
- Late orders in the recap are counted by FS relative to the recap date. They are announced (as
  a warning) and listed only when the recap date is today in WIB; for any other date they are
  left out, because orders due today would wrongly look late for tomorrow.
- Cards hold at most `MAX_ROWS` rows; `total_rows` counts before truncation, `truncated` is set
  when rows were cut. Totals are computed here, never by an LLM.
- Customer names arrive already shortened (`OrderResult.customer_short`).
- `OrderSearchResult.active_only`: the answer says the history is not shown and suggests a
  fuller name.
"""

from collections.abc import Collection, Iterable
from datetime import date, datetime, timedelta, timezone
from enum import StrEnum

from app.schemas.assistant import AssistantFunction, DataCard, DataRow, Option
from app.schemas.assistant_internal import (
    CollateralStatus,
    CollateralType,
    ItemMatch,
    OrderResult,
    OrderSearchResult,
    OrderStatus,
    RecapFocus,
    RecapResult,
    StockOnDate,
    StockResult,
)
from app.schemas.extract import CatalogItem

MAX_ITEMS = 5
MAX_ROWS = 5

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


def _is_today(day: date, as_of: datetime) -> bool:
    """True when `day` is today for the staff member: `as_of` converted to WIB."""
    local = as_of.astimezone(WIB) if as_of.tzinfo else as_of
    return day == local.date()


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
        if not mention.item_ids:
            if mention.raw_name not in not_found:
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


def _merge_orders(*groups: Iterable[OrderResult]) -> list[OrderResult]:
    """Concatenate groups in the given order, dropping repeated order ids."""
    seen: set[str] = set()
    merged: list[OrderResult] = []
    for group in groups:
        for order in group:
            if order.order_id not in seen:
                seen.add(order.order_id)
                merged.append(order)
    return merged


def _late_warning(count: int) -> str:
    """Warning sentence for `count` late orders."""
    return f"PERINGATAN: {count} pesanan terlambat dikembalikan, segera hubungi pelanggannya."


def _focused_recap(
    recap: RecapResult, focus: RecapFocus, label: str, warn_late: bool
) -> tuple[list[str], list[OrderResult]]:
    """Sentences and orders of the group that `focus` names; the groups follow the FS daily recap.

    `warn_late` (recap date is today and there are late orders) only matters for KEMBALI: the late
    warning follows its sentence and the late orders are listed after the orders due back. TERLAMBAT
    already is the late group, so it never adds a warning.
    """
    if focus == RecapFocus.TERLAMBAT:
        count, orders = recap.total_terlambat, recap.terlambat
        found, empty = f"Terlambat dikembalikan per {label}: {count} pesanan.", f"Tidak ada pesanan terlambat per {label}."
    elif focus == RecapFocus.AMBIL:
        count = recap.total_disiapkan + recap.total_diambil
        orders = _merge_orders(recap.disiapkan, recap.diambil)
        found = (
            f"Pengambilan {label}: {count} pesanan, {recap.total_disiapkan} belum diambil "
            f"dan {recap.total_diambil} sudah diambil."
        )
        empty = f"Tidak ada pengambilan untuk {label}."
    elif focus == RecapFocus.KEMBALI:
        count = recap.total_dikembalikan
        orders = _merge_orders(recap.dikembalikan, recap.terlambat if warn_late else ())
        found, empty = f"Dijadwalkan kembali {label}: {count} pesanan.", f"Tidak ada pesanan yang dijadwalkan kembali {label}."
        sentences = [found if count or recap.dikembalikan else empty]
        if warn_late:
            sentences.append(_late_warning(recap.total_terlambat))
        return sentences, orders
    else:
        count, orders = recap.total_disiapkan, recap.disiapkan
        found, empty = f"Perlu disiapkan {label}: {count} pesanan.", f"Tidak ada pesanan yang perlu disiapkan {label}."
    if not count and not orders:
        return [empty], []
    return [found], _merge_orders(orders)


def answer_recap(
    recap: RecapResult, as_of: datetime, focus: RecapFocus | None = None
) -> tuple[str, DataCard]:
    """Answer and card for `rekap_harian`.

    Without `focus` every group is counted and listed (late orders first). With `focus` only its
    group is: TERLAMBAT `terlambat`, AMBIL `disiapkan` and `diambil` (pickup on the recap date),
    KEMBALI `dikembalikan` (plus the late orders when warned), DISIAPKAN `disiapkan`.

    Late orders are announced with a warning, and listed, only when the recap date is today in
    WIB: FS counts them relative to the recap date, so for another date they would be wrong.
    Counts in sentences are always the full counts; the card keeps at most `MAX_ROWS` rows.
    """
    label = _date_label(recap.recap_date, as_of)
    is_today = _is_today(recap.recap_date, as_of)
    warn_late = is_today and recap.total_terlambat > 0
    if focus is not None:
        sentences, orders = _focused_recap(recap, focus, label, warn_late)
    else:
        late_orders = recap.terlambat if is_today else ()
        orders = _merge_orders(late_orders, recap.disiapkan, recap.diambil, recap.dikembalikan)
        totals = [recap.total_disiapkan, recap.total_diambil, recap.total_dikembalikan]
        if is_today:
            totals.append(recap.total_terlambat)
        if not any(totals) and not orders:
            return f"Tidak ada pesanan untuk {label}.", _card(AssistantFunction.REKAP_HARIAN, as_of, [])
        summary = (
            f"Rekap {label}: {recap.total_disiapkan} pesanan perlu disiapkan, "
            f"{recap.total_diambil} sudah diambil, {recap.total_dikembalikan} dijadwalkan kembali."
        )
        sentences = [summary]
        if warn_late:
            sentences.append(_late_warning(recap.total_terlambat))
        elif is_today:
            sentences.append("Tidak ada pesanan yang terlambat.")
    rows = [DataRow(label=_order_label(o), value=_order_value(o)) for o in orders]
    card = _card(AssistantFunction.REKAP_HARIAN, as_of, rows)
    if card.truncated:
        sentences.append(f"Menampilkan {len(card.rows)} dari {card.total_rows} pesanan.")
    return " ".join(sentences), card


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