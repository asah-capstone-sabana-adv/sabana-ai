"""Tests for the FS client (`app/services/fs_client.py`, ASST-08).

FS is replaced by `httpx.MockTransport`. Response shapes come from `tests/fixtures/fs/`, which
copy the FS shapes including sensitive fields, so the whitelist can be checked.

The first five classes test the pure functions on their own; the rest test `FsClient`.
"""

import copy
import json
import logging
from datetime import date, timedelta
from pathlib import Path

import httpx
import pytest

from app.logger import logger
from app.schemas.assistant_internal import OrderStatus
from app.services.fs_client import (
    CREATED_ON_MAX_PAGES,
    FsClient,
    FsError,
    FsErrorKind,
    _FsOrder,
    booked_on,
    compute_ready,
    filter_by_name,
    shorten_name,
    to_order_result,
    urgency_key,
)

FIXTURES = Path(__file__).parent / "fixtures" / "fs"
BASE_URL = "http://fs.test/api/v1"
TOKEN = "token-asisten-RAHASIA"
TODAY = date(2026, 12, 5)
NOT_FOUND = {"code": "NOT_FOUND", "message": "tidak ada"}
SENSITIVE = ("Zulaikha Pratiwi", "Pratiwi", "081234567890", "WILAYAH-RAHASIA", "987654", "CATATAN", "PETUGAS-RAHASIA")


def load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def order_json(**changes) -> dict:
    """The order of `order_detail.json` with some fields replaced."""
    order = copy.deepcopy(load("order_detail.json")["data"])
    order.update(changes)
    return order


def fs_order(**changes) -> _FsOrder:
    return _FsOrder.model_validate(order_json(**changes))


def named(*names: str) -> list[_FsOrder]:
    return [fs_order(id=f"ORD-202612-{n:04}", customer_name=name) for n, name in enumerate(names, 1)]


def holding(item_id: str, quantity: int, status: str = "DIAMBIL") -> dict:
    return order_json(status=status, items=[{"item_id": item_id, "item_name": "alat", "quantity": quantity}])


def orders_page(orders: list[dict], total_pages: int = 1, total_items: int | None = None) -> dict:
    total = len(orders) if total_items is None else total_items
    return {"data": orders, "pagination": {"page": 1, "limit": 100, "total_items": total, "total_pages": total_pages}}


class FakeFs:
    """Mock FS backend. Route keys are paths below the base URL; the order list is keyed as
    "/orders?<status>&<page>". A value is a JSON body, a ready response, or an exception."""

    def __init__(self, routes: dict):
        self.routes = routes
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path.removeprefix("/api/v1")
        if path == "/orders":
            params = request.url.params
            path = f"/orders?{params.get('status', '')}&{params.get('page', '1')}"
        answer = self.routes.get(path)
        if answer is None:
            return httpx.Response(404, json=NOT_FOUND)
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, httpx.Response):
            return answer
        query = request.url.params.get("q")
        if query and "data" in answer:
            # Like FS: `q` is a case-insensitive substring of the code, name, or phone number.
            fields = ("id", "customer_name", "customer_phone")
            rows = [row for row in answer["data"]
                    if any(query.lower() in str(row.get(field, "")).lower() for field in fields)]
            answer = {**answer, "data": rows}
        return httpx.Response(200, json=answer)

    @property
    def client(self) -> FsClient:
        return FsClient(httpx.AsyncClient(transport=httpx.MockTransport(self)), BASE_URL)

    @property
    def paths(self) -> list[str]:
        return [request.url.path.removeprefix("/api/v1") for request in self.requests]


def stock_routes(taken: list[dict], preparing: list[dict] = ()) -> dict:
    return {
        "/items/TND-03": load("item_tnd03.json"),
        "/orders?DIAMBIL&1": orders_page(list(taken)),
        "/orders?DISIAPKAN&1": orders_page(list(preparing)),
    }


# Pure functions
class TestComputeReady:
    @pytest.mark.parametrize(
        "stok_tersedia, disewa, disiapkan, expected",
        [(10, 3, 2, 5), (4, 0, 0, 4), (5, 5, 0, 0), (2, 3, 1, 0), (0, 0, 0, 0)],
    )
    def test_rumus_ready(self, stok_tersedia, disewa, disiapkan, expected):
        assert compute_ready(stok_tersedia, disewa, disiapkan) == expected


def booking_json(item_id: str, quantity: int, pickup: str, back: str, status: str = "DISIAPKAN") -> dict:
    return order_json(
        status=status,
        pickup_date=pickup,
        return_date=back,
        items=[{"item_id": item_id, "item_name": "alat", "quantity": quantity}],
    )


def booking(item_id: str, quantity: int, pickup: str, back: str, status: str = "DISIAPKAN") -> _FsOrder:
    return _FsOrder.model_validate(booking_json(item_id, quantity, pickup, back, status))


class TestBookedOn:
    """TODAY is Saturday 2026-12-05."""

    def test_pesanan_menutupi_tanggal(self):
        orders = [booking("TND-03", 2, "2026-12-12", "2026-12-14")]

        assert booked_on(orders, "TND-03", date(2026, 12, 13), TODAY) == 2
        assert booked_on(orders, "TND-03", date(2026, 12, 15), TODAY) == 0
        assert booked_on(orders, "TND-03", date(2026, 12, 11), TODAY) == 0

    def test_hari_ambil_dan_hari_kembali_ikut(self):
        orders = [booking("TND-03", 2, "2026-12-12", "2026-12-14")]

        assert booked_on(orders, "TND-03", date(2026, 12, 12), TODAY) == 2
        assert booked_on(orders, "TND-03", date(2026, 12, 14), TODAY) == 2

    def test_hanya_alat_yang_ditanya_dan_dijumlahkan(self):
        orders = [
            booking("TND-03", 2, "2026-12-12", "2026-12-14"),
            booking("TND-03", 3, "2026-12-13", "2026-12-15", status="DIAMBIL"),
            booking("SB-01", 9, "2026-12-12", "2026-12-14"),
        ]

        assert booked_on(orders, "TND-03", date(2026, 12, 13), TODAY) == 5
        assert booked_on(orders, "SB-01", date(2026, 12, 13), TODAY) == 9

    def test_pesanan_telat_masih_di_luar(self):
        orders = [booking("TND-03", 2, "2026-12-01", "2026-12-03", status="DIAMBIL")]

        assert booked_on(orders, "TND-03", TODAY, TODAY) == 2
        assert booked_on(orders, "TND-03", date(2026, 12, 12), TODAY) == 2

    def test_diambil_yang_kembali_sebelum_tanggal_tidak_ikut(self):
        orders = [booking("TND-03", 2, "2026-12-04", "2026-12-07", status="DIAMBIL")]

        assert booked_on(orders, "TND-03", date(2026, 12, 6), TODAY) == 2
        assert booked_on(orders, "TND-03", date(2026, 12, 8), TODAY) == 0

    def test_disiapkan_yang_periodenya_lewat_tidak_ikut(self):
        orders = [booking("TND-03", 2, "2026-12-01", "2026-12-03", status="DISIAPKAN")]

        assert booked_on(orders, "TND-03", date(2026, 12, 12), TODAY) == 0

    def test_tanpa_pesanan(self):
        assert booked_on([], "TND-03", date(2026, 12, 12), TODAY) == 0


