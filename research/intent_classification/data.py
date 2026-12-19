"""Data access for the intent router experiments, and the source of the frozen ALAT word list.

`app/model/router_alat_words.json` is what serving loads (the catalog is not in the Docker image).
Regenerate it after the catalog changes with:
    uv run python -m research.intent_classification.data --write-alat-words
"""

import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data" / "assistant"
CATALOG = ROOT / "data" / "catalog" / "catalog_snapshot.json"
# v3.1: the v3 test set (used once, 19 Dec 2026) is training data; the next test set is v4.
SPLIT_FILE = DATA / "split_v3_1.json"
ALAT_WORDS_FILE = ROOT / "app" / "model" / "router_alat_words.json"
REJECT_TAGS = {"mencurigakan", "perintah_tulis"}


def load_rows(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def load_split(name):
    """Questions whose group is assigned to `name` ("train" or "test") in `SPLIT_FILE`."""
    split = json.loads(SPLIT_FILE.read_text(encoding="utf-8"))
    groups = set(split[name])
    return [r for r in load_rows(DATA / "questions.jsonl") if r["group_id"] in groups]


def build_alat_words():
    """Words from catalog item names, plus common gear words, used to mask item mentions."""
    items = json.loads(CATALOG.read_text(encoding="utf-8"))["items"]
    words = {w for it in items for w in re.findall(r"[a-z]{3,}", it["name"].lower())}
    words |= {"carrier", "matras", "hammock", "sleeping", "bag", "tenda", "kompor", "senter",
              "headlamp", "flysheet", "sepatu", "gaiter", "jaket", "kursi", "meja", "lampu",
              "lentera", "powerbank", "trekking", "pole", "gas", "kaleng"}
    return words - {"set", "pro", "mini"}


def write_alat_words(path=ALAT_WORDS_FILE):
    """Writes `build_alat_words()` as a sorted JSON list."""
    path.write_text(json.dumps(sorted(build_alat_words()), indent=2, ensure_ascii=False) + "\n",
                    encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write-alat-words", action="store_true",
                        help="write app/model/router_alat_words.json from the catalog snapshot")
    if parser.parse_args().write_alat_words:
        write_alat_words()
        print(f"Tersimpan di {ALAT_WORDS_FILE}")
    else:
        parser.print_help()
