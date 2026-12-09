"""Selection stage of the daily recap: decides WHAT is shown, never HOW it is phrased.

`select_recap` is a pure function (no I/O, no sentences). It takes the FS daily recap, the
focus the staff member asked about and today's date in WIB, and returns a `RecapSelection`:
the orders to list in display order and the counts the answer may quote.

The same selection is meant to feed both the template answer (`app/services/answer.py`) and,
later, the facts given to the LLM, so the template and the LLM follow one set of rules and
cannot disagree about which orders or numbers belong in the answer.

Groups, as FS builds them for the recap date D:
- `disiapkan`: pickup on D, not yet picked up.
- `diambil`: pickup on D, already picked up.
- `dikembalikan`: return date D.
- `terlambat`: return date before D and still out. FS counts it relative to D, so it is only
  correct when D is today; for any other date it is left out (no orders, no late sentence).

What each focus selects:
- TERLAMBAT: `terlambat`.
- AMBIL: `disiapkan` then `diambil`.
- KEMBALI: `dikembalikan`, then `terlambat` only when D is today and there are late orders.
- DISIAPKAN: `disiapkan`.
- no focus: every group, late orders first (late orders only when D is today).

The late warning applies only when D is today and the late total is above zero. Orders are
de-duplicated by order id: the first occurrence in display order wins.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from app.schemas.assistant_internal import OrderResult, RecapFocus, RecapResult


@dataclass(frozen=True)
class RecapSelection:
    """What the recap answer is built from.

    `orders` are in display order and already de-duplicated. The counts are the full totals
    reported by FS, not the length of `orders`. `late_count` is the late total, whether or not
    late orders are listed. `late_warning` says the late sentence applies. `is_empty` says
    there is nothing to report for the chosen focus, so the answer states that instead.
    """

    recap_date: date
    is_today: bool
    focus: RecapFocus | None
    orders: tuple[OrderResult, ...]
    disiapkan: int
    diambil: int
    dikembalikan: int
    late_count: int
    late_warning: bool
    is_empty: bool


def _merge_orders(*groups: Iterable[OrderResult]) -> tuple[OrderResult, ...]:
    """Concatenate groups in the given order, dropping repeated order ids."""
    seen: set[str] = set()
    merged: list[OrderResult] = []
    for group in groups:
        for order in group:
            if order.order_id not in seen:
                seen.add(order.order_id)
                merged.append(order)
    return tuple(merged)


def select_recap(recap: RecapResult, focus: RecapFocus | None, today: date) -> RecapSelection:
    """Select the orders and counts of `recap` for `focus`; `today` is the current date in WIB."""
    is_today = recap.recap_date == today
    late_warning = is_today and recap.total_terlambat > 0

    if focus is None:
        late_orders = recap.terlambat if is_today else ()
        orders = _merge_orders(late_orders, recap.disiapkan, recap.diambil, recap.dikembalikan)
        totals = [recap.total_disiapkan, recap.total_diambil, recap.total_dikembalikan]
        if is_today:
            totals.append(recap.total_terlambat)
        is_empty = not any(totals) and not orders
    elif focus == RecapFocus.TERLAMBAT:
        orders = _merge_orders(recap.terlambat)
        is_empty = not recap.total_terlambat and not orders
    elif focus == RecapFocus.AMBIL:
        orders = _merge_orders(recap.disiapkan, recap.diambil)
        is_empty = not (recap.total_disiapkan + recap.total_diambil) and not orders
    elif focus == RecapFocus.KEMBALI:
        orders = _merge_orders(recap.dikembalikan, recap.terlambat if late_warning else ())
        # Late orders listed after the returns do not make "nothing is due back" untrue.
        is_empty = not (recap.total_dikembalikan or recap.dikembalikan)
    else:
        orders = _merge_orders(recap.disiapkan)
        is_empty = not recap.total_disiapkan and not orders

    return RecapSelection(
        recap_date=recap.recap_date,
        is_today=is_today,
        focus=focus,
        orders=orders,
        disiapkan=recap.total_disiapkan,
        diambil=recap.total_diambil,
        dikembalikan=recap.total_dikembalikan,
        late_count=recap.total_terlambat,
        late_warning=late_warning,
        is_empty=is_empty,
    )
