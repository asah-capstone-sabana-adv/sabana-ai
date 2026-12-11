"""Blind side-by-side test of LLM models on the answer evaluation set (ASST-14b).

Sends the `rekap_harian` and `cari_pesanan` cases of `data/assistant/answer_questions.jsonl`
(ASST-14a) to every model in `research.llm.compare_llm.TARGETS` (Gemma and GLM on Cloudflare,
Qwen on Groq), with the facts and prompt that production uses (`app/services/answer_llm.py`).
Calls are interleaved: the models take turns inside each case, the case order is shuffled with a
fixed seed on every round, and each (case, round, model) is called once. Thinking is switched off
as in `app/llm/models.json`, temperature is 0, and the same key is used for all models.

Every reply gets automatic checks (shape, numbers, history note, no enum status, Indonesian).
Replies are then written to a rating sheet WITHOUT model names, in shuffled order, with identical
replies to the same case merged; the key that maps sheet ids back to models goes to a separate
file. Rate the sheet first, open the key afterwards.

Winner criteria (written before the run; see CRITERIA and `docs/assistant/model_candidates.md`
section 7). A model qualifies when ALL of these hold:
    - production checks (shape, numbers, history note) pass for at least 95% of its replies,
    - at most 5% of its rated replies get 0 for faithfulness,
    - the p95 latency is at most 8 seconds,
    - at most 5% of its calls fail.
Among qualifying models the highest mean rating (0-5) wins; a difference below 0.25 is a tie,
and a tie keeps the order already decided (Gemma, Qwen, GLM).

Output goes to docs/dump/chatbot/ (gitignored); API keys are never printed or written.

Run (from the repository root):
    uv run python -m research.llm.compare_answers plan                 # no network, no keys
    uv run python -m research.llm.compare_answers run --repeats 3
    uv run python -m research.llm.compare_answers score RATED.csv KEY.json RESULTS.jsonl
"""

import argparse
import csv
import json
import random
import statistics
import sys
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import httpx

from app.schemas.assistant import AssistantFunction
from app.schemas.assistant_internal import OrderSearchResult, RecapResult
from app.services.answer_llm import (
    MAX_TOKENS,
    SYSTEM,
    build_facts,
    build_prompt,
    check_numbers,
    check_shape,
    render_facts,
)
from research.llm import compare_llm
from research.llm.compare_llm import (
    ENGLISH_HINTS,
    ENUM_STATUS,
    MAX_ATTEMPTS,
    MAX_WAIT_S,
    OUT_DIR,
    TARGETS,
    Credentials,
    Target,
    error_message,
    retry_after,
)
from scripts.build_answer_questions import TODAY

DATA = Path(__file__).resolve().parents[2] / "data" / "assistant" / "answer_questions.jsonl"
LLM_FUNCTIONS = {"rekap_harian", "cari_pesanan"}
DEFAULT_SEED = 42

CRITERIA = {
    "production_pass_min": 0.95,
    "faithful_zero_max": 0.05,
    "p95_latency_max_s": 8.0,
    "error_rate_max": 0.05,
    "tie_margin": 0.25,
}

# rating scale per column: (maximum, meaning)
RUBRIC = {
    "setia": (
        2,
        ("0 ada yang salah atau dikarang; 1 benar tetapi ada hal penting yang terlewat; "
         "2 benar dan cukup untuk pertanyaan"),
    ),
    "langsung": (1, "1 bila kalimat pertama langsung menjawab pertanyaan"),
    "ringkas": (1, "1 bila netral dan ringkas, tanpa salam atau basa-basi"),
    "bahasa": (1, "1 bila bahasa Indonesia wajar dan mudah dibaca pegawai"),
}


@dataclass(frozen=True)
class Case:
    case_id: str
    function: AssistantFunction
    question: str
    result: RecapResult | OrderSearchResult
    facts: dict
    notes: str

    @property
    def facts_text(self) -> str:
        return render_facts(self.facts)


@dataclass(frozen=True)
class Job:
    case_id: str
    run: int
    model: str


# cases and schedule
def load_cases(path: Path = DATA) -> list[Case]:
    """The cases that go through the LLM, with facts built exactly as in production."""
    cases = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        raw = json.loads(line)
        if raw["function"] not in LLM_FUNCTIONS:
            continue
        function = AssistantFunction(raw["function"])
        model = RecapResult if function == AssistantFunction.REKAP_HARIAN else OrderSearchResult
        result = model.model_validate(raw["result"])
        facts = build_facts(function, result, today=TODAY)
        cases.append(Case(raw["id"], function, raw["question"], result, facts, raw["notes"]))
    return cases


