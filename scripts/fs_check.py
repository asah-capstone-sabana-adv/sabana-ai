"""Manual check of the FS client against a running FS backend, using a staff login.

Logs in with a staff account, compares the field names of real responses with the fixtures in
`tests/fixtures/fs/`, and then runs the FsClient calls. Only GET requests follow the login, so
no shop data changes. The output holds order codes, dates, and counts, but no credentials,
customer names, or phone numbers. Not run in CI.

The account comes from FS_CHECK_USERNAME and FS_CHECK_PASSWORD in .env when set, otherwise
from the prompt. Only this script reads them; use a test account and never set them on a server.

The staff token stands in for the per-question assistant token, which FS creates only inside
its own assistant route, so the assistant scope itself is not covered by this check.

Needs FS_BASE_URL in .env, ending in /api/v1.

Run: uv run python -m scripts.fs_check
     uv run python -m scripts.fs_check --item TND-03 --code ORD-202612-0007 --name rani --name budi
     uv run python -m scripts.fs_check --probe-name budi    # does FS still tell upper and lower case apart?
"""

import argparse
import asyncio
import getpass
import json
import time
from collections.abc import Awaitable
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.config import env_file, get_settings
from app.schemas.assistant_internal import OrderSearchResult, OrderStatus
from app.services.fs_client import MAX_ITEMS, FsClient, FsError

FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "fs"
WAKE_TIMEOUT_S = 90.0  # a sleeping free instance needs about a minute to start
SAMPLE_ITEMS = 3
LOCAL_HOSTS = {"localhost", "127.0.0.1"}


class StaffAccount(BaseSettings):
    """Optional staff login for this script; the service settings do not include it."""

    model_config = SettingsConfigDict(env_file=env_file, env_file_encoding="utf-8", extra="ignore")
    username: str = Field(default="", validation_alias="FS_CHECK_USERNAME")
    password: SecretStr = Field(default=SecretStr(""), validation_alias="FS_CHECK_PASSWORD")


async def login(http: httpx.AsyncClient, base_url: str) -> str:
    account = StaffAccount()
    username = account.username or input("Username pegawai: ").strip()
    password = account.password.get_secret_value() or getpass.getpass("Password (tidak ditampilkan): ")
    print("Menghubungi backend (bisa sampai 1 menit kalau layanannya sedang tidur)...")
    start = time.perf_counter()
    response = await http.post(
        f"{base_url}/auth/login", json={"username": username, "password": password}, timeout=WAKE_TIMEOUT_S
    )
    print(f"login: HTTP {response.status_code}, {time.perf_counter() - start:.1f} s")
    if response.status_code != 200:
        raise SystemExit(
            "Login gagal. 401: username atau password salah. 404: FS_BASE_URL harus berakhiran /api/v1. "
            "429: terlalu sering mencoba, tunggu 15 menit."
        )
    return response.json()["data"]["token"]


async def raw(http: httpx.AsyncClient, base_url: str, token: str, path: str, params: dict | None = None):
    """Response body as sent by FS, or None when the status is not 200."""
    response = await http.get(
        f"{base_url}{path}", params=params, headers={"Authorization": f"Bearer {token}"}, timeout=WAKE_TIMEOUT_S
    )
    if response.status_code != 200:
        print(f"  GET {path}: HTTP {response.status_code}")
        return None
    return response.json()


def fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))["data"]


def compare(label: str, expected: dict, actual: dict) -> None:
    """Prints field names only: "hilang" is in the fixture but not in FS, "baru" the reverse."""
    missing = sorted(expected.keys() - actual.keys())
    extra = sorted(actual.keys() - expected.keys())
    if not missing and not extra:
        print(f"  {label}: sama")
        return
    print(f"  {label}: hilang={missing or '-'} baru={extra or '-'}")


async def compare_fields(http: httpx.AsyncClient, base_url: str, token: str, item_id: str, code: str, today: date):
    print("\n== Nama field respons asli dibanding fixture")
    item = await raw(http, base_url, token, f"/items/{item_id}")
    if item:
        compare("alat", fixture("item_tnd03.json"), item["data"])

    detail = await raw(http, base_url, token, f"/orders/{code}")
    if detail:
        order, expected = detail["data"], fixture("order_detail.json")
        compare("pesanan", expected, order)
        if order.get("items"):
            compare("barang pesanan", expected["items"][0], order["items"][0])
        if order.get("collateral"):
            compare("jaminan", expected["collateral"], order["collateral"])

    recap = await raw(http, base_url, token, "/recaps/daily", {"date": today.isoformat()})
    if recap:
        data, expected = recap["data"], fixture("recap_daily.json")
        compare("rekap", expected, data)
        compare("ringkasan rekap", expected["summary"], data.get("summary", {}))
        rows = [row for group in data.get("groups", {}).values() for row in group]
        if rows:
            compare("pesanan dalam rekap", expected["groups"]["disiapkan"][0], rows[0])
        else:
            print("  pesanan dalam rekap: tidak ada pesanan hari ini")


async def check(failures: list[str], label: str, call: Awaitable):
    start = time.perf_counter()
    try:
        result = await call
    except FsError as error:
        failures.append(label)
        print(f"{label}: GAGAL {error.kind} (HTTP {error.status_code}), {time.perf_counter() - start:.2f} s")
        return None
    print(f"{label}: ok, {time.perf_counter() - start:.2f} s")
    return result


def show_orders(result: OrderSearchResult | None) -> None:
    if result is None:
        return
    print(f"    total={result.total}" + ("  (pesanan aktif saja)" if result.active_only else ""))
    for order in result.orders:
        print(
            f"    {order.order_id}  {order.status:<12} ambil={order.pickup_date} kembali={order.return_date} "
            f"telat={order.days_late} barang={len(order.lines)} jaminan={order.collateral_type}"
        )


