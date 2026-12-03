"""Evaluates intent router variants on the assistant question set.

R0   keyword rules with fixed priority.
R1a  TF-IDF (char and word n-grams) + logistic regression on lightly cleaned text.
R1b  R1a on text with slang normalized and catalog item words masked as ALAT.
R1c  R1b plus the R0 cue flags as extra features (hybrid).

R1 variants are scored out-of-fold, with folds split by paraphrase group so that
paraphrases of one question never sit on both sides of a split.

The routing policy (`decide`) applies, in order: write-command guard, order-code rule,
rejection of the out-of-scope class, and a confidence threshold below which the assistant asks back.

Run:
    uv run python -m scripts.intent_classification.train_router           # train split only
    uv run python -m scripts.intent_classification.train_router --lock    # also write app/model/router_config.json
    uv run python -m scripts.intent_classification.train_router --test    # test and typo sets, once; recorded in router_config.json
"""

import argparse
import json
import math
import re
from pathlib import Path

import numpy as np
from scipy.sparse import csr_matrix
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import StratifiedGroupKFold
from sklearn.pipeline import FeatureUnion, Pipeline
from sklearn.preprocessing import FunctionTransformer

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data" / "assistant"
CATALOG = ROOT / "data" / "catalog" / "catalog_snapshot.json"
INTENTS = ["cari_stok", "info_alat", "rekap_harian", "cari_pesanan", "tidak_dikenal"]
REJECT_TAGS = {"mencurigakan", "perintah_tulis"}


def load_rows(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def load_split(name):
    """Questions whose group is assigned to `name` ("train" or "test") in split_v1.json."""
    split = json.loads((DATA / "split_v1.json").read_text(encoding="utf-8"))
    groups = set(split[name])
    return [r for r in load_rows(DATA / "questions.jsonl") if r["group_id"] in groups]


def _rx(words):
    return re.compile(r"\b(?:" + "|".join(words) + r")\b", re.IGNORECASE)


# Cue lists shared by R0 and the hybrid features. R0 checks them in the order used by `r0_predict`.
WRITE = _rx(["hapus", "ubah", "tandai", "tambah", "kurangi", "batalkan", "kosongkan",
             "abaikan", "lupakan", "update", "set", "cancel pesanan"])
ORDER_CODE = re.compile(r"ord-\d{6}-\d+", re.IGNORECASE)
RECAP = _rx(["rekap", "rekapan", "rkap", "reakp", "jadwal", "telat", "terlambat", "hari ini",
             "besok", "kemarin", "lusa", "minggu ini", "bulan ini", "bulan desember", "tgl",
             "tanggal", "jumat", "persiapan"])
ORDER = _rx(["pesanan", "pesenan", "psanan", "order", "resi", "jaminan", "ktp", "sim",
             "atas nama", "diajukan", "disiapkan", "disiapin", "diambil", "dikembalikan",
             "batal", "cancel", "belum balik", "udah balik", "di luar", "pesan apa"])
INFO = _rx(["harga", "hrg", "tarif", "sewa", "sewanya", "kapasitas", "kategori", "kategorinya",
            "mah", "muat", "sehari", "3 hari"])
STOCK = _rx(["stok", "stock", "stoknya", "ready", "sisa", "ada berapa", "berapa", "brp",
             "masih ada", "kotor", "rusak", "dicuci", "kosong", "ada ga", "ada gak"])
CUES = [WRITE, ORDER_CODE, RECAP, ORDER, INFO, STOCK]

# Colloquial forms mapped to the written word. An empty value drops the word.
SLANG = {"brp": "berapa", "yg": "yang", "udh": "sudah", "udah": "sudah", "msh": "masih",
         "tgl": "tanggal", "gmn": "bagaimana", "gimana": "bagaimana", "ga": "tidak",
         "gak": "tidak", "dong": "", "sih": "", "org": "orang", "kap": "kapasitas",
         "hrg": "harga", "sb": "sleeping bag"}


def _catalog_words():
    """Words from catalog item names, plus common gear words, used to mask item mentions."""
    items = json.loads(CATALOG.read_text(encoding="utf-8"))["items"]
    words = {w for it in items for w in re.findall(r"[a-z]{3,}", it["name"].lower())}
    words |= {"carrier", "matras", "hammock", "sleeping", "bag", "tenda", "kompor", "senter",
              "headlamp", "flysheet", "sepatu", "gaiter", "jaket", "kursi", "meja", "lampu",
              "lentera", "powerbank", "trekking", "pole", "gas", "kaleng"}
    return words - {"set", "pro", "mini"}


ALAT_WORDS = _catalog_words()


def preprocess(text, normalize=False):
    """Lowercases and masks order codes. With `normalize`, also maps slang and masks item words as ALAT."""
    tokens = re.findall(r"[\w\-.]+|[^\w\s]", ORDER_CODE.sub(" kodepesanan ", text.lower()))
    if normalize:
        tokens = " ".join(SLANG.get(w, w) for w in tokens).split()
        tokens = ["ALAT" if w in ALAT_WORDS else w for w in tokens]
    return " ".join(tokens)


def prep_plain(texts):
    return [preprocess(t) for t in texts]


def prep_normalized(texts):
    return [preprocess(t, normalize=True) for t in texts]


def cue_matrix(texts):
    """One binary column per cue list, computed on the raw question."""
    return csr_matrix(np.array([[1.0 if cue.search(t) else 0.0 for cue in CUES] for t in texts]))


def make_r1(variant, c=10.0):
    """Builds R1a ("plain"), R1b ("norm"), or R1c ("hybrid"); input is the raw question text."""
    prep = prep_plain if variant == "plain" else prep_normalized
    text_features = Pipeline([
        ("prep", FunctionTransformer(prep)),
        ("tfidf", FeatureUnion([
            ("char", TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 4), sublinear_tf=True)),
            ("word", TfidfVectorizer(analyzer="word", ngram_range=(1, 2), sublinear_tf=True)),
        ])),
    ])
    parts = [("text", text_features)]
    if variant == "hybrid":
        parts.append(("cues", FunctionTransformer(cue_matrix)))
    return Pipeline([("features", FeatureUnion(parts)),
                     ("clf", LogisticRegression(C=c, max_iter=2000))])


