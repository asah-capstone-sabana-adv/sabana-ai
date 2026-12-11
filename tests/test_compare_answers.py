"""Tests for the pure parts of `research/llm/compare_answers.py` (ASST-14b).

No network and no API key: the schedule, the automatic checks, the blind rating sheet, and the
scoring are all plain functions.
"""

import csv
import json

import pytest

from app.schemas.assistant_internal import OrderSearchResult
from research.llm.compare_answers import (
    CRITERIA,
    RUBRIC,
    auto_checks,
    build_rating_sheet,
    build_schedule,
    choose,
    load_cases,
    model_report,
    percentile,
    pick_targets,
    production_pass,
    qualifies,
    read_ratings,
    write_sheet,
)

MODELS = ["gemma", "qwen", "glm"]


@pytest.fixture(scope="module")
def cases():
    return {c.case_id: c for c in load_cases()}


def first_case(cases, active_only=False):
    for case in cases.values():
        is_active = isinstance(case.result, OrderSearchResult) and case.result.active_only
        if is_active == active_only:
            return case
    raise AssertionError("no such case")


class TestCases:
    def test_hanya_fungsi_yang_memakai_llm(self, cases):
        assert cases
        assert {c.function.value for c in cases.values()} == {"rekap_harian", "cari_pesanan"}

    def test_fakta_dibangun_seperti_produksi(self, cases):
        for case in cases.values():
            assert case.facts
            assert "DIAMBIL" not in case.facts_text


class TestJadwal:
    def test_setiap_kombinasi_tepat_sekali(self):
        ids = ["c1", "c2", "c3", "c4"]
        jobs = build_schedule(ids, MODELS, repeats=3, seed=42)
        assert len(jobs) == 4 * 3 * 3
        assert len({(j.case_id, j.run, j.model) for j in jobs}) == len(jobs)

    def test_deterministik_menurut_seed(self):
        ids = [f"c{i}" for i in range(8)]
        assert build_schedule(ids, MODELS, 2, 42) == build_schedule(ids, MODELS, 2, 42)
        assert build_schedule(ids, MODELS, 2, 42) != build_schedule(ids, MODELS, 2, 7)

    def test_model_bergantian_dalam_satu_kasus(self):
        jobs = build_schedule(["c1", "c2", "c3", "c4", "c5", "c6"], MODELS, 1, 42)
        blocks = [jobs[i:i + 3] for i in range(0, len(jobs), 3)]
        assert all({j.model for j in b} == set(MODELS) for b in blocks)
        assert all(len({j.case_id for j in b}) == 1 for b in blocks)
        starts = [b[0].model for b in blocks]
        assert len(set(starts)) == len(MODELS)  # the starting model rotates

    def test_urutan_kasus_diacak_tiap_putaran(self):
        ids = [f"c{i}" for i in range(10)]
        jobs = build_schedule(ids, ["a", "b"], 2, 42)
        round_1 = [j.case_id for j in jobs if j.run == 1][::2]
        round_2 = [j.case_id for j in jobs if j.run == 2][::2]
        assert sorted(round_1) == sorted(round_2) == sorted(ids)
        assert round_1 != round_2

    def test_urutan_model_yang_diputuskan(self):
        names = [t.model for t in pick_targets(None)]
        assert "gemma" in names[0] and "qwen" in names[1] and "glm" in names[2]
        assert [t.model for t in pick_targets(["qwen"])] == [names[1]]


