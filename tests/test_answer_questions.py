"""Checks the answer evaluation set (`data/assistant/answer_questions.jsonl`, ASST-14a).

The set is built by `scripts/build_answer_questions.py`. These tests keep the file in step
with the script and with the shapes in `app/schemas/assistant_internal.py`, and make sure it
carries no personal data.
"""

import json
import re
from collections import Counter
from datetime import date

import pytest

from app.schemas.assistant import AssistantFunction
from app.schemas.assistant_internal import (
    ItemMatch,
    OrderResult,
    OrderSearchResult,
    OrderStatus,
    RecapResult,
    StockResult,
)
from app.schemas.extract import CatalogItem
from scripts.build_answer_questions import OUTPUT, TODAY, build_cases, render

REQUIRED_TAGS = {"kosong", "terlambat", "ambigu", "lebih_dari_lima", "jaminan"}
# The anomaly list, the briefing, and the stock condition list are template-only and have no cases in the set.
TEMPLATE_ONLY_FUNCTIONS = (
    AssistantFunction.DAFTAR_ANOMALI,
    AssistantFunction.BRIEFING,
    AssistantFunction.KONDISI_STOK,
)
EVALUATED_FUNCTIONS = [f for f in AssistantFunction if f not in TEMPLATE_ONLY_FUNCTIONS]


@pytest.fixture(scope="module")
def cases() -> list[dict]:
    text = OUTPUT.read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def all_orders(case: dict) -> list[OrderResult]:
    result = case["result"]
    if case["function"] == "cari_pesanan":
        return OrderSearchResult.model_validate(result).orders
    if case["function"] == "rekap_harian":
        recap = RecapResult.model_validate(result)
        return recap.disiapkan + recap.diambil + recap.dikembalikan + recap.terlambat
    return []


def test_file_sesuai_skrip(cases):
    assert OUTPUT.read_text(encoding="utf-8") == render(build_cases())


def test_jumlah_kasus_dua_puluh_sampai_tiga_puluh(cases):
    assert 20 <= len(cases) <= 30


def test_id_unik_dan_berpola(cases):
    ids = [c["id"] for c in cases]
    assert len(ids) == len(set(ids))
    for case in cases:
        assert re.fullmatch(rf"aq-{case['function']}-\d{{2}}", case["id"])


def test_setiap_fungsi_punya_kasus(cases):
    counts = Counter(c["function"] for c in cases)
    for function in EVALUATED_FUNCTIONS:
        assert counts[function.value] >= 4, function


def test_bidang_wajib(cases):
    for case in cases:
        assert case["question"].strip()
        assert case["notes"].strip()
        assert isinstance(case["tags"], list)


def test_bentuk_hasil_sesuai_skema(cases):
    for case in cases:
        result = case["result"]
        match case["function"]:
            case "cari_stok":
                assert result
                [StockResult.model_validate(r) for r in result]
            case "info_alat":
                assert result
                [CatalogItem.model_validate(r) for r in result]
            case "rekap_harian":
                RecapResult.model_validate(result)
            case "cari_pesanan":
                OrderSearchResult.model_validate(result)
            case other:
                pytest.fail(f"fungsi tidak dikenal: {other}")


def test_mention_hanya_untuk_stok_dan_info(cases):
    for case in cases:
        has_mentions = "mentions" in case
        assert has_mentions == (case["function"] in {"cari_stok", "info_alat"}), case["id"]
        if has_mentions:
            [ItemMatch.model_validate(m) for m in case["mentions"]]


def test_id_alat_di_mention_punya_data(cases):
    """The first five mentioned ids each have a result; later ones are the unchecked ones."""
    for case in cases:
        if "mentions" not in case:
            continue
        have = {r["item_id"] for r in case["result"]}
        wanted = [i for m in case["mentions"] for i in m["item_ids"]]
        assert have <= set(wanted), case["id"]
        assert set(wanted[:5]) <= have, case["id"]


def test_tag_wajib_tercakup(cases):
    tags = {t for c in cases for t in c["tags"]}
    assert tags >= REQUIRED_TAGS


def test_active_only_ada_di_pesanan(cases):
    flagged = [c for c in cases if "active_only" in c["tags"]]
    assert flagged
    for case in flagged:
        assert case["result"]["active_only"] is True


def test_hari_terlambat_konsisten_dengan_tanggal(cases):
    for case in cases:
        for o in all_orders(case):
            overdue = o.status == OrderStatus.DIAMBIL and o.return_date < TODAY
            expected = (TODAY - o.return_date).days if overdue else None
            assert o.days_late == expected, (case["id"], o.order_id)


def test_nama_pelanggan_bentuk_pendek(cases):
    for case in cases:
        for o in all_orders(case):
            assert o.customer_short.endswith("."), (case["id"], o.customer_short)
            assert len(o.customer_short) <= 16


def test_tanpa_data_pribadi(cases):
    text = OUTPUT.read_text(encoding="utf-8")
    assert not re.search(r"(?<!\d)(?:\+62|62|0)8\d{7,}", text)
    assert "@" not in text


def test_tanggal_acuan():
    assert date(2026, 12, 5) == TODAY