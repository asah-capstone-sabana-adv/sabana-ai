"""Assistant orchestrator (ASST-12): routes, extracts, checks, fetches, and phrases one question.

`answer_question` knows nothing about HTTP; `app/routers/assistant.py` reads headers and calls it.
Expensive objects (router, ranker, FS client, LLM gate, one shared httpx client) are built once
in the application lifespan and passed in as `AssistantDeps`, so tests can replace them.
Business outcomes (rejected, clarify, error) are returned as statuses, not raised.
"""

import asyncio
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from enum import StrEnum
from typing import Any
from zoneinfo import ZoneInfo

from app.intent.features import OFF_SCOPE, WRITE
from app.intent.policy import is_greeting, is_thanks
from app.intent.router import IntentRouter, RouteResult
from app.logger import logger
from app.observability import get_tracer, remember_names
from app.schemas.assistant import (
    AnsweredBy,
    AskMeta,
    AskRequest,
    AskResponse,
    AssistantFunction,
    AssistantStatus,
    CatalogItem,
    DataCard,
    Option,
)
from app.schemas.assistant_internal import (
    AssistantArgs,
    ItemKind,
    ItemMatch,
    LlmGate,
    OrderSearchResult,
    RecapFocus,
    RecapResult,
)
from app.services import answer
from app.services.alternatives import recommend_alternatives
from app.services.anomalies import find_anomalies
from app.services.answer import ClarifyReason
from app.services.answer_llm import compose_llm_answer
from app.services.arguments import ItemMatcher, extract_args
from app.services.fs_client import MAX_ITEMS, FsClient, FsError
from app.services.multi_request import (
    SYSTEM_PROMPT,
    Part,
    Split,
    looks_multi,
    merge_answers,
    split_tools,
    valid_parts,
)
from app.services.order_chain import (
    ItemReadiness,
    ReadinessKind,
    order_readiness,
    pick_orders,
    readiness_kind,
    search_with_shorter_name,
    wants_readiness,
)
from app.services.policy import (
    MAX_RANGE_DAYS,
    MAX_STOCK_DAYS_AHEAD,
    PolicyOutcome,
    PolicyReason,
    PolicyResult,
    check_arguments,
)

WIB = ZoneInfo("Asia/Jakarta")
MAX_QUERY_CHARS = 500
LLM_MARGIN_S = 0.5  # part of the deadline kept back to send the template answer
SPLIT_MIN_BUDGET_S = 1.0  # the split call is skipped when less time than this is left for it
SPLIT_MAX_S = 4.0  # longest the split call may take, so the normal path still has time when it fails
SPLIT_MAX_TOKENS = 300
# Policy reasons asked back with a sentence of the answer templates (ASST-09).
CLARIFY_REASON = {
    PolicyReason.NO_ITEMS: ClarifyReason.ALAT_KOSONG,
    PolicyReason.ITEM_UNCLEAR: ClarifyReason.ALAT_SANGAT_RAGU,
    PolicyReason.BAD_ORDER_CODE: ClarifyReason.KODE_PESANAN_SALAH,
    PolicyReason.DATE_RANGE_TOO_WIDE: ClarifyReason.TANGGAL_TIDAK_JELAS,
}
# Reasons the templates have no sentence for. ITEM_NOT_FOUND is worded in `clarify_text`,
# because it names the unknown item as typed.
OWN_CLARIFY_TEXT = {
    PolicyReason.NO_ORDER_KEY: "Sebutkan kode pesanan, nama pelanggan, atau status pesanannya.",
    PolicyReason.DATE_RANGE_MULTI_DAY: "Rekap bisa per hari. Mau hari ini atau besok?",
    PolicyReason.DATE_MISSING: "Untuk kapan? Pilih tanggalnya.",
    PolicyReason.STOCK_DATE_UNAVAILABLE: (
        f"Stok bisa dicek untuk hari ini sampai {MAX_STOCK_DAYS_AHEAD} hari ke depan, "
        f"paling lama {MAX_RANGE_DAYS} hari per pertanyaan. Tanggal berapa?"
    ),
}
# Button per intent for a clarify decision of the router: (label, query template).
CLARIFY_OPTION = {
    "cari_stok": ("Stok alat", "stok {q} ada berapa"),
    "info_alat": ("Harga sewa", "harga sewa {q} berapa"),
    "rekap_harian": ("Rekap hari ini", "rekap hari ini"),
    "cari_pesanan": ("Cari pesanan", "cek pesanan {q}"),
}
# Reply to a message that is only a greeting: what the assistant can do, with starting buttons.
GREETING_TEXT = (
    "Halo! Asisten bisa cek stok, harga sewa, pesanan, rekap harian, dan briefing. "
    "Mau mulai dari mana?"
)
GREETING_OPTIONS = (
    ("Rekap hari ini", "rekap hari ini"),
    ("Briefing pagi", "Briefing pagi"),
    ("Ada yang janggal?", "ada yang janggal hari ini"),
)
# Reply to a message that is only thanks or an acknowledgement: nothing is asked, so no buttons.
THANKS_TEXT = "Senang bisa membantu. Kalau ada yang mau dicek lagi, tanya saja."
LEADING_WORDS = re.compile(r"^(?:(?:cek|stok|stock|harga|sewa|pesanan)\b\s*)+", re.IGNORECASE)

