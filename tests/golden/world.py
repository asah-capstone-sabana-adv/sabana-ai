"""Fake FS world shared by the golden flow tests and the research checks.

One fixed store state: today is 15 Des 2026, 08:00 WIB. It holds two orders to prepare today, one
order due back today, thirteen late orders, an order for tomorrow, a future order, a cancelled
order, and a stock table with sold-out, low, dirty, washing, broken and repairing items. Item
names come from the real catalog snapshot `data/catalog/catalog_snapshot.json`.

`WorldFs` is an `httpx.MockTransport` handler that serves the FS read routes (prefix /api/v1):
GET /orders (status, q, page, limit), GET /orders/{id}, GET /items (page, limit), GET /items/{id}
and GET /recaps/daily (date). It keeps every request, so a test can count FS reads.

The daily recap mirrors the FS daily-recap queries:
- disiapkan: pickup on the date, status DIAJUKAN or DISIAPKAN
- diambil: pickup on the date, status DIAMBIL or DIKEMBALIKAN
- dikembalikan: return on the date, status DIAMBIL or DIKEMBALIKAN
- terlambat: return before the date, status DIAMBIL (oldest return date first)
"""

import json
from datetime import UTC, date, datetime
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
CATALOG_PATH = ROOT / "data" / "catalog" / "catalog_snapshot.json"

NOW = datetime(2026, 12, 15, 1, 0, tzinfo=UTC)  # 08:00 WIB
TODAY = date(2026, 12, 15)
CATALOG: list[dict] = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))["items"]
NAME = {item["item_id"]: item["name"] for item in CATALOG}


def order(
    order_id: str,
    status: str,
    name: str,
    pickup: str,
    ret: str,
    items: list[tuple[str, int]],
    created: str,
) -> dict:
    """One FS order with its item lines; item names are taken from the catalog."""
    return {
        "id": order_id, "status": status, "customer_name": name,
        "pickup_date": pickup, "return_date": ret, "created_at": created,
        "items": [{"item_id": item_id, "item_name": NAME[item_id], "quantity": quantity}
                  for item_id, quantity in items],
    }


# Customers of the 13 late orders; the first one is the latest (due back on 2 Des).
LATE_NAMES = [
    "Agus Salim", "Bayu Pratama", "Citra Lestari", "Dedi Kurnia", "Eka Putri", "Fajar Nugroho",
    "Gita Savitri", "Hendra Wijaya", "Indah Permata", "Joko Susilo", "Kurniawan Adi", "Lina Marlina",
    "Maya Sari",
]

ORDERS = [
    order("ORD-202612-2622", "DIAJUKAN", "Pria Soloo", "2026-12-15", "2026-12-16",
          [("CAR-02", 2), ("SLT-05", 1), ("TDR-03", 3)], "2026-12-14T03:00:00.000Z"),
    order("ORD-202612-2623", "DISIAPKAN", "Rudi Hartono", "2026-12-15", "2026-12-17",
          [("TND-03", 1)], "2026-12-15T00:30:00.000Z"),
    order("ORD-202612-2624", "DISIAPKAN", "Rafi Ahmad", "2026-12-16", "2026-12-18",
          [("AKS-04", 5), ("PKN-06", 5), ("PKN-01", 3), ("PKN-03", 3)], "2026-12-15T01:30:00.000Z"),
    order("ORD-202612-2625", "DIAMBIL", "Siti Rahma", "2026-12-13", "2026-12-15",
          [("TND-04", 1)], "2026-12-10T02:00:00.000Z"),
    order("ORD-202612-2626", "DIAJUKAN", "Nanda Prasetyo", "2026-12-18", "2026-12-20",
          [("MSK-01", 1)], "2026-12-15T00:45:00.000Z"),
    order("ORD-202612-2627", "BATAL", "Dimas Anggara", "2026-12-12", "2026-12-14",
          [("MSK-02", 1)], "2026-12-09T02:00:00.000Z"),
    *[
        order(f"ORD-202612-{2600 + n}", "DIAMBIL", name, f"2026-12-{n:02d}", f"2026-12-{n + 1:02d}",
              [("AKS-01", 1)], f"2026-11-{20 + n % 10:02d}T02:00:00.000Z")
        for n, name in enumerate(LATE_NAMES, start=1)
    ],
]
# Orders created today: 3, while only 2 orders are to be prepared today.
CREATED_TODAY = ["ORD-202612-2623", "ORD-202612-2624", "ORD-202612-2626"]