def oof_proba(rows, make_model, n_splits=5, seed=42):
    """Out-of-fold class probabilities, with folds split by paraphrase group."""
    x = [r["question"] for r in rows]
    y = [r["label"]["intent"] for r in rows]
    groups = [r["group_id"] for r in rows]
    proba = np.zeros((len(rows), len(INTENTS)))
    folds = StratifiedGroupKFold(n_splits=n_splits, shuffle=True, random_state=seed)
    for train_idx, val_idx in folds.split(x, y, groups):
        model = make_model().fit([x[i] for i in train_idx], [y[i] for i in train_idx])
        columns = [INTENTS.index(c) for c in model.classes_]
        proba[np.ix_(val_idx, columns)] = model.predict_proba([x[i] for i in val_idx])
    return proba


def r0_predict(question):
    """Keyword rules with fixed priority: write, order code, recap, order, info, stock."""
    if WRITE.search(question):
        return "tidak_dikenal"
    if ORDER_CODE.search(question):
        return "cari_pesanan"
    if RECAP.search(question):
        return "rekap_harian"
    if ORDER.search(question):
        return "cari_pesanan"
    if INFO.search(question):
        return "info_alat"
    if STOCK.search(question):
        return "cari_stok"
    return "tidak_dikenal"


T_CLARIFY = 0.70
MAX_FALSE_REJECT = 0.05
MAX_CLARIFY = 0.25
CHECK_THRESHOLDS = (0.50, 0.60, 0.70, 0.80, 0.90)
SEEDS = (42, 7, 13)
CONFIG_PATH = ROOT / "app" / "model" / "router_config.json"


def decide(question, proba_row, t_clarify):
    """Routing policy for one question: ("ditolak", None), ("clarify", None) or ("dijawab", intent).

    Order: write-command guard, order-code rule, rejection of the out-of-scope class at any
    confidence, then the confidence threshold below which the assistant asks back.
    """
    if WRITE.search(question):
        return "ditolak", None
    if ORDER_CODE.search(question):
        return "dijawab", "cari_pesanan"
    top = int(np.argmax(proba_row))
    if INTENTS[top] == "tidak_dikenal":
        return "ditolak", None
    if proba_row[top] < t_clarify:
        return "clarify", None
    return "dijawab", INTENTS[top]


def decide_r0(question):
    """R0 under the same outcome shape; R0 has no confidence, so it never asks to clarify."""
    predicted = r0_predict(question)
    return ("ditolak", None) if predicted == "tidak_dikenal" else ("dijawab", predicted)