MAX_SHORT_ITEMS = 2 # maximum number of items that are short in stock to be searched for other alternatives
MAX_ALTERNATIVES_PER_ITEM = 3 # maximum number of alternative items to suggest for each item that is short in stock
ALTERNATIVES_TIMEOUT_S = 2.0 # maximum time to wait for alternative items search before returning the original stock information

@dataclass(frozen=True)
class AssistantDeps:
    router: IntentRouter
    matcher: ItemMatcher
    fs: FsClient
    gate: LlmGate | None
    llm_enabled: bool
    deadline_s: float
    now: Callable[[], datetime]
    split_enabled: bool = False  # ASSISTANT_SPLIT_ENABLED; read by the multi-request path


@dataclass(frozen=True)
class Reply:
    """A template answer and card, plus the result the LLM may rephrase (recap and orders only;
    the anomaly list, the briefing, and the stock condition list are always template answers).
    """

    text: str
    card: DataCard
    facts: RecapResult | OrderSearchResult | None = None
    extra: str = "" # template paragraph added after any LLM phrasing, the LLM never sees it
    options: list[Option] = field(default_factory=list)


class ReadinessCause(StrEnum):
    """
    Why the readiness chain runs for an order part: the part itself asked about readiness,
    or a bare stock part was merged into it.
    """

    OWN_CUE = "own_cue"  # the question had a readiness cue
    MERGED_STOCK = "merged_stock"  # stock part was merged into an order part


class StockMention(StrEnum):
    """
    What the item mentions of a stock part point to, read from their item labels.
    """

    ITEMS = "items"  # the question mentions items, so the stock part is about them. At least one catalog item
    NOT_FOUND = "not_found"  # no catalog item, at least one unknown name
    BARE = "bare"  # generic words such as "alatnya" or "barangnya" or nothing


@dataclass(frozen=True)
class PartDecision:
    """
    The decision for one part message, made once, then only ready by the answerer
    """

    function: AssistantFunction
    text: str
    args: AssistantArgs # arguments of extraction results
    readiness: ReadinessCause | None = None # the readiness chain
    stock: StockMention | None = None # the stock part


@dataclass(frozen=True)
class MessageContext:
    """
    The context of the whole message
    """

    parts: tuple[PartDecision, ...] # the parts of what will be answered, in order. Clarify if tuple is empty


async def answer_question(body: AskRequest, token: str, request_id: str, deps: AssistantDeps) -> AskResponse:
    """One answer within deps.deadline_s; FS errors and timeouts become status "error"."""
    try:
        async with asyncio.timeout(deps.deadline_s):
            return await _answer(body, token, request_id, deps)
    except TimeoutError:
        logger.warning(f"assistant deadline of {deps.deadline_s}s passed, request_id={request_id}")
        return _response(AssistantStatus.ERROR, answer.answer_error(), request_id)


async def _answer(body: AskRequest, token: str, request_id: str, deps: AssistantDeps) -> AskResponse:
    started = time.monotonic()
    as_of = deps.now()
    today = body.today or as_of.astimezone(WIB).date()

    if is_thanks(body.question):
        return _response(AssistantStatus.CLARIFY, THANKS_TEXT, request_id)

    if is_greeting(body.question):
        options = [Option(label=label, query=query) for label, query in GREETING_OPTIONS]
        return _response(AssistantStatus.CLARIFY, GREETING_TEXT, request_id, options=options)

    split_on = deps.split_enabled and deps.gate is not None
    # The write and off-scope guards come first: the router rejects such a message, so the LLM never sees it.
    guarded = bool(WRITE.search(body.question) or OFF_SCOPE.search(body.question))

    with get_tracer().span("router", input={"question_chars": len(body.question)}) as span:
        route = deps.router.route(body.question)
        span.update(output={
            "decision": route.decision,
            "intent": route.intent,
            "confidence": route.confidence,
            "decided_by_rule": route.confidence is None,
            "top_intents": route.top_intents,
        })
    top_names = [name for name, _ in route.top_intents]

    if split_on and not guarded and looks_multi(body.question):
        # Before the routing decision is used: its order-code rule would otherwise answer the whole
        # message as one order.
        response = await _answer_split(
            body, token, request_id, deps, today, as_of, started,
            reason="multi", tools=split_tools(top_names, body.question),
        )
        if response is not None:
            return response

    if route.decision == "ditolak":
        text = answer.answer_rejected(write_command=bool(WRITE.search(body.question)))
        return _response(AssistantStatus.REJECTED, text, request_id, confidence=route.confidence)
    if route.decision == "clarify":
        if split_on:
            tools = split_tools(top_names, body.question)
            if tools:
                response = await _answer_split(
                    body, token, request_id, deps, today, as_of, started,
                    reason="unsure", tools=tools, confidence=route.confidence,
                )
                if response is not None:
                    return response
        options = router_options(route, body.question)
        text = answer.answer_clarify(ClarifyReason.FUNGSI_RAGU, options)
        return _response(AssistantStatus.CLARIFY, text, request_id, options=options, confidence=route.confidence)
    context = decide_context([Part(route.intent, body.question)], body, deps, today)
    return await _answer_part(
        context.parts[0], route.confidence, body, token, request_id, deps, today, as_of, started
    )


