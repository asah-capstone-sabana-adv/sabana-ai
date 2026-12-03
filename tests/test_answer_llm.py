"""Tests for LLM-written answers (`app/services/answer_llm.py`, ASST-11).

The gate is a fake implementing `LlmGate` that returns a fixed `LlmReply` or None, so the tests
need no network and no API key. Remove the module-level skip when ASST-11 starts.
"""

import pytest

pytestmark = pytest.mark.skip(reason="ASST-11: LLM answers not implemented yet")


class TestFakta:
    def test_hanya_field_daftar_putih(self):
        """Facts hold no phone number, notes, or costs, and names stay short ("Rani S.")."""

    def test_total_sudah_dihitung(self):
        """Totals are present in the facts, so the LLM never has to add numbers."""


class TestPrompt:
    def test_fakta_di_dalam_pembatas(self):
        """The user prompt wraps the facts in <fakta>...</fakta>."""


class TestCekBentuk:
    def test_jawaban_wajar_lolos(self):
        """One paragraph, two sentences, no markdown: accepted."""

    def test_markdown_ditolak(self):
        """'**', '#', backticks, or a line starting with '-': rejected."""

    def test_baris_baru_ditolak(self):
        """A newline: rejected."""

    def test_lebih_dari_tiga_kalimat_ditolak(self):
        """Four sentences or more than 400 characters: rejected."""


class TestCekAngka:
    def test_angka_dari_fakta_lolos(self):
        """Every number and ORD- code is in the facts: accepted."""

    def test_angka_karangan_ditolak(self):
        """A number not present in the facts: rejected."""

    def test_kata_bilangan_ditolak(self):
        """'dua pesanan terlambat': rejected even though 2 is in the facts."""

    def test_kode_pesanan_karangan_ditolak(self):
        """An ORD- code not in the facts: rejected."""


class TestJatuhKeTemplat:
    def test_gerbang_none(self):
        """The gate returns None: compose_llm_answer returns None."""

    def test_sisa_tenggat_kurang_dari_tiga_detik(self):
        """remaining_s below 3: the gate is not called, result None."""

    def test_cek_gagal(self):
        """Shape or number check fails: result None."""