class TestShortenName:
    @pytest.mark.parametrize(
        "full_name, expected",
        [
            ("Rani Saputri", "Rani S."),
            ("Budi Santoso Wijaya", "Budi W."),
            ("Rani", "Rani"),
            ("  rani  saputri ", "rani s."),
            ("", ""),
            ("   ", ""),
        ],
    )
    def test_nama_dipendekkan(self, full_name, expected):
        assert shorten_name(full_name) == expected


class TestToOrderResult:
    def test_field_dipetakan(self):
        result = to_order_result(fs_order(), TODAY)

        assert (result.order_id, result.status, result.customer_short) == ("ORD-202612-0007", "DIAMBIL", "Zulaikha P.")
        assert (result.pickup_date, result.return_date) == (date(2026, 12, 1), date(2026, 12, 3))
        assert [(line.item_name, line.quantity) for line in result.lines] == [
            ("Tenda Contoh 4P", 2),
            ("Sleeping Bag Contoh", 1),
        ]
        assert (result.collateral_type, result.collateral_status) == ("KTP", "DITAHAN")

    def test_tanpa_jaminan_dan_barang(self):
        """Recap orders carry neither items nor collateral."""
        recap_order = load("recap_daily.json")["data"]["groups"]["disiapkan"][0]

        result = to_order_result(_FsOrder.model_validate(recap_order), TODAY)

        assert (result.lines, result.collateral_type, result.collateral_status) == ([], None, None)

    @pytest.mark.parametrize(
        "status, return_date, expected",
        [
            ("DIAMBIL", "2026-12-03", 2),
            ("DIAMBIL", "2026-12-05", None),
            ("DIAMBIL", "2026-12-06", None),
            ("DIKEMBALIKAN", "2026-12-01", None),
            ("DISIAPKAN", "2026-12-01", None),
        ],
    )
    def test_days_late(self, status, return_date, expected):
        result = to_order_result(fs_order(status=status, return_date=return_date), TODAY)

        assert result.days_late == expected

    def test_tanpa_data_pribadi(self):
        dumped = to_order_result(fs_order(), TODAY).model_dump_json()

        assert [text for text in SENSITIVE if text in dumped] == []


class TestFilterByName:
    @staticmethod
    def names(query: str, *candidates: str) -> list[str]:
        return [order.customer_name for order in filter_by_name(named(*candidates), query)]

    def test_awal_kata(self):
        assert self.names("rani", "Rani Saputri", "Maharani Putri", "Budi") == ["Rani Saputri"]

    def test_awal_kata_nama_belakang(self):
        assert self.names("SAPUT", "Rani Saputri", "Budi Santoso") == ["Rani Saputri"]

    def test_semua_kata_harus_cocok(self):
        assert self.names("rani sap", "Rani Saputri", "Rani Wijaya") == ["Rani Saputri"]

    def test_potongan_bebas_bila_awal_kata_kosong(self):
        assert self.names("rani", "Maharani Putri", "Budi") == ["Maharani Putri"]

    def test_potongan_bebas_semua_kata(self):
        assert self.names("hara tri", "Maharani Putri", "Maharani Dewi") == ["Maharani Putri"]

    def test_urutan_dipertahankan(self):
        assert self.names("rani", "Rani Wijaya", "Budi", "Rani Saputri") == ["Rani Wijaya", "Rani Saputri"]

    @pytest.mark.parametrize("query", ["12", "(", "r.ni"])
    def test_bukan_nama_dibuang(self, query):
        """FS also matches phone numbers and codes; regex characters are plain text."""
        assert self.names(query, "Rani Saputri", "Budi") == []


class TestUrgencyKey:
    def test_terlambat_dulu_lalu_pengambilan_terdekat(self):
        orders = [
            fs_order(id="AMBIL-8", status="DISIAPKAN", pickup_date="2026-12-08"),
            fs_order(id="TELAT-2", status="DIAMBIL", return_date="2026-12-03"),
            fs_order(id="AMBIL-6", status="DISIAPKAN", pickup_date="2026-12-06"),
            fs_order(id="TELAT-5", status="DIAMBIL", return_date="2026-11-30"),
        ]

        results = sorted((to_order_result(order, TODAY) for order in orders), key=urgency_key)

        assert [result.order_id for result in results] == ["TELAT-5", "TELAT-2", "AMBIL-6", "AMBIL-8"]

    def test_tanggal_tindakan_berikutnya(self):
        """A rented order is placed by its return date, a waiting order by its pickup date."""
        rows = [
            ("AMBIL-12", "DIAJUKAN", "2026-12-12", "2026-12-14"),
            ("SEWA-PANJANG", "DIAMBIL", "2026-11-20", "2026-12-20"),
            ("AMBIL-BESOK", "DISIAPKAN", "2026-12-06", "2026-12-08"),
            ("BALIK-HARI-INI", "DIAMBIL", "2026-12-01", "2026-12-05"),
            ("TELAT", "DIAMBIL", "2026-11-28", "2026-12-02"),
        ]
        orders = [fs_order(id=i, status=s, pickup_date=p, return_date=r) for i, s, p, r in rows]

        results = sorted((to_order_result(order, TODAY) for order in orders), key=urgency_key)

        assert [result.order_id for result in results] == [
            "TELAT", "BALIK-HARI-INI", "AMBIL-BESOK", "AMBIL-12", "SEWA-PANJANG",
        ]

    def test_arsip_di_bawah_aktif_dengan_urutan_masuk(self):
        """Returned and cancelled orders go below active ones and keep the order FS sent."""
        orders = [
            fs_order(id="KEMBALI-NOV", status="DIKEMBALIKAN", pickup_date="2026-11-08"),
            fs_order(id="AKTIF", status="DISIAPKAN", pickup_date="2026-12-06"),
            fs_order(id="BATAL-OKT", status="BATAL", pickup_date="2026-10-04"),
            fs_order(id="KEMBALI-DES", status="DIKEMBALIKAN", pickup_date="2026-12-01"),
        ]

        results = sorted((to_order_result(order, TODAY) for order in orders), key=urgency_key)

        assert [result.order_id for result in results] == ["AKTIF", "KEMBALI-NOV", "BATAL-OKT", "KEMBALI-DES"]