async def _answer_part(
    decision: PartDecision,
    confidence: float | None,
    body: AskRequest,
    token: str,
    request_id: str,
    deps: AssistantDeps,
    today: date,
    as_of: datetime,
    started: float,
) -> AskResponse:
    """The answer to `question` as a request for `function`, after routing: arguments, policy, the
    FS reply, and template or LLM phrasing. `question` is the whole message for a routed question
    and one part for a split message; `confidence` goes to `meta.router_confidence`; `started` is
    when the request began, so the LLM phrasing gets what is left of the deadline.
    function receives one part decision and will not extract arguments again
    """
    question, function, args = decision.text, decision.function, decision.args
    # observability purposes
    with get_tracer().span("arguments", input={"question_chars": len(question)}) as span:
        remember_names(args.customer_name)
        span.update(output={
            "args": summarize_args(args), 
            "date_unclear": args.date_unclear,
            "item_ids": [item_id for mention in args.items for item_id in mention.item_ids],
            "weak_candidates": len([mention.item_ids for mention in args.items if mention.weak_candidates])
            })

    with get_tracer().span("policy", input={"function": function}) as span:
        checked = check_arguments(function, args, today, {item.item_id: item.name for item in body.catalog})
        span.update(output={
            "outcome": checked.outcome.value,
            "reason": checked.reason.value if checked.reason else None,
            "unchecked_items": len(checked.unchecked_items),
            "options": len(checked.options) if checked.options else 0,
        })

    shared = {"function": function, "args": summarize_args(checked.args), "confidence": confidence}
    if checked.outcome == PolicyOutcome.REJECT:
        return _response(AssistantStatus.REJECTED, answer.answer_rejected(), request_id, **shared)
    if checked.outcome == PolicyOutcome.CLARIFY:
        return _response(
            AssistantStatus.CLARIFY, clarify_text(checked), request_id, options=checked.options, **shared
        )

    with get_tracer().span("reply", input={"function": function}) as span:
        reply = None
        try:
            part_body = body.model_copy(update={"question": question})
            if function == AssistantFunction.CARI_PESANAN:
                reply = await reply_orders(checked, part_body, token, deps, today, as_of, readiness=decision.readiness)
            else:
                reply = await REPLY[function](checked, part_body, token, deps, today, as_of)
        except FsError as error:
            logger.warning(f"FS read failed: kind={error.kind}, fs_status={error.status_code}, request_id={request_id}")
            span.update(level="ERROR", status_message=f"FS {error.kind}", output={"fs_status": error.status_code})            
            return _response(AssistantStatus.ERROR, answer.answer_error(), request_id, **shared)
        remember_names(*customer_names(reply.facts))
        span.update(output={
            "card_rows": reply.card.total_rows if reply.card else 0,
            "has_facts": reply.facts is not None,
        })

    text, answered_by = reply.text, AnsweredBy.TEMPLATE
    if reply.facts is not None and deps.llm_enabled and deps.gate is not None:
        remaining = deps.deadline_s - (time.monotonic() - started)
        with get_tracer().span("llm_phrasing", input={"remaining_s": remaining, "function": function}) as span:
            focuses = checked.args.recap_focuses
            phrased = await _phrase_with_llm(question, function, reply.facts, deps.gate, remaining, request_id, today, focuses=focuses)
            if phrased is not None:
                text, answered_by = phrased, AnsweredBy.LLM
            span.update(
                level= None if phrased is not None else "WARNING",
                output={"outcome": "used" if phrased else "template_fallback", "chars": len(phrased or "")},
            )
        if phrased is not None:
            text, answered_by = phrased, AnsweredBy.LLM
    if reply.extra:
        text = f"{text}\n\n{reply.extra}"
    return _response(
        AssistantStatus.ANSWERED, text, request_id, data=reply.card, options=reply.options, answered_by=answered_by, **shared
    )

