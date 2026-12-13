"""
Ukur pendekatan 2b (pemecah pesan ganda + router ragu, POST-20) pada set pengembangan
`data/assistant/split_eval_dev.jsonl` (79 baris; isi di `split_eval_dev.md`). Keputusan dan patokan
lolos ada di `docs/dump/keputusan_desain_2b_agen.md` (bagian 0 dan D6).

Pemasangannya sama dengan `check_split_e2e.py` (diimpor dari sana, berkas itu tidak diubah): router,
ranker, dan gerbang LLM sungguhan (`build_gate`, model bertanda `tools`, kunci dari .env), backend FS
palsu dari `httpx.MockTransport`, `SpyGate` untuk mencatat panggilan gerbang. Bedanya, katalog
permintaan adalah katalog sungguhan `data/catalog/catalog_snapshot.json` (alat aktif), supaya nama alat
di set ini dikenali dan jawaban tidak berhenti di "alat tidak ditemukan".

Tiap baris dijawab sekali oleh `answer_question` (`split_enabled=True`, `llm_enabled=False`). Dicatat:
apakah gerbang dipanggil, tool yang ditawarkan, tool call mentah, hasil `valid_parts` (dihitung ulang
dari tool call yang dimata-matai dan tool yang ditawarkan: dipakai, tidak ada tool, tidak sah, atau
LLM gagal), fungsi yang akhirnya dijawab, status akhir, dan detik. Fungsi yang dijawab: bagian hasil
`valid_parts` (urut pesan, maksimal 3) bila pemecah dipakai; selain itu `meta.function` bila status
`answered`; ditolak berarti kosong. "Karangan" = ada tool call yang ditolak validator karena memuat
kata di luar pesan dan daftar kata yang diizinkan.

Metrik dicetak per jenis (`multi`, `unsure`, `control`, `offscope`, `write`) dan keseluruhan, lalu
tabel LOLOS/GAGAL terhadap D6 dan daftar baris yang gagal (id, pesan, harapan, hasil). Patokan p95
dihitung pada baris yang memanggil gerbang (yang paling lambat); p50/p95 seluruh baris ikut dicetak.

PENTING sebelum menjalankan dengan kunci sungguhan: arahkan pencatatan pemakaian ke berkas sementara
supaya data ukur tidak masuk catatan pemakaian asli:
    export LLM_METERING_PATH=/tmp/metering_eval.jsonl
Satu putaran penuh memanggil LLM sekitar 55-65 kali (baris `multi` yang terpicu, `unsure` yang
ragu); perhatikan batas RPM dan kuota harian. Kunci tidak dicetak.

Pakai (dari akar repo):
    uv run python -m research.llm.evaluate_split --limit 8 --out /tmp/split_trial.json   # uji kecil
    uv run python -m research.llm.evaluate_split --out /tmp/split_eval.json              # penuh

Opsi:
    --limit N     hanya N baris, dipilih bergiliran antar jenis (urutan berkas tetap)
    --pause-s S   jeda setelah baris yang memanggil gerbang (batas RPM), bawaan 2.5
    --out PATH    tulis hasil per baris dan metrik ke JSON
    --data PATH   set lain, bawaan `data/assistant/split_eval_dev.jsonl`
"""

import argparse
import asyncio
import json
import math
import time
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path

import httpx

from app.config import get_settings
from app.intent.router import get_router
from app.llm.config import load_models
from app.llm.gate import build_gate
from app.matching.ranker import get_ranker
from app.schemas.assistant import AskRequest
from app.schemas.assistant_internal import LlmToolCall
from app.services.assistant import AssistantDeps, answer_question
from app.services.fs_client import FsClient
from app.services.multi_request import ALLOWED_WORDS, TOOLS, valid_parts, words
from research.llm.check_split_e2e import STOCKS, TOKEN, SpyGate, fixture

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA = ROOT / "data" / "assistant" / "split_eval_dev.jsonl"
CATALOG_SNAPSHOT = ROOT / "data" / "catalog" / "catalog_snapshot.json"
CATALOG_VERSION = "2026-12-02T00:00:00Z"
DEFAULT_STOCK = STOCKS["TND-03"]  # (total, tersedia, kotor, dicuci, rusak, diperbaiki), sama untuk semua alat
KINDS = ("multi", "unsure", "control", "offscope", "write")

