from research.intent_classification.data import load_split
from research.intent_classification.evaluate import (
    CHECK_THRESHOLDS,
    evaluate,
    mean_oof,
    print_policy_header,
    print_policy_row,
)
from research.intent_classification.models import VARIANTS

rows = load_split("train")
print_policy_header()
for name, make_model in VARIANTS.items():
    proba = mean_oof(rows, make_model)
    for t in CHECK_THRESHOLDS:
        print_policy_row(name, t, evaluate(rows, proba, t))