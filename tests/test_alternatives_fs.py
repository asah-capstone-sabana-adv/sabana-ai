"""Availability built from `FsClient` results feeds `pick_alternatives` (ticket 7).

The fake FS (`httpx.MockTransport`) and its helpers come from `tests/test_fs_client.py`, so the
response shapes are the ones in `tests/fixtures/fs/`. No real backend is called.

The fake FS serves one item, TND-03. It therefore stands in for the candidate here, and the
requested (sold-out) item is TND-04, which is only used as the argument of `pick_alternatives`.
"""

from datetime import date

import pytest

from app.schemas.extract import CatalogItem
from app.services.alternatives import (
    availability_from_stock,
    availability_on_date,
    pick_alternatives,
    shortlist_candidates,
)
from tests.test_fs_client import (
    TODAY,
    TOKEN,
    FakeFs,
    booking_json,
    holding,
    stock_routes,
)

DAY = date(2026, 12, 13)

REQUESTED = CatalogItem(
    item_id="TND-04", name="Tenda Tendaki Borneo / Java 4", category="Tenda",
    capacity="4-5 Orang", price_per_day=40000,
)
CANDIDATE = CatalogItem(
    item_id="TND-03", name="Tenda Keluarga Malano 4.1 Hitam", category="Tenda",
    capacity="4-5 Orang", price_per_day=72000,
)
CATALOG = [REQUESTED, CANDIDATE]


@pytest.mark.asyncio
async def test_stok_sekarang_menjadi_availability():
    fs = FakeFs(stock_routes(taken=[holding("TND-03", 2)],
                             preparing=[holding("TND-03", 1, "DISIAPKAN")]))

    stocks = await fs.client.get_stock(["TND-03"], TOKEN)
    availability = availability_from_stock(stocks)

    assert availability == {"TND-03": 5}  # same numbers as TestStok in test_fs_client.py
    assert pick_alternatives(REQUESTED, CATALOG, availability) == ["TND-03"]


@pytest.mark.asyncio
async def test_stok_habis_tidak_dipilih():
    fs = FakeFs(stock_routes(taken=[holding("TND-03", 20)]))

    availability = availability_from_stock(await fs.client.get_stock(["TND-03"], TOKEN))

    assert availability == {"TND-03": 0}
    assert pick_alternatives(REQUESTED, CATALOG, availability) == []


@pytest.mark.asyncio
async def test_alat_404_tidak_ada_di_availability_dan_tidak_dipilih():
    fs = FakeFs(stock_routes(taken=[]))

    stocks = await fs.client.get_stock(["TND-03", "XXX-99"], TOKEN)
    availability = availability_from_stock(stocks)

    assert "XXX-99" not in availability
    unknown = CatalogItem(item_id="XXX-99", name="Tenda Tidak Ada", category="Tenda",
                          capacity="4-5 Orang")
    assert pick_alternatives(REQUESTED, [*CATALOG, unknown], availability) == ["TND-03"]


@pytest.mark.asyncio
async def test_stok_pada_tanggal_menjadi_availability():
    preparing = [booking_json("TND-03", 3, "2026-12-12", "2026-12-14")]
    fs = FakeFs(stock_routes(taken=[], preparing=preparing))

    stocks = await fs.client.get_stock_on(["TND-03"], DAY, DAY, TOKEN, TODAY)
    availability = availability_on_date(stocks)

    assert availability == {"TND-03": 5}  # 8 not broken or dirty, 3 booked that day
    assert pick_alternatives(REQUESTED, CATALOG, availability) == ["TND-03"]


@pytest.mark.asyncio
async def test_tanggal_penuh_dipesan_tidak_dipilih():
    preparing = [booking_json("TND-03", 20, "2026-12-12", "2026-12-14")]
    fs = FakeFs(stock_routes(taken=[], preparing=preparing))

    availability = availability_on_date(
        await fs.client.get_stock_on(["TND-03"], DAY, DAY, TOKEN, TODAY)
    )

    assert availability == {"TND-03": 0}
    assert pick_alternatives(REQUESTED, CATALOG, availability) == []


@pytest.mark.asyncio
async def test_shortlist_tidak_melebihi_batas_fs():
    """FsClient rejects more than 5 items per call, the shortlist stops at 4."""
    many = [CatalogItem(item_id=f"TND-{n:02}", name=f"Tenda Contoh {n}", category="Tenda",
                        capacity="4-5 Orang") for n in range(10, 20)]

    shortlist = shortlist_candidates(REQUESTED, [REQUESTED, *many])
    fs = FakeFs(stock_routes(taken=[]))

    assert len(shortlist) == 4
    with pytest.raises(ValueError):
        await fs.client.get_stock([*shortlist, "TND-03", "TND-04"], TOKEN)