# FsClient
class TestStok:
    @pytest.mark.asyncio
    async def test_ready_dikurangi_disewa_dan_disiapkan(self):
        fs = FakeFs(stock_routes(taken=[holding("TND-03", 2), holding("SB-01", 9)],
                                 preparing=[holding("TND-03", 1, "DISIAPKAN")]))

        stock = (await fs.client.get_stock(["TND-03"], TOKEN))["TND-03"]

        assert (stock.name, stock.ready, stock.disewa, stock.disiapkan) == ("Tenda Contoh 4P", 5, 2, 1)
        assert (stock.total, stock.kotor, stock.dicuci, stock.rusak, stock.diperbaiki) == (12, 1, 1, 1, 1)

    @pytest.mark.asyncio
    async def test_ready_tidak_negatif(self):
        fs = FakeFs(stock_routes(taken=[holding("TND-03", 20)]))

        assert (await fs.client.get_stock(["TND-03"], TOKEN))["TND-03"].ready == 0

    @pytest.mark.asyncio
    async def test_alat_404_tidak_masuk_hasil(self):
        fs = FakeFs(stock_routes(taken=[]))

        assert list(await fs.client.get_stock(["TND-03", "XXX-99"], TOKEN)) == ["TND-03"]

    @pytest.mark.asyncio
    async def test_semua_halaman_pesanan_dibaca(self):
        routes = stock_routes(taken=[])
        routes["/orders?DIAMBIL&1"] = orders_page([holding("TND-03", 2)], total_pages=2)
        routes["/orders?DIAMBIL&2"] = orders_page([holding("TND-03", 3)], total_pages=2)
        fs = FakeFs(routes)

        stock = (await fs.client.get_stock(["TND-03"], TOKEN))["TND-03"]

        assert stock.disewa == 5
        lists = [request.url.params for request in fs.requests if request.url.path.endswith("/orders")]
        assert all((p["include_details"], p["limit"]) == ("true", "100") for p in lists)

    @pytest.mark.asyncio
    async def test_halaman_gagal_jadi_galat(self):
        """A partial order list would give a too-high ready."""
        routes = stock_routes(taken=[])
        routes["/orders?DIAMBIL&1"] = orders_page([holding("TND-03", 2)], total_pages=2)
        routes["/orders?DIAMBIL&2"] = httpx.Response(503)

        with pytest.raises(FsError) as caught:
            await FakeFs(routes).client.get_stock(["TND-03"], TOKEN)

        assert caught.value.kind == FsErrorKind.UNAVAILABLE

    @pytest.mark.asyncio
    async def test_lebih_dari_lima_halaman_incomplete(self):
        routes = stock_routes(taken=[])
        for number in range(1, 8):
            routes[f"/orders?DIAMBIL&{number}"] = orders_page([], total_pages=7)

        with pytest.raises(FsError) as caught:
            await FakeFs(routes).client.get_stock(["TND-03"], TOKEN)

        assert caught.value.kind == FsErrorKind.INCOMPLETE

    @pytest.mark.asyncio
    async def test_tanpa_alat_tidak_memanggil_fs(self):
        fs = FakeFs({})

        assert await fs.client.get_stock([], TOKEN) == {}
        assert fs.requests == []

    @pytest.mark.asyncio
    async def test_lebih_dari_lima_alat_ditolak(self):
        with pytest.raises(ValueError):
            await FakeFs({}).client.get_stock(["a", "b", "c", "d", "e", "f"], TOKEN)


class TestStokTanggal:
    """TND-03 has 8 units that are not dirty, being washed, broken, or in repair (fixture); TODAY is 2026-12-05."""

    DAY = date(2026, 12, 13)

    async def stock_on(self, taken=(), preparing=(), first=DAY, last=DAY, ids=("TND-03",)):
        fs = FakeFs(stock_routes(taken=list(taken), preparing=list(preparing)))
        result = await fs.client.get_stock_on(list(ids), first, last, TOKEN, TODAY)
        return result, fs

    @pytest.mark.asyncio
    async def test_tanpa_pesanan_semua_tersedia(self):
        result, _ = await self.stock_on()

        stock = result["TND-03"]
        assert (stock.name, stock.available, stock.booked, stock.stock_now) == ("Tenda Contoh 4P", 8, 0, 8)
        assert (stock.date_from, stock.date_to) == (self.DAY, self.DAY)

    @pytest.mark.asyncio
    async def test_pesanan_yang_menutupi_tanggal_mengurangi(self):
        preparing = [booking_json("TND-03", 3, "2026-12-12", "2026-12-14")]

        stock = (await self.stock_on(preparing=preparing))[0]["TND-03"]

        assert (stock.available, stock.booked) == (5, 3)

    @pytest.mark.asyncio
    async def test_pesanan_di_luar_tanggal_tidak_mengurangi(self):
        preparing = [booking_json("TND-03", 3, "2026-12-20", "2026-12-22")]

        assert (await self.stock_on(preparing=preparing))[0]["TND-03"].available == 8

    @pytest.mark.asyncio
    async def test_pesanan_telat_mengurangi(self):
        taken = [booking_json("TND-03", 2, "2026-12-01", "2026-12-03", status="DIAMBIL")]

        assert (await self.stock_on(taken=taken))[0]["TND-03"].available == 6

    @pytest.mark.asyncio
    async def test_rentang_memakai_hari_terpadat(self):
        preparing = [
            booking_json("TND-03", 3, "2026-12-12", "2026-12-13"),
            booking_json("TND-03", 4, "2026-12-14", "2026-12-14"),
        ]

        stock = (await self.stock_on(preparing=preparing, first=date(2026, 12, 12), last=date(2026, 12, 14)))[0]["TND-03"]

        assert (stock.available, stock.booked) == (4, 4)

    @pytest.mark.asyncio
    async def test_tidak_negatif(self):
        preparing = [booking_json("TND-03", 20, "2026-12-12", "2026-12-14")]

        assert (await self.stock_on(preparing=preparing))[0]["TND-03"].available == 0

    @pytest.mark.asyncio
    async def test_alat_404_tidak_masuk_hasil(self):
        result, _ = await self.stock_on(ids=("TND-03", "NONE-99"))

        assert list(result) == ["TND-03"]

    @pytest.mark.asyncio
    async def test_tanpa_panggilan_tambahan_dari_get_stock(self):
        _, fs = await self.stock_on()

        assert sorted(fs.paths) == ["/items/TND-03", "/orders", "/orders"]

    @pytest.mark.asyncio
    async def test_terlalu_banyak_alat(self):
        fs = FakeFs(stock_routes(taken=[]))

        with pytest.raises(ValueError):
            await fs.client.get_stock_on([f"A-{n}" for n in range(6)], self.DAY, self.DAY, TOKEN, TODAY)


