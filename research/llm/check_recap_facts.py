"""Does the phrasing LLM name the asked group, and does it ever claim there is nothing?

When the assistant lets the LLM rephrase a `rekap_harian` or `cari_pesanan` answer
(`app/services/answer_llm.py`), the reply should name the customers of the group the question
asks about ("yang kembali hari ini siapa" -> the customers due back today). Two properties are
checked on 8 questions:

- P7, the facts: do the facts sent to the LLM hold the names of the asked group? With many late
  orders the recap facts list only the first few orders, so a focused group can keep its count
  but lose its names. A missing name in the facts is the usual cause of a missing name in the
  reply, so this is printed per question before its replies.
- P8, the reply: does the reply claim there is nothing ("tidak ada", "belum ada", "kosong", ...)
  while the asked group is not empty? A reply that is used (passes the production checks), makes
  such a claim, belongs to a question whose asked group is not empty, and names none of that
  group's customers is counted as a problem. An empty claim next to the asked names can be true
  ("belum ada yang sudah diambil" while the names are listed as to be prepared), so it is not
  counted.

What is real: `FsClient`, `build_facts`, `compose_llm_answer` with its shape and number checks,
the recap focus reader of `app/services/arguments.py`, and the LLM gate built from the service
config (`get_settings()` + `build_gate`, keys from .env; keys are never printed). What is fake: the
FS backend, served by `tests.golden.world.WorldFs` (today 15 Des 2026, 08:00 WIB) through
`httpx.MockTransport`. The gate is wrapped in a spy that keeps the raw reply text, also when a check
rejects it.

When `compose_llm_answer` and `build_facts` accept a `focuses` parameter, recap questions get the
focus read by the argument extractor, as the assistant passes it; otherwise they are called without
it. The mode in use is printed at the start.

A real run calls the LLM 8 x repeats times (24 with the default `--repeats 3`). Before a real run,
point the metering log to a temporary file so these calls do not enter the real usage log:
    export LLM_METERING_PATH="$(mktemp)"

Run (from the repository root):
    uv run python -m research.llm.check_recap_facts --dry --repeats 1   # no network, no keys
    uv run python -m research.llm.check_recap_facts                     # real LLM, 24 calls

Options:
    --repeats N   replies per question, default 3
    --dry         fake gate that always returns the same text; checks the script only
    --out PATH    JSONL output, default docs/dump/llm_checks/check_recap_facts_<UTC timestamp>.jsonl
                  (gitignored); a dry run adds "_dry" to the name, so it never overwrites a real run

Output: one JSONL row per reply (question, attempt, text, used, shape_ok, numbers_ok,
facts_have_names, names_in_reply, empty_claim, problem, and context fields), one printed line per
reply, and a summary.
"""

import argparse
import asyncio
import inspect
import json
import os
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import httpx

from app.schemas.assistant import AssistantFunction
from app.schemas.assistant_internal import (
    LlmReply,
    OrderSearchResult,
    RecapFocus,
    RecapResult,
)
from app.services import arguments
from app.services.answer_llm import (
    build_facts,
    check_numbers,
    check_shape,
    compose_llm_answer,
    render_facts,
)
from app.services.fs_client import FsClient
from tests.golden.world import TODAY, WorldFs

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = ROOT / "docs" / "dump" / "llm_checks"
TOKEN = "token-check"
REMAINING_S = 9.0  # the default answer deadline, as if nothing else had used time yet
DRY_TEXT = "Tidak ada pesanan yang kembali hari ini."
EMPTY_CLAIM = re.compile(r"\b(tidak ada|belum ada|kosong|tidak ditemukan|nihil|tidak terdapat)\b", re.IGNORECASE)

RECAP = AssistantFunction.REKAP_HARIAN
ORDERS = AssistantFunction.CARI_PESANAN
COMPOSE_TAKES_FOCUSES = "focuses" in inspect.signature(compose_llm_answer).parameters
FACTS_TAKE_FOCUSES = "focuses" in inspect.signature(build_facts).parameters


@dataclass(frozen=True)
class Case:
    question: str
    function: AssistantFunction
    group: tuple[str, ...]  # short names of the asked group in the fake world; empty: no group asked
    customer_name: str | None = None  # the name an order search looks for