def build_schedule(case_ids: list[str], models: list[str], repeats: int, seed: int) -> list[Job]:
    """Every (case, round, model) once. The case order is shuffled each round, and the models
    take turns: the starting model rotates from case to case."""
    rng = random.Random(seed)
    jobs: list[Job] = []
    for run in range(1, repeats + 1):
        order = list(case_ids)
        rng.shuffle(order)
        for position, case_id in enumerate(order):
            shift = (position + run) % len(models)
            for model in models[shift:] + models[:shift]:
                jobs.append(Job(case_id, run, model))
    return jobs


# automatic checks
def auto_checks(answer: str, case: Case) -> dict[str, bool]:
    """Production checks plus two diagnostics; True means the reply passes."""
    needs_note = isinstance(case.result, OrderSearchResult) and case.result.active_only
    return {
        "shape": check_shape(answer),
        "numbers": check_numbers(answer, case.facts),
        "history_note": (not needs_note) or "riwayat" in answer.lower(),
        "no_enum": not ENUM_STATUS.search(answer),
        "indonesian": len(ENGLISH_HINTS.findall(answer)) <= 1,
    }


def production_pass(checks: dict[str, bool]) -> bool:
    return all(checks[name] for name in ("shape", "numbers", "history_note"))


def percentile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(q * (len(ordered) - 1)))]


# provider call
def ask(http: httpx.Client, target: Target, url: str, token: str, system: str, user: str) -> dict:
    """One call with the production prompt; HTTP 429 is waited out as the server asks."""
    body = {
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "max_tokens": MAX_TOKENS,
        "temperature": 0,
        **target.thinking_off,
    }
    if target.provider == "groq":
        body["model"] = target.model
    response = None
    latency = 0.0
    attempt = 1
    for attempt in range(1, MAX_ATTEMPTS + 1):
        start = time.perf_counter()
        try:
            response = http.post(url, headers={"Authorization": f"Bearer {token}"}, json=body)
        except httpx.HTTPError as exc:
            return {"error": type(exc).__name__, "latency_s": time.perf_counter() - start,
                    "rate_limit_waits": attempt - 1}
        latency = time.perf_counter() - start
        wait = retry_after(response)
        if response.status_code != 429 or attempt == MAX_ATTEMPTS or wait > MAX_WAIT_S:
            break
        print(f"    429 dari {target.provider}, menunggu {wait:.0f}s")
        time.sleep(wait)
    if response is None or response.status_code != 200:
        code = None if response is None else response.status_code
        message = "" if response is None else error_message(response)
        return {"error": code, "error_message": message, "latency_s": latency,
                "rate_limit_waits": attempt - 1}
    data = response.json()
    result = data.get("result", {}) if target.provider == "cloudflare" else data
    choice = (result.get("choices") or [{}])[0]
    message = choice.get("message", {})
    answer = message.get("content") or ""
    usage = result.get("usage", {})
    return {
        "served_model": result.get("model"),
        "answer": answer,
        "reasoning_returned": bool(message.get("reasoning") or message.get("reasoning_content")
                                   or "<think>" in answer.lower()),
        "finish_reason": choice.get("finish_reason"),
        "tokens_in": usage.get("prompt_tokens"),
        "tokens_out": usage.get("completion_tokens"),
        "latency_s": latency,
        "rate_limit_waits": attempt - 1,
    }


# blind rating sheet
def build_rating_sheet(
    rows: list[dict], cases: dict[str, Case], seed: int
) -> tuple[list[dict], dict]:
    """Sheet rows (no model names, shuffled) and the key that maps sheet ids back to models.

    Identical replies to the same case are merged into one sheet row and rated once."""
    groups: dict[tuple[str, str], list[dict]] = {}
    for row in rows:
        if "error" in row or not row.get("answer", "").strip():
            continue
        groups.setdefault((row["case"], " ".join(row["answer"].split())), []).append(row)
    items = list(groups.items())
    random.Random(seed).shuffle(items)

    sheet, key = [], {}
    for number, ((case_id, text), members) in enumerate(items, start=1):
        item_id = f"A{number:03d}"
        case = cases[case_id]
        sheet.append({
            "id": item_id, "kasus": case_id, "pertanyaan": case.question,
            "fakta": case.facts_text.replace("\n", " | "), "jawaban": text,
            **dict.fromkeys(RUBRIC, ""), "catatan": "",
        })
        key[item_id] = {"case": case_id,
                        "members": [{"model": m["model"], "run": m["run"]} for m in members]}
    return sheet, key


def write_sheet(path: Path, sheet: list[dict]) -> None:
    columns = ["id", "kasus", "pertanyaan", "fakta", "jawaban", *RUBRIC, "catatan"]
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        writer.writerows(sheet)


