"""Per-slot accuracy of argument extraction on the training split (ASST-06).

Runs `app.services.arguments.extract_args` with the real Model B ranker on
`load_split("train")` and prints, per slot, exact-match accuracy against the labels and the
rows that were wrong. Only rows whose intent uses the slot are counted. The test split is
scored once, together with the router, in ASST-05b.

Item mentions are paired with labels by their ids: a labeled item counts when a mention names
it first, an ambiguous label when a mention shares a candidate, and a missing item when a
mention has no id.

Run: uv run python -m research.arguments.evaluate [--all]
     uv run python -m research.arguments.evaluate --test    # test split, once, before the router test
"""

import argparse
import json
import re
from collections import defaultdict
from datetime import date

from app.matching.ranker import get_ranker
from app.schemas.assistant import AssistantFunction
from app.schemas.assistant_internal import AssistantArgs, ItemMatch
from app.schemas.extract import CatalogItem
from app.services.arguments import extract_args
from research.intent_classification.data import CATALOG, ROOT, load_split
from research.intent_classification.evaluate import ci_text

ITEM_FUNCTIONS = (AssistantFunction.CARI_STOK, AssistantFunction.INFO_ALAT)
CONFIG_PATH = ROOT / "app" / "model" / "router_config.json"
SHOWN_ERRORS = 12
ORDER_CODE = re.compile(r"\bORD[\s\-]*(\d{6})[\s\-]*(\d{1,4})\b", flags=re.IGNORECASE)  # same rule as the extractor
TARGETS = {"alat ber-id (top-1)": 0.85, "tanggal": 0.95}


class Tally:
    """Correct and total counts per slot, with a note for every wrong row."""

    def __init__(self):
        self.counts: dict[str, list[int]] = defaultdict(lambda: [0, 0])
        self.errors: dict[str, list[str]] = defaultdict(list)

    def add(self, slot: str, correct: bool, note: str) -> None:
        self.counts[slot][0] += correct
        self.counts[slot][1] += 1
        if not correct:
            self.errors[slot].append(note)

    def report(self, show_all: bool) -> None:
        for slot, (correct, total) in self.counts.items():
            target = f"  (target {TARGETS[slot]:.2f})" if slot in TARGETS else ""
            print(f"{slot}: {correct}/{total} = {correct / total:.3f}{target}")
            errors = self.errors[slot]
            for note in errors if show_all else errors[:SHOWN_ERRORS]:
                print(f"    {note}")
            if not show_all and len(errors) > SHOWN_ERRORS:
                print(f"    ... {len(errors) - SHOWN_ERRORS} lagi (pakai --all)")


def score_items(tally: Tally, question: str, predicted: list[ItemMatch], labels: list[dict]) -> None:
    found = [(m.raw_name, m.item_ids) for m in predicted]
    note = f"{question!r}: label={[(i['raw_name'], i['item_id'] or i.get('note')) for i in labels]} hasil={found}"
    tally.add("jumlah sebutan per pertanyaan", len(predicted) == len(labels), note)
    remaining = list(predicted)
    for label in labels:
        if label["item_id"]:
            slot = "alat ber-id (top-1)"
            match = next((m for m in remaining if m.item_ids[:1] == [label["item_id"]]), None)
        elif label.get("note") == "tidak_ada":
            slot = "alat tidak ada (tanpa id)"
            match = next((m for m in remaining if not m.item_ids), None)
        else:
            slot = "alat ambigu (memuat kandidat)"
            wanted = set(label.get("candidates") or [])
            match = next((m for m in remaining if wanted & set(m.item_ids)), None)
        if match:
            remaining.remove(match)
        tally.add(slot, match is not None, note)


def normalize_order_code(code: str | None) -> str | None:
    """Writes an order code as "ORD-<6 digits>-<sequence as typed>", as the extractor does.

    Labels keep the code as staff typed it ("ord 202612 0042"), so both sides are put in the
    standard form before comparing. A value that does not match the pattern is returned as is.
    """
    found = ORDER_CODE.search(code) if code else None
    return f"ORD-{found.group(1)}-{found.group(2)}" if found else code


def normalize_name(name: str | None) -> str | None:
    """Casefolds a customer name and collapses runs of spaces; the shop search ignores case too."""
    return " ".join(name.casefold().split()) if name else name


def score_slot(tally: Tally, slot: str, question: str, expected, got) -> None:
    tally.add(slot, expected == got, f"{question!r}: label={expected} hasil={got}")


def score_row(tally: Tally, row: dict, args: AssistantArgs) -> None:
    question, label = row["question"], row["label"]
    if label["intent"] in ITEM_FUNCTIONS:
        score_items(tally, question, args.items, label["items"])
    elif label["intent"] == AssistantFunction.REKAP_HARIAN:
        got = tuple(day.isoformat() if day else None for day in (args.date_from, args.date_to))
        score_slot(tally, "tanggal", question, (label["date_from"], label["date_to"]), got)
    else:
        status = str(args.order_status) if args.order_status else None
        score_slot(
            tally,
            "kode pesanan",
            question,
            normalize_order_code(label["order_code"]),
            normalize_order_code(args.order_code),
        )
        score_slot(tally, "status", question, label["order_status"], status)
        score_slot(
            tally, "nama", question, normalize_name(label["customer_name"]), normalize_name(args.customer_name)
        )


def evaluate_split(split: str) -> tuple[Tally, int]:
    """Scores `extract_args` with the real ranker on the questions of `split` that have a function."""
    catalog = [CatalogItem(**item) for item in json.loads(CATALOG.read_text(encoding="utf-8"))["items"]]
    matcher = get_ranker()
    tally = Tally()
    rows = [r for r in load_split(split) if r["label"]["intent"] in set(AssistantFunction)]
    for row in rows:
        function = AssistantFunction(row["label"]["intent"])
        args = extract_args(row["question"], function, catalog, date.fromisoformat(row["today"]), matcher)
        score_row(tally, row, args)
    return tally, len(rows)


def run_test() -> None:
    """Scores the test split once and records the counts in router_config.json before printing."""
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    if "arguments_test_metrics" in config:
        print("Data uji argumen sudah dipakai (arguments_test_metrics ada); tidak dijalankan lagi.")
        return
    tally, n_rows = evaluate_split("test")
    config["arguments_test_metrics"] = {
        slot: {"benar": correct, "total": total} for slot, (correct, total) in tally.counts.items()
    }
    CONFIG_PATH.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    print(f"Data uji, {n_rows} pertanyaan dengan fungsi; selang kepercayaan 95% (Wilson) dalam kurung siku\n")
    for slot, (correct, total) in tally.counts.items():
        print(f"{slot}: {correct}/{total}  {ci_text(correct / total, total)}")
    tally.report(show_all=True)
    print(f"\nHasil uji dicatat di {CONFIG_PATH}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Akurasi ekstraksi argumen di data latih.")
    parser.add_argument("--all", action="store_true", help="cetak semua baris yang salah")
    parser.add_argument("--test", action="store_true", help="skor data uji sekali dan catat di router_config.json")
    args = parser.parse_args()
    if args.test:
        run_test()
        return
    tally, n_rows = evaluate_split("train")
    print(f"Data latih, {n_rows} pertanyaan dengan fungsi\n")
    tally.report(args.all)


if __name__ == "__main__":
    main()
