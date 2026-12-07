"""R1 model variants for the intent router, and the registry the evaluation iterates over.

Adding a candidate takes one factory and one `VARIANTS` entry. Feature functions come from
`app.intent.features` so that a pickled model never references this package.
"""

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import FeatureUnion, Pipeline
from sklearn.preprocessing import FunctionTransformer

from app.intent.features import cue_matrix, prep_normalized, prep_plain
from research.intent_classification.candidates import CANDIDATES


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


R1A = "R1a TF-IDF + LR"
R1B = "R1b + normalisasi + ALAT"
R1C = "R1c + penanda R0 (hibrida)"

# Display name -> zero-argument factory returning a fresh, unfitted estimator.
VARIANTS = {
    R1A: lambda: make_r1("plain"),
    R1B: lambda: make_r1("norm"),
    R1C: lambda: make_r1("hybrid"),
}
VARIANTS.update(CANDIDATES)
