"""
Buat pembagian data latih, validasi, dan uji dari data sintetis DS.

Aturan (lihat docs/chat_extraction/experiment_sheet.md bagian 3.3):
- dipecah per id chat, bukan per item, supaya item satu chat tidak terpecah
- stratifikasi menurut `kind` (format_toko, casual) dan ada tidaknya item
  `tidak_ada` (menurut catatan DS), supaya irisan penting ada di ketiga bagian
- seed tetap, hasilnya disimpan sebagai daftar id (file ini yang di-commit)
- hash file sumber ikut disimpan, jadi perubahan data terdeteksi

Pakai:
    uv run python scripts/make_split.py            # buat data/splits/split_v1.json
    uv run python scripts/make_split.py --verify   # periksa file split terhadap data
"""

import argparse
import hashlib
import json
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data/synthetic_chat.jsonl"
OUT = ROOT / "data/splits/split_v1.json"

RATIOS = {"train": 0.70, "val": 0.15, "test": 0.15}
PARTS = ("train", "val", "test")


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_chats(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def stratum(chat: dict) -> str:
    """Kunci stratifikasi: jenis chat dan ada tidaknya item `tidak_ada`."""
    has_missing = any(i.get("catatan") == "tidak_ada" for i in chat["order"]["items"])
    return f'{chat["kind"]}|{"ada_tidak_ada" if has_missing else "semua_ada"}'


def allocate(n: int) -> tuple[int, int, int]:
    """Jumlah (train, val, test) untuk satu strata berisi n chat."""
    n_val = int(n * RATIOS["val"] + 0.5)
    n_test = int(n * RATIOS["test"] + 0.5)
    return n - n_val - n_test, n_val, n_test


def split_ids(chats: list[dict], seed: int) -> dict[str, list[str]]:
    strata: dict[str, list[str]] = defaultdict(list)
    for chat in sorted(chats, key=lambda c: c["id"]):  # urutan tetap sebelum diacak
        strata[stratum(chat)].append(chat["id"])

    rng = random.Random(seed)
    result: dict[str, list[str]] = {p: [] for p in PARTS}
    for key in sorted(strata):  # urutan strata tetap
        ids = strata[key]
        rng.shuffle(ids)
        n_train, n_val, n_test = allocate(len(ids))
        result["train"] += ids[:n_train]
        result["val"] += ids[n_train : n_train + n_val]
        result["test"] += ids[n_train + n_val : n_train + n_val + n_test]
    return {p: sorted(ids) for p, ids in result.items()}


def check_split(ids: dict[str, list[str]], chats: list[dict]) -> None:
    """Setiap id tepat satu kali, dan tidak ada id yang tidak dikenal."""
    all_ids = [i for p in PARTS for i in ids[p]]
    expected = {c["id"] for c in chats}
    if len(all_ids) != len(set(all_ids)):
        raise SystemExit("GAGAL: ada id di lebih dari satu bagian")
    if set(all_ids) != expected:
        missing = expected - set(all_ids)
        extra = set(all_ids) - expected
        raise SystemExit(f"GAGAL: id hilang={len(missing)}, id tak dikenal={len(extra)}")


def summarize(ids: dict[str, list[str]], chats: list[dict]) -> dict:
    by_id = {c["id"]: c for c in chats}
    out: dict = {"chats": {p: len(ids[p]) for p in PARTS}}
    for label, fn in (
        ("kind", lambda c: c["kind"]),
        ("strata", stratum),
    ):
        out[label] = {p: dict(sorted(Counter(fn(by_id[i]) for i in ids[p]).items())) for p in PARTS}
    out["item_rows"] = {p: sum(len(by_id[i]["order"]["items"]) for i in ids[p]) for p in PARTS}
    out["item_tidak_ada"] = {
        p: sum(
            1
            for i in ids[p]
            for it in by_id[i]["order"]["items"]
            if it.get("catatan") == "tidak_ada"
        )
        for p in PARTS
    }
    return out


def rare_in_train(ids: dict[str, list[str]], chats: list[dict], k: int = 3) -> list[tuple[str, int]]:
    """Nama resmi (bukan `tidak_ada`) yang muncul kurang dari k kali di data latih."""
    by_id = {c["id"]: c for c in chats}
    train_count: Counter = Counter()
    all_names: set[str] = set()
    for c in chats:
        for it in c["order"]["items"]:
            if it.get("catatan") != "tidak_ada":
                all_names.add(it["nama"])
    for i in ids["train"]:
        for it in by_id[i]["order"]["items"]:
            if it.get("catatan") != "tidak_ada":
                train_count[it["nama"]] += 1
    return sorted(((n, train_count[n]) for n in all_names if train_count[n] < k), key=lambda x: x[1])


def build(seed: int, version: str) -> dict:
    chats = load_chats(DATA)
    ids = split_ids(chats, seed)
    check_split(ids, chats)
    return {
        "split_version": version,
        "seed": seed,
        "ratios": RATIOS,
        "stratify_by": ["kind", "ada_item_tidak_ada"],
        "unit": "id chat",
        "source": {
            "file": str(DATA.relative_to(ROOT)),
            "sha256": sha256_of(DATA),
            "chats": len(chats),
        },
        "summary": summarize(ids, chats),
        "ids": ids,
    }


def verify(path: Path) -> None:
    split = json.loads(path.read_text(encoding="utf-8"))
    if sha256_of(DATA) != split["source"]["sha256"]:
        raise SystemExit("GAGAL: data sumber berubah sejak split dibuat (hash beda)")
    chats = load_chats(DATA)
    check_split(split["ids"], chats)
    rebuilt = split_ids(chats, split["seed"])
    if rebuilt != split["ids"]:
        raise SystemExit("GAGAL: split tidak bisa direproduksi dari seed")
    print(f"OK: {path.name} cocok dengan data dan seed {split['seed']}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--version", default="v1")
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--verify", action="store_true", help="periksa file split yang ada, tanpa menulis")
    args = parser.parse_args()

    if args.verify:
        verify(args.out)
        return

    split = build(args.seed, args.version)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(split, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    s = split["summary"]
    print(f"Ditulis: {args.out}")
    print("chat      :", s["chats"])
    print("item      :", s["item_rows"])
    print("tidak_ada :", s["item_tidak_ada"])
    for key, count in s["strata"]["train"].items():
        print(f"  {key:28} train={count:4} val={s['strata']['val'].get(key, 0):4} test={s['strata']['test'].get(key, 0):4}")
    rare = rare_in_train(split["ids"], load_chats(DATA))
    if rare:
        print(f"Nama dengan < 3 contoh di data latih: {len(rare)}", file=sys.stderr)
        for name, n in rare:
            print(f"  {n}  {name}", file=sys.stderr)


if __name__ == "__main__":
    main()
