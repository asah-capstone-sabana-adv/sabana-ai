"""Tests for the alias table (`app/matching/aliases.py`)."""

import json
from pathlib import Path

import pytest

from app.matching.aliases import AMBIGUOUS_SCORE, HIT_SCORE, apply_aliases, lookup

SCORED = [("TDR-02", 0.40), ("TDR-01", 0.32), ("TND-03", 0.01)]
SNAPSHOT = Path(__file__).resolve().parents[1] / "data" / "catalog" / "catalog_snapshot.json"


@pytest.fixture(scope="module")
def catalog() -> list[dict]:
    return json.loads(SNAPSHOT.read_text(encoding="utf-8"))["items"]


class TestLookup:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("tongkat gunung", ["AKS-01"]),
            ("Tongkat Gunung warna hijau", ["AKS-01"]),
            ("tongkt hiking warna hijau", ["AKS-01"]),  # typo of 'tongkat'
            ("tongkat trekking", ["AKS-01"]),
            ("lmp kepala", ["LMP-02"]),
            ("ayunan hammock", ["SLT-05"]),
            ("pket bbq", ["MSK-07"]),
            ("grill pan komplit", ["MSK-07"]),
            ("sb polar", ["TDR-01"]),
            ("paket bbq 2", ["MSK-07"]),
            ("carier sedang", ["CAR-02"]),  # typo of 'carrier'
            ("carrier besar", ["CAR-01"]),
            ("tas guung 60l", ["CAR-02", "CAR-01"]),  # typo of 'gunung'
            ("gaiter", ["PKN-04"]),
            ("cover sepatu", ["PKN-04"]),
        ],
    )
    def test_alias_cocok(self, raw, expected):
        assert lookup(raw) == expected

    @pytest.mark.parametrize("raw", ["SB", "sb", "sb 2", "SB x3"])
    def test_singkatan_ambigu_tepat_sama(self, raw):
        assert lookup(raw) == ["TDR-01", "TDR-02"]

    @pytest.mark.parametrize(
        "raw",
        [
            "sb bulu tebal",  # exact entry: more words than the key
            "carrier 60 liter",
            "carrier rei 70l",
            "tenda prisma",
            "sleeping bag polar",
            "tongkat",
            "kursi lipat mini",
            "",
        ],
    )
    def test_bukan_alias(self, raw):
        assert lookup(raw) == []


class TestApply:
    def test_satu_alat_di_atas_ambang_auto(self, catalog):
        out = apply_aliases("tongkat gunung", [("PKN-05", 0.03), ("SLT-05", 0.01)], catalog)

        assert out[0] == ("AKS-01", HIT_SCORE)
        assert all(score < HIT_SCORE for _, score in out[1:])

    def test_ambigu_urutan_daftar(self, catalog):
        out = apply_aliases("sb", SCORED, catalog)

        assert out[:2] == [("TDR-01", AMBIGUOUS_SCORE), ("TDR-02", AMBIGUOUS_SCORE)]
        assert [i for i, _ in out] == ["TDR-01", "TDR-02", "TND-03"]

    def test_tanpa_alias_tidak_berubah(self, catalog):
        assert apply_aliases("tenda prisma", SCORED, catalog) is SCORED

    def test_item_di_luar_katalog_diabaikan(self, catalog):
        small = [item for item in catalog if item["item_id"] != "AKS-01"]

        assert apply_aliases("tongkat gunung", [("PKN-05", 0.03)], small) == [("PKN-05", 0.03)]