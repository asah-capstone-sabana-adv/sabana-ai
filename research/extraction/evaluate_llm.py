"""
Ukur pembacaan chat bebas: konfigurasi P (parser aturan) lawan P+L (parser dan LLM), POST-09.

Bahan: chat `casual` berlabel di data/synthetic_chat.jsonl, katalog penuh 48 alat, dan ranker
sungguhan. Konfigurasi P menjalankan `extract_draft` tanpa gerbang; P+L memakai gerbang LLM
dari konfigurasi layanan (kunci provider dari .env atau lingkungan).

Pembagian data (D6): `train` dan `val` untuk pengembangan prompt dan aturan; `test` (38 chat
casual) disimpan untuk satu kali ukur akhir dan hanya bisa dipilih dengan `--final-test`.

Metrik per konfigurasi:
- barang top-1: barang berlabel yang ada di katalog dan dikenali sebagai kandidat teratas draf
  (item_id bila cocok otomatis, kalau tidak kandidat pertama); barang draf yang tidak cocok
  dengan label apa pun dihitung sebagai barang lebih
- jumlah: dari barang yang dikenali, jumlahnya sama dengan label
- tanggal ambil dan nama pelanggan: sama dengan label (kosong sama dengan kosong)
- panggilan LLM, jatuh ke cadangan (LLM_SKIPPED), draf tanpa barang, waktu p50 dan p95

Panggilan P+L memakai LLM sungguhan dan masuk ke berkas metering layanan, jadi ikut menghabiskan
jatah harian `extraction`. Arahkan LLM_METERING_PATH ke berkas sementara bila tidak ingin
mencampur dengan data layanan.

Pakai (dari akar repo):
    uv run python -m research.extraction.evaluate_llm                   # P saja, tanpa LLM
    uv run python -m research.extraction.evaluate_llm --llm             # P dan P+L, latih + val
    uv run python -m research.extraction.evaluate_llm --llm --limit 20  # percobaan kecil
    uv run python -m research.extraction.evaluate_llm --llm --parts test --final-test   # sekali saja
"""

import argparse
import asyncio
import json
import time
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import httpx

from app.config import get_settings
from app.llm.config import load_models
from app.llm.gate import build_gate
from app.matching.ranker import Ranker, get_ranker
from app.schemas.assistant_internal import LlmGate
from app.schemas.extract import DraftOrderItem, DraftWarning, ExtractOrderRequest
from app.services.extractor import extract_draft
from research.data import CATALOG, EVAL_ACTIVE_ONLY, ROOT, load_catalog, load_split

CHATS = ROOT / "data/synthetic_chat.jsonl"
DEFAULT_PARTS = ("train", "val")
TARGET_S = 15.0  # target waktu dengan LLM (experiment sheet)


@dataclass
class Tally:
    """Hitungan satu konfigurasi atas semua chat yang diukur."""

    chats: int = 0
    gold_items: int = 0
    items_hit: int = 0
    extra_items: int = 0
    qty_total: int = 0
    qty_hit: int = 0
    date_hit: int = 0
    name_hit: int = 0
    llm_calls: int = 0
    fallbacks: int = 0
    empty_drafts: int = 0
    seconds: list[float] = field(default_factory=list)


def top1(item: DraftOrderItem) -> str | None:
    """Kandidat teratas: item_id bila cocok otomatis, kalau tidak kandidat pertama."""
    if item.item_id:
        return item.item_id
    return item.candidates[0].item_id if item.candidates else None


def score_chat(tally: Tally, chat: dict, draft_items: list[DraftOrderItem], pickup: date | None,
               name: str | None, id_of: dict[str, str]) -> None:
    """Tambahkan hasil satu draf ke `tally`, dibandingkan dengan label chat."""
    order = chat["order"]
    gold = [(id_of.get(i["nama"]), i["jumlah"]) for i in order["items"]]
    remaining = list(draft_items)
    for gold_id, gold_qty in gold:
        if gold_id is None:  # barang tidak ada di katalog: tidak ikut hitungan top-1
            continue
        tally.gold_items += 1
        match = next((i for i in remaining if top1(i) == gold_id), None)
        if match is None:
            continue
        remaining.remove(match)
        tally.items_hit += 1
        tally.qty_total += 1
        tally.qty_hit += match.quantity == gold_qty
    tally.extra_items += len(remaining)

    gold_date = date.fromisoformat(order["pickup_date"]) if order.get("pickup_date") else None
    tally.date_hit += pickup == gold_date
    gold_name = (order.get("customer_name") or "").strip().lower() or None
    tally.name_hit += ((name or "").strip().lower() or None) == gold_name
    tally.chats += 1


def load_chats(parts: tuple[str, ...], limit: int | None) -> list[dict]:
    """Chat casual dari bagian split yang dipilih, urut seperti di berkas data."""
    split = load_split()["ids"]
    wanted = {chat_id for part in parts for chat_id in split[part]}
    rows = [json.loads(line) for line in CHATS.read_text(encoding="utf-8").splitlines() if line.strip()]
    chats = [r for r in rows if r["kind"] == "casual" and r["id"] in wanted]
    return chats[:limit] if limit else chats