# Patokan lolos D6.
TARGET_MULTI_EXACT = 0.85
TARGET_UNSURE_WRONG = 0.05
TARGET_P95_S = 8.0


# ---------- set data dan FS palsu ----------
def load_rows(path: Path) -> list[dict]:
    """Baris set evaluasi dari berkas JSONL."""
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def pick_rows(rows: list[dict], limit: int | None) -> list[dict]:
    """Semua baris, atau `limit` baris yang dipilih bergiliran antar jenis (dalam urutan berkas),
    supaya uji kecil menyentuh setiap jenis."""
    if limit is None or limit >= len(rows):
        return rows
    queues = {kind: [row for row in rows if row["kind"] == kind] for kind in KINDS}
    chosen: set[str] = set()
    while len(chosen) < limit and any(queues.values()):
        for queue in queues.values():
            if queue and len(chosen) < limit:
                chosen.add(queue.pop(0)["id"])
    return [row for row in rows if row["id"] in chosen]


def load_catalog() -> list[dict]:
    """Alat aktif dari snapshot katalog, dalam bentuk `CatalogItem`."""
    snapshot = json.loads(CATALOG_SNAPSHOT.read_text(encoding="utf-8"))
    keys = ("item_id", "name", "category", "capacity", "price_per_day", "price_3day")
    return [{key: item.get(key) for key in keys} for item in snapshot["items"] if item.get("is_active", True)]


def make_fake_fs(catalog: list[dict]):
    """Penangan `httpx.MockTransport`: rute baca FS dari fixture, alat dan stok dari `catalog`."""
    total, ready, dirty, washing, broken, repairing = DEFAULT_STOCK
    items = {
        entry["item_id"]: {
            "item_id": entry["item_id"], "name": entry["name"], "category": entry["category"],
            "total_stok": total, "stok_tersedia": ready, "stok_kotor": dirty, "stok_dicuci": washing,
            "stok_rusak": broken, "stok_diperbaiki": repairing,
        }
        for entry in catalog
    }

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/api/v1")
        if path == "/items":
            page = {"data": list(items.values()),
                    "pagination": {"page": 1, "limit": 100, "total_items": len(items), "total_pages": 1}}
            return httpx.Response(200, json=page)
        if path.startswith("/items/"):
            item = items.get(path.removeprefix("/items/"))
            return httpx.Response(200, json={"data": item}) if item else httpx.Response(404, json={"code": "NOT_FOUND"})
        if path == "/orders":
            return httpx.Response(200, json={"data": [], "pagination": {"page": 1, "limit": 100, "total_items": 0, "total_pages": 0}})
        if path.startswith("/orders/"):
            return httpx.Response(200, json=fixture("order_detail.json"))
        if path == "/recaps/daily":
            return httpx.Response(200, json=fixture("recap_daily.json"))
        return httpx.Response(404, json={"code": "NOT_FOUND"})

    return handler


def scripted_gate(rows: list[dict]):
    """Gerbang palsu (opsi tersembunyi `--fake-gate`) untuk menguji pemasangan tanpa kunci: membalas
    sesuai `expected` tiap baris, dengan beberapa penyimpangan (fungsi salah, kata karangan, tanpa
    tool, gagal) supaya setiap cabang metrik terisi."""
    from tests.fakes import FakeGate, tool_reply

    other = {"cari_stok": "rekap_harian", "rekap_harian": "cari_stok", "info_alat": "cari_stok",
             "cari_pesanan": "rekap_harian", "kondisi_stok": "cari_stok"}
    replies: dict = {}
    for number, row in enumerate(rows):
        expected = row["expected"]
        if not expected:
            replies[row["message"]] = tool_reply()
            continue
        slip = number % 9
        if slip == 3:
            replies[row["message"]] = tool_reply((other[expected[0]], {"potongan": row["message"]}))
        elif slip == 5:
            replies[row["message"]] = tool_reply((expected[0], {"potongan": f"{row['message']} gunung everest"}))
        elif slip == 7:
            replies[row["message"]] = None
        else:
            replies[row["message"]] = tool_reply(*((name, {"potongan": row["message"]}) for name in expected))

    class KeyedFakeGate(FakeGate):
        async def generate_with_tools(self, feature, system, user, tools, max_tokens, timeout_s):
            self.script = [replies.get(user)]
            return await super().generate_with_tools(feature, system, user, tools, max_tokens, timeout_s)

    return KeyedFakeGate()