def read_ratings(path: Path) -> dict[str, dict[str, int]]:
    """Ratings by sheet id; raises ValueError for blank or out-of-range cells."""
    ratings = {}
    with path.open(encoding="utf-8-sig", newline="") as handle:
        for line in csv.DictReader(handle):
            scores = {}
            for name, (maximum, _) in RUBRIC.items():
                cell = (line.get(name) or "").strip()
                if not cell.isdigit() or not 0 <= int(cell) <= maximum:
                    raise ValueError(
                        f"{line['id']}: kolom {name} harus 0-{maximum}, isinya {cell!r}"
                    )
                scores[name] = int(cell)
            ratings[line["id"]] = scores
    return ratings


# scoring
def model_report(model: str, rows: list[dict], ratings: dict, key: dict) -> dict:
    """Automatic and manual figures for one model."""
    mine = [r for r in rows if r["model"] == model]
    ok = [r for r in mine if "error" not in r]
    report = {
        "model": model, "calls": len(mine), "errors": len(mine) - len(ok),
        "error_rate": (len(mine) - len(ok)) / len(mine) if mine else 1.0,
        "production_pass": sum(r["production_pass"] for r in ok) / len(ok) if ok else 0.0,
        "numbers_ok": sum(r["checks"]["numbers"] for r in ok) / len(ok) if ok else 0.0,
        "latency_p50": statistics.median([r["latency_s"] for r in ok]) if ok else None,
        "latency_p95": percentile([r["latency_s"] for r in ok], 0.95),
        "tokens_in": statistics.mean([r["tokens_in"] or 0 for r in ok]) if ok else None,
        "tokens_out": statistics.mean([r["tokens_out"] or 0 for r in ok]) if ok else None,
    }
    scored = [scores for item_id, scores in ratings.items()
              for member in key[item_id]["members"] if member["model"] == model]
    report["rated"] = len(scored)
    if scored:
        report["faithful_zero"] = sum(s["setia"] == 0 for s in scored) / len(scored)
        report["rating_mean"] = statistics.mean(sum(s.values()) for s in scored)
        for name in RUBRIC:
            report[f"mean_{name}"] = statistics.mean(s[name] for s in scored)
    return report


def qualifies(report: dict) -> bool:
    return (
        report["production_pass"] >= CRITERIA["production_pass_min"]
        and report.get("faithful_zero", 1.0) <= CRITERIA["faithful_zero_max"]
        and report["latency_p95"] is not None
        and report["latency_p95"] <= CRITERIA["p95_latency_max_s"]
        and report["error_rate"] <= CRITERIA["error_rate_max"]
        and report["rated"] > 0
    )


def choose(reports: list[dict], order: list[str]) -> tuple[str | None, str]:
    """Winner among qualifying models and the reason. `order` is the decided model order."""
    good = [r for r in reports if qualifies(r)]
    if not good:
        return None, "tidak ada model yang memenuhi semua kriteria"
    best = max(r["rating_mean"] for r in good)
    close = [r for r in good if best - r["rating_mean"] < CRITERIA["tie_margin"]]
    if len(close) == 1:
        return close[0]["model"], "nilai rata-rata tertinggi"
    close.sort(key=lambda r: order.index(r["model"]) if r["model"] in order else len(order))
    return close[0]["model"], "seri (selisih di bawah 0,25), memakai urutan yang sudah diputuskan"