class TestPesananPerKode:
    @pytest.mark.asyncio
    async def test_kode_lengkap_ditemukan(self):
        fs = FakeFs({"/orders/ORD-202612-0007": load("order_detail.json")})

        result = await fs.client.get_order("ORD-202612-0007", TOKEN, TODAY)

        assert (result.total, result.orders[0].order_id) == (1, "ORD-202612-0007")
        assert len(fs.requests) == 1

    @pytest.mark.asyncio
    async def test_kode_pendek_diisi_nol(self):
        fs = FakeFs({"/orders/ORD-202612-0007": load("order_detail.json")})

        result = await fs.client.get_order(" ord-202612-007 ", TOKEN, TODAY)

        assert result.total == 1
        assert fs.paths == ["/orders/ORD-202612-007", "/orders/ORD-202612-0007"]

    @pytest.mark.asyncio
    async def test_kode_tidak_ada_hasil_kosong(self):
        result = await FakeFs({}).client.get_order("ORD-202612-999", TOKEN, TODAY)

        assert (result.orders, result.total) == ([], 0)

    @pytest.mark.asyncio
    @pytest.mark.parametrize("code", ["..", "ORD/../items", "ORD-1?limit=100", ""])
    async def test_teks_aneh_tidak_dikirim(self, code):
        fs = FakeFs({})

        assert (await fs.client.get_order(code, TOKEN, TODAY)).total == 0
        assert fs.requests == []


class TestPesananPerNama:
    @staticmethod
    def fs_with(*orders: dict, status: str = "") -> FakeFs:
        return FakeFs({f"/orders?{status}&1": orders_page(list(orders))})

    @pytest.mark.asyncio
    async def test_cocok_nomor_hp_saja_dibuang(self):
        fs = self.fs_with(order_json(customer_name="Budi Santoso"))

        result = await fs.client.search_orders(TOKEN, TODAY, customer_name="1234")

        assert (result.orders, result.total) == ([], 0)

    @pytest.mark.asyncio
    async def test_cocok_awal_kata(self):
        fs = self.fs_with(
            order_json(id="ORD-202612-0001", customer_name="Maharani Putri"),
            order_json(id="ORD-202612-0002", customer_name="Rani Saputri"),
        )

        result = await fs.client.search_orders(TOKEN, TODAY, customer_name="Rani")

        assert [order.customer_short for order in result.orders] == ["Rani S."]

    @pytest.mark.asyncio
    async def test_lebih_dari_lima_dipotong_terlambat_dulu(self):
        orders = [order_json(id=f"AMBIL-{n}", status="DISIAPKAN", pickup_date=f"2026-12-{n:02}") for n in range(6, 12)]
        orders.append(order_json(id="TELAT", status="DIAMBIL", return_date="2026-12-01"))

        result = await self.fs_with(*orders).client.search_orders(TOKEN, TODAY, customer_name="zulaikha")

        assert result.total == 7
        assert [order.order_id for order in result.orders] == ["TELAT", "AMBIL-6", "AMBIL-7", "AMBIL-8", "AMBIL-9"]

    @pytest.mark.asyncio
    async def test_terlalu_banyak_riwayat_cari_aktif_saja(self):
        """A name matching more orders than can be read falls back to the active statuses."""
        fs = FakeFs({
            "/orders?&1": orders_page([], total_pages=25),
            "/orders?DIAJUKAN&1": orders_page([]),
            "/orders?DISIAPKAN&1": orders_page([order_json(id="AMBIL", status="DISIAPKAN", pickup_date="2026-12-06")]),
            "/orders?DIAMBIL&1": orders_page([order_json(id="TELAT", status="DIAMBIL", return_date="2026-12-01"),
                                              order_json(id="NOMOR-HP", customer_name="Budi Santoso")]),
        })

        result = await fs.client.search_orders(TOKEN, TODAY, customer_name="zulaikha")

        assert (result.active_only, result.total) == (True, 2)
        assert [order.order_id for order in result.orders] == ["TELAT", "AMBIL"]
        # One full search rejected, then one search per active status.
        assert len(fs.requests) == 4
        assert {request.url.params["q"] for request in fs.requests} == {"zulaikha"}

    @pytest.mark.asyncio
    async def test_hasil_lengkap_tidak_ditandai(self):
        result = await self.fs_with(order_json()).client.search_orders(TOKEN, TODAY, customer_name="zulaikha")

        assert result.active_only is False

    @pytest.mark.asyncio
    async def test_terlalu_banyak_dengan_status_tetap_galat(self):
        """With a status given there is nothing narrower to search."""
        fs = FakeFs({"/orders?DIKEMBALIKAN&1": orders_page([], total_pages=25)})

        with pytest.raises(FsError) as caught:
            await fs.client.search_orders(TOKEN, TODAY, status=OrderStatus.DIKEMBALIKAN, customer_name="zulaikha")

        assert caught.value.kind == FsErrorKind.INCOMPLETE
        assert len(fs.requests) == 1  # no fallback

    @pytest.mark.asyncio
    async def test_aktif_juga_terlalu_banyak_jadi_galat(self):
        routes = {f"/orders?{status}&1": orders_page([], total_pages=25) for status in ("", "DIAJUKAN", "DISIAPKAN", "DIAMBIL")}

        with pytest.raises(FsError) as caught:
            await FakeFs(routes).client.search_orders(TOKEN, TODAY, customer_name="zulaikha")

        assert caught.value.kind == FsErrorKind.INCOMPLETE

    @pytest.mark.asyncio
    async def test_nama_dan_status_dikirim(self):
        fs = self.fs_with(order_json(), status="DIAMBIL")

        await fs.client.search_orders(TOKEN, TODAY, status=OrderStatus.DIAMBIL, customer_name=" Zulaikha ")

        assert [request.url.params["q"] for request in fs.requests] == ["Zulaikha"]
        params = fs.requests[0].url.params
        assert (params["status"], params["include_details"]) == ("DIAMBIL", "true")


