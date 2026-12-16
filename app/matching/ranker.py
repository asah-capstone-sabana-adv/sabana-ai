"""
Pemuat dan pemakai model pemeringkat nama alat (Model B) untuk layanan.

Artefak dan ambang dibaca sekali dari `app/model/`:
- `ranker.joblib`: classifier terlatih (dari `scripts/train_ranker.py`)
- `ranker_config.json`: ambang terkunci, versi fitur, dan `candidate_top_k`

Skor kandidat adalah probabilitas cocok dari classifier (0..1). Keputusan memakai skor teratas:
>= t_auto dicocokkan otomatis, >= t_review perlu dicek pegawai, selain itu tidak ditemukan.

Sebelum dan sesudah classifier ada tiga langkah yang tidak mengubah model maupun ambang:
1. angka dieja diubah menjadi angka ("tenda empat orang" -> "tenda 4 orang"), `numbers.py`;
2. kamus alias (sinonim, singkatan, salah ketik, dan default toko untuk nama umum tanpa ukuran)
   mengisi kandidat teratas, `aliases.py`; alias yang menunjuk beberapa alat disaring dengan angka
   di nama mentah; alias yang menunjuk satu alat dipakai apa adanya dan kandidat lainnya dibatasi di
   bawah ambang auto;
3. kembaran dan petunjuk kapasitas, `ambiguity.py`: nama yang angkanya dijelaskan dua alat sama
   baiknya ("tenda kapasitas 2") tidak boleh auto, dan angka yang hanya cocok dengan satu alat lain
   menjadikan alat itu top-1 dengan review.
"""

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import joblib

from app import config
from app.matching.aliases import HIT_SCORE, apply_aliases
from app.matching.ambiguity import MARGIN, settle
from app.matching.features import FEATURE_NAMES, build_pairs, featurize
from app.matching.numbers import spelled_to_digits

Decision = Literal["auto", "review", "not_found"]


@dataclass(frozen=True)
class Ranker:
    model: Any
    t_auto: float
    t_review: float
    top_k: int
    version: str

    def _model_scores(self, raw_name: str, catalog: list[dict]) -> list[tuple[str, float]]:
        """Skor classifier saja, urut menurun."""
        row = {"chat_id": "", "line_idx": 0, "raw_name": raw_name, "gold_item_id": None}
        pairs = build_pairs([row], catalog, top_k=self.top_k)
        if not pairs:
            return []
        X = featurize(pairs, catalog)
        proba = self.model.predict_proba(X)[:, 1]
        scored = [(p["item_id"], float(s)) for p, s in zip(pairs, proba, strict=True)]
        scored.sort(key=lambda x: x[1], reverse=True)
        return scored

    def rank(self, raw_name: str, catalog: list[dict]) -> list[tuple[str, float]]:
        """Kandidat (item_id, skor 0..1) untuk satu nama mentah, urut menurun."""
        name = spelled_to_digits(raw_name)
        scored = self._model_scores(name, catalog)
        aliased = apply_aliases(name, scored, catalog)
        if aliased is not scored and aliased[0][1] >= HIT_SCORE:
            # satu alias pasti: alat itu saja yang auto, kandidat lain menjadi alternatif di bawahnya
            ceiling = min(HIT_SCORE, self.t_auto) - MARGIN
            return aliased[:1] + [(i, min(s, ceiling)) for i, s in aliased[1:]]
        return settle(name, aliased, catalog, self.t_auto, self.t_review)

    def decide(self, top_score: float) -> Decision:
        """Keputusan dari skor kandidat teratas."""
        if top_score >= self.t_auto:
            return "auto"
        elif top_score >= self.t_review:
            return "review"
        else:
            return "not_found"


def load_ranker(model_dir: Path) -> Ranker:
    """
    Read config and artifacts of model,
    then ensure the version of features is compatible with the model.
    """
    # read config
    config_path = model_dir / "ranker_config.json"
    with open(config_path, "r", encoding="utf-8") as f:
        cfg = json.load(f)
        if cfg["feature_names"] != FEATURE_NAMES:
            raise ValueError(f"Versi fitur {FEATURE_NAMES} tidak cocok dengan model {cfg['feature_names']}")
        if not 0 < cfg["t_review"] < cfg["t_auto"] <= 1:
            raise ValueError(f"Ambang tidak valid: t_review={cfg['t_review']}, t_auto={cfg['t_auto']}")
    # read model artifact
    model_path = model_dir / "ranker.joblib"
    model = joblib.load(model_path)
    return Ranker(
        model=model,
        t_auto=cfg["t_auto"],
        t_review=cfg["t_review"],
        top_k=cfg["candidate_top_k"],
        version=f'{cfg["classifier"]}-{cfg["feature_version"]}',
    )


@lru_cache
def get_ranker() -> Ranker:
    """once per process, cache di memori supaya tidak perlu baca berkas tiap kali ada request"""
    return load_ranker(config.get_settings().model_dir)


def ranker_loaded() -> bool:
    """
    True when ranker is loaded successfully, False otherwise.
    """
    return get_ranker.cache_info().currsize > 0