class TestCekOtomatis:
    def test_jawaban_wajar_lolos(self, cases):
        case = cases["aq-rekap_harian-01"]
        answer = "Hari ini 1 pesanan perlu disiapkan dan 2 pesanan terlambat kembali."
        checks = auto_checks(answer, case)
        assert production_pass(checks)

    def test_angka_karangan_gagal(self, cases):
        checks = auto_checks("Ada 9 pesanan terlambat kembali.", cases["aq-rekap_harian-01"])
        assert not checks["numbers"]
        assert not production_pass(checks)

    def test_status_enum_dan_inggris_terdeteksi(self, cases):
        case = cases["aq-rekap_harian-01"]
        assert not auto_checks("Pesanan DIAMBIL ada 1.", case)["no_enum"]
        assert not auto_checks("The order is ready and the status is fine.", case)["indonesian"]

    def test_catatan_riwayat_wajib_untuk_active_only(self, cases):
        case = first_case(cases, active_only=True)
        total = case.result.total
        tanpa = auto_checks(f"Ada {total} pesanan aktif.", case)
        dengan = auto_checks(f"Ada {total} pesanan aktif, riwayat tidak ditampilkan.", case)
        assert not tanpa["history_note"]
        assert dengan["history_note"]

    def test_persentil(self):
        assert percentile([], 0.95) is None
        assert percentile([1.0], 0.95) == 1.0
        assert percentile([1, 2, 3, 4, 5], 0.5) == 3


class TestLembarButa:
    def rows(self):
        def row(model, run, answer, **extra):
            return {"model": model, "run": run, "case": "aq-rekap_harian-01",
                    "answer": answer, **extra}

        return [
            row("gemma", 1, "Ada 2 pesanan terlambat."),
            row("gemma", 2, "Ada 2 pesanan terlambat."),
            row("qwen", 1, "Terdapat 2 pesanan yang terlambat."),
            row("glm", 1, "", error=429),
            row("glm", 2, "Ada  2 pesanan   terlambat."),
        ]

    def test_jawaban_kembar_digabung_dan_galat_dilewati(self, cases):
        sheet, key = build_rating_sheet(self.rows(), cases, seed=1)
        assert len(sheet) == 2
        members = sorted(len(v["members"]) for v in key.values())
        assert members == [1, 4 - 1]  # 3 identical replies (whitespace ignored), 1 distinct

    def test_lembar_tanpa_nama_model(self, cases):
        sheet, _ = build_rating_sheet(self.rows(), cases, seed=1)
        text = " ".join(str(v) for row in sheet for v in row.values()).lower()
        for name in ("gemma", "qwen", "glm", "cloudflare", "groq"):
            assert name not in text

    def test_kunci_memetakan_ke_model(self, cases):
        _, key = build_rating_sheet(self.rows(), cases, seed=1)
        models = {m["model"] for v in key.values() for m in v["members"]}
        assert models == {"gemma", "qwen", "glm"}
        assert all(item_id.startswith("A") for item_id in key)

    def test_acak_deterministik(self, cases):
        a, _ = build_rating_sheet(self.rows(), cases, seed=1)
        b, _ = build_rating_sheet(self.rows(), cases, seed=1)
        assert a == b

    def test_kolom_penilaian_kosong(self, cases):
        sheet, _ = build_rating_sheet(self.rows(), cases, seed=1)
        assert all(row[name] == "" for row in sheet for name in RUBRIC)