class TestKapitalNama:
    """FS compares `q` without regard to case, so the name is sent once, as typed."""

    @staticmethod
    async def search(name: str, *orders: dict):
        fs = FakeFs({"/orders?&1": orders_page(list(orders))})
        return await fs.client.search_orders(TOKEN, TODAY, customer_name=name), fs

    @pytest.mark.asyncio
    async def test_huruf_kecil_menemukan_nama_berkapital(self):
        result, fs = await self.search("budi santoso", order_json(customer_name="Budi Santoso"))

        assert result.total == 1
        assert [request.url.params["q"] for request in fs.requests] == ["budi santoso"]

    @pytest.mark.asyncio
    async def test_kapital_campur_ketemu_dengan_huruf_kecil(self):
        result, _ = await self.search("mcdonald", order_json(customer_name="Ronald McDonald"))

        assert result.total == 1


class TestPesananPerStatus:
    @pytest.mark.asyncio
    async def test_status_aktif_semua_halaman_diurutkan(self):
        first = [order_json(id=f"AMBIL-{n}", status="DIAMBIL", return_date=f"2026-12-{n:02}") for n in range(6, 11)]
        late = order_json(id="TELAT", status="DIAMBIL", return_date="2026-12-01")
        fs = FakeFs({
            "/orders?DIAMBIL&1": orders_page(first, total_pages=2),
            "/orders?DIAMBIL&2": orders_page([late], total_pages=2),
        })

        result = await fs.client.search_orders(TOKEN, TODAY, status=OrderStatus.DIAMBIL)

        assert (result.total, len(result.orders), result.orders[0].order_id) == (6, 5, "TELAT")

    @pytest.mark.asyncio
    async def test_status_arsip_satu_halaman_urutan_fs(self):
        orders = [order_json(id=f"BARU-{n}", status="DIKEMBALIKAN", pickup_date=f"2026-11-{30 - n}") for n in range(5)]
        fs = FakeFs({"/orders?DIKEMBALIKAN&1": orders_page(orders, total_pages=20, total_items=98)})

        result = await fs.client.search_orders(TOKEN, TODAY, status=OrderStatus.DIKEMBALIKAN)

        assert result.total == 98
        assert [order.order_id for order in result.orders] == [f"BARU-{n}" for n in range(5)]
        assert len(fs.requests) == 1
        assert fs.requests[0].url.params["limit"] == "5"

    @pytest.mark.asyncio
    async def test_tanpa_status_dan_nama_ditolak(self):
        with pytest.raises(ValueError):
            await FakeFs({}).client.search_orders(TOKEN, TODAY, customer_name="  ")


class TestRekap:
    @pytest.mark.asyncio
    async def test_ringkasan_dan_grup(self):
        fs = FakeFs({"/recaps/daily": load("recap_daily.json")})

        recap = await fs.client.get_recap(date(2026, 12, 5), TOKEN, TODAY)

        assert fs.requests[0].url.params["date"] == "2026-12-05"
        assert (recap.recap_date, recap.total_disiapkan, recap.total_diambil) == (date(2026, 12, 5), 1, 1)
        assert (recap.total_dikembalikan, recap.total_terlambat) == (0, 2)
        assert [order.customer_short for order in recap.disiapkan] == ["Zulaikha P."]
        assert [order.order_id for order in recap.terlambat] == ["ORD-202612-0001", "ORD-202612-0003"]

    @pytest.mark.asyncio
    async def test_route_hilang_jadi_galat(self):
        with pytest.raises(FsError) as caught:
            await FakeFs({}).client.get_recap(TODAY, TOKEN, TODAY)

        assert caught.value.kind == FsErrorKind.UNAVAILABLE


class TestSaringan:
    @pytest.mark.asyncio
    async def test_hasil_tanpa_data_pribadi(self):
        fs = FakeFs({
            "/orders/ORD-202612-0007": load("order_detail.json"),
            "/orders?&1": orders_page([order_json()]),
            "/recaps/daily": load("recap_daily.json"),
        })
        client = fs.client

        results = [
            await client.get_order("ORD-202612-0007", TOKEN, TODAY),
            await client.search_orders(TOKEN, TODAY, customer_name="Zulaikha"),
            await client.get_recap(TODAY, TOKEN, TODAY),
        ]

        dumped = "".join(result.model_dump_json() for result in results)
        assert "Zulaikha P." in dumped
        assert [text for text in SENSITIVE if text in dumped] == []


