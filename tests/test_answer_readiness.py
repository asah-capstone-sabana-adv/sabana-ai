"""Sentence on whether an order's items are ready (rantai pesanan -> stok alat, R2, R3)."""

from datetime import date

import pytest

from app.schemas.assistant_internal import OrderResult, OrderStatus
from app.services.answer import answer_name_shortened, answer_readiness
from app.services.order_chain import ItemReadiness, ReadinessKind

HEAD = "pesanan ORD-202612-0007 atas nama Rudi H."


def order(status=OrderStatus.DIAJUKAN, order_id="ORD-202612-0007"):
    return OrderResult(order_id=order_id, status=status, customer_short="Rudi H.",
                       pickup_date=date(2026, 12, 20), return_date=date(2026, 12, 22))


@pytest.mark.parametrize(
    ("status", "kind", "expected"),
    [
        (OrderStatus.DISIAPKAN, ReadinessKind.PREPARED, f"Alat {HEAD} sudah disiapkan."),
        (OrderStatus.DIAMBIL, ReadinessKind.TAKEN, f"Alat {HEAD} sudah diambil oleh pelanggan."),
        (OrderStatus.DIKEMBALIKAN, ReadinessKind.CLOSED,
         "Pesanan ORD-202612-0007 atas nama Rudi H. sudah dikembalikan, tidak perlu cek kesiapan alat."),
        (OrderStatus.BATAL, ReadinessKind.CLOSED,
         "Pesanan ORD-202612-0007 atas nama Rudi H. dibatalkan, tidak perlu cek kesiapan alat."),
    ],
)
def test_kind_answered_from_status(status, kind, expected):
    assert answer_readiness(order(status), kind, [], []) == expected


def test_check_all_enough():
    items = [ItemReadiness("Tenda 4 orang", 1, 3), ItemReadiness("Carrier 60L", 2, 2)]
    assert answer_readiness(order(), ReadinessKind.CHECK, items, []) == f"Alat {HEAD} cukup untuk 20-22 Des."


def test_check_names_only_short_and_unknown_items():
    items = [ItemReadiness("Tenda 4 orang", 1, 3), ItemReadiness("Carrier 60L", 2, 1),
             ItemReadiness("Alat lama", 1, None)]
    assert answer_readiness(order(), ReadinessKind.CHECK, items, []) == (
        f"Alat {HEAD} untuk 20-22 Des belum semua aman: Carrier 60L kurang 1 (butuh 2, tersedia 1); "
        "stok Alat lama belum bisa dicek."
    )


def test_check_without_items_starts_with_a_capital():
    assert answer_readiness(order(), ReadinessKind.CHECK, [], []) == (
        "Pesanan ORD-202612-0007 atas nama Rudi H. tidak punya daftar alat untuk dicek."
    )


def test_other_orders_with_the_same_name_are_mentioned():
    others = [order(order_id="ORD-202612-0009"), order(OrderStatus.DISIAPKAN, order_id="ORD-202612-0011")]
    sentence = answer_readiness(order(OrderStatus.DISIAPKAN), ReadinessKind.PREPARED, [], others)
    assert sentence == (
        f"Alat {HEAD} sudah disiapkan. Ada juga pesanan aktif lain atas nama Rudi H. "
        "(ORD-202612-0009, ORD-202612-0011); pilih untuk cek kesiapannya."
    )


def test_shortened_name_notice():
    assert answer_name_shortened("rudi alatnya", "rudi") == (
        'Tidak ada pesanan atas nama "rudi alatnya"; yang ditampilkan pesanan atas nama "rudi".'
    )
