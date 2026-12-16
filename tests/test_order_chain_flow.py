"""The order-to-stock chain through the whole assistant (decisions R1-R3, option i, R1b, P-a), and
the notice when the customer name was shortened (option c, part b).

FS is an in-memory fake that serves orders (searched by name and status) and items (stock), so a
question such as "pesanan atas nama Rudi alatnya ready semua?" runs the real order search, the
readiness chain, and the templates. Today is 2 Des 2026 (`NOW` of the API tests).
"""

import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.intent.router import RouteResult, get_router
from app.main import app
from app.matching.ranker import get_ranker
from app.routers.assistant import get_assistant_deps
from app.schemas.assistant import AssistantFunction
from app.services.assistant import AssistantDeps
from app.services.fs_client import FsClient
from tests.fakes import FakeGate, text_reply, tool_reply
from tests.test_assistant_api import HEADERS, NOW, URL, FixedRouter, body

client = TestClient(app)

ORDERS_ROUTER = FixedRouter(RouteResult("dijawab", AssistantFunction.CARI_PESANAN, 0.95, [("cari_pesanan", 0.95)]))


def fs_order(order_id, status, name="Rudi Hartono", pickup="2026-12-05", ret="2026-12-07", items=()):
    return {"id": order_id, "status": status, "customer_name": name, "pickup_date": pickup, "return_date": ret,
            "items": [{"item_id": i, "item_name": n, "quantity": q} for i, n, q in items]}


SNAPSHOT = Path("data/catalog/catalog_snapshot.json")

TENT = ("TND-03", "Tenda Kapasitas 4", 2)
BAG = ("TDR-01", "Sleeping Bag Polar Standar", 3)


class ChainFs:
    """Orders and items in memory; `GET /orders` filters by `status` and `q` (name), `GET /items/{id}`
    returns the item's stock. Every request is kept."""

    def __init__(self, orders, stock):
        self.orders = orders
        self.stock = stock  # item_id -> units on hand
        self.requests: list[httpx.Request] = []

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path.removeprefix("/api/v1")
        if path == "/orders":
            status, q = request.url.params.get("status"), (request.url.params.get("q") or "").lower()
            rows = [o for o in self.orders if (not status or o["status"] == status) and q in o["customer_name"].lower()]
            return httpx.Response(200, json={"data": rows, "pagination": {
                "page": 1, "limit": 100, "total_items": len(rows), "total_pages": 1 if rows else 0}})
        if path.startswith("/orders/"):
            found = [o for o in self.orders if o["id"] == path.split("/")[-1]]
            return httpx.Response(200, json={"data": found[0]}) if found else httpx.Response(404, json={})
        if path.startswith("/items/"):
            item_id = path.split("/")[-1]
            if item_id not in self.stock:
                return httpx.Response(404, json={})
            units = self.stock[item_id]
            return httpx.Response(200, json={"data": {"item_id": item_id, "name": item_id, "total_stok": units,
                                                      "stok_tersedia": units}})
        return httpx.Response(404, json={})

    def item_reads(self) -> int:
        return sum(r.url.path.startswith("/api/v1/items/") for r in self.requests)


@pytest.fixture
def serve():
    def install(fs: ChainFs, **changes):
        deps = AssistantDeps(
            router=ORDERS_ROUTER, matcher=get_ranker(),
            fs=FsClient(httpx.AsyncClient(transport=httpx.MockTransport(fs)), "http://fs.test/api/v1"),
            gate=None, llm_enabled=False, deadline_s=9.0, now=lambda: NOW,
        )
        app.dependency_overrides[get_assistant_deps] = lambda: AssistantDeps(**{**deps.__dict__, **changes})
        return fs

    yield install
    app.dependency_overrides.pop(get_assistant_deps, None)


def ask(question: str, **extra) -> dict:
    response = client.post(URL, json=body(question, **extra), headers=HEADERS)
    assert response.status_code == 200
    return response.json()