class TestGalat:
    @staticmethod
    async def error_of(answer) -> FsError:
        with pytest.raises(FsError) as caught:
            await FakeFs({"/orders/ORD-1": answer}).client.get_order("ORD-1", TOKEN, TODAY)
        return caught.value

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "status, kind",
        [(401, "auth"), (403, "auth"), (400, "invalid"), (422, "invalid"), (429, "unavailable"),
         (500, "unavailable"), (503, "unavailable")],
    )
    async def test_status_http(self, status, kind):
        error = await self.error_of(httpx.Response(status, json={"code": "X"}))

        assert (error.kind, error.status_code) == (kind, status)

    @pytest.mark.asyncio
    @pytest.mark.parametrize("failure", [httpx.ReadTimeout("lambat"), httpx.ConnectError("putus")])
    async def test_jaringan_unavailable(self, failure):
        assert (await self.error_of(failure)).kind == FsErrorKind.UNAVAILABLE

    @pytest.mark.asyncio
    async def test_json_rusak_unavailable(self):
        assert (await self.error_of(httpx.Response(200, content=b"<html>"))).kind == FsErrorKind.UNAVAILABLE

    @pytest.mark.asyncio
    @pytest.mark.parametrize("body", [{"data": {"id": "ORD-1"}}, {"oops": 1}, []])
    async def test_bentuk_berubah_unavailable(self, body):
        assert (await self.error_of(httpx.Response(200, json=body))).kind == FsErrorKind.UNAVAILABLE

    @pytest.mark.asyncio
    async def test_header_token_terkirim(self):
        fs = FakeFs(stock_routes(taken=[]))

        await fs.client.get_stock(["TND-03"], TOKEN)

        assert len(fs.requests) == 3
        assert all(request.headers["authorization"] == f"Bearer {TOKEN}" for request in fs.requests)

    @pytest.mark.asyncio
    async def test_token_dan_nama_tidak_masuk_log(self, caplog):
        messages: list[str] = []
        sink = logger.add(messages.append, level="DEBUG")
        try:
            with caplog.at_level(logging.DEBUG):
                found = FakeFs({"/orders?&1": orders_page([order_json()])})
                await found.client.search_orders(TOKEN, TODAY, customer_name="Zulaikha")
                broken = FakeFs({"/orders?&1": {"data": [{"customer_name": "Zulaikha"}]}})
                with pytest.raises(FsError):
                    await broken.client.search_orders(TOKEN, TODAY, customer_name="Zulaikha")
        finally:
            logger.remove(sink)

        logged = "".join(str(message) for message in messages) + caplog.text
        assert "fs GET /orders" in logged
        assert "Zulaikha" not in logged and TOKEN not in logged


def item_json(item_id: str, **changes) -> dict:
    """An entry of `GET /items`: the item of `item_tnd03.json` with some fields replaced."""
    item = copy.deepcopy(load("item_tnd03.json")["data"])
    item.update(item_id=item_id, name=f"Alat {item_id}", **changes)
    return item


def items_page(items: list[dict], total_pages: int = 1) -> dict:
    pagination = {"page": 1, "limit": 100, "total_items": len(items), "total_pages": total_pages}
    return {"data": items, "pagination": pagination, "meta": {"catalog_version": "2026-12-01T02:15:00.000Z"}}


def anomaly_routes(**overrides) -> dict:
    routes = {
        "/recaps/daily": load("recap_daily.json"),
        "/orders?DIAJUKAN&1": orders_page([order_json(id="ORD-AJUKAN", status="DIAJUKAN", pickup_date="2026-12-06")]),
        "/orders?DISIAPKAN&1": orders_page([order_json(id="ORD-SIAP", status="DISIAPKAN", pickup_date="2026-12-03")]),
        "/items": items_page([item_json("TND-03", total_stok=4, stok_kotor=3, stok_rusak=2), item_json("SB-01")]),
    }
    routes.update(overrides)
    return routes


class TestDataAnomali:
    @pytest.mark.asyncio
    async def test_empat_sumber_menjadi_satu_hasil(self):
        data = await FakeFs(anomaly_routes()).client.get_anomaly_data(TOKEN, TODAY)

        assert [order.order_id for order in data.late_orders] == ["ORD-202612-0001", "ORD-202612-0003"]
        assert [order.days_late for order in data.late_orders] == [(TODAY - order.return_date).days for order in data.late_orders]
        assert [(o.order_id, o.status, o.pickup_date) for o in data.pending_orders] == [
            ("ORD-AJUKAN", OrderStatus.DIAJUKAN, date(2026, 12, 6)),
            ("ORD-SIAP", OrderStatus.DISIAPKAN, date(2026, 12, 3)),
        ]
        assert [(i.item_id, i.total, i.kotor, i.dicuci, i.rusak, i.diperbaiki) for i in data.items] == [
            ("TND-03", 4, 3, 1, 2, 1), ("SB-01", 12, 1, 1, 1, 1),
        ]

    @pytest.mark.asyncio
    async def test_parameter_setiap_sumber(self):
        fs = FakeFs(anomaly_routes())

        await fs.client.get_anomaly_data(TOKEN, TODAY)

        params = {request.url.path.removeprefix("/api/v1"): dict(request.url.params) for request in fs.requests}
        assert params["/recaps/daily"] == {"date": "2026-12-05"}
        assert params["/items"] == {"is_active": "true", "page": "1", "limit": "100"}
        sent = [dict(request.url.params) for request in fs.requests if request.url.path.endswith("/orders")]
        submitted = next(p for p in sent if p["status"] == "DIAJUKAN")
        prepared = next(p for p in sent if p["status"] == "DISIAPKAN")
        assert submitted["include_details"] == prepared["include_details"] == "true"
        assert submitted["start_date"] == prepared["start_date"] == (TODAY - timedelta(days=14)).isoformat() == "2026-11-21"

    @pytest.mark.asyncio
    async def test_semua_halaman_alat_dibaca(self):
        pages = {"1": items_page([item_json("A-01")], total_pages=2), "2": items_page([item_json("A-02")], total_pages=2)}

        class PagedItems(FakeFs):
            def __call__(self, request):
                if request.url.path.endswith("/items"):
                    self.requests.append(request)
                    return httpx.Response(200, json=pages[request.url.params["page"]])
                return super().__call__(request)

        data = await PagedItems(anomaly_routes()).client.get_anomaly_data(TOKEN, TODAY)

        assert [item.item_id for item in data.items] == ["A-01", "A-02"]

    @pytest.mark.asyncio
    async def test_semua_kosong_hasil_sah(self):
        fs = FakeFs(anomaly_routes(**{
            "/recaps/daily": {"data": {"date": "2026-12-05",
                                       "summary": {"total_disiapkan": 0, "total_diambil": 0, "total_dikembalikan": 0, "total_terlambat": 0},
                                       "groups": {"disiapkan": [], "diambil": [], "dikembalikan": [], "terlambat": []}}},
            "/orders?DIAJUKAN&1": orders_page([]),
            "/orders?DISIAPKAN&1": orders_page([]),
            "/items": items_page([]),
        }))

        data = await fs.client.get_anomaly_data(TOKEN, TODAY)

        assert (data.late_orders, data.pending_orders, data.items) == ([], [], [])

    @pytest.mark.asyncio
    async def test_header_token_terkirim_di_semua_panggilan(self):
        fs = FakeFs(anomaly_routes())

        await fs.client.get_anomaly_data(TOKEN, TODAY)

        assert len(fs.requests) == 4
        assert all(request.headers["authorization"] == f"Bearer {TOKEN}" for request in fs.requests)

    @pytest.mark.asyncio
    async def test_hasil_tanpa_data_pribadi(self):
        data = await FakeFs(anomaly_routes()).client.get_anomaly_data(TOKEN, TODAY)

        dumped = data.model_dump_json()
        assert "Zulaikha P." in dumped
        assert [text for text in SENSITIVE if text in dumped] == []

    @pytest.mark.asyncio
    @pytest.mark.parametrize("route", ["/recaps/daily", "/orders?DIAJUKAN&1", "/orders?DISIAPKAN&1", "/items"])
    @pytest.mark.parametrize(
        "answer, kind",
        [(httpx.Response(503), "unavailable"), (httpx.Response(401, json={"code": "X"}), "auth"),
         (httpx.Response(422, json={"code": "X"}), "invalid"), (httpx.Response(200, content=b"<html>"), "unavailable"),
         (httpx.Response(200, json={"oops": 1}), "unavailable"), (httpx.ReadTimeout("lambat"), "unavailable")],
    )
    async def test_satu_sumber_gagal_seluruhnya_galat(self, route, answer, kind):
        """A missing source would hide anomalies, so no partial result is returned."""
        fs = FakeFs(anomaly_routes(**{route: answer}))

        with pytest.raises(FsError) as caught:
            await fs.client.get_anomaly_data(TOKEN, TODAY)

        assert caught.value.kind == kind

    @pytest.mark.asyncio
    @pytest.mark.parametrize("route", ["/orders?DIAJUKAN&1", "/orders?DISIAPKAN&1", "/items"])
    async def test_lebih_dari_lima_halaman_incomplete(self, route):
        body = items_page([], total_pages=7) if route == "/items" else orders_page([], total_pages=7)
        fs = FakeFs(anomaly_routes(**{route: body}))

        with pytest.raises(FsError) as caught:
            await fs.client.get_anomaly_data(TOKEN, TODAY)

        assert caught.value.kind == FsErrorKind.INCOMPLETE

    @pytest.mark.asyncio
    async def test_route_hilang_jadi_galat(self):
        routes = anomaly_routes()
        del routes["/items"]

        with pytest.raises(FsError) as caught:
            await FakeFs(routes).client.get_anomaly_data(TOKEN, TODAY)

        assert (caught.value.kind, caught.value.status_code) == (FsErrorKind.UNAVAILABLE, 404)


