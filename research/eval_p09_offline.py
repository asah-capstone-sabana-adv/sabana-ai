"""Offline check of the item ranker on chats already read by the LLM (ticket 8). No LLM call.

Reads data/extraction_llm/p09_trainval.json (never p09_test.json), the labels in
data/synthetic_chat.jsonl, and the catalog snapshot, then runs the current ranker on every
raw_name.

Run: uv run python -m research.eval_p09_offline [--key P+L] [--show 20]
"""

import argparse
import json
from collections import Counter
from pathlib import Path

from app.matching.numbers import spelled_to_digits
from app.matching.ranker import load_ranker

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
UNKNOWN = "?"  # label name that is not in the catalog and not marked tidak_ada


def load_labels() -> dict[str, list[dict]]:
    labels = {}
    for line in (DATA / "synthetic_chat.jsonl").read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            labels[row["id"]] = row["order"]["items"]
    return labels


def gold_id(label_item: dict, id_of: dict[str, str]) -> str | None:
    """item_id of a label, None for an item outside the catalog, UNKNOWN for an unmapped name."""
    if label_item.get("catatan") == "tidak_ada":
        return None
    return id_of.get(label_item["nama"], UNKNOWN)


def position(ranked: list[tuple[str, float]], gold: str) -> str:
    ids = [item_id for item_id, _ in ranked]
    if gold not in ids:
        return "absent"
    rank = ids.index(gold) + 1
    return str(rank) if rank <= 3 else ">3"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--key", default="P+L", help="P (parser only) or P+L (parser + LLM)")
    parser.add_argument("--show", type=int, default=45, help="how many mistakes to print")
    args = parser.parse_args()

    catalog = json.loads((DATA / "catalog" / "catalog_snapshot.json").read_text(encoding="utf-8"))["items"]
    id_of = {item["name"]: item["item_id"] for item in catalog}
    ranker = load_ranker(ROOT / "app" / "model")
    chats = json.loads((DATA / "extraction_llm" / "p09_trainval.json").read_text(encoding="utf-8"))[args.key]
    labels = load_labels()

    same = Counter()
    stats = Counter()
    decisions = Counter()
    wrong_auto = Counter()
    where = Counter()
    mistakes = []
    moves = Counter()  # (old decision, new decision, old right, new right), model-only vs now
    downgraded = []  # items that were auto with the model alone and are not now

    for chat in chats:
        gold_items = labels.get(chat["id"])
        items = chat["items"]
        aligned = gold_items is not None and len(gold_items) == len(items)
        stats["chats"] += 1
        stats["chats_aligned"] += aligned
        for n, item in enumerate(items):
            ranked = ranker.rank(item["raw_name"], catalog)
            top_id, score = ranked[0] if ranked else (None, 0.0)
            second_id, second = ranked[1] if len(ranked) > 1 else (None, 0.0)
            decision = ranker.decide(score)
            shown = top_id if decision != "not_found" else None
            same["items"] += 1
            same["top1_equals_stored_raw"] += top_id == item["top1"]
            same["top1_equals_stored_by_decision"] += shown == item["top1"]
            if not aligned:
                continue
            gold = gold_id(gold_items[n], id_of)
            if gold == UNKNOWN:
                stats["label_unmapped"] += 1
                continue
            decisions[decision] += 1
            old = ranker._model_scores(spelled_to_digits(item["raw_name"]), catalog)
            old_top, old_score = old[0] if old else (None, 0.0)
            old_decision = ranker.decide(old_score)
            if gold is None:
                right_old, right_new = old_decision == "not_found", decision == "not_found"
            else:
                right_old = old_top == gold and old_decision != "not_found"
                right_new = top_id == gold and decision != "not_found"
            moves[(old_decision, decision, right_old, right_new)] += 1
            if old_decision == "auto" and decision != "auto":
                downgraded.append((chat["id"], item["raw_name"], gold, old_top, top_id, decision, right_old))
            if gold is None:
                stats["out_of_catalog"] += 1
                stats["out_of_catalog_rejected"] += decision == "not_found"
                if decision != "not_found":
                    wrong_auto["auto_out_of_catalog"] += decision == "auto"
                    mistakes.append(
                        (chat["id"], item["raw_name"], None, top_id, decision, score, second_id, second)
                    )
                continue
            stats["in_catalog"] += 1
            correct = top_id == gold
            stats["top1_correct"] += correct
            where[position(ranked, gold)] += 1
            if decision == "auto" and not correct:
                wrong_auto[decision] += 1
            if not correct:
                mistakes.append(
                    (chat["id"], item["raw_name"], gold, top_id, decision, score, second_id, second)
                )

    print(f"kunci={args.key}  chat={stats['chats']}  chat dengan jumlah barang sama dengan label="
          f"{stats['chats_aligned']}")
    print(f"reproduksi top1 tersimpan: mentah {same['top1_equals_stored_raw']}/{same['items']}, "
          f"menurut keputusan {same['top1_equals_stored_by_decision']}/{same['items']}")
    total = stats["in_catalog"]
    print(f"top-1 di katalog: {stats['top1_correct']}/{total} = "
          f"{stats['top1_correct'] / total:.3f}" if total else "tidak ada barang berlabel")
    print(f"di luar katalog ditolak: {stats['out_of_catalog_rejected']}/{stats['out_of_catalog']}")
    auto_wrong = wrong_auto["auto"] + wrong_auto["auto_out_of_catalog"]
    print(f"keputusan (berlabel): {dict(decisions)}")
    print(f"auto tapi salah: {auto_wrong} (di katalog {wrong_auto['auto']}, "
          f"di luar katalog {wrong_auto['auto_out_of_catalog']})  <- tidak boleh naik")
    print(f"posisi jawaban benar di daftar ranker: {dict(where)}")
    print(f"label tanpa pemetaan nama: {stats['label_unmapped']}")
    print("\nperubahan keputusan, model saja -> sekarang (benar sebelum -> benar sesudah):")
    for (old_d, new_d, right_old, right_new), count in sorted(moves.items()):
        if old_d != new_d or right_old != right_new:
            print(f"  {old_d:>9} -> {new_d:<9} {count:3d}   benar {int(right_old)} -> {int(right_new)}")
    print(f"\nauto yang turun: {len(downgraded)} "
          f"(benar sebelumnya {sum(row[-1] for row in downgraded)}, salah {sum(not row[-1] for row in downgraded)})")
    for chat_id, raw, gold, old_top, top, decision, was_right in downgraded[: args.show]:
        mark = "benar" if was_right else "SALAH"
        print(f"  {chat_id} | {raw!r} | label={gold} | dulu auto {old_top} ({mark}) | kini {top} {decision}")
    print(f"\n{min(args.show, len(mistakes))} dari {len(mistakes)} kesalahan:")
    for chat_id, raw, gold, top, decision, score, second_id, second in mistakes[: args.show]:
        print(f"  {chat_id} | {raw!r} | label={gold} | top1={top} {score:.2f} {decision} "
              f"| top2={second_id} {second:.2f}")


if __name__ == "__main__":
    main()