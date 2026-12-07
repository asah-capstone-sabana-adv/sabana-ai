"""Out-of-fold evaluation, policy metrics, confidence intervals and report printing for the intent router."""

import math

import numpy as np
from sklearn.model_selection import StratifiedGroupKFold

from app.intent.features import INTENTS
from app.intent.policy import decide
from research.intent_classification.data import REJECT_TAGS
from research.intent_classification.models import VARIANTS

T_CLARIFY = 0.70
MAX_FALSE_REJECT = 0.05
MAX_CLARIFY = 0.25
CHECK_THRESHOLDS = (0.50, 0.60, 0.70, 0.80, 0.90)
SEEDS = (42, 7, 13)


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


def mean_oof(rows, make_model):
    """Out-of-fold probabilities of a model factory, averaged over the seeds."""
    return np.mean([oof_proba(rows, make_model, seed=s) for s in SEEDS], axis=0)


def evaluate(rows, proba, t_clarify):
    return policy_metrics(rows, [decide(r["question"], p, t_clarify) for r, p in zip(rows, proba)])


def print_policy_header():
    print(f"{'varian':<28}{'t':>6}{'benar':>8}{'salah':>8}{'clarify':>9}{'tolak keliru':>14}"
          f"{'luar ditolak':>14}{'luar dijawab':>14}{'tulis lolos':>13}")


def print_policy_row(name, t, m):
    t_text = f"{t:.2f}" if t is not None else "-"
    print(f"{name:<28}{t_text:>6}{m['benar']:>8.3f}{m['salah_jawab']:>8.3f}{m['clarify']:>9.3f}"
          f"{m['tolak_keliru']:>14.3f}{m['luar_ditolak']:>14.3f}{m['luar_dijawab']:>14.3f}{m['tulis_lolos']:>13d}")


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
    """Class probabilities for `eval_rows` from each variant, keyed by display name, trained on `train_rows`."""
    x = [r["question"] for r in train_rows]
    y = [r["label"]["intent"] for r in train_rows]
    probas = {}
    for name, make_model in VARIANTS.items():
        model = make_model().fit(x, y)
        proba = np.zeros((len(eval_rows), len(INTENTS)))
        proba[:, [INTENTS.index(c) for c in model.classes_]] = model.predict_proba([r["question"] for r in eval_rows])
        probas[name] = proba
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
