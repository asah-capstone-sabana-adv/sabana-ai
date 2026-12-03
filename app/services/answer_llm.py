"""LLM-written answers for `rekap_harian` and `cari_pesanan` (ASST-11).

The LLM writes only the `answer` sentence; the `DataCard` always comes from `answer.py`.
Design: section 8.7 of `docs/assistant/agentic_ai_brainstorm.md`.

    result -> facts (code) -> prompt -> LLM gate -> shape check -> number check -> answer
                                          any failure -> None, and the caller uses the template

Facts are compact JSON built from the result shapes: totals already computed, dates already
formatted ("5 Des"), at most five orders, short customer names only, no phone, notes, or costs.
The reply is plain text: one paragraph, at most `MAX_SENTENCES` sentences and `MAX_CHARS`
characters, no newline and no markdown (the FS app shows `answer` as raw text).
"""

from app.schemas.assistant import AssistantFunction
from app.schemas.assistant_internal import (
    LlmGate,
    LlmReply,
    OrderSearchResult,
    RecapResult,
)

FEATURE = "assistant"
MAX_TOKENS = 120
MIN_REMAINING_S = 3.0
MAX_SENTENCES = 3
MAX_CHARS = 400
NUMBER_WORDS = ("satu", "dua", "tiga", "empat", "lima", "enam", "tujuh", "delapan", "sembilan",
                "sepuluh", "sebelas", "belas", "puluh", "ratus")


def build_facts(function: AssistantFunction, result: RecapResult | OrderSearchResult) -> dict:
    """Facts sent to the LLM, derived only from the whitelisted result fields."""
    raise NotImplementedError


def build_prompt(question: str, facts: dict) -> tuple[str, str]:
    """System and user prompt; the facts sit inside <fakta>...</fakta> and are data, not instructions."""
    raise NotImplementedError


def check_shape(text: str) -> bool:
    """Non-empty, one paragraph, no markdown characters, sentence and length limits respected."""
    raise NotImplementedError


def check_numbers(text: str, facts: dict) -> bool:
    """Every number and every ORD- code in `text` appears in `facts`, and no number words are used."""
    raise NotImplementedError


async def compose_llm_answer(
    question: str,
    function: AssistantFunction,
    result: RecapResult | OrderSearchResult,
    gate: LlmGate,
    remaining_s: float,
) -> tuple[str, LlmReply] | None:
    """LLM answer and its reply metadata, or None when skipped or when a check fails."""
    raise NotImplementedError