async def probe_case(http: httpx.AsyncClient, base_url: str, token: str, name: str) -> int:
    """Asks FS for orders matching `name` as title case, lower case, and upper case, without the
    client's capitalisation workaround, and says whether FS still tells the cases apart.
    Prints counts only.
    """
    totals = {}
    for label, text in (("Title Case", name.title()), ("huruf kecil", name.lower()), ("HURUF BESAR", name.upper())):
        body = await raw(http, base_url, token, "/orders", {"q": text, "limit": 1})
        totals[label] = ((body or {}).get("pagination") or {}).get("total_items")
        print(f"  q {label}: {totals[label]} pesanan")
    counts = set(totals.values())
    if counts <= {0, None}:
        print("Tidak ada hasil untuk nama itu; coba nama pelanggan yang ada.")
        return 1
    if len(counts) == 1:
        print("FS tidak lagi membedakan huruf besar dan kecil: akalan kapital boleh dicabut.")
        return 0
    print("FS masih membedakan huruf besar dan kecil: akalan kapital masih diperlukan.")
    return 1


def short_code(code: str) -> str | None:
    """The code with a 3-digit sequence, to try the zero-padding retry; None when not possible."""
    head, hyphen, sequence = code.rpartition("-")
    if not (hyphen and sequence.isdigit() and len(sequence) == 4 and sequence.startswith("0")):
        return None
    return f"{head}-{sequence[1:]}"


async def run(args: argparse.Namespace) -> int:
    base_url = (get_settings().fs_base_url or "").rstrip("/")
    if not base_url:
        raise SystemExit("Isi FS_BASE_URL di .env, contoh bentuk: https://<backend-fs>/api/v1")
    url = httpx.URL(base_url)
    if url.scheme != "https" and url.host not in LOCAL_HOSTS:
        raise SystemExit("FS_BASE_URL harus https supaya password tidak terkirim tanpa enkripsi.")
    today = datetime.now(ZoneInfo("Asia/Jakarta")).date()

    async with httpx.AsyncClient() as http:
        try:
            token = await login(http, base_url)
            if args.probe_name:
                return await probe_case(http, base_url, token, args.probe_name)
            listing = await raw(http, base_url, token, "/orders", {"include_details": "true", "limit": 20})
        except httpx.HTTPError as error:
            raise SystemExit(f"Backend tidak bisa dihubungi: {type(error).__name__}") from None
        if not listing or not listing["data"]:
            raise SystemExit("Daftar pesanan kosong atau tidak bisa dibaca; tidak ada contoh untuk diuji.")
        orders = listing["data"]
        # Prefer an order with collateral and items, so those shapes get compared too.
        sample = max(orders, key=lambda o: (bool(o.get("collateral")), bool(o.get("items"))))
        code = args.code or sample["id"]
        found_ids = sorted({line["item_id"] for order in orders for line in order.get("items", [])})
        item_ids = (args.item or found_ids[:SAMPLE_ITEMS])[:MAX_ITEMS]
        if not item_ids:
            raise SystemExit("Tidak ada id alat dari daftar pesanan; beri lewat --item.")
        names = args.name or [sample["customer_name"].split()[0]]
        compare("paginasi", {"page": 0, "limit": 0, "total_items": 0, "total_pages": 0}, listing.get("pagination", {}))
        await compare_fields(http, base_url, token, item_ids[0], code, today)

        print(f"\n== FsClient (batas 3 s per panggilan), hari ini {today}")
        client = FsClient(http, base_url)
        failures: list[str] = []

        stock = await check(failures, f"stok {item_ids}", client.get_stock(item_ids, token))
        for item in (stock or {}).values():
            print(
                f"    {item.item_id}  siap={item.ready} disewa={item.disewa} disiapkan={item.disiapkan} "
                f"kotor={item.kotor} dicuci={item.dicuci} rusak={item.rusak} diperbaiki={item.diperbaiki} "
                f"total={item.total}  {item.name}"
            )
        show_orders(await check(failures, f"kode {code}", client.get_order(code, token, today)))
        if shorter := short_code(code):
            show_orders(await check(failures, f"kode pendek {shorter}", client.get_order(shorter, token, today)))
        for number, name in enumerate(names, 1):
            label = f"nama #{number} (disembunyikan)"
            show_orders(await check(failures, label, client.search_orders(token, today, customer_name=name)))
        for status in (OrderStatus.DIAMBIL, OrderStatus.DIKEMBALIKAN):
            show_orders(await check(failures, f"status {status}", client.search_orders(token, today, status=status)))
        recap = await check(failures, "rekap hari ini", client.get_recap(today, token, today))
        if recap:
            print(
                f"    disiapkan={recap.total_disiapkan} diambil={recap.total_diambil} "
                f"dikembalikan={recap.total_dikembalikan} terlambat={recap.total_terlambat}"
            )

    print(f"\nSelesai: {len(failures)} panggilan gagal" + (f" ({', '.join(failures)})" if failures else ""))
    return 1 if failures else 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Uji FsClient ke backend FS dengan login pegawai.")
    parser.add_argument("--item", action="append", help="id alat, boleh diulang; default dari daftar pesanan")
    parser.add_argument("--code", help="kode pesanan; default dari daftar pesanan")
    parser.add_argument("--probe-name", help="hanya cek apakah pencarian nama FS masih membedakan huruf besar dan kecil")
    parser.add_argument(
        "--name", action="append", help="nama pelanggan untuk dicari, boleh diulang; default dari daftar pesanan, tidak dicetak"
    )
    raise SystemExit(asyncio.run(run(parser.parse_args())))


if __name__ == "__main__":
    main()