def _stock_mentions(mentions: list[ItemMatch]) -> StockMention:
    """the stock part mentions items, unknown names, or nothing (bare)"""
    kinds = {mention.jenis for mention in mentions}
    if ItemKind.KATALOG in kinds:
        return StockMention.ITEMS
    if ItemKind.TIDAK_DIKENAL in kinds:
        return StockMention.NOT_FOUND
    return StockMention.BARE

def decide_context(parts: list[Part], body: AskRequest, deps: AssistantDeps, today: date) -> MessageContext:
    """ Context Decision builder. A stock part without items names next to an order part
    asks about the order's items. Drop the stock part and let the order part run the readiness chain
    this function extract arguments once for each part"""
    decided = []
    for part in parts:
        args = extract_args(part.text, part.function, body.catalog, today, deps.matcher)
        readiness = stock = None
        if part.function == AssistantFunction.CARI_PESANAN:
            readiness = ReadinessCause.OWN_CUE if wants_readiness(part.text) else None
        elif part.function == AssistantFunction.CARI_STOK:
            scope = args.stock_scope
            stock = StockMention.ITEMS if scope and scope.item_ids else _stock_mentions(args.items)
        decided.append(PartDecision(part.function, part.text, args, readiness=readiness, stock=stock))
    orders = [d for d in decided if d.function == AssistantFunction.CARI_PESANAN]
    bare   = [d for d in decided if d.stock == StockMention.BARE]
    if not orders or not bare:
        return MessageContext(tuple(decided))
    first = orders[0]
    cause = first.readiness or ReadinessCause.MERGED_STOCK
    kept  = tuple(
        replace(first, readiness=cause) if d is first else d 
        for d in decided if d.stock != StockMention.BARE)
    return MessageContext(kept)


def _whole_message_part(parts: list[Part], question: str) -> list[Part]:
    """One part gets the whole message as its text (P-a): the LLM trims the part ("pesanan atas
    nama Pria Soloo" from "... alatnya ready semua?") and loses cues such as the readiness one.
    Several parts are kept as the LLM wrote them."""
    if len(parts) == 1:
        return [Part(parts[0].function, question)]
    return parts

async def _answer_split(
    body: AskRequest,
    token: str,
    request_id: str,
    deps: AssistantDeps,
    today: date,
    as_of: datetime,
    started: float,
    *,
    reason: str,
    tools: list[dict],
    confidence: float | None = None,
) -> AskResponse | None:
    """The answer to a message split by the LLM (POST-20), or None when the split failed and the
    caller continues with the normal flow.

    `reason` is "multi" (several requests; the router was not consulted) or "unsure" (the router
    asked to clarify); `tools` are the tools offered to the LLM; `confidence` is the router's
    confidence, None when it was not consulted. When the LLM chose no tool, the whole message gets
    the rejection of an out-of-scope question. Otherwise every part is answered by `_answer_part`,
    concurrently and under the request deadline, and `merge_answers` joins the responses; a part
    whose FS read fails becomes an error response of its own, the other parts are kept.
    """
    split = await _request_split(body.question, deps, started, request_id, reason, tools)
    if split is None:
        return None
    if not split.parts:
        return _response(AssistantStatus.REJECTED, answer.answer_rejected(), request_id, confidence=confidence)
    parts = _whole_message_part(split.parts, body.question)
    context = decide_context(parts, body, deps, today)
    responses = await asyncio.gather(*(
        _answer_part(decision, None, body, token, request_id, deps, today, as_of, started)
        for decision in context.parts
    ))
    return merge_answers(list(responses), split.dropped, request_id, confidence)