READY_Q = "pesanan atas nama Rudi alatnya ready semua?"  # "alatnya" ends the name: the name read is "Rudi"
# SHORT_READY_Q reads the name "Rudi Ganteng"; FS has no such customer, so the search is retried as "Rudi"
SHORT_READY_Q = "pesanan atas nama Rudi Ganteng alatnya ready semua?"
SHORTENED = 'Tidak ada pesanan atas nama "Rudi Ganteng"; yang ditampilkan pesanan atas nama "Rudi".'


# ---------- R1a + R3 ----------
def test_submitted_order_with_enough_stock(serve):
    serve(ChainFs([fs_order("ORD-202612-0007", "DIAJUKAN", items=[TENT, BAG])], {"TND-03": 5, "TDR-01": 4}))
    data = ask(READY_Q)
    assert data["status"] == "answered"
    assert data["answer"].endswith("Alat pesanan ORD-202612-0007 atas nama Rudi H. cukup untuk 5-7 Des.")
    assert "\n\n" in data["answer"]  # order paragraph first, readiness paragraph after
    assert data["data"]["function"] == "cari_pesanan"


def test_submitted_order_short_of_one_item(serve):
    serve(ChainFs([fs_order("ORD-202612-0007", "DIAJUKAN", items=[TENT, BAG])], {"TND-03": 5, "TDR-01": 1}))
    data = ask(READY_Q)
    assert "Sleeping Bag Polar Standar kurang 2 (butuh 3, tersedia 1)" in data["answer"]
    assert "Tenda Kapasitas 4" not in data["answer"].split("\n\n")[-1]  # only the short item is named


def test_prepared_order_does_not_read_stock(serve):
    fs = serve(ChainFs([fs_order("ORD-202612-0007", "DISIAPKAN", items=[TENT])], {"TND-03": 5}))
    data = ask(READY_Q)
    assert data["answer"].endswith("Alat pesanan ORD-202612-0007 atas nama Rudi H. sudah disiapkan.")
    assert fs.item_reads() == 0  # its units are already set aside; reading stock would count them twice


def test_taken_order_answers_from_status(serve):
    serve(ChainFs([fs_order("ORD-202612-0007", "DIAMBIL", items=[TENT])], {"TND-03": 5}))
    assert ask(READY_Q)["answer"].endswith("sudah diambil oleh pelanggan.")


def test_pickup_already_passed_checks_from_today(serve):
    order = fs_order("ORD-202612-0007", "DIAJUKAN", pickup="2026-11-30", ret="2026-12-04", items=[TENT])
    serve(ChainFs([order], {"TND-03": 5}))
    assert "cukup untuk" in ask(READY_Q)["answer"]


def test_question_without_readiness_cue_is_unchanged(serve):
    fs = serve(ChainFs([fs_order("ORD-202612-0007", "DIAJUKAN", items=[TENT])], {"TND-03": 5}))
    data = ask("pesanan atas nama Rudi gimana")
    assert "\n\n" not in data["answer"]
    assert data["options"] == []
    assert fs.item_reads() == 0


# ---------- R2 ----------
def test_other_active_orders_get_a_button(serve):
    orders = [fs_order("ORD-202612-0007", "DIAJUKAN", pickup="2026-12-03", items=[TENT]),
              fs_order("ORD-202612-0009", "DISIAPKAN", pickup="2026-12-06", items=[BAG])]
    serve(ChainFs(orders, {"TND-03": 5, "TDR-01": 5}))
    data = ask(READY_Q)
    assert "Ada juga pesanan aktif lain atas nama Rudi H. (ORD-202612-0009); pilih untuk cek kesiapannya." in data["answer"]
    assert data["options"] == [{"label": "ORD-202612-0009", "query": "ORD-202612-0009 alatnya ready ga"}]


