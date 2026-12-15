"""Chain from an order to the stock of its items (decisions R1-R3)."""

from datetime import date

import pytest

from app.schemas.assistant_internal import (
    OrderLine,
    OrderResult,
    OrderSearchResult,
    OrderStatus,
    StockOnDate,
)
from app.services.order_chain import (
    MAX_ORDERS_SHOWN,
    ItemReadiness,
    OrderPick,
    ReadinessKind,
    order_readiness,
    pick_orders,
    readiness_kind,
    wants_readiness,
)

PICKUP, RETURN = date(2026, 12, 20), date(2026, 12, 22)


def order(status=OrderStatus.DIAJUKAN, lines=(), order_id="ORD-202612-0007", name="Rudi H."):
    return OrderResult(order_id=order_id, status=status, customer_short=name, pickup_date=PICKUP,
                       return_date=RETURN, lines=list(lines))


def line(item_id, name, quantity):
    return OrderLine(item_id=item_id, item_name=name, quantity=quantity)


def stock(item_id, available):
    return StockOnDate(item_id=item_id, name=item_id, date_from=PICKUP, date_to=RETURN, available=available,
                       booked=0, stock_now=available)


# ---------- readiness_kind (R3) ----------
@pytest.mark.parametrize(
    ("status", "kind"),
    [
        (OrderStatus.DIAJUKAN, ReadinessKind.CHECK),
        (OrderStatus.DISIAPKAN, ReadinessKind.PREPARED),
        (OrderStatus.DIAMBIL, ReadinessKind.TAKEN),
        (OrderStatus.DIKEMBALIKAN, ReadinessKind.CLOSED),
        (OrderStatus.BATAL, ReadinessKind.CLOSED),
    ],
)
def test_readiness_kind_follows_status(status, kind):
    assert readiness_kind(order(status)) == kind


# ---------- order_readiness ----------
def test_enough_and_short_items():
    o = order(lines=[line("TND-04", "Tenda 4 orang", 1), line("CRR-60", "Carrier 60L", 2)])
    result = order_readiness(o, {"TND-04": stock("TND-04", 3), "CRR-60": stock("CRR-60", 1)})
    assert result == [ItemReadiness("Tenda 4 orang", 1, 3), ItemReadiness("Carrier 60L", 2, 1)]
    assert [r.enough for r in result] == [True, False]


def test_exactly_enough_is_enough():
    o = order(lines=[line("TND-04", "Tenda 4 orang", 2)])
    assert order_readiness(o, {"TND-04": stock("TND-04", 2)})[0].enough is True


def test_lines_of_the_same_item_are_added_up_in_first_line_order():
    o = order(lines=[line("SB-01", "Sleeping Bag", 1), line("TND-04", "Tenda 4 orang", 1),
                     line("SB-01", "Sleeping Bag", 2)])
    result = order_readiness(o, {"SB-01": stock("SB-01", 2), "TND-04": stock("TND-04", 1)})
    assert result == [ItemReadiness("Sleeping Bag", 3, 2), ItemReadiness("Tenda 4 orang", 1, 1)]


def test_missing_stock_or_item_id_is_unknown_not_enough():
    o = order(lines=[line("TND-04", "Tenda 4 orang", 1), OrderLine(item_name="Alat lama", quantity=1)])
    result = order_readiness(o, {})
    assert result == [ItemReadiness("Tenda 4 orang", 1, None), ItemReadiness("Alat lama", 1, None)]
    assert not any(r.enough for r in result)


def test_order_without_lines():
    assert order_readiness(order(lines=[]), {}) == []


# ---------- pick_orders (R2) ----------
def result(*orders):
    return OrderSearchResult(orders=list(orders), total=len(orders))


def test_one_active_order():
    a = order(order_id="ORD-1")
    assert pick_orders(result(a)) == OrderPick(main=a, others=[])


def test_more_active_orders_main_first_and_at_most_two_shown():
    a, b, c = order(order_id="ORD-1"), order(OrderStatus.DISIAPKAN, order_id="ORD-2"), order(order_id="ORD-3")
    pick = pick_orders(result(a, b, c))
    assert pick.main == a
    assert pick.others == [b]
    assert 1 + len(pick.others) == MAX_ORDERS_SHOWN


def test_inactive_orders_are_skipped():
    done = order(OrderStatus.DIKEMBALIKAN, order_id="ORD-0")
    a = order(order_id="ORD-1")
    assert pick_orders(result(done, a)) == OrderPick(main=a, others=[])


def test_no_active_order():
    done = order(OrderStatus.BATAL, order_id="ORD-0")
    assert pick_orders(result(done)) == OrderPick(main=None, others=[])
    assert pick_orders(result()) == OrderPick(main=None, others=[])


# ---------- wants_readiness (R1a) ----------
@pytest.mark.parametrize(
    "question",
    [
        "pesanan Rudi alatnya ready semua ga?",
        "pesanan saya atas nama pria solo apakah sudah siap?",
        "ORD-202612-0007 stoknya cukup ga",
        "alat pesanan Sari masih ada?",
        "pesanan Dimas barangnya tersedia semua?",
    ],
)
def test_wants_readiness_true(question):
    assert wants_readiness(question) is True


@pytest.mark.parametrize(
    "question",
    [
        "pesanan Rudi gimana",
        "ORD-202612-0007 udah diambil belum",
        "status pesanan atas nama Sari",
        "Rudi jaminannya apa",
    ],
)
def test_wants_readiness_false(question):
    assert wants_readiness(question) is False