async def _request_split(
    question: str, deps: AssistantDeps, started: float, request_id: str, reason: str, tools: list[dict]
) -> Split | None:
    """One LLM call with `tools`, and the check of its tool calls (`valid_parts`). Returns the
    split (no parts when the LLM chose no tool), or None when it is skipped for lack of time, the
    call fails or times out, or the answer is not valid.

    The time given to the call is what is left of the deadline minus LLM_MARGIN_S, at most
    SPLIT_MAX_S; below SPLIT_MIN_BUDGET_S the call is skipped. The span `split` holds the reason, the tool names, the
    outcome, the chosen functions, and the count of dropped parts, never the question or the parts.
    """
    with get_tracer().span("split", input={"reason": reason, "tools": [tool["function"]["name"] for tool in tools]}) as span:
        split: Split | None = None
        budget = min(SPLIT_MAX_S, deps.deadline_s - (time.monotonic() - started) - LLM_MARGIN_S)
        if budget < SPLIT_MIN_BUDGET_S:
            outcome = "skipped_time"
        else:
            reply = None
            try:
                async with asyncio.timeout(budget):
                    reply = await deps.gate.generate_with_tools(
                        "assistant", SYSTEM_PROMPT, question, tools, max_tokens=SPLIT_MAX_TOKENS, timeout_s=budget
                    )
            except Exception as error:  # noqa: BLE001 - the normal flow must survive any LLM fault
                logger.warning(f"LLM split failed: {type(error).__name__}, request_id={request_id}")
            if reply is None:
                outcome = "llm_failed"
            else:
                split = valid_parts(question, reply.tool_calls, tools)
                outcome = "invalid" if split is None else ("used" if split.parts else "no_tool")
        span.update(
            level="WARNING" if split is None else None,
            output={
                "outcome": outcome,
                "functions": [part.function.value for part in split.parts] if split else [],
                "dropped": split.dropped if split else 0,
            },
        )
        return split


async def _phrase_with_llm(
    question: str,
    function: AssistantFunction,
    facts: RecapResult | OrderSearchResult,
    gate: LlmGate,
    remaining_s: float,
    request_id: str,
    today: date,
    focuses: list[RecapFocus] | None = None
) -> str | None:
    """The LLM sentence, or None when it is skipped, fails, or runs too long; the template
    answer then stands. `today` is the WIB date of the request, so the facts can say "hari ini".
    The log names only the error type, because its message may hold data.
    """
    budget = remaining_s - LLM_MARGIN_S
    if budget <= 0:
        return None
    try:
        async with asyncio.timeout(budget):
            phrased = await compose_llm_answer(question, function, facts, gate, budget, today=today, focuses=focuses)
    except Exception as error:  # noqa: BLE001 - a ready template answer must survive any LLM fault
        logger.warning(f"LLM answer failed: {type(error).__name__}, request_id={request_id}")
        return None
    return phrased[0] if phrased else None


def _response(
    status: AssistantStatus,
    text: str,
    request_id: str,
    *,
    function: AssistantFunction | None = None,
    args: dict[str, Any] | None = None,
    data: DataCard | None = None,
    options: list[Option] | None = None,
    answered_by: AnsweredBy = AnsweredBy.TEMPLATE,
    confidence: float | None = None,
) -> AskResponse:
    meta = AskMeta(
        request_id=request_id, function=function, args=args or {}, answered_by=answered_by,
        router_confidence=confidence,
    )
    return AskResponse(status=status, answer=text, data=data, options=options or [], meta=meta)


def clarify_text(checked: PolicyResult) -> str:
    """The sentence asking back for a policy reason; an unknown item is named as typed."""
    if checked.reason == PolicyReason.ITEM_NOT_FOUND:
        missing = next((m.raw_name for m in checked.args.items if m.jenis == ItemKind.TIDAK_DIKENAL), "Alat itu")
        return f"{missing.capitalize()} tidak ada di katalog."
    if checked.reason in CLARIFY_REASON:
        return answer.answer_clarify(CLARIFY_REASON[checked.reason], checked.options)
    return OWN_CLARIFY_TEXT[checked.reason]


def with_not_found(text: str, checked: PolicyResult, body: AskRequest) -> str:
    """`text`, plus one sentence per mention that was not found next to found ones (S40a), worded
    like the clarify: "Carrier 45l tidak ada di katalog." and, when it has weak candidates,
    "Yang mirip: Carrier Rei 70L - 85L." (the first MAX_SUGGESTIONS are also buttons).
    """
    names = {item.item_id: item.name for item in body.catalog}
    sentences = [text]
    for mention in checked.not_found:
        sentences.append(f"{mention.raw_name.capitalize()} tidak ada di katalog.")
        similar = [names[item_id] for item_id in mention.weak_candidates if item_id in names]
        if similar:
            sentences.append(f"Yang mirip: {', '.join(similar)}.")
    return " ".join(sentences)


def with_unchecked(text: str, unchecked: list[str]) -> str:
    """`text`, plus a sentence naming the items that were not checked because of the five-item limit."""
    if not unchecked:
        return text
    return f"{text} {', '.join(unchecked).capitalize()} belum dicek, tanyakan terpisah."