# ---------- option i: LLM phrases the order part, the readiness paragraph is added after ----------
def test_llm_phrasing_keeps_the_readiness_paragraph(serve):
    gate = FakeGate(text_reply("Pesanan Rudi sudah tercatat dan menunggu disiapkan."))
    serve(ChainFs([fs_order("ORD-202612-0007", "DIAJUKAN", items=[TENT])], {"TND-03": 5}),
          gate=gate, llm_enabled=True)
    data = ask(READY_Q)
    readiness = "Alat pesanan ORD-202612-0007 atas nama Rudi H. cukup untuk 5-7 Des."
    assert data["answer"].endswith(readiness)
    assert readiness not in gate.calls[0]["user"]  # the LLM never sees the readiness paragraph
    if data["meta"]["answered_by"] == "llm":
        assert data["answer"].startswith("Pesanan Rudi sudah tercatat dan menunggu disiapkan.")


# ---------- 2b: no leak between parts, and R1b ----------
def test_stock_word_in_another_part_does_not_start_the_chain(serve):
    message = "stok tenda kapasitas 4 berapa, terus pesanan atas nama Rudi gimana"
    gate = FakeGate(tool_reply(("cari_stok", {"potongan": "stok tenda kapasitas 4 berapa"}),
                               ("cari_pesanan", {"potongan": "pesanan atas nama Rudi gimana"})))
    fs = serve(ChainFs([fs_order("ORD-202612-0007", "DIAJUKAN", items=[BAG])], {"TND-03": 5, "TDR-01": 5}),
               router=get_router(), gate=gate, split_enabled=True)
    data = ask(message)
    assert len(gate.calls) == 1
    assert "cukup untuk" not in data["answer"]  # "stok" belongs to the stock part, not the order part
    assert fs.item_reads() == 1  # the stock part's own read of TND-03 only


def test_bare_stock_part_next_to_an_order_part_runs_the_chain(serve):
    message = "pesanan atas nama Rudi gimana, terus alatnya ready ga"
    gate = FakeGate(tool_reply(("cari_pesanan", {"potongan": "pesanan atas nama Rudi gimana"}),
                               ("cari_stok", {"potongan": "alatnya ready ga"})))
    serve(ChainFs([fs_order("ORD-202612-0007", "DIAJUKAN", items=[TENT])], {"TND-03": 5}),
          router=get_router(), gate=gate, split_enabled=True)
    data = ask(message)
    assert data["status"] == "answered"
    assert data["answer"].endswith("Alat pesanan ORD-202612-0007 atas nama Rudi H. cukup untuk 5-7 Des.")
    assert "alat yang dimaksud" not in data["answer"].lower()  # no clarify for the bare stock part


def test_generic_word_found_in_the_catalog_still_runs_the_chain(serve):
    # with the real catalog "alat" alone is matched to MSK-08, MSK-09, and TND-01 (a small catalog
    # matches nothing); it is still a bare stock part
    catalog = json.loads(SNAPSHOT.read_text())["items"]
    message = "pesanan atas nama Rudi gimana, terus alat ready ga"
    gate = FakeGate(tool_reply(("cari_pesanan", {"potongan": "pesanan atas nama Rudi gimana"}),
                               ("cari_stok", {"potongan": "alat ready ga"})))
    fs = serve(ChainFs([fs_order("ORD-202612-0007", "DIAJUKAN", items=[TENT])], {"TND-03": 5}),
               router=get_router(), gate=gate, split_enabled=True)
    data = ask(message, catalog=catalog)
    assert data["answer"].endswith("Alat pesanan ORD-202612-0007 atas nama Rudi H. cukup untuk 5-7 Des.")
    assert fs.item_reads() == 1  # the order's tent only, not the matched items


@pytest.mark.xfail(strict=True, reason="known limitation: an item outside the catalog has no item_ids, so the "
                   "stock part is taken as bare and merged into the order part; to be fixed with error class A")
def test_item_outside_the_catalog_is_not_merged(serve):
    message = "pesanan atas nama Rudi gimana, terus drone ada ga"
    gate = FakeGate(tool_reply(("cari_pesanan", {"potongan": "pesanan atas nama Rudi gimana"}),
                               ("cari_stok", {"potongan": "drone ada ga"})))
    serve(ChainFs([fs_order("ORD-202612-0007", "DIAJUKAN", items=[TENT])], {"TND-03": 5}),
          router=get_router(), gate=gate, split_enabled=True)
    assert "drone" in ask(message)["answer"].lower()


