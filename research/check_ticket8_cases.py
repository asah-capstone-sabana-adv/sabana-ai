"""Ticket 8 cases through the ranker: model alone ("dulu") and with spelled numbers, aliases, and
look-alike limit ("kini"). Prints the decision and the top candidates. No LLM, no test data.

Run: uv run python -m research.check_ticket8_cases
"""

import json
from pathlib import Path

from app.matching.numbers import spelled_to_digits
from app.matching.ranker import load_ranker

ROOT = Path(__file__).resolve().parents[1]

CASES = [
    # alias
    "sb", "drone", "tongkat gunung", "lmp kepala", "pket bbq", "carier sedang",
    # spelled numbers
    "tenda empat orang", "carrier enam puluh liter", "tenda enam orang",
    # generic words: the staff (or the assistant) should be asked which one
    "tenda", "carrier", "sleeping bag", "meja lipat", "flysheet",
    # letters that look alike
    "kompor", "kompas",
    # condition words
    "alat yang dicuci", "alat yang kotor",
    # specific names that must stay automatic
    "tenda prisma", "cooking set ds-300", "kursi lipat mini", "carrier 60 liter",
]


def show(label: str, scored: list[tuple[str, float]], ranker, names: dict[str, str]) -> None:
    top = scored[:3]
    decision = ranker.decide(top[0][1]) if top else "not_found"
    shown = "; ".join(f"{i} {s:.2f} {names[i][:28]}" for i, s in top)
    print(f"    {label:5} {decision:9} {shown}")


def main() -> None:
    snapshot = ROOT / "data" / "catalog" / "catalog_snapshot.json"
    catalog = json.loads(snapshot.read_text(encoding="utf-8"))["items"]
    names = {item["item_id"]: item["name"] for item in catalog}
    ranker = load_ranker(ROOT / "app" / "model")
    for raw in CASES:
        print(repr(raw))
        show("dulu", ranker._model_scores(spelled_to_digits(raw), catalog), ranker, names)
        show("kini", ranker.rank(raw, catalog), ranker, names)


if __name__ == "__main__":
    main()