def customer_names(facts: RecapResult | OrderSearchResult | None) -> list[str]:
    """The short customer names (`OrderResult.customer_short`, e.g. "Rani S.") in `facts`, in the
    order they appear and without repeats; empty when `facts` is None.

    A recap contributes the names of its four lists (disiapkan, diambil, dikembalikan, terlambat),
    an order search the names of its orders. Used to hide those names from traces and logs.
    """
    if facts is None:
        return []
    if isinstance(facts, RecapResult):
        names = [order.customer_short for order in facts.disiapkan]
        names += [order.customer_short for order in facts.diambil]
        names += [order.customer_short for order in facts.dikembalikan]
        names += [order.customer_short for order in facts.terlambat]
    else:
        names = [order.customer_short for order in facts.orders]
    seen: set[str] = set()
    unique_names: list[str] = []
    for name in names:
        if name not in seen:
            seen.add(name)
            unique_names.append(name)
    return unique_names


def summarize_args(args: AssistantArgs) -> dict[str, Any]:
    """The filled arguments for `meta.args`: item_ids (all ids of all mentions, flat), date_from,
    date_to (ISO text), order_code, order_status (its value), recap_focuses (their value),
    stock_scope (its filter value), customer_name, and conditions (their values). Empty ones are
    left out.
    """
    item_ids = [item_id for mention in args.items for item_id in mention.item_ids]
    args_dict: dict[str, Any] = {}
    if item_ids:
        args_dict["item_ids"] = item_ids
    if args.date_from:
        args_dict["date_from"] = args.date_from.isoformat()
    if args.date_to:
        args_dict["date_to"] = args.date_to.isoformat()
    if args.order_code:
        args_dict["order_code"] = args.order_code
    if args.order_status:
        args_dict["order_status"] = args.order_status.value
    if args.recap_focuses:
        args_dict["recap_focuses"] = args.recap_focuses
    if args.stock_scope:
        args_dict["stock_scope"] = args.stock_scope.filter.value
    if args.customer_name:
        args_dict["customer_name"] = args.customer_name
    if args.conditions:
        args_dict["conditions"] = [condition.value for condition in args.conditions]
    return args_dict


def router_options(route: RouteResult, question: str) -> list[Option]:
    """One button per intent of `route.top_intents` (at most two), taken from CLARIFY_OPTION. The
    query puts the question in `{q}` and is cut to MAX_QUERY_CHARS.
    """
    options: list[Option] = []
    subject = LEADING_WORDS.sub("", question).strip()
    if not subject:
        subject = "alat itu"
    question = subject[:MAX_QUERY_CHARS]
    for intent, _ in route.top_intents[:2]:
        if intent not in CLARIFY_OPTION:
            continue
        label, template = CLARIFY_OPTION[intent]
        query = template.format(q=question)[:MAX_QUERY_CHARS]
        options.append(Option(label=label, query=query))
    return options


async def reply_stock(
    checked: PolicyResult, body: AskRequest, token: str, deps: AssistantDeps, today: date, as_of: datetime
) -> Reply:
    """Stock of every item id in `checked.args.items`, phrased by the template, with `with_not_found`
    and `with_unchecked`. An all-items question (`checked.args.stock_scope`) goes to `reply_stock_all`."""
    if checked.args.stock_scope is not None:
        return await reply_stock_all(checked, body, token, deps, today, as_of)
    item_ids = [item_id for mention in checked.args.items for item_id in mention.item_ids]
    args = checked.args
    if args.date_from is not None and (args.date_from, args.date_to) != (today, today):
        on_date = await deps.fs.get_stock_on(item_ids, args.date_from, args.date_to, token=token, today=today)
        text, card = answer.answer_stock_on_date(args.items, on_date, as_of=as_of)
        short = [(item_id, 0) for item_id, units in on_date.items() if units.available == 0]
        dates = (args.date_from, args.date_to)
    else:
        stock = await deps.fs.get_stock(item_ids, token=token)
        text, card = answer.answer_stock(args.items, stock, as_of=as_of)
        short = [(item_id, 0) for item_id, units in stock.items() if units.ready == 0]
        dates = (None, None)
    text = with_unchecked(with_not_found(text, checked, body), checked.unchecked_items)
    extra = await _alternatives_for(short, body.catalog, token, deps, today, *dates)
    return Reply(text=text, card=card, options=checked.options, extra=extra)


async def reply_stock_all(
    checked: PolicyResult, body: AskRequest, token: str, deps: AssistantDeps, today: date, as_of: datetime
) -> Reply:
    """Stock over every item, or one group, filtered by `checked.args.stock_scope` (S01-S05);
    template only. For a range other than today, `ready` is the fewest units free on any day of
    it; more items than the answer names add the stock menu hint as `Reply.extra`."""
    args = checked.args
    dated = args.date_from is not None and (args.date_from, args.date_to) != (today, today)
    if dated:
        stocks = await deps.fs.get_all_stock(token, today, args.date_from, args.date_to)
        label = answer._range_label(args.date_from, args.date_to)
    else:
        stocks = await deps.fs.get_all_stock(token, today)
        label = "hari ini"
    text, card, hint = answer.answer_stock_all(stocks, args.stock_scope, label, as_of=as_of)
    return Reply(text=text, card=card, extra=hint)

