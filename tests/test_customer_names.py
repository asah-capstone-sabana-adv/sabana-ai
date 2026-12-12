"""`customer_names` collects the short customer names of a result so the tracer can hide them."""

from datetime import date

from app.schemas.assistant_internal import (
    OrderResult,
    OrderSearchResult,
    OrderStatus,
    RecapResult,
)
from app.services.assistant import customer_names


def order(code: str, name: str, status: OrderStatus = OrderStatus.DISIAPKAN) -> OrderResult:
    return OrderResult(
        order_id=code, status=status, customer_short=name,
        pickup_date=date(2026, 12, 12), return_date=date(2026, 12, 14),
    )


def recap(**groups) -> RecapResult:
    return RecapResult(
        recap_date=date(2026, 12, 12), total_disiapkan=0, total_diambil=0,
        total_dikembalikan=0, total_terlambat=0, **groups,
    )


def test_tanpa_fakta_tidak_ada_nama():
    assert customer_names(None) == []


def test_pencarian_pesanan_mengumpulkan_nama_pesanannya():
    facts = OrderSearchResult(orders=[order("ORD-1", "Rani S."), order("ORD-2", "Budi A.")], total=2)

    assert customer_names(facts) == ["Rani S.", "Budi A."]


def test_pencarian_tanpa_pesanan_kosong():
    assert customer_names(OrderSearchResult(orders=[], total=0)) == []


def test_rekap_mengumpulkan_nama_dari_keempat_daftar():
    facts = recap(
        disiapkan=[order("ORD-1", "Rani S.")],
        diambil=[order("ORD-2", "Budi A.", OrderStatus.DIAMBIL)],
        dikembalikan=[order("ORD-3", "Citra D.", OrderStatus.DIKEMBALIKAN)],
        terlambat=[order("ORD-4", "Doni E.", OrderStatus.DIAMBIL)],
    )

    assert sorted(customer_names(facts)) == ["Budi A.", "Citra D.", "Doni E.", "Rani S."]


def test_nama_yang_sama_hanya_sekali():
    facts = recap(
        disiapkan=[order("ORD-1", "Rani S.")],
        terlambat=[order("ORD-2", "Rani S.", OrderStatus.DIAMBIL), order("ORD-3", "Budi A.", OrderStatus.DIAMBIL)],
    )

    assert customer_names(facts) == ["Rani S.", "Budi A."]


def test_rekap_kosong_tanpa_nama():
    assert customer_names(recap()) == []
