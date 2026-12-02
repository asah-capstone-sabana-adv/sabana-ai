"""
Penerus tipis ke `app/matching/fuzzy.py` (normalisasi teks dan pencocokan fuzzy nama alat).

Berkas ini dipertahankan agar notebook, tes, dan skrip riset yang mengimpor
`research.matchers.fuzzy` tetap jalan tanpa perubahan. Jangan menaruh logika di sini;
ubah `app/matching/fuzzy.py`.
"""

from app.matching.fuzzy import build_aliases, match, normalize

__all__ = ["build_aliases", "match", "normalize"]