CASES = [
    Case("yang kembali hari ini siapa", RECAP, ("Siti R.",)),
    Case("yang ambil hari ini siapa", RECAP, ("Pria S.", "Rudi H.")),
    Case("siapa yang akan mengambil sewaan hari ini", RECAP, ("Pria S.", "Rudi H.")),
    Case("Siapa saja pelanggan yang jadwal ambil dan mengembalikan alat hari ini?", RECAP,
         ("Pria S.", "Rudi H.", "Siti R.")),
    Case("pesanan apa saja yang perlu disiapkan hari ini", RECAP, ("Pria S.", "Rudi H.")),
    Case("rekap hari ini", RECAP, ()),
    Case("yang telat siapa saja", RECAP, ("Agus S.",)),
    Case("Pesanan atas nama Rafi Ahmad statusnya sudah sampai mana dan barangnya apa saja?", ORDERS,
         ("Rafi A.",), customer_name="Rafi Ahmad"),
]


class DryGate:
    """Fake gate for `--dry`: always the same reply, no network."""

    async def generate(self, feature, system, user, max_tokens, timeout_s) -> LlmReply:
        return LlmReply(text=DRY_TEXT, model="dry", tokens_in=0, tokens_out=0)


class SpyGate:
    """Passes `generate` calls to the inner gate and keeps the raw reply text of the last call."""

    def __init__(self, inner) -> None:
        self.inner = inner
        self.text: str | None = None

    def reset(self) -> None:
        self.text = None

    async def generate(self, feature, system, user, max_tokens, timeout_s) -> LlmReply | None:
        reply = await self.inner.generate(feature, system, user, max_tokens, timeout_s)
        self.text = reply.text if reply is not None else None
        return reply


def read_focuses(question: str) -> list[RecapFocus]:
    """Recap focuses read by the argument extractor: `extract_recap_focuses` when it exists,
    otherwise `extract_recap_focus` as a list of at most one."""
    read_many = getattr(arguments, "extract_recap_focuses", None)
    if read_many is not None:
        return list(read_many(question))
    focus = arguments.extract_recap_focus(question)
    return [focus] if focus is not None else []


def out_path(path: Path | None, dry: bool) -> Path:
    """The output file; a dry run always ends in "_dry" so it never overwrites a real run."""
    if path is None:
        path = OUT_DIR / f"check_recap_facts_{datetime.now(UTC):%Y%m%dT%H%M%SZ}.jsonl"
    if dry and not path.stem.endswith("_dry"):
        path = path.with_name(f"{path.stem}_dry{path.suffix}")
    return path


def real_gate(http: httpx.AsyncClient):
    """The gate the service builds, after the metering warning; exits when no model is configured."""
    from app.config import get_settings
    from app.llm.config import load_models
    from app.llm.gate import build_gate

    settings = get_settings()
    if not load_models(settings):
        raise SystemExit("No LLM model is configured (provider keys missing in .env?).")
    if "LLM_METERING_PATH" not in os.environ:
        print(f"WARNING: LLM_METERING_PATH is not set; these calls go to the real metering log "
              f"{settings.llm_metering_path}. Run `export LLM_METERING_PATH=\"$(mktemp)\"` first.")
    else:
        print(f"metering log: {settings.llm_metering_path}")
    return build_gate(settings, http)


async def fetch(fs: FsClient, case: Case) -> RecapResult | OrderSearchResult:
    if case.function == RECAP:
        return await fs.get_recap(TODAY, TOKEN, TODAY)
    return await fs.search_orders(TOKEN, TODAY, customer_name=case.customer_name)


async def ask(case: Case, result, gate: SpyGate, focuses: list[RecapFocus] | None) -> tuple[str, str | None]:
    """One phrasing call: ("used" | "rejected" | "failed", raw reply text)."""
    gate.reset()
    extra = {"focuses": focuses} if focuses is not None and COMPOSE_TAKES_FOCUSES else {}
    try:
        answer = await compose_llm_answer(case.question, case.function, result, gate, REMAINING_S,
                                          today=TODAY, **extra)
    except Exception as error:  # noqa: BLE001  a failed call is counted, not fatal
        print(f"    call raised {type(error).__name__}")
        return "failed", gate.text
    if gate.text is None:
        return "failed", None
    return ("used" if answer is not None else "rejected"), gate.text


