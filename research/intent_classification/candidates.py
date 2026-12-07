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


def make_fasttext_supervised():
    """R6: fastText supervised classifier (AI 1, ASST-05a F2)."""
    raise NotImplementedError


def make_fasttext_vectors_lr():
    """R7: mean of pretrained cc.id vectors + logistic regression (AI 1, ASST-05a F1, comparison only)."""
    raise NotImplementedError


def make_svm():
    raise NotImplementedError


def make_naive_bayes():
    raise NotImplementedError


def make_word2vec_lr():
    raise NotImplementedError


def make_embedding_lr():
    raise NotImplementedError


# Display name -> factory. Add an entry only once its factory works.
CANDIDATES = {}