def format_report(reports: list[dict], winner: str | None, reason: str) -> str:
    def f(value, spec=".2f"):
        return "-" if value is None else format(value, spec)

    lines = [
        (
            "| Model | Panggilan | Gagal | Lolos cek produksi | Setia 0 | Nilai rata-rata (0-5) "
            "| Latensi p50 / p95 (s) | Token masuk / keluar | Memenuhi kriteria |"
        ),
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in reports:
        lines.append(
            f"| {r['model']} | {r['calls']} | {r['errors']} | {f(r['production_pass'])} "
            f"| {f(r.get('faithful_zero'))} | {f(r.get('rating_mean'))} "
            f"| {f(r['latency_p50'])} / {f(r['latency_p95'])} "
            f"| {f(r['tokens_in'], '.0f')} / {f(r['tokens_out'], '.0f')} "
            f"| {'ya' if qualifies(r) else 'tidak'} |"
        )
    lines += ["", f"Pemenang: {winner or 'belum ada'} ({reason})."]
    return "\n".join(lines)


# commands
def pick_targets(names: list[str] | None) -> list[Target]:
    targets = [t for t in TARGETS if not names or any(n.lower() in t.model.lower() for n in names)]
    rank = {"gemma": 0, "qwen": 1, "glm": 2}  # decided order
    return sorted(targets, key=lambda t: next((v for k, v in rank.items() if k in t.model), 9))


def cmd_plan(args: argparse.Namespace) -> None:
    cases = load_cases()
    targets = pick_targets(args.models)
    jobs = build_schedule([c.case_id for c in cases], [t.model for t in targets],
                          args.repeats, args.seed)
    print(f"{len(cases)} kasus, {len(targets)} model, {args.repeats} putaran")
    print(f"-> {len(jobs)} panggilan")
    for t in targets:
        print(f"  {t.provider:<10} {t.model}")
    print("\nKriteria pemenang:", json.dumps(CRITERIA, indent=2))
    case = cases[0]
    system, user = build_prompt(case.question, case.facts)
    print(f"\nContoh prompt ({case.case_id}):\n[system] {system}\n[user]\n{user}")
    first = [(j.case_id, j.run, j.model.split("/")[-1]) for j in jobs[:6]]
    print("\nUrutan 6 panggilan pertama:", first)


def cmd_run(args: argparse.Namespace) -> None:
    if SYSTEM != compare_llm.SYSTEM:
        raise SystemExit("SYSTEM in answer_llm.py differs from compare_llm.py; align them first.")
    credentials = Credentials()
    targets = []
    for target in pick_targets(args.models):
        if credentials.endpoint(target):
            targets.append(target)
        else:
            print(f"Dilewati (kredensial {target.provider} tidak ada): {target.model}")
    if not targets:
        raise SystemExit(
            "Isi kunci di .env dulu (CLOUDFLARE_ACCOUNT_ID, CLOUDFLARE_API_TOKEN, GROQ_API_KEY)."
        )

    cases = {c.case_id: c for c in load_cases()}
    by_model = {t.model: t for t in targets}
    jobs = build_schedule(list(cases), list(by_model), args.repeats, args.seed)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    results_path = OUT_DIR / f"answers_{stamp}.jsonl"
    rows: list[dict] = []
    print(f"{len(jobs)} panggilan -> {results_path}")
    with httpx.Client(timeout=30.0) as http, results_path.open("w", encoding="utf-8") as out:
        for number, job in enumerate(jobs, start=1):
            case, target = cases[job.case_id], by_model[job.model]
            url, token = credentials.endpoint(target)
            system, user = build_prompt(case.question, case.facts)
            result = ask(http, target, url, token, system, user)
            checks = auto_checks(result["answer"], case) if "answer" in result else {}
            row = {"model": job.model, "provider": target.provider, "case": job.case_id,
                   "run": job.run, **result, "checks": checks,
                   "production_pass": bool(checks) and production_pass(checks),
                   "passed_all": bool(checks) and all(checks.values())}
            rows.append(row)
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
            out.flush()
            if "error" in result:
                status = "galat"
            else:
                status = "lolos" if row["production_pass"] else "gagal"
            print(f"[{number:>3}/{len(jobs)}] {target.name:<22} {job.case_id:<22} "
                  f"#{job.run} {result.get('latency_s', 0):5.2f}s {status}")

    sheet, key = build_rating_sheet(rows, cases, args.seed)
    sheet_path = OUT_DIR / f"rating_{stamp}.csv"
    key_path = OUT_DIR / f"rating_{stamp}_key.json"
    write_sheet(sheet_path, sheet)
    key_path.write_text(json.dumps(key, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\nLembar penilaian ({len(sheet)} jawaban unik): {sheet_path}")
    print(f"Kunci (JANGAN dibuka sebelum selesai menilai): {key_path}")
    for name, (maximum, meaning) in RUBRIC.items():
        print(f"  {name} (0-{maximum}): {meaning}")


def cmd_score(args: argparse.Namespace) -> None:
    key = json.loads(Path(args.key).read_text(encoding="utf-8"))
    ratings = read_ratings(Path(args.rated))
    missing = set(key) - set(ratings)
    if missing:
        raise SystemExit(f"{len(missing)} jawaban belum dinilai, mis. {sorted(missing)[:3]}")
    lines = Path(args.results).read_text(encoding="utf-8").splitlines()
    rows = [json.loads(x) for x in lines if x.strip()]
    models = [t.model for t in pick_targets(None)]
    seen = {r["model"] for r in rows}
    reports = [model_report(m, rows, ratings, key) for m in models if m in seen]
    winner, reason = choose(reports, models)
    text = format_report(reports, winner, reason)
    print(text)
    out = Path(args.results).with_suffix(".md")
    out.write_text(text + "\n", encoding="utf-8")
    print(f"\nRingkasan: {out}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("plan", "run"):
        p = sub.add_parser(name)
        p.add_argument("--repeats", type=int, default=3)
        p.add_argument("--seed", type=int, default=DEFAULT_SEED)
        p.add_argument("--models", nargs="*", help="part of a model name, e.g. gemma qwen")
    score = sub.add_parser("score")
    score.add_argument("rated")
    score.add_argument("key")
    score.add_argument("results")
    args = parser.parse_args(argv)
    {"plan": cmd_plan, "run": cmd_run, "score": cmd_score}[args.command](args)


if __name__ == "__main__":
    main(sys.argv[1:])