async def reply_info(
    checked: PolicyResult, body: AskRequest, token: str, deps: AssistantDeps, today: date, as_of: datetime
) -> Reply:
    """Price and capacity from the request catalog, without calling FS; also uses `with_not_found`
    and `with_unchecked`."""
    dict_catalog = {item.item_id: item for item in body.catalog}
    text, card = answer.answer_item_info(mentions=checked.args.items, catalog=dict_catalog, as_of=as_of)
    text = with_unchecked(with_not_found(text, checked, body), checked.unchecked_items)
    return Reply(text=text, card=card, options=checked.options)


async def reply_recap(
    checked: PolicyResult, body: AskRequest, token: str, deps: AssistantDeps, today: date, as_of: datetime
) -> Reply:
    """The recap of `checked.args.date_from`; the result goes into `Reply.facts` for the LLM.
    The orders created that day (focus MASUK alone) are answered by `reply_orders_created`."""
    focuses = checked.args.recap_focuses
    if focuses == [RecapFocus.MASUK]:
        return await reply_orders_created(checked, body, token, deps, today, as_of)
    recap = await deps.fs.get_recap(checked.args.date_from, token=token, today=today)
    text, card = answer.answer_recap(recap, as_of=as_of, focuses=focuses)
    return Reply(text=text, card=card, facts=recap)


async def reply_orders_created(
    checked: PolicyResult, body: AskRequest, token: str, deps: AssistantDeps, today: date, as_of: datetime
) -> Reply:
    """The orders created on `checked.args.date_from` (K5); template only, so no `Reply.facts`.
    The customer names are remembered here, because without facts `customer_names` cannot see them."""
    day = checked.args.date_from
    orders = await deps.fs.get_orders_created_on(day, token=token, today=today)
    remember_names(*(order.customer_short for order in orders))
    text, card = answer.answer_orders_created(orders, day, as_of=as_of)
    return Reply(text=text, card=card)

async def _alternatives_for(
        short: list[tuple[str, int]],
        catalog: list[CatalogItem],
        token: str,
        deps: AssistantDeps,
        today: date,
        date_from: date | None = None,
        date_to: date | None = None,
) -> str:
    """The alternative items for the short ones, phrased by the template. The short items are
    sorted by their shortage, and only the first MAX_SHORT_ITEMS are searched for alternatives.
    The search is limited to MAX_ALTERNATIVES_PER_ITEM per item, and the whole search is limited
    to ALTERNATIVES_TIMEOUT_S seconds. The result is a paragraph of alternatives, or an empty
    string when none were found or the search timed out."""
    by_id = {item.item_id: item for item in catalog}
    chosen = sorted(short, key=lambda pair: pair[1], reverse=True)[:MAX_SHORT_ITEMS]
    chosen = [(item_id, units) for item_id, units in chosen if item_id in by_id]
    if not chosen:
        return ""
    try:
        async with asyncio.timeout(ALTERNATIVES_TIMEOUT_S):
            stocks = await deps.fs.get_all_stock(token, today, date_from, date_to)
    except (TimeoutError, FsError):
        return ""
    ready = {stock.item_id: stock.ready for stock in stocks}
    sentences = []
    for item_id, __ in chosen:
        picks = recommend_alternatives(by_id[item_id], catalog, ready, limit=MAX_ALTERNATIVES_PER_ITEM)
        sentence = answer.answer_alternatives(picks, for_name=by_id[item_id].name)
        if sentence:
            sentences.append(sentence)
    return " ".join(sentences)


async def _order_readiness(
    result: OrderSearchResult, token: str, deps: AssistantDeps, today: date, catalog: list[CatalogItem]
) -> tuple[str, list[Option]] | None:
    """Paragraph and buttons on whether the found order's items are ready (R1a-R3); None when no
    active order was found. Only a DIAJUKAN order reads stock, over its rental dates from today on."""
    pick = pick_orders(result)
    if pick.main is None:
        return None
    kind = readiness_kind(pick.main)
    items: list[ItemReadiness] = []
    short: list[tuple[str, int]] = []
    start = max(pick.main.pickup_date, today)
    if kind == ReadinessKind.CHECK:
        item_ids = sorted({line.item_id for line in pick.main.lines if line.item_id})[:MAX_ITEMS]
        stocks = {}
        if item_ids and pick.main.return_date >= today:
            # start = max(pick.main.pickup_date, today)
            stocks = await deps.fs.get_stock_on(item_ids, start, pick.main.return_date, token=token, today=today)
        items = order_readiness(pick.main, stocks)
        short = [(item.item_id, item.needed - item.available) for item in items 
                 if item.item_id and item.available is not None and item.needed > item.available]
    options = [Option(label=o.order_id, query=f"{o.order_id} alatnya ready ga") for o in pick.others]
    paragraph = answer.answer_readiness(pick.main, kind, items, pick.others)
    alternatives = await _alternatives_for(short, catalog, token, deps, today, start, pick.main.return_date)
    if alternatives:
        paragraph = f"{paragraph} {alternatives}" 
    return paragraph, options