class TestDataBriefing:
    @pytest.mark.asyncio
    async def test_rekap_dan_data_anomali_dari_empat_pembacaan(self):
        fs = FakeFs(anomaly_routes())

        recap, data = await fs.client.get_briefing_data(TOKEN, TODAY)

        assert recap.recap_date == TODAY
        assert [order.order_id for order in recap.terlambat] == [order.order_id for order in data.late_orders]
        assert [order.order_id for order in data.pending_orders] == ["ORD-AJUKAN", "ORD-SIAP"]
        assert len(fs.requests) == 4
        assert [r.url.path.removeprefix("/api/v1") for r in fs.requests].count("/recaps/daily") == 1

    @pytest.mark.asyncio
    async def test_sama_dengan_get_anomaly_data(self):
        _, via_briefing = await FakeFs(anomaly_routes()).client.get_briefing_data(TOKEN, TODAY)
        via_anomaly = await FakeFs(anomaly_routes()).client.get_anomaly_data(TOKEN, TODAY)

        assert via_briefing == via_anomaly

    @pytest.mark.asyncio
    async def test_satu_sumber_gagal_seluruhnya_galat(self):
        fs = FakeFs(anomaly_routes(**{"/items": httpx.Response(503)}))

        with pytest.raises(FsError):
            await fs.client.get_briefing_data(TOKEN, TODAY)


class TestStokPerKondisi:
    @pytest.mark.asyncio
    async def test_hanya_daftar_alat_dibaca_dan_sama_dengan_data_anomali(self):
        fs = FakeFs(anomaly_routes())

        stocks = await fs.client.get_item_stocks(TOKEN)
        data = await FakeFs(anomaly_routes()).client.get_anomaly_data(TOKEN, TODAY)

        assert [request.url.path.removeprefix("/api/v1") for request in fs.requests] == ["/items"]
        assert dict(fs.requests[0].url.params) == {"is_active": "true", "page": "1", "limit": "100"}
        assert stocks == data.items

    @pytest.mark.asyncio
    async def test_daftar_kosong_hasil_sah(self):
        assert await FakeFs(anomaly_routes(**{"/items": items_page([])})).client.get_item_stocks(TOKEN) == []

    @pytest.mark.asyncio
    async def test_galat_fs_diteruskan(self):
        fs = FakeFs(anomaly_routes(**{"/items": httpx.Response(503)}))

        with pytest.raises(FsError):
            await fs.client.get_item_stocks(TOKEN)


def all_stock_routes(taken=(), preparing=(), items=None) -> dict:
    """Items TND-03 (8 units on the shelf) and SB-01 (3 units), plus the DIAMBIL and DISIAPKAN orders."""
    if items is None:
        items = [item_json("TND-03"), item_json("SB-01", total_stok=5, stok_tersedia=3)]
    return {
        "/items": items_page(items),
        "/orders?DIAMBIL&1": orders_page(list(taken)),
        "/orders?DISIAPKAN&1": orders_page(list(preparing)),
    }


