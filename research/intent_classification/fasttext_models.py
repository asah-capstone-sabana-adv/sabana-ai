"""fastText models behind the scikit-learn fit/predict_proba interface (ASST-05a).

`FastTextClassifier` trains fastText in supervised mode on the router questions (candidate F2).
`FastTextMeanVectors` turns each question into the mean of pretrained fastText word vectors
(candidate F1, comparison only). Both apply `app.intent.features.prep_normalized` first, so the
comparison with R1b and R1c is fair. Requires the `fasttext-numpy2` package (research group).
"""

from sklearn.base import BaseEstimator, ClassifierMixin, TransformerMixin


class FastTextClassifier(BaseEstimator, ClassifierMixin):
    """fastText supervised classifier; thread=1 keeps results reproducible."""

    def __init__(self, dim=50, epoch=50, lr=0.5, minn=2, maxn=4, word_ngrams=2, bucket=200_000, seed=0):
        self.dim = dim
        self.epoch = epoch
        self.lr = lr
        self.minn = minn
        self.maxn = maxn
        self.word_ngrams = word_ngrams
        self.bucket = bucket
        self.seed = seed

    def fit(self, texts, labels):
        raise NotImplementedError

    def predict_proba(self, texts):
        """Columns follow self.classes_."""
        raise NotImplementedError


class FastTextMeanVectors(BaseEstimator, TransformerMixin):
    """Mean pretrained word vector per question; the model file is loaded once per process."""

    def __init__(self, model_path: str):
        self.model_path = model_path

    def fit(self, texts, labels=None):
        return self

    def transform(self, texts):
        raise NotImplementedError
