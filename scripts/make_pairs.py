"""
Pra-label pasangan (raw_name -> item_id) untuk chat format_toko.

Alur (docs/chat_extraction/labeling_guide.md bagian 6, langkah 3):
- parser aturan membaca baris barang dari teks chat (raw_name, jumlah, ukuran)
- baris ke-i dipasangkan dengan item ke-i di `order` dari DS
- `item_id` diturunkan dari nama resmi lewat snapshot katalog
- item `catatan: tidak_ada` mendapat item_id null dan note `tidak_ada`
- label DS dipakai apa adanya (termasuk TND-01 yang nonaktif)

Keluaran: data/pairs/pairs_v1.jsonl, satu baris per barang. Hanya chat format_toko.
Chat casual belum dicakup (tidak terbaca aturan, jalurnya LLM atau manual).

Pakai:
    uv run python scripts/make_pairs.py            # tulis berkas dan cetak ringkasan
    uv run python scripts/make_pairs.py --sample 20  # cetak 20 baris acak untuk dicek manual
"""

import argparse
import json
import random
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.services.rule_parser import parse_order

CHATS = ROOT / "data/synthetic_chat.jsonl"
CATALOG = ROOT / "data/catalog/catalog_snapshot.json"
SPLIT = ROOT / "data/splits/split_v1.json"
OUT = ROOT / "data/pairs/pairs_v1.jsonl"
LABEL_VERSION = "v0.2"


def normalize(text: str) -> str:
    return " ".join(text.lower().split())


def load_jsonl(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def build_rows() -> list[dict]:
    chats = [c for c in load_jsonl(CHATS) if c["kind"] == "format_toko"]
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))["items"]
    id_by_name = {item["name"]: item["item_id"] for item in catalog}
    split = json.loads(SPLIT.read_text(encoding="utf-8"))["ids"]
    part_of = {cid: part for part, ids in split.items() for cid in ids}

    rows: list[dict] = []
    for chat in chats:
        parsed = parse_order(chat["text"], date.fromisoformat(chat["today"]))
        gold_items = chat["order"]["items"]
        if len(parsed.items) != len(gold_items):
            raise SystemExit(
                f'{chat["id"]}: baris terurai {len(parsed.items)} != item order {len(gold_items)}'
            )
        for idx, (item, gold) in enumerate(zip(parsed.items, gold_items, strict=True)):
            not_found = gold.get("catatan") == "tidak_ada"
            if not_found:
                item_id = None
            elif gold["nama"] in id_by_name:
                item_id = id_by_name[gold["nama"]]
            else:
                raise SystemExit(f'{chat["id"]}: nama tidak ada di katalog: {gold["nama"]!r}')
            rows.append(
                {
                    "chat_id": chat["id"],
                    "line_idx": idx,
                    "split": part_of[chat["id"]],
                    "kind": chat["kind"],
                    "tags": chat["tags"],
                    "raw_name": item.raw_name,
                    "quantity": item.quantity,
                    "quantity_gold": gold["jumlah"],
                    "attribute": item.attribute,
                    "gold_item_id": item_id,
                    "gold_name": None if not_found else gold["nama"],
                    "note": "tidak_ada" if not_found else None,
                    "label_version": LABEL_VERSION,
                }
            )

    # irisan ambigu: teks nama sama terpetakan ke lebih dari satu alat (hanya untuk pelaporan)
    ids_by_text: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        if row["gold_item_id"]:
            ids_by_text[normalize(row["raw_name"])].add(row["gold_item_id"])
    for row in rows:
        row["ambiguous"] = len(ids_by_text.get(normalize(row["raw_name"]), ())) > 1
        # perlu dicek manual: jumlah parser beda dari DS, atau teks ambigu
        row["needs_check"] = row["quantity"] != row["quantity_gold"] or row["ambiguous"]
    return rows


def summarize(rows: list[dict]) -> None:
    by_split = Counter(r["split"] for r in rows)
    print(f"baris pasangan     : {len(rows)}  (chat: {len({r['chat_id'] for r in rows})})")
    print("per bagian         :", dict(sorted(by_split.items())))
    print("item tidak_ada     :", sum(r["note"] == "tidak_ada" for r in rows))
    print("irisan ambigu      :", sum(r["ambiguous"] for r in rows), "baris")
    agree = sum(r["quantity"] == r["quantity_gold"] for r in rows)
    print(f"jumlah parser==DS  : {agree}/{len(rows)} = {100 * agree / len(rows):.1f}%")
    print("perlu dicek manual :", sum(r["needs_check"] for r in rows), "baris")
    # sanity: item_id null persis ketika note = tidak_ada
    assert all((r["gold_item_id"] is None) == (r["note"] == "tidak_ada") for r in rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--sample", type=int, default=0, help="cetak N baris acak (seed tetap)")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()

    rows = build_rows()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"ditulis: {args.out}")
    summarize(rows)

    if args.sample:
        rng = random.Random(7)
        print(f"\ncontoh {args.sample} baris untuk dicek manual:")
        for row in rng.sample(rows, min(args.sample, len(rows))):
            flag = " [CEK]" if row["needs_check"] else ""
            print(
                f'  {row["chat_id"]}#{row["line_idx"]}  {row["raw_name"]!r} '
                f'-> {row["gold_item_id"]} ({row["gold_name"] or row["note"]}){flag}'
            )


if __name__ == "__main__":
    main()