async def run(args: argparse.Namespace) -> None:
    path = out_path(args.out, args.dry)
    path.parent.mkdir(parents=True, exist_ok=True)
    print(f"focuses: compose_llm_answer takes them: {COMPOSE_TAKES_FOCUSES}; "
          f"build_facts takes them: {FACTS_TAKE_FOCUSES}")
    print(f"output: {path}")

    tally = {"used": 0, "rejected": 0, "failed": 0, "named_whole_group": 0, "used_with_group": 0, "problems": 0}
    async with (
        httpx.AsyncClient() as http,
        httpx.AsyncClient(transport=httpx.MockTransport(WorldFs())) as fs_http,
    ):
        gate = SpyGate(DryGate() if args.dry else real_gate(http))
        fs = FsClient(fs_http, "http://fs.test/api/v1")
        with path.open("w", encoding="utf-8") as out:
            for case in CASES:
                result = await fetch(fs, case)
                focuses = read_focuses(case.question) if case.function == RECAP else None
                facts_extra = {"focuses": focuses} if focuses is not None and FACTS_TAKE_FOCUSES else {}
                facts = build_facts(case.function, result, today=TODAY, **facts_extra)
                rendered = render_facts(facts)
                names_in_facts = [name for name in case.group if name in rendered]
                facts_have_names = len(names_in_facts) == len(case.group)
                print(f"\n=== {case.question}")
                print(f"  focus read: {[f.value for f in focuses] if focuses is not None else '-'}"
                      f" | asked group: {list(case.group)} | names in facts (P7): {names_in_facts}")

                for attempt in range(1, args.repeats + 1):
                    outcome, raw = await ask(case, result, gate, focuses)
                    text = raw or ""
                    used = outcome == "used"
                    empty_claim = bool(EMPTY_CLAIM.search(text))
                    names_in_reply = [name for name in case.group if name.lower() in text.lower()]
                    problem = used and empty_claim and bool(case.group) and not names_in_reply
                    tally[outcome] += 1
                    tally["problems"] += problem
                    if used and case.group:
                        tally["used_with_group"] += 1
                        tally["named_whole_group"] += len(names_in_reply) == len(case.group)
                    print(f"  #{attempt} {outcome:<8}{' PROBLEM' if problem else ''} empty_claim={empty_claim} "
                          f"names={names_in_reply} | {text}")
                    out.write(json.dumps({
                        "question": case.question, "function": case.function.value, "attempt": attempt,
                        "group": list(case.group),
                        "focuses": [f.value for f in focuses] if focuses is not None else None,
                        "focuses_passed": bool(focuses is not None and COMPOSE_TAKES_FOCUSES),
                        "text": text, "outcome": outcome, "used": used,
                        "shape_ok": check_shape(text) if text else None,
                        "numbers_ok": check_numbers(text, facts) if text else None,
                        "facts_have_names": facts_have_names, "names_in_facts": names_in_facts,
                        "names_in_reply": names_in_reply, "empty_claim": empty_claim, "problem": problem,
                    }, ensure_ascii=False) + "\n")
                    out.flush()

    total = tally["used"] + tally["rejected"] + tally["failed"]
    print("\n=== summary")
    print(f"  replies: {total}  used: {tally['used']}  rejected by checks: {tally['rejected']}  "
          f"failed calls: {tally['failed']}")
    print(f"  used replies naming the whole asked group: {tally['named_whole_group']} of "
          f"{tally['used_with_group']}")
    print(f"  problems (used, empty claim, asked group not empty, none of its names): {tally['problems']}")
    print(f"  rows written to {path}")


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--repeats", type=int, default=3, help="replies per question (default 3)")
    parser.add_argument("--dry", action="store_true", help="fake gate with a fixed reply; no network, no keys")
    parser.add_argument("--out", type=Path, default=None, help="JSONL output path")
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be at least 1")
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