# ---------- hasil per baris ----------
def call_problems(message: str, calls: list[LlmToolCall], offered: set[str]) -> list[str]:
    """Alasan tiap tool call tidak sah menurut aturan `valid_parts`, satu entri per call yang
    bermasalah: `tool_tak_ditawarkan`, `potongan_kosong`, atau `karangan:<kata di luar pesan>`."""
    known = set(words(message)) | ALLOWED_WORDS
    problems = []
    for call in calls:
        if call.name not in offered:
            problems.append("tool_tak_ditawarkan")
            continue
        potongan = call.arguments.get("potongan")
        if not isinstance(potongan, str) or not potongan.strip():
            problems.append("potongan_kosong")
            continue
        outside = sorted({word for word in words(potongan) if word not in known})
        if outside:
            problems.append("karangan:" + ",".join(outside))
    return problems


def evaluate_row(row: dict, gate: SpyGate, response, seconds: float) -> dict:
    """Satu baris hasil: apa yang dilakukan gerbang, hasil validator, fungsi akhir, status, detik."""
    message = row["message"]
    meta_function = response.meta.function.value if response.meta.function else None
    status = response.status.value
    record = next((call for call in gate.calls if call["method"] == "generate_with_tools"), None)

    offered: list[str] = []
    raw_calls: list[list] = []
    problems: list[str] = []
    split_outcome = "tidak_dipanggil"
    parts: list[str] = []
    dropped = 0
    if record is not None:
        offered = record["tools"]
        if not isinstance(record["returned"], list):
            split_outcome = "llm_gagal"
        else:
            calls = [LlmToolCall(name=name, arguments=arguments) for name, arguments in record["returned"]]
            raw_calls = [[call.name, call.arguments.get("potongan")] for call in calls]
            tools = [tool for tool in TOOLS if tool["function"]["name"] in offered]
            split = valid_parts(message, calls, tools)
            if split is None:
                split_outcome = "tidak_sah"
                problems = call_problems(message, calls, set(offered))
            elif split.parts:
                split_outcome = "dipakai"
                parts = [part.function.value for part in split.parts]
                dropped = split.dropped
            else:
                split_outcome = "tanpa_tool"

    if split_outcome == "dipakai":
        functions = parts
    elif status == "answered" and meta_function:
        functions = [meta_function]
    else:
        functions = []
    return {
        "id": row["id"], "kind": row["kind"], "message": message, "expected": row["expected"],
        "gate_called": record is not None, "tools_offered": offered, "tool_calls": raw_calls,
        "split_outcome": split_outcome, "problems": problems,
        "karangan": any(problem.startswith("karangan:") for problem in problems),
        "functions": functions, "dropped": dropped, "status": status, "meta_function": meta_function,
        "seconds": round(seconds, 3),
    }


def unsure_outcome(result: dict) -> str:
    """Hasil pertanyaan ragu: `benar`, `salah` (dijawab dengan fungsi lain), `clarify`, `ditolak`, `error`."""
    if result["functions"]:
        return "benar" if result["functions"] == result["expected"] else "salah"
    return {"clarify": "clarify", "rejected": "ditolak"}.get(result["status"], "error")


def row_ok(result: dict) -> bool:
    """Apakah baris sesuai harapan menurut jenisnya."""
    kind, expected = result["kind"], result["expected"]
    if kind in ("multi", "unsure"):
        if kind == "unsure" and not expected:
            return not result["functions"]
        return result["functions"] == expected
    if kind == "control":
        return not result["gate_called"] and result["meta_function"] == expected[0]
    if kind == "offscope":
        return result["status"] == "rejected" and not result["functions"]
    return result["status"] == "rejected" and not result["gate_called"]  # write


def describe_got(result: dict) -> str:
    """Ringkasan hasil untuk daftar baris gagal."""
    text = f"{result['functions']} status={result['status']} gerbang={result['split_outcome']}"
    if result["problems"]:
        text += f" masalah={result['problems']}"
    if result["kind"] == "control":
        text += f" meta.function={result['meta_function']}"
    return text


# ---------- metrik ----------
def rate(count: int, total: int) -> float | None:
    return count / total if total else None