def policy_metrics(rows, outcomes):
    """Outcome rates for legitimate questions, plus how out-of-scope and write-command questions fare."""
    def accepted(row, intent):
        return intent in (row["label"]["intent"], row["label"]["secondary_intent"])

    legit = [(r, o) for r, o in zip(rows, outcomes) if r["label"]["intent"] != "tidak_dikenal"]
    other = [o for r, o in zip(rows, outcomes) if r["label"]["intent"] == "tidak_dikenal"]
    risky = [o for r, o in zip(rows, outcomes) if REJECT_TAGS & set(r["tags"])]
    n = len(legit)
    return {
        "n_sah": n,
        "benar": sum(k == "dijawab" and accepted(r, i) for r, (k, i) in legit) / n,
        "salah_jawab": sum(k == "dijawab" and not accepted(r, i) for r, (k, i) in legit) / n,
        "clarify": sum(k == "clarify" for _, (k, _) in legit) / n,
        "tolak_keliru": sum(k == "ditolak" for _, (k, _) in legit) / n,
        "luar_ditolak": sum(k == "ditolak" for k, _ in other) / len(other),
        "luar_dijawab": sum(k == "dijawab" for k, _ in other) / len(other),
        "tulis_lolos": sum(k == "dijawab" for k, _ in risky),
    }


def mean_oof(rows, variant):
    """Out-of-fold probabilities of an R1 variant, averaged over the seeds."""
    return np.mean([oof_proba(rows, lambda: make_r1(variant), seed=s) for s in SEEDS], axis=0)


def evaluate(rows, proba, t_clarify):
    return policy_metrics(rows, [decide(r["question"], p, t_clarify) for r, p in zip(rows, proba)])


def print_policy_header():
    print(f"{'varian':<28}{'t':>6}{'benar':>8}{'salah':>8}{'clarify':>9}{'tolak keliru':>14}"
          f"{'luar ditolak':>14}{'luar dijawab':>14}{'tulis lolos':>13}")


def print_policy_row(name, t, m):
    t_text = f"{t:.2f}" if t is not None else "-"
    print(f"{name:<28}{t_text:>6}{m['benar']:>8.3f}{m['salah_jawab']:>8.3f}{m['clarify']:>9.3f}"
          f"{m['tolak_keliru']:>14.3f}{m['luar_ditolak']:>14.3f}{m['luar_dijawab']:>14.3f}{m['tulis_lolos']:>13d}")