class TestStokSemuaAlat:
    """`get_all_stock`: every active item, for all-items stock questions. TODAY is 2026-12-05."""

    @pytest.mark.asyncio
    async def test_ready_tiap_alat_dikurangi_disewa_dan_disiapkan(self):
        fs = FakeFs(all_stock_routes(
            taken=[holding("TND-03", 2), holding("SB-01", 1)],
            preparing=[holding("TND-03", 1, "DISIAPKAN")],
        ))

        stocks = await fs.client.get_all_stock(TOKEN, TODAY)

        assert [(s.item_id, s.ready, s.disewa, s.disiapkan, s.total) for s in stocks] == [
            ("TND-03", 5, 2, 1, 12), ("SB-01", 2, 1, 0, 5),
        ]
        assert (stocks[0].kotor, stocks[0].dicuci, stocks[0].rusak, stocks[0].diperbaiki) == (1, 1, 1, 1)

    @pytest.mark.asyncio
    async def test_ready_tidak_negatif(self):
        fs = FakeFs(all_stock_routes(taken=[holding("SB-01", 9)]))

        stocks = await fs.client.get_all_stock(TOKEN, TODAY)

        assert [s.ready for s in stocks] == [8, 0]

    @pytest.mark.asyncio
    async def test_tiga_sumber_dengan_parameternya(self):
        fs = FakeFs(all_stock_routes())

        await fs.client.get_all_stock(TOKEN, TODAY)

        assert sorted(fs.paths) == ["/items", "/orders", "/orders"]
        params = {request.url.path.removeprefix("/api/v1"): dict(request.url.params) for request in fs.requests}
        assert params["/items"] == {"is_active": "true", "page": "1", "limit": "100"}
        sent = [dict(request.url.params) for request in fs.requests if request.url.path.endswith("/orders")]
        assert sorted(p["status"] for p in sent) == ["DIAMBIL", "DISIAPKAN"]
        assert all(p["include_details"] == "true" for p in sent)

    @pytest.mark.asyncio
    async def test_rentang_memakai_hari_terpadat(self):
        preparing = [
            booking_json("TND-03", 3, "2026-12-12", "2026-12-13"),
            booking_json("TND-03", 6, "2026-12-14", "2026-12-14"),
            booking_json("SB-01", 1, "2026-12-20", "2026-12-21"),
        ]
        fs = FakeFs(all_stock_routes(preparing=preparing))

        stocks = await fs.client.get_all_stock(TOKEN, TODAY, date(2026, 12, 12), date(2026, 12, 14))

        assert [(s.item_id, s.ready) for s in stocks] == [("TND-03", 2), ("SB-01", 3)]

    @pytest.mark.asyncio
    async def test_rentang_menghitung_pesanan_telat(self):
        taken = [booking_json("SB-01", 2, "2026-12-01", "2026-12-03", status="DIAMBIL")]
        fs = FakeFs(all_stock_routes(taken=taken))

        stocks = await fs.client.get_all_stock(TOKEN, TODAY, date(2026, 12, 13), date(2026, 12, 13))

        assert [(s.item_id, s.ready) for s in stocks] == [("TND-03", 8), ("SB-01", 1)]

    @pytest.mark.asyncio
    async def test_daftar_kosong_hasil_sah(self):
        assert await FakeFs(all_stock_routes(items=[])).client.get_all_stock(TOKEN, TODAY) == []

    @pytest.mark.asyncio
    @pytest.mark.parametrize("route", ["/items", "/orders?DIAMBIL&1", "/orders?DISIAPKAN&1"])
    async def test_satu_sumber_gagal_seluruhnya_galat(self, route):
        fs = FakeFs({**all_stock_routes(), route: httpx.Response(503)})

        with pytest.raises(FsError) as caught:
            await fs.client.get_all_stock(TOKEN, TODAY)

        assert caught.value.kind == FsErrorKind.UNAVAILABLE

    @pytest.mark.asyncio
    async def test_hasil_tanpa_data_pribadi(self):
        fs = FakeFs(all_stock_routes(taken=[holding("TND-03", 1)]))

        stocks = await fs.client.get_all_stock(TOKEN, TODAY)

        dumped = "".join(s.model_dump_json() for s in stocks)
        assert [text for text in SENSITIVE if text in dumped] == []


class TestPesananMasuk:
    """K5: orders created on a day, filtered here by `created_at` in WIB."""

    @pytest.mark.asyncio
    async def test_saring_tanggal_dibuat_wib_urut_terlama(self):
        orders = [
            order_json(id="ORD-SORE", created_at="2026-12-05T09:00:00.000Z"),  # 16:00 WIB, 5 Des
            order_json(id="ORD-PAGI", created_at="2026-12-04T17:30:00.000Z"),  # 00:30 WIB, 5 Des
            order_json(id="ORD-KEMARIN", created_at="2026-12-04T16:59:00.000Z"),  # 23:59 WIB, 4 Des
            order_json(id="ORD-BESOK", created_at="2026-12-05T17:00:00.000Z"),  # 00:00 WIB, 6 Des
            order_json(id="ORD-TANPA", created_at=None),
        ]
        fs = FakeFs({"/orders?&1": orders_page(orders)})

        result = await fs.client.get_orders_created_on(TODAY, TOKEN, TODAY)

        assert [order.order_id for order in result] == ["ORD-PAGI", "ORD-SORE"]
        assert all("Pratiwi" not in order.customer_short for order in result)
        assert "status" not in fs.requests[0].url.params

    @pytest.mark.asyncio
    async def test_semua_halaman_dibaca(self):
        fs = FakeFs({
            "/orders?&1": orders_page([order_json(id="ORD-1", created_at="2026-12-05T01:00:00Z")], total_pages=2),
            "/orders?&2": orders_page([order_json(id="ORD-2", created_at="2026-12-05T02:00:00Z")], total_pages=2),
        })

        result = await fs.client.get_orders_created_on(TODAY, TOKEN, TODAY)

        assert [order.order_id for order in result] == ["ORD-1", "ORD-2"]

    @pytest.mark.asyncio
    async def test_tanpa_zona_waktu_dibaca_utc(self):
        fs = FakeFs({"/orders?&1": orders_page([order_json(id="ORD-1", created_at="2026-12-04T18:00:00")])})

        result = await fs.client.get_orders_created_on(TODAY, TOKEN, TODAY)

        assert [order.order_id for order in result] == ["ORD-1"]

    @pytest.mark.asyncio
    async def test_lebih_dari_lima_halaman_tetap_dibaca(self):
        """Unlike the other order lists, the whole list is read up to CREATED_ON_MAX_PAGES pages."""
        pages = CREATED_ON_MAX_PAGES
        fs = FakeFs({
            f"/orders?&{n}": orders_page([order_json(id=f"ORD-{n}", created_at="2026-12-05T01:00:00Z")],
                                         total_pages=pages)
            for n in range(1, pages + 1)
        })

        result = await fs.client.get_orders_created_on(TODAY, TOKEN, TODAY)

        assert len(result) == pages
        assert len(fs.requests) == pages

    @pytest.mark.asyncio
    async def test_terlalu_banyak_halaman_galat(self):
        fs = FakeFs({"/orders?&1": orders_page([], total_pages=CREATED_ON_MAX_PAGES + 1)})

        with pytest.raises(FsError) as caught:
            await fs.client.get_orders_created_on(TODAY, TOKEN, TODAY)

        assert caught.value.kind == FsErrorKind.INCOMPLETE
