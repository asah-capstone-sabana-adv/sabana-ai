"""Evaluates intent router variants on the assistant question set.

R0   keyword rules with fixed priority.
R1a  TF-IDF (char and word n-grams) + logistic regression on lightly cleaned text.
R1b  R1a on text with slang normalized and catalog item words masked as ALAT.
R1c  R1b plus the R0 cue flags as extra features (hybrid).

R1 variants are scored out-of-fold, with folds split by paraphrase group so that
paraphrases of one question never sit on both sides of a split.

The routing policy (`app.intent.policy.decide`) applies, in order: write-command guard,
off-scope guard, order-code rule, rejection of the out-of-scope class, and a confidence threshold below which
the assistant asks back.

Run:
    uv run python -m research.intent_classification.train_router           # train split only
    uv run python -m research.intent_classification.train_router --lock    # also write app/model/router_config.json and router.joblib
    uv run python -m research.intent_classification.train_router --lock --variant "R1c + penanda R0 (hibrida)"
    uv run python -m research.intent_classification.train_router --test    # test and typo sets, once; recorded in router_config.json
"""

import argparse
import hashlib
import json
import pickle

import joblib
import sklearn

from app.intent.policy import decide, decide_r0
from research.intent_classification.data import DATA, ROOT, load_rows, load_split
from research.intent_classification.evaluate import (
    CHECK_THRESHOLDS,
    MAX_CLARIFY,
    MAX_FALSE_REJECT,
    SEEDS,
    T_CLARIFY,
    evaluate,
    fit_probas,
    mean_oof,
    policy_metrics,
    print_cases,
    print_policy_header,
    print_policy_row,
    print_test_tables,
)
from research.intent_classification.models import R1C, VARIANTS

MODEL_DIR = ROOT / "app" / "model"
CONFIG_PATH = MODEL_DIR / "router_config.json"
ARTIFACT_NAME = "router.joblib"


def lock_config(path, m, n_rows, variant_name):
    """Writes the routing configuration of `variant_name` with its out-of-fold metrics and returns
    True; the test set is untouched at this point. Returns False when the metrics break a limit.
    """
    if m["tolak_keliru"] > MAX_FALSE_REJECT or m["clarify"] > MAX_CLARIFY:
        print("\nAmbang melanggar batas penolakan keliru atau clarify; konfigurasi tidak disimpan.")
        return False
    config = {
        "variant_name": variant_name,
        "t_clarify": T_CLARIFY,
        "policy": ["write_guard", "off_scope_guard", "order_code_rule", "operational_rule", "reject_out_of_scope", "clarify_below_threshold"],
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
    return True


def save_model(variant_name, rows, model_dir=MODEL_DIR):
    """Trains the variant on every training row, saves it as router.joblib, and adds the artifact
    name, its SHA-256, and the scikit-learn version to the configuration.
    """
    model = VARIANTS[variant_name]().fit([r["question"] for r in rows], [r["label"]["intent"] for r in rows])
    assert b"research" not in pickle.dumps(model), "pipeline references research code; move it to app/"
    artifact = model_dir / ARTIFACT_NAME
    joblib.dump(model, artifact)
    config_path = model_dir / "router_config.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    config.update(
        sklearn_version=sklearn.__version__,
        artifact=ARTIFACT_NAME,
        artifact_sha256=hashlib.sha256(artifact.read_bytes()).hexdigest(),
    )
    config_path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    print(f"Model akhir tersimpan di {artifact} ({artifact.stat().st_size / 1024:.0f} KB)")


def run_test():
    """Scores R0 and the R1 variants on the test and typo sets, once, and records the run in the config."""
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    if config["test_touched"]:
        print("Data uji sudah dipakai (test_touched = true); tidak dijalankan lagi.")
        return
    if "artifact_sha256" not in config:
        print("Model akhir belum dikunci; jalankan --lock lebih dulu.")
        return
    winner = config["variant_name"]
    train = load_split("train")
    evaluated = []
    for title, rows in (("data uji", load_split("test")),
                        ("data uji salah ketik", load_rows(DATA / "questions_test_typo.jsonl"))):
        results = {"R0 aturan": [decide_r0(r["question"]) for r in rows]}
        for name, proba in fit_probas(train, rows).items():
            results[name] = [decide(r["question"], p, config["t_clarify"])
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
        print_cases(rows, results[winner], f"{winner} pada {title}")
    print(f"\nHasil uji dicatat di {CONFIG_PATH}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--test", action="store_true", help="score the test and typo sets once and record the run")
    parser.add_argument("--lock", action="store_true", help="write the routing configuration and the final model to app/model/")
    parser.add_argument("--variant", default=R1C, choices=list(VARIANTS), help="variant to lock (default R1c)")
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
    for name, make_model in VARIANTS.items():
        probas[name] = mean_oof(rows, make_model)
        print_policy_row(name, T_CLARIFY, evaluate(rows, probas[name], T_CLARIFY))

    print("\nR1c pada beberapa ambang")
    print_policy_header()
    for t in CHECK_THRESHOLDS:
        print_policy_row(R1C, t, evaluate(rows, probas[R1C], t))

    outcomes = [decide(r["question"], p, T_CLARIFY) for r, p in zip(rows, probas[args.variant])]
    print_cases(rows, outcomes, f"{args.variant} pada ambang {T_CLARIFY:.2f}")

    if args.lock and lock_config(CONFIG_PATH, policy_metrics(rows, outcomes), len(rows), args.variant):
        save_model(args.variant, rows)


if __name__ == "__main__":
    main()