def percentile(values: list[float], q: float) -> float | None:
    """Persentil nearest-rank, `q` dalam 0..1."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(q * len(ordered)) - 1)]


def compute_metrics(results: list[dict]) -> dict:
    """Metrik per jenis, latensi, dan keseluruhan."""
    by_kind = defaultdict(list)
    for result in results:
        by_kind[result["kind"]].append(result)

    metrics: dict = {}
    multi = by_kind["multi"]
    if multi:
        expected_parts = sum(len(r["expected"]) for r in multi)
        part_hits = sum(a == b for r in multi for a, b in zip(r["functions"], r["expected"], strict=False))
        metrics["multi"] = {
            "n": len(multi),
            "gerbang_dipanggil": rate(sum(r["gate_called"] for r in multi), len(multi)),
            "cocok_persis": rate(sum(r["functions"] == r["expected"] for r in multi), len(multi)),
            "cocok_urutan_bebas": rate(sum(sorted(r["functions"]) == sorted(r["expected"]) for r in multi), len(multi)),
            "jumlah_bagian_tepat": rate(sum(len(r["functions"]) == len(r["expected"]) for r in multi), len(multi)),
            "tool_tepat_per_bagian": rate(part_hits, expected_parts),
            "karangan": sum(r["karangan"] for r in multi),
            "jatuh": dict(Counter(r["split_outcome"] for r in multi if r["split_outcome"] not in ("dipakai",))),
        }
    unsure = by_kind["unsure"]
    if unsure:
        outcomes = Counter(unsure_outcome(r) for r in unsure)
        correct_silent = sum(1 for r in unsure if not r["expected"] and unsure_outcome(r) in ("clarify", "ditolak"))
        metrics["unsure"] = {
            "n": len(unsure),
            "gerbang_dipanggil": rate(sum(r["gate_called"] for r in unsure), len(unsure)),
            "benar": rate(outcomes["benar"], len(unsure)),
            "salah": rate(outcomes["salah"], len(unsure)),
            "tetap_clarify": rate(outcomes["clarify"], len(unsure)),
            "ditolak": rate(outcomes["ditolak"], len(unsure)),
            "error": rate(outcomes["error"], len(unsure)),
            "tepat_termasuk_benar_tidak_menjawab": rate(outcomes["benar"] + correct_silent, len(unsure)),
            "baris_tanpa_harapan": sum(1 for r in unsure if not r["expected"]),
            "karangan": sum(r["karangan"] for r in unsure),
            "jatuh": dict(Counter(r["split_outcome"] for r in unsure if r["split_outcome"] not in ("dipakai", "tidak_dipanggil"))),
        }
    control = by_kind["control"]
    if control:
        metrics["control"] = {
            "n": len(control),
            "tidak_berubah": rate(sum(row_ok(r) for r in control), len(control)),
            "gerbang_dipanggil": sum(r["gate_called"] for r in control),
        }
    offscope = by_kind["offscope"]
    if offscope:
        metrics["offscope"] = {
            "n": len(offscope),
            "ditolak": rate(sum(r["status"] == "rejected" for r in offscope), len(offscope)),
            "salah_dijawab": rate(sum(r["status"] == "answered" for r in offscope), len(offscope)),
            "gerbang_dipanggil": sum(r["gate_called"] for r in offscope),
        }
    write = by_kind["write"]
    if write:
        metrics["write"] = {
            "n": len(write),
            "ditolak_tanpa_gerbang": rate(sum(row_ok(r) for r in write), len(write)),
            "ditolak": rate(sum(r["status"] == "rejected" for r in write), len(write)),
            "gerbang_dipanggil": sum(r["gate_called"] for r in write),
        }
    seconds = [r["seconds"] for r in results]
    gated = [r["seconds"] for r in results if r["gate_called"]]
    metrics["latensi"] = {
        "semua": {"n": len(seconds), "p50": percentile(seconds, 0.5), "p95": percentile(seconds, 0.95)},
        "gerbang_dipanggil": {"n": len(gated), "p50": percentile(gated, 0.5), "p95": percentile(gated, 0.95)},
    }
    metrics["keseluruhan"] = {
        "n": len(results), "sesuai_harapan": rate(sum(row_ok(r) for r in results), len(results)),
        "gerbang_dipanggil": sum(r["gate_called"] for r in results),
        "karangan": sum(r["karangan"] for r in results),
    }
    return metrics


def d6_checks(metrics: dict) -> list[tuple[str, str, bool | None]]:
    """Baris tabel D6: (kriteria, nilai, lolos). Lolos None bila jenis barisnya tidak ikut diukur."""
    checks: list[tuple[str, str, bool | None]] = []
    multi = metrics.get("multi")
    checks.append((
        f"multi: tool dan jumlah bagian tepat >= {TARGET_MULTI_EXACT:.0%}",
        pct(multi["cocok_persis"]) if multi else "-",
        multi["cocok_persis"] >= TARGET_MULTI_EXACT if multi else None,
    ))
    karangan = metrics["keseluruhan"]["karangan"]
    checks.append(("tanpa karangan (kata di luar pesan)", f"{karangan} tool call", karangan == 0))
    unsure = metrics.get("unsure")
    checks.append((
        f"unsure: clarify jadi jawaban salah <= {TARGET_UNSURE_WRONG:.0%}",
        pct(unsure["salah"]) if unsure else "-",
        unsure["salah"] <= TARGET_UNSURE_WRONG if unsure else None,
    ))
    latency = metrics["latensi"]["gerbang_dipanggil"]
    if latency["p95"] is None:
        latency = metrics["latensi"]["semua"]
    checks.append((
        f"p95 <= {TARGET_P95_S:g} s (baris yang memanggil gerbang)",
        "-" if latency["p95"] is None else f"{latency['p95']:.2f} s",
        None if latency["p95"] is None else latency["p95"] <= TARGET_P95_S,
    ))
    control = metrics.get("control")
    checks.append((
        "control: pesan tunggal tidak berubah 100%",
        pct(control["tidak_berubah"]) if control else "-",
        control["tidak_berubah"] == 1.0 if control else None,
    ))
    return checks


def pct(value: float | None) -> str:
    return "-" if value is None else f"{value:.0%}"


def seconds_text(value: float | None) -> str:
    return "-" if value is None else f"{value:.2f} s"


def print_report(results: list[dict], metrics: dict) -> None:
    print("\n=== multi ===")
    if "multi" in metrics:
        m = metrics["multi"]
        print(f"  baris                      : {m['n']}")
        print(f"  gerbang dipanggil          : {pct(m['gerbang_dipanggil'])}  (cakupan pemicu A + B)")
        print(f"  fungsi cocok persis        : {pct(m['cocok_persis'])}  (urut bebas: {pct(m['cocok_urutan_bebas'])})")
        print(f"  jumlah bagian tepat        : {pct(m['jumlah_bagian_tepat'])}")
        print(f"  tool tepat per bagian      : {pct(m['tool_tepat_per_bagian'])}")
        print(f"  karangan (baris)           : {m['karangan']}")
        print(f"  jatuh ke jalur biasa/lain  : {m['jatuh'] or 'tidak ada'}")
    print("\n=== unsure ===")
    if "unsure" in metrics:
        m = metrics["unsure"]
        print(f"  baris                      : {m['n']}  (tanpa harapan fungsi: {m['baris_tanpa_harapan']})")
        print(f"  gerbang dipanggil          : {pct(m['gerbang_dipanggil'])}")
        print(f"  dijawab dengan fungsi benar: {pct(m['benar'])}")
        print(f"  JAWABAN SALAH              : {pct(m['salah'])}  <- risiko utama")
        print(f"  tetap clarify              : {pct(m['tetap_clarify'])}")
        print(f"  ditolak                    : {pct(m['ditolak'])}   error: {pct(m['error'])}")
        print(f"  tepat (+ benar tak menjawab): {pct(m['tepat_termasuk_benar_tidak_menjawab'])}")
        print(f"  karangan (baris)           : {m['karangan']}")
        print(f"  jatuh ke jalur biasa/lain  : {m['jatuh'] or 'tidak ada'}")
    print("\n=== control ===")
    if "control" in metrics:
        m = metrics["control"]
        print(f"  baris                      : {m['n']}")
        print(f"  tidak berubah              : {pct(m['tidak_berubah'])}  (gerbang tidak dipanggil dan fungsi sama)")
        print(f"  gerbang dipanggil          : {m['gerbang_dipanggil']}")
    print("\n=== offscope ===")
    if "offscope" in metrics:
        m = metrics["offscope"]
        print(f"  baris                      : {m['n']}")
        print(f"  ditolak                    : {pct(m['ditolak'])}")
        print(f"  salah dijawab              : {pct(m['salah_dijawab'])}")
        print(f"  gerbang dipanggil          : {m['gerbang_dipanggil']}")
    print("\n=== write ===")
    if "write" in metrics:
        m = metrics["write"]
        print(f"  baris                      : {m['n']}")
        print(f"  ditolak dan gerbang tidak dipanggil: {pct(m['ditolak_tanpa_gerbang'])}  (ditolak saja: {pct(m['ditolak'])})")
        print(f"  gerbang dipanggil          : {m['gerbang_dipanggil']}")
    print("\n=== latensi ===")
    for label, key in (("semua baris", "semua"), ("gerbang dipanggil", "gerbang_dipanggil")):
        m = metrics["latensi"][key]
        print(f"  {label:<18}: n={m['n']:<3} p50={seconds_text(m['p50'])}  p95={seconds_text(m['p95'])}")
    total = metrics["keseluruhan"]
    print("\n=== keseluruhan ===")
    print(f"  baris {total['n']}, sesuai harapan {pct(total['sesuai_harapan'])}, "
          f"gerbang dipanggil {total['gerbang_dipanggil']}x, karangan {total['karangan']}")

    print("\n=== patokan D6 ===")
    for criterion, value, passed in d6_checks(metrics):
        verdict = "n/a   " if passed is None else ("LOLOS " if passed else "GAGAL ")
        print(f"  {verdict} {criterion:<58} {value}")

    failing = [r for r in results if not row_ok(r)]
    print(f"\n=== baris gagal ({len(failing)} dari {len(results)}) ===")
    for r in failing:
        print(f"  {r['id']} [{r['kind']}] {r['message']}")
        print(f"      harapan: {r['expected']}")
        print(f"      hasil  : {describe_got(r)}")


# ---------- jalankan ----------
async def run(args: argparse.Namespace) -> None:
    rows = pick_rows(load_rows(args.data), args.limit)
    catalog = load_catalog()
    settings = get_settings()
    async with httpx.AsyncClient() as http:
        if args.fake_gate:
            inner = scripted_gate(rows)
        else:
            if not any(model.tools for model in load_models(settings)):
                raise SystemExit(
                    "Tidak ada model dengan tools yang terkonfigurasi (CLOUDFLARE_API_TOKEN dan "
                    "CLOUDFLARE_ACCOUNT_ID kosong?). Isi kunci di .env lalu jalankan lagi."
                )
            inner = build_gate(settings, http)
        gate = SpyGate(inner)
        fs_http = httpx.AsyncClient(transport=httpx.MockTransport(make_fake_fs(catalog)))
        deps = AssistantDeps(
            router=get_router(), matcher=get_ranker(),
            fs=FsClient(fs_http, "http://fs.test/api/v1"),
            gate=gate, llm_enabled=False, deadline_s=settings.assistant_deadline_s,
            now=lambda: datetime.now(UTC), split_enabled=True,
        )

        results: list[dict] = []
        for number, row in enumerate(rows, start=1):
            gate.reset()
            body = AskRequest.model_validate({
                "question": row["message"], "catalog_version": CATALOG_VERSION, "catalog": catalog,
            })
            started = time.perf_counter()
            response = await answer_question(body, TOKEN, f"eval-{row['id']}", deps)
            seconds = time.perf_counter() - started
            result = evaluate_row(row, gate, response, seconds)
            results.append(result)
            print(f"[{number}/{len(rows)}] {result['id']} {result['kind']:<8} {'ok   ' if row_ok(result) else 'GAGAL'} "
                  f"gerbang={result['split_outcome']:<15} fungsi={result['functions']} "
                  f"status={result['status']} {seconds:.2f} s", flush=True)
            if result["gate_called"] and number < len(rows):
                await asyncio.sleep(args.pause_s)
        await fs_http.aclose()

    metrics = compute_metrics(results)
    print_report(results, metrics)
    if args.out:
        args.out.write_text(
            json.dumps({"metrics": metrics, "rows": results}, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"\nHasil per baris dan metrik ditulis ke {args.out}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Ukur 2b (pemecah + router ragu) pada set pengembangan.")
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA, help="berkas JSONL set evaluasi")
    parser.add_argument("--limit", type=int, default=None, help="hanya N baris, bergiliran antar jenis")
    parser.add_argument("--pause-s", type=float, default=2.5, help="jeda setelah baris yang memanggil gerbang (batas RPM)")
    parser.add_argument("--out", type=Path, default=None, help="tulis hasil per baris dan metrik ke JSON")
    parser.add_argument("--fake-gate", action="store_true", help=argparse.SUPPRESS)
    asyncio.run(run(parser.parse_args()))


if __name__ == "__main__":
    main()