# ---------- P-a: a one-part split is answered from the whole message ----------
def test_one_trimmed_part_keeps_the_readiness_cue(serve):
    # the LLM returns one part and trims it, dropping "alatnya ready semua?" (seen in 9 of 9 probe
    # replies); the part is answered from the whole message, so the readiness chain still runs
    message = "pesanan atas nama Rudi alatnya ready semua?"
    gate = FakeGate(tool_reply(("cari_pesanan", {"potongan": "pesanan atas nama Rudi"})))
    serve(ChainFs([fs_order("ORD-202612-0007", "DIAJUKAN", items=[TENT])], {"TND-03": 5}),
          router=get_router(), gate=gate, split_enabled=True)
    data = ask(message)
    assert len(gate.calls) == 1  # the message did go through the split
    assert data["answer"].endswith("Alat pesanan ORD-202612-0007 atas nama Rudi H. cukup untuk 5-7 Des.")


# ---------- option c, part b: shortened customer name ----------
def test_shortened_name_is_told_before_the_readiness_paragraph(serve):
    serve(ChainFs([fs_order("ORD-202612-0007", "DIAJUKAN", items=[TENT])], {"TND-03": 5}))
    paragraphs = ask(SHORT_READY_Q)["answer"].split("\n\n")
    assert paragraphs[-2] == SHORTENED
    assert paragraphs[-1] == "Alat pesanan ORD-202612-0007 atas nama Rudi H. cukup untuk 5-7 Des."


def test_shortened_name_is_told_without_a_readiness_cue(serve):
    serve(ChainFs([fs_order("ORD-202612-0007", "DIAJUKAN", items=[TENT])], {"TND-03": 5}))
    answer = ask("pesanan atas nama Rudi Ganteng")["answer"]
    assert answer.endswith('Tidak ada pesanan atas nama "Rudi Ganteng"; yang ditampilkan pesanan atas nama "Rudi".')
    assert "ORD-202612-0007" in answer


def test_shortened_name_notice_survives_llm_phrasing(serve):
    gate = FakeGate(text_reply("Pesanan Rudi sudah tercatat dan menunggu disiapkan."))
    serve(ChainFs([fs_order("ORD-202612-0007", "DIAJUKAN", items=[TENT])], {"TND-03": 5}),
          gate=gate, llm_enabled=True)
    data = ask(SHORT_READY_Q)
    assert SHORTENED in data["answer"]
    assert SHORTENED not in gate.calls[0]["user"]  # added after phrasing, like the readiness paragraph


def test_name_with_a_status_filter_is_not_shortened(serve):
    fs = serve(ChainFs([fs_order("ORD-202612-0007", "BATAL")], {}))
    answer = ask("pesanan atas nama Rudi Ganteng yang batal")["answer"]
    searches = [r.url.params.get("q") for r in fs.requests if r.url.path == "/api/v1/orders"]
    assert searches == ["Rudi Ganteng"]
    assert "yang ditampilkan" not in answer
    assert "ORD-202612-0007" not in answer


def test_name_found_at_once_gets_no_notice(serve):
    serve(ChainFs([fs_order("ORD-202612-0007", "DIAJUKAN", items=[TENT])], {"TND-03": 5}))
    assert "yang ditampilkan" not in ask("pesanan atas nama Rudi gimana")["answer"]


def test_generic_word_after_the_name_is_not_part_of_it(serve):
    # "alatnya" ends the customer name, so the order is found at once, with no shortening notice
    fs = serve(ChainFs([fs_order("ORD-202612-0007", "DIAJUKAN", items=[TENT])], {"TND-03": 5}))
    answer = ask(READY_Q)["answer"]
    # name searches only; the readiness chain also reads orders by status, without a name
    searches = [r.url.params.get("q") for r in fs.requests if r.url.path == "/api/v1/orders" and r.url.params.get("q")]
    assert searches == ["Rudi"]
    assert "yang ditampilkan" not in answer
