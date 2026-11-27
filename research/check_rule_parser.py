"""
Ukur parser aturan terhadap data DS (chat format_toko).

Perbandingan memakai `order` dari DS sebagai kunci. Ukuran utama:
- baris sejajar: jumlah baris barang terurai == jumlah item di `order`
  (syarat membuat pasangan raw_name -> item_id per baris)
- nama, tanggal ambil, jumlah per item (hanya pada chat yang barisnya sejajar)

Pakai (dari akar repo):  uv run python -m research.check_rule_parser
"""

import json
from datetime import date
from pathlib import Path

from app.services.rule_parser import parse_order

DATA = Path(__file__).resolve().parents[1] / "data/synthetic_chat.jsonl"


def pct(num: int, den: int) -> str:
    return f"{num}/{den} = {100 * num / den:.1f}%" if den else "-"


def main() -> None:
    chats = [json.loads(line) for line in DATA.open(encoding="utf-8")]
    chats = [c for c in chats if c["kind"] == "format_toko"]

    aligned = name_ok = date_ok = qty_total = qty_ok = 0
    misses: dict[str, list] = {"tanggal": [], "nama": [], "jumlah": [], "baris": []}

    for chat in chats:
        parsed = parse_order(chat["text"], date.fromisoformat(chat["today"]))
        order = chat["order"]

        if (parsed.customer_name or None) == (order.get("customer_name") or None):
            name_ok += 1
        else:
            misses["nama"].append((chat["id"], parsed.customer_name, order.get("customer_name")))

        gold_date = date.fromisoformat(order["pickup_date"]) if order.get("pickup_date") else None
        if parsed.pickup_date == gold_date:
            date_ok += 1
        else:
            misses["tanggal"].append((chat["id"], parsed.pickup_date, gold_date))

        if len(parsed.items) != len(order["items"]):
            misses["baris"].append((chat["id"], len(parsed.items), len(order["items"])))
            continue
        aligned += 1
        for item, gold in zip(parsed.items, order["items"], strict=True):
            qty_total += 1
            if item.quantity == gold["jumlah"]:
                qty_ok += 1
            else:
                misses["jumlah"].append((chat["id"], item.raw_name, item.quantity, gold["jumlah"]))

    print(f"chat format_toko    : {len(chats)}")
    print(f"baris sejajar       : {pct(aligned, len(chats))}")
    print(f"nama cocok          : {pct(name_ok, len(chats))}")
    print(f"tanggal ambil cocok : {pct(date_ok, len(chats))}")
    print(f"jumlah item cocok   : {pct(qty_ok, qty_total)} (chat yang barisnya sejajar)")
    for title, rows in misses.items():
        if rows:
            print(f"\nselisih {title}: {len(rows)} (contoh)")
            for row in rows[:5]:
                print("  ", row)


if __name__ == "__main__":
    main()