class TestPenilaian:
    def test_baca_nilai_dan_validasi(self, cases, tmp_path):
        sheet, _ = build_rating_sheet(
            [{"model": "gemma", "run": 1, "case": "aq-rekap_harian-01", "answer": "Ada 2."}],
            cases, seed=1,
        )
        path = tmp_path / "rating.csv"
        write_sheet(path, sheet)
        with pytest.raises(ValueError):
            read_ratings(path)  # blank cells

        sheet[0].update({"setia": "2", "langsung": "1", "ringkas": "1", "bahasa": "1"})
        write_sheet(path, sheet)
        expected = {"A001": {"setia": 2, "langsung": 1, "ringkas": 1, "bahasa": 1}}
        assert read_ratings(path) == expected

        sheet[0]["setia"] = "3"
        write_sheet(path, sheet)
        with pytest.raises(ValueError):
            read_ratings(path)

    def results(self, model, n, *, latency, passed=True):
        return [
            {"model": model, "run": i, "case": f"c{i}", "answer": "x", "latency_s": latency,
             "tokens_in": 500, "tokens_out": 40, "checks": {"numbers": passed},
             "production_pass": passed}
            for i in range(n)
        ]

    def rated(self, model, items, setia, rest=1):
        key = {f"{model}{i}": {"case": "c", "members": [{"model": model, "run": i}]}
               for i in range(items)}
        one = {"setia": setia, "langsung": rest, "ringkas": rest, "bahasa": rest}
        scores = dict.fromkeys(key, one)
        return key, scores

    def report(self, model, *, latency=2.0, passed=True, setia=2, items=20):
        key, ratings = self.rated(model, items, setia)
        return model_report(model, self.results(model, items, latency=latency, passed=passed),
                            ratings, key)

    def test_model_baik_memenuhi_kriteria(self):
        assert qualifies(self.report("gemma"))

    @pytest.mark.parametrize("kwargs", [
        {"latency": CRITERIA["p95_latency_max_s"] + 1},
        {"passed": False},
        {"setia": 0},
    ])
    def test_pelanggaran_kriteria_menggugurkan(self, kwargs):
        assert not qualifies(self.report("gemma", **kwargs))

    def test_galat_banyak_menggugurkan(self):
        rows = self.results("gemma", 10, latency=1.0)
        rows[:3] = [{"model": "gemma", "run": i, "case": "c", "error": 429, "latency_s": 1.0}
                    for i in range(3)]
        key, ratings = self.rated("gemma", 7, 2)
        assert not qualifies(model_report("gemma", rows, ratings, key))

    def test_pemenang_nilai_tertinggi(self):
        good = self.report("qwen", setia=2)
        weaker = self.report("gemma", setia=1)  # 1 less point of 5
        winner, reason = choose([weaker, good], ["gemma", "qwen"])
        assert winner == "qwen"
        assert "tertinggi" in reason

    def test_seri_memakai_urutan_yang_diputuskan(self):
        a, b = self.report("gemma"), self.report("qwen")
        winner, reason = choose([b, a], ["gemma", "qwen"])
        assert winner == "gemma"
        assert "seri" in reason

    def test_tanpa_pemenang(self):
        winner, _ = choose([self.report("gemma", passed=False)], ["gemma"])
        assert winner is None


class TestAlurLengkap:
    """`run` and `score` end to end with a fake provider call: no network, no key."""

    def test_run_lalu_score(self, monkeypatch, tmp_path, capsys):
        from research.llm import compare_answers as ca

        class FakeCredentials:
            def endpoint(self, target):
                return "https://example.invalid", "token"

        calls = []

        def fake_ask(http, target, url, token, system, user):
            calls.append(target.model)
            return {"answer": "Ada 2 pesanan terlambat kembali.", "latency_s": 1.5,
                    "tokens_in": 500, "tokens_out": 20, "rate_limit_waits": 0}

        monkeypatch.setattr(ca, "Credentials", FakeCredentials)
        monkeypatch.setattr(ca, "ask", fake_ask)
        monkeypatch.setattr(ca, "OUT_DIR", tmp_path)

        ca.main(["run", "--repeats", "2", "--models", "gemma", "qwen"])
        out = capsys.readouterr().out
        assert "Kunci (JANGAN dibuka" in out
        n_cases = len(load_cases())
        assert len(calls) == n_cases * 2 * 2

        results = next(tmp_path.glob("answers_*.jsonl"))
        sheet_path = next(tmp_path.glob("rating_*.csv"))
        key_path = next(tmp_path.glob("rating_*_key.json"))
        assert "gemma" not in sheet_path.read_text(encoding="utf-8-sig").lower()

        # identical replies per case collapse to one row per case
        with sheet_path.open(encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
        assert len(rows) == n_cases
        for row in rows:
            row.update({"setia": "2", "langsung": "1", "ringkas": "1", "bahasa": "1"})
        write_sheet(sheet_path, rows)
        assert len(json.loads(key_path.read_text(encoding="utf-8"))) == n_cases

        ca.main(["score", str(sheet_path), str(key_path), str(results)])
        report = capsys.readouterr().out
        assert "| Model |" in report
        assert "Pemenang:" in report
        assert results.with_suffix(".md").exists()