def percentile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(q * len(ordered)))] if ordered else 0.0


async def evaluate(
    chats: list[dict], ranker: Ranker, catalog: list[dict], gate: LlmGate | None, pause_s: float = 0.0
) -> tuple[Tally, list[dict]]:
    """Jalankan `extract_draft` atas semua chat; hitungan dan baris hasil per chat."""
    id_of = {item["name"]: item["item_id"] for item in catalog}
    tally = Tally()
    rows = []
    for chat in chats:
        body = ExtractOrderRequest.model_validate({
            "chat_text": chat["text"], "today": chat["today"],
            "catalog_version": "2026-01-01T00:00:00Z", "catalog": catalog,
        })
        started = time.perf_counter()
        result = await extract_draft(body, ranker, gate)
        elapsed = time.perf_counter() - started
        draft = result.draft
        tally.seconds.append(elapsed)
        skipped = DraftWarning.LLM_SKIPPED in draft.warnings
        tally.llm_calls += skipped or result.llm_model is not None
        tally.fallbacks += skipped
        tally.empty_drafts += not draft.items
        score_chat(tally, chat, draft.items, draft.pickup_date, draft.customer_name, id_of)
        rows.append({
            "id": chat["id"], "llm_model": result.llm_model, "warnings": [str(w) for w in draft.warnings],
            "items": [{"raw_name": i.raw_name, "top1": top1(i), "quantity": i.quantity} for i in draft.items],
            "pickup_date": str(draft.pickup_date) if draft.pickup_date else None,
            "customer_name": draft.customer_name, "seconds": round(elapsed, 2),
        })
        if gate is not None and pause_s:
            await asyncio.sleep(pause_s)  # menjaga batas permintaan per menit penyedia
    return tally, rows


def pct(num: int, den: int) -> str:
    return f"{num}/{den} = {100 * num / den:.1f}%" if den else "-"


def report(title: str, t: Tally) -> None:
    print(f"\n== {title} ({t.chats} chat casual) ==")
    print(f"barang top-1        : {pct(t.items_hit, t.gold_items)}")
    print(f"barang lebih        : {t.extra_items} (barang draf yang tidak cocok dengan label)")
    print(f"jumlah              : {pct(t.qty_hit, t.qty_total)} (dari barang yang dikenali)")
    print(f"tanggal ambil       : {pct(t.date_hit, t.chats)}")
    print(f"nama pelanggan      : {pct(t.name_hit, t.chats)}")
    print(f"draf tanpa barang   : {pct(t.empty_drafts, t.chats)}")
    print(f"panggilan LLM       : {pct(t.llm_calls, t.chats)}")
    print(f"jatuh ke cadangan   : {pct(t.fallbacks, t.llm_calls)} dari panggilan LLM")
    p50, p95 = percentile(t.seconds, 0.5), percentile(t.seconds, 0.95)
    print(f"waktu               : p50 {p50:.2f} s, p95 {p95:.2f} s (target {TARGET_S:.0f} s dengan LLM)")


async def main_async(args: argparse.Namespace) -> None:
    parts = tuple(args.parts)
    if "test" in parts and not args.final_test:
        raise SystemExit("Bagian test hanya untuk satu kali ukur akhir; tambahkan --final-test bila memang itu maksudnya.")
    chats = load_chats(parts, args.limit)
    catalog = load_catalog(active_only=EVAL_ACTIVE_ONLY)
    ranker = get_ranker()
    print(f"Katalog {CATALOG.name}: {len(catalog)} alat; bagian {', '.join(parts)}")

    p_tally, p_rows = await evaluate(chats, ranker, catalog, None)
    report("P: parser aturan", p_tally)
    rows = {"P": p_rows}

    if args.llm:
        settings = get_settings()
        if not load_models(settings):
            raise SystemExit("Tidak ada model LLM yang terkonfigurasi (kunci provider kosong); P+L tidak dijalankan.")
        async with httpx.AsyncClient() as http:
            gate = build_gate(settings, http)
            pl_tally, pl_rows = await evaluate(chats, ranker, catalog, gate, args.pause_s)
        report("P+L: parser aturan dan LLM", pl_tally)
        rows["P+L"] = pl_rows

    if args.out:
        args.out.write_text(json.dumps(rows, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"\nHasil per chat ditulis ke {args.out}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Konfigurasi P lawan P+L di chat casual berlabel.")
    parser.add_argument("--llm", action="store_true", help="jalankan juga P+L; memanggil LLM sungguhan")
    parser.add_argument("--parts", nargs="+", choices=("train", "val", "test"), default=list(DEFAULT_PARTS))
    parser.add_argument("--final-test", action="store_true", help="izinkan bagian test (satu kali ukur akhir)")
    parser.add_argument("--limit", type=int, help="batasi jumlah chat, untuk percobaan kecil")
    parser.add_argument("--pause-s", type=float, default=2.0, help="jeda antar panggilan LLM (detik)")
    parser.add_argument("--out", type=Path, help="tulis hasil per chat ke berkas JSON")
    asyncio.run(main_async(parser.parse_args()))


if __name__ == "__main__":
    main()
