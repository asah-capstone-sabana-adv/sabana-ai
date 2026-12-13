"""Additional router candidates for ASST-05a, kept apart from `models.py` so that each
experimenter edits a separate file.

A candidate is a zero-argument factory returning a fresh, unfitted estimator with `fit(texts,
labels)` and `predict_proba(texts)`, where texts are raw questions. Register it in `CANDIDATES`
under its display name; `models.VARIANTS` includes every entry, so `train_router` scores it with
the same folds, seeds, threshold, and metrics as R1a-R1c.

Functions used inside a pipeline must come from `app.intent.features` (or another module under
`app/`), never from this package, so that a pickled model loads in the Docker image.

Candidates owned by AI 2:
- R2 TF-IDF + Linear SVM: `LinearSVC` has no `predict_proba`; wrap it in `CalibratedClassifierCV`.
  Its inner folds ignore `group_id`, so note that probabilities may be slightly overconfident.
- R3 TF-IDF + Naive Bayes.
- R4 word2vec + logistic regression: pretrained Indonesian vectors, mean of word vectors.
- R5 lightweight sentence embedding + logistic regression: also record RAM and latency.
"""

from sklearn.calibration import CalibratedClassifierCV
from sklearn.naive_bayes import MultinomialNB
from sklearn.pipeline import Pipeline
from sklearn.svm import LinearSVC


def _r1c_with(classifier):
    """R1c's feature stack (normalised text, char+word TF-IDF, R0 cue flags) with another classifier.

    Reusing `make_r1` keeps the features identical to R1c, so R2 and R3 differ from it only in
    the classifier. The import is inside the function because `models` imports this module.
    """
    from research.intent_classification.models import make_r1

    return Pipeline(make_r1("hybrid").steps[:-1] + [("clf", classifier)])


def make_fasttext_supervised():
    """R6: fastText supervised classifier (AI 1, ASST-05a F2)."""
    raise NotImplementedError


def make_fasttext_vectors_lr():
    """R7: mean of pretrained cc.id vectors + logistic regression (AI 1, ASST-05a F1, comparison only)."""
    raise NotImplementedError


def make_svm():
    """R2: R1c features + LinearSVC, with sigmoid calibration so `predict_proba` exists.

    Sigmoid rather than isotonic because the training set is small (isotonic overfits below
    roughly 1000 rows). The inner 3 folds ignore `group_id` (see module docstring).
    """
    return _r1c_with(CalibratedClassifierCV(LinearSVC(C=1.0), method="sigmoid", cv=3))


def make_naive_bayes():
    """R3: R1c features + multinomial Naive Bayes (all features are non-negative).

    Naive Bayes probabilities tend to be extreme, so the 0.70 threshold will separate fewer
    cases than for R1c; compare `clarify` and `salah` rather than `benar` alone.
    """
    return _r1c_with(MultinomialNB(alpha=0.1))


def make_word2vec_lr():
    raise NotImplementedError


def make_embedding_lr():
    raise NotImplementedError


# Display name -> factory. Add an entry only once its factory works.
CANDIDATES = {
    "R2 TF-IDF + SVM terkalibrasi": make_svm,
    "R3 TF-IDF + Naive Bayes": make_naive_bayes,
}