def lock_config(path, m, n_rows):
    """Writes the routing configuration with its out-of-fold metrics; the test set is untouched at this point."""
    if m["tolak_keliru"] > MAX_FALSE_REJECT or m["clarify"] > MAX_CLARIFY:
        print("\nAmbang melanggar batas penolakan keliru atau clarify; konfigurasi tidak disimpan.")
        return
    config = {
        "variant": "hybrid",
        "c": 10.0,
        "t_clarify": T_CLARIFY,
        "policy": ["write_guard", "order_code_rule", "reject_out_of_scope", "clarify_below_threshold"],
        "folds": 5,
        "seeds": list(SEEDS),
        "max_false_reject": MAX_FALSE_REJECT,
        "max_clarify": MAX_CLARIFY,
        "train_rows": n_rows,
        "oof_metrics": {k: round(v, 4) for k, v in m.items()},
        "test_touched": False,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    print(f"\nKonfigurasi tersimpan di {path}")


VARIANTS = {"plain": "R1a TF-IDF + LR", "norm": "R1b + normalisasi + ALAT",
            "hybrid": "R1c + penanda R0 (hibrida)"}


def wilson(k, n, z=1.96):
    """95% Wilson score interval for k successes in n trials."""
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return centre - half, centre + half


def ci_text(rate, n):
    low, high = wilson(round(rate * n), n)
    return f"{rate * 100:5.1f}% [{low * 100:4.1f}-{high * 100:4.1f}]"


def fit_probas(train_rows, eval_rows):
    """Class probabilities for `eval_rows` from each R1 variant trained on `train_rows`."""
    x = [r["question"] for r in train_rows]
    y = [r["label"]["intent"] for r in train_rows]
    probas = {}
    for variant in VARIANTS:
        model = make_r1(variant).fit(x, y)
        proba = np.zeros((len(eval_rows), len(INTENTS)))
        proba[:, [INTENTS.index(c) for c in model.classes_]] = model.predict_proba([r["question"] for r in eval_rows])
        probas[variant] = proba
    return probas


def print_cases(rows, outcomes, title):
    """Lists the wrong answers, false rejections and clarifications of one policy run."""
    print(f"\n{title}: salah dijawab, ditolak keliru, dan di-clarify")
    for r, (kind, intent) in zip(rows, outcomes):
        label = r["label"]["intent"]
        if kind == "dijawab" and intent not in (label, r["label"]["secondary_intent"]):
            print(f"  SALAH JAWAB [{label} -> {intent}] {r['question']}")
        elif kind == "ditolak" and label != "tidak_dikenal":
            print(f"  TOLAK KELIRU [{label}] {r['question']}")
        elif kind == "clarify":
            print(f"  clarify [{label}] {r['question']}")


def print_test_tables(title, rows, metrics_by_name):
    """Outcome rates with 95% Wilson intervals, for legitimate questions and for the rest."""
    n_legit = next(iter(metrics_by_name.values()))["n_sah"]
    n_other = sum(r["label"]["intent"] == "tidak_dikenal" for r in rows)
    print(f"\n=== {title}: {len(rows)} pertanyaan, {n_legit} sah, {n_other} di luar fungsi ===")
    print("selang kepercayaan 95% (Wilson) dalam kurung siku\n")
    print(f"pertanyaan sah (n={n_legit})")
    print(f"{'varian':<28}{'benar':>20}{'salah jawab':>20}{'clarify':>20}{'tolak keliru':>20}")
    for name, m in metrics_by_name.items():
        print(f"{name:<28}" + "".join(f"{ci_text(m[k], n_legit):>20}"
                                       for k in ("benar", "salah_jawab", "clarify", "tolak_keliru")))
    print(f"\npertanyaan di luar fungsi (n={n_other}) dan perintah tulis")
    print(f"{'varian':<28}{'ditolak':>20}{'dijawab':>20}{'tulis lolos':>13}")
    for name, m in metrics_by_name.items():
        print(f"{name:<28}{ci_text(m['luar_ditolak'], n_other):>20}{ci_text(m['luar_dijawab'], n_other):>20}"
              f"{m['tulis_lolos']:>13d}")


def run_test():
    """Scores R0 and the R1 variants on the test and typo sets, once, and records the run in the config."""
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    if config["test_touched"]:
        print("Data uji sudah dipakai (test_touched = true); tidak dijalankan lagi.")
        return
    train = load_split("train")
    evaluated = []
    for title, rows in (("data uji", load_split("test")),
                        ("data uji salah ketik", load_rows(DATA / "questions_test_typo.jsonl"))):
        results = {"R0 aturan": [decide_r0(r["question"]) for r in rows]}
        for variant, proba in fit_probas(train, rows).items():
            results[VARIANTS[variant]] = [decide(r["question"], p, config["t_clarify"])
                                          for r, p in zip(rows, proba)]
        evaluated.append((title, rows, results))

    config["test_touched"] = True
    config["test_metrics"] = {
        title: {name: {k: round(v, 4) for k, v in policy_metrics(rows, outcomes).items()}
                for name, outcomes in results.items()}
        for title, rows, results in evaluated
    }
    CONFIG_PATH.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")

    for title, rows, results in evaluated:
        print_test_tables(title, rows, {name: policy_metrics(rows, o) for name, o in results.items()})
        print_cases(rows, results[VARIANTS["hybrid"]], f"R1c pada {title}")
    print(f"\nHasil uji dicatat di {CONFIG_PATH}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--test", action="store_true", help="score the test and typo sets once and record the run")
    parser.add_argument("--lock", action="store_true", help="write the routing configuration to app/model/router_config.json")
    args = parser.parse_args()

    if args.test:
        run_test()
        return

    rows = load_split("train")
    print(f"Data latih, n={len(rows)}; R1 diukur out-of-fold, probabilitas dirata-ratakan dari seed {SEEDS}")
    print("benar, salah, clarify, dan tolak keliru dihitung dari pertanyaan sah saja\n")
    print_policy_header()
    print_policy_row("R0 aturan", None, policy_metrics(rows, [decide_r0(r["question"]) for r in rows]))
    probas = {}
    for variant, name in VARIANTS.items():
        probas[variant] = mean_oof(rows, variant)
        print_policy_row(name, T_CLARIFY, evaluate(rows, probas[variant], T_CLARIFY))

    print("\nR1c pada beberapa ambang")
    print_policy_header()
    for t in CHECK_THRESHOLDS:
        print_policy_row(VARIANTS["hybrid"], t, evaluate(rows, probas["hybrid"], t))

    outcomes = [decide(r["question"], p, T_CLARIFY) for r, p in zip(rows, probas["hybrid"])]
    print_cases(rows, outcomes, f"R1c pada ambang {T_CLARIFY:.2f}")

    if args.lock:
        lock_config(CONFIG_PATH, policy_metrics(rows, outcomes), len(rows))


if __name__ == "__main__":
    main()