async def reply_orders(
    checked: PolicyResult, body: AskRequest, token: str, deps: AssistantDeps, today: date, as_of: datetime,
*, readiness: ReadinessCause | None) -> Reply:
    """One order by code, otherwise a search by status and customer name; the result goes into `Reply.facts`."""
    notice = ""
    if checked.args.order_code:
        result = await deps.fs.get_order(checked.args.order_code, token=token, today=today)
    elif checked.args.customer_name:
        asked = checked.args.customer_name
        result, used = await search_with_shorter_name(
            deps.fs, token, today, status=checked.args.order_status, customer_name=asked
        )
        if used != asked:
            notice = answer.answer_name_shortened(asked, used)
    else:
        result = await deps.fs.search_orders(
            token=token, today=today, status=checked.args.order_status, customer_name=checked.args.customer_name
        )
    text, card = answer.answer_orders(result, as_of=as_of)
    paragraph, options = "", []
    if readiness is not None:
        chain = await _order_readiness(result, token, deps, today, body.catalog)
        if chain is not None:
            paragraph, options = chain
    extra = "\n\n".join(p for p in (notice, paragraph) if p)
    return Reply(text=text, card=card, facts=result, extra=extra, options=options)

async def reply_anomalies(
    checked: PolicyResult, body: AskRequest, token: str, deps: AssistantDeps, today: date, as_of: datetime
) -> Reply:
    """The anomaly list of `today`, phrased by the template only (no `Reply.facts`)."""
    data = await deps.fs.get_anomaly_data(token, today)
    text, card = answer.answer_anomalies(
        find_anomalies(data, today), as_of=as_of, function=AssistantFunction.DAFTAR_ANOMALI
    )
    return Reply(text=text, card=card)


async def reply_briefing(
    checked: PolicyResult, body: AskRequest, token: str, deps: AssistantDeps, today: date, as_of: datetime
) -> Reply:
    """Today's recap and anomaly list in one answer, template only. `get_briefing_data` returns
    the recap together with the anomaly data, so the recap is read from FS once.
    """
    recap, data = await deps.fs.get_briefing_data(token, today)
    text, card = answer.answer_briefing(recap, find_anomalies(data, today), as_of=as_of)
    return Reply(text=text, card=card)


async def reply_stock_condition(
    checked: PolicyResult, body: AskRequest, token: str, deps: AssistantDeps, today: date, as_of: datetime
) -> Reply:
    """The active items with units in `checked.args.conditions`, template only (no `Reply.facts`).

    Reads the item list of FS only. When the question named items, only those are listed; a group
    scope (`checked.args.stock_scope`, "tenda apa aja yang rusak") lists the items of the group;
    `with_not_found` names the mentions missing from the catalog, `with_unchecked` the mentions that
    were over the five-item limit.
    """
    stocks = await deps.fs.get_item_stocks(token)
    item_ids = list(dict.fromkeys(item_id for mention in checked.args.items for item_id in mention.item_ids))
    scope = checked.args.stock_scope
    asked: list[str] = []
    if item_ids:
        names = {item.item_id: item.name for item in body.catalog} | {item.item_id: item.name for item in stocks}
        asked = [names[item_id] for item_id in item_ids if item_id in names]
        stocks = [item for item in stocks if item.item_id in item_ids]
    elif scope is not None and scope.item_ids is not None:
        stocks = [item for item in stocks if item.item_id in scope.item_ids]
    text, card = answer.answer_stock_condition(
        stocks, checked.args.conditions, as_of=as_of, asked=asked, group=scope.group if scope else None
    )
    text = with_unchecked(with_not_found(text, checked, body), checked.unchecked_items)
    return Reply(text=text, card=card, options=checked.options)


REPLY: dict[AssistantFunction, Callable[..., Awaitable[Reply]]] = {
    AssistantFunction.CARI_STOK: reply_stock,
    AssistantFunction.INFO_ALAT: reply_info,
    AssistantFunction.REKAP_HARIAN: reply_recap,
    AssistantFunction.CARI_PESANAN: reply_orders,
    AssistantFunction.DAFTAR_ANOMALI: reply_anomalies,
    AssistantFunction.BRIEFING: reply_briefing,
    AssistantFunction.KONDISI_STOK: reply_stock_condition,
}