# item_id -> (total, on hand, kotor, dicuci, rusak, diperbaiki); other items use DEFAULT_STOCK.
DEFAULT_STOCK = (10, 10, 0, 0, 0, 0)
STOCK = {
    "AKS-01": (30, 30, 0, 0, 0, 0),   # the 13 late orders hold one each -> ready 17
    "AKS-03": (2, 0, 2, 0, 0, 0),     # sold out
    "MSK-05": (3, 0, 0, 0, 0, 3),     # sold out
    "SLT-03": (2, 0, 0, 0, 2, 0),     # sold out
    "TND-05": (5, 2, 0, 0, 0, 0),     # low: ready 2 (< 3)
    "LMP-02": (30, 3, 0, 0, 0, 0),    # low: ready 3 = 10% of 30
    "TND-03": (4, 4, 0, 0, 0, 0),     # one unit held by a DISIAPKAN order -> ready 3, not low (boundary)
    "TDR-01": (10, 8, 0, 2, 0, 0),    # dicuci 2
    "PKN-01": (10, 9, 0, 1, 0, 0),    # dicuci 1
    "TND-01": (4, 3, 1, 0, 0, 0),     # kotor 1
    "MSK-04": (6, 5, 0, 0, 1, 0),     # rusak 1
    "CAR-01": (5, 4, 0, 0, 0, 1),     # diperbaiki 1
}
HABIS = ["AKS-03", "MSK-05", "SLT-03"]
MENIPIS = ["TND-05", "LMP-02"]


def item_payload(item_id: str) -> dict:
    """The FS item body for one catalog item, with its stock counts."""
    total, on_hand, kotor, dicuci, rusak, diperbaiki = STOCK.get(item_id, DEFAULT_STOCK)
    item = next(entry for entry in CATALOG if entry["item_id"] == item_id)
    return {"item_id": item_id, "name": item["name"], "category": item["category"],
            "capacity": item.get("capacity"), "total_stok": total, "stok_tersedia": on_hand,
            "stok_kotor": kotor, "stok_dicuci": dicuci, "stok_rusak": rusak, "stok_diperbaiki": diperbaiki,
            "is_active": True}


def ready(item_id: str) -> int:
    """Ready units as `FsClient` computes them: on hand minus the units of DIAMBIL and DISIAPKAN orders."""
    on_hand = STOCK.get(item_id, DEFAULT_STOCK)[1]
    held = sum(line["quantity"] for o in ORDERS if o["status"] in ("DIAMBIL", "DISIAPKAN")
               for line in o["items"] if line["item_id"] == item_id)
    return max(0, on_hand - held)


def page(rows: list[dict], params: dict) -> dict:
    """One FS page of `rows` with its pagination block."""
    number, limit = int(params.get("page", 1)), int(params.get("limit", 100))
    chunk = rows[(number - 1) * limit : number * limit]
    pages = (len(rows) + limit - 1) // limit
    return {"data": chunk,
            "pagination": {"page": number, "limit": limit, "total_items": len(rows), "total_pages": pages}}


def recap(day: str) -> dict:
    """The FS daily recap body for `day` (ISO date)."""
    groups = {
        "disiapkan": [o for o in ORDERS if o["pickup_date"] == day and o["status"] in ("DIAJUKAN", "DISIAPKAN")],
        "diambil": [o for o in ORDERS if o["pickup_date"] == day and o["status"] in ("DIAMBIL", "DIKEMBALIKAN")],
        "dikembalikan": [o for o in ORDERS if o["return_date"] == day and o["status"] in ("DIAMBIL", "DIKEMBALIKAN")],
        "terlambat": sorted((o for o in ORDERS if o["return_date"] < day and o["status"] == "DIAMBIL"),
                            key=lambda o: o["return_date"]),
    }
    summary = {f"total_{key}": len(rows) for key, rows in groups.items()}
    return {"date": day, "summary": summary, "groups": groups}


class WorldFs:
    """`httpx.MockTransport` handler for the FS read routes; every request is kept in `requests`."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path.removeprefix("/api/v1")
        params = dict(request.url.params)
        if path == "/orders":
            status, q = params.get("status"), (params.get("q") or "").lower()
            rows = [o for o in ORDERS if (not status or o["status"] == status) and q in o["customer_name"].lower()]
            return httpx.Response(200, json=page(rows, params))
        if path.startswith("/orders/"):
            found = [o for o in ORDERS if o["id"] == path.split("/")[-1]]
            return httpx.Response(200, json={"data": found[0]}) if found else httpx.Response(404, json={})
        if path == "/items":
            return httpx.Response(200, json=page([item_payload(i["item_id"]) for i in CATALOG], params))
        if path.startswith("/items/"):
            item_id = path.split("/")[-1]
            if item_id not in NAME:
                return httpx.Response(404, json={})
            return httpx.Response(200, json={"data": item_payload(item_id)})
        if path == "/recaps/daily":
            return httpx.Response(200, json={"data": recap(params["date"])})
        return httpx.Response(404, json={})

    def item_list_reads(self) -> int:
        """How many times the full item list was read."""
        return sum(r.url.path == "/api/v1/items" for r in self.requests)

    def name_searches(self) -> list[str]:
        """The `q` values of the order searches by customer name, in order."""
        return [r.url.params.get("q") for r in self.requests
                if r.url.path == "/api/v1/orders" and r.url.params.get("q")]
