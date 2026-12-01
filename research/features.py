"""
Penerus tipis ke `app/matching/features.py` (kandidat, pasangan, dan fitur pemeringkat).

Kodenya dipindah ke `app/` supaya pelatihan dan layanan memakai fitur yang persis sama.
Berkas ini dipertahankan agar notebook, tes, dan skrip riset yang mengimpor `research.features`
tetap jalan tanpa perubahan. Jangan menaruh logika di sini; ubah `app/matching/features.py`.
"""

from app.matching.features import (
    FEATURE_NAMES,
    build_pairs,
    candidate_ids,
    featurize,
    fits,
    numbers_in,
)

__all__ = ["FEATURE_NAMES", "build_pairs", "candidate_ids", "featurize", "fits", "numbers_in"]