"""Argument policy for the assistant: validates and normalizes the arguments extracted for the
function chosen by the router. Routing rules (write guard, off-scope guard, order-code rule,
confidence threshold) live in `app/intent/policy.py`.

`check_arguments` is a pure function: it calls neither the FS backend nor the LLM. Rules run
in order per function; the first rule that does not return PROCEED decides the result. A rule
that only normalizes (trimming items to five, filling today's date) passes the updated
arguments on to the next rule.
"""

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum

from app.schemas.assistant import AssistantFunction, Option
from app.schemas.assistant_internal import AssistantArgs, ItemKind, ItemMatch

MAX_ITEM_IDS = 5
MAX_SUGGESTIONS = 2
MAX_RANGE_DAYS = 31
MAX_DAYS_FROM_TODAY = 365
MAX_STOCK_DAYS_AHEAD = 60
ORDER_CODE_PATTERN = r"^ORD-\d{6}-\d{1,4}$"
QUERY_PREFIX = {
    AssistantFunction.CARI_STOK: "stok",
    AssistantFunction.INFO_ALAT: "harga sewa",
    AssistantFunction.KONDISI_STOK: "kondisi alat",
}


class PolicyOutcome(StrEnum):
    PROCEED = "proceed"
    CLARIFY = "clarify"
    REJECT = "reject"


class PolicyReason(StrEnum):
    OK = "ok"
    NO_ITEMS = "no_items"
    ITEM_NOT_FOUND = "item_not_found"
    ITEM_UNCLEAR = "item_unclear"
    NO_ORDER_KEY = "no_order_key"
    BAD_ORDER_CODE = "bad_order_code"
    DATE_RANGE_TOO_WIDE = "date_range_too_wide"
    DATE_RANGE_MULTI_DAY = "date_range_multi_day"
    STOCK_DATE_UNAVAILABLE = "stock_date_unavailable"
    DATE_MISSING = "date_missing"
    UNKNOWN_FUNCTION = "unknown_function"


@dataclass(frozen=True)
class PolicyResult:
    outcome: PolicyOutcome
    reason: PolicyReason
    args: AssistantArgs
    unchecked_items: list[str] = field(default_factory=list)
    options: list[Option] = field(default_factory=list)
    # Mentions without a catalog item next to found ones: the found items are answered and these
    # are named as not found (S40a); `options` then suggests their weak candidates.
    not_found: list[ItemMatch] = field(default_factory=list)


@dataclass(frozen=True)
class RuleContext:
    """What a rule may read besides the arguments."""

    function: AssistantFunction
    today: date
    item_names: Mapping[str, str]


Rule = Callable[[AssistantArgs, RuleContext], PolicyResult]


def check_arguments(
    function: AssistantFunction, args: AssistantArgs, today: date, item_names: Mapping[str, str]
) -> PolicyResult:
    """Validates and normalizes `args` for `function`; never mutates the caller's `args`.

    `item_names` maps item_id to catalog name and is used for suggestion buttons.
    """
    rules = RULES_BY_FUNCTION.get(function)
    if rules is None:
        return PolicyResult(PolicyOutcome.REJECT, PolicyReason.UNKNOWN_FUNCTION, args)
    context = RuleContext(function, today, item_names)
    current = args.model_copy(deep=True)
    unchecked: list[str] = []
    not_found: list[ItemMatch] = []
    options: list[Option] = []
    for rule in rules:
        result = rule(current, context)
        if result.outcome != PolicyOutcome.PROCEED:
            return result
        current = result.args
        unchecked.extend(result.unchecked_items)
        not_found.extend(result.not_found)
        options.extend(result.options)
    return PolicyResult(
        PolicyOutcome.PROCEED, PolicyReason.OK, current, unchecked_items=unchecked, options=options, not_found=not_found
    )


def normalize_order_code(raw: str) -> str:
    """Upper-cases and joins spaced codes: "ord 202612 7" -> "ORD-202612-7". Does not validate."""
    normalized = re.sub(r"[\s-]+", "-", raw.strip().upper())
    return normalized


def _proceed(args: AssistantArgs, unchecked_items: list[str] | None = None) -> PolicyResult:
    return PolicyResult(PolicyOutcome.PROCEED, PolicyReason.OK, args, unchecked_items=unchecked_items or [])


def _clarify(reason: PolicyReason, args: AssistantArgs, options: list[Option] | None = None) -> PolicyResult:
    return PolicyResult(PolicyOutcome.CLARIFY, reason, args, options=options or [])


def _date_options() -> list[Option]:
    return [Option(label="Hari ini", query="rekap hari ini"), Option(label="Besok", query="rekap besok")]


# Day buttons of a pickup question that named no day (K4): (label, query).
PICKUP_DAY_OPTIONS = (
    ("Hari ini", "siapa yang ambil hari ini"),
    ("Besok", "siapa yang ambil besok"),
    ("Lusa", "siapa yang ambil lusa"),
)


def _ask_missing_date(args: AssistantArgs, context: RuleContext) -> PolicyResult:
    """CLARIFY with DATE_MISSING and one button per day of PICKUP_DAY_OPTIONS when a pickup
    question named no day (`args.date_missing`, K4)."""
    if args.date_missing:
        options = [Option(label=label, query=query) for label, query in PICKUP_DAY_OPTIONS]
        return _clarify(PolicyReason.DATE_MISSING, args, options=options)
    return _proceed(args)


def _candidate_options(item_ids: list[str], context: RuleContext) -> list[Option]:
    """One button per suggested item, at most MAX_SUGGESTIONS; the ids come from the request catalog."""
    prefix = QUERY_PREFIX[context.function]
    names = [context.item_names[item_id] for item_id in item_ids[:MAX_SUGGESTIONS]]
    return [Option(label=name, query=f"{prefix} {name}") for name in names]


def _require_items(args: AssistantArgs, context: RuleContext) -> PolicyResult:
    """CLARIFY with NO_ITEMS when no item was mentioned; an all-items stock question
    (`args.stock_scope`) needs none."""
    named = [mention for mention in args.items if mention.jenis != ItemKind.UMUM]
    if not named and args.stock_scope is None:
        return _clarify(PolicyReason.NO_ITEMS, args)
    return _proceed(args)

def _reject_unknown_items(args: AssistantArgs, context: RuleContext) -> PolicyResult:
    """Mentions without item_ids.

    When another mention was found (S40a), PROCEED with the found mentions only; the others go to
    `not_found` and their weak candidates become suggestion buttons (at most MAX_SUGGESTIONS).
    When none was found, CLARIFY for the first mention without item_ids: ITEM_UNCLEAR with
    candidate buttons when it has weak_candidates, otherwise ITEM_NOT_FOUND.
    """
    found = [mention for mention in args.items if mention.jenis == ItemKind.KATALOG]
    missing = [mention for mention in args.items if mention.jenis == ItemKind.TIDAK_DIKENAL]
    if found and missing:
        weak = list(dict.fromkeys(item_id for mention in missing for item_id in mention.weak_candidates))
        return PolicyResult(
            PolicyOutcome.PROCEED, PolicyReason.OK, args.model_copy(update={"items": found}),
            options=_candidate_options(weak, context), not_found=missing,
        )
    for mention in missing:
        if mention.weak_candidates:
            return _clarify(
                PolicyReason.ITEM_UNCLEAR, args, options=_candidate_options(mention.weak_candidates, context)
            )
        else:
            return _clarify(PolicyReason.ITEM_NOT_FOUND, args)
    return _proceed(args)


def _limit_items(args: AssistantArgs, context: RuleContext) -> PolicyResult:
    """Keeps mentions in order while their ids total at most MAX_ITEM_IDS. The first mention that
    does not fit and every mention after it go to unchecked_items; a mention is never split.
    """
    total = 0
    for i, mention in enumerate(args.items):
        if total + len(mention.item_ids) > MAX_ITEM_IDS:
            return _proceed(args.model_copy(update={"items": args.items[:i]}), unchecked_items=[m.raw_name for m in args.items[i:]])
        total += len(mention.item_ids)
    return _proceed(args)


def _check_date_range(args: AssistantArgs, context: RuleContext) -> PolicyResult:
    """Fills and orders the recap dates; CLARIFY for an unreadable, distant, or multi-day range."""
    if args.date_unclear:
        return _clarify(PolicyReason.DATE_RANGE_TOO_WIDE, args, options=_date_options())
    start = args.date_from or args.date_to or context.today
    end = args.date_to or args.date_from or start
    start, end = sorted((start, end))
    if (end - start).days + 1 > MAX_RANGE_DAYS:
         return _clarify(PolicyReason.DATE_RANGE_TOO_WIDE, args, options=_date_options())
    if abs(start - context.today).days > MAX_DAYS_FROM_TODAY or (end - context.today).days > MAX_DAYS_FROM_TODAY:
         return _clarify(PolicyReason.DATE_RANGE_TOO_WIDE, args, options=_date_options())
    if start != end:
         return _clarify(PolicyReason.DATE_RANGE_MULTI_DAY, args, options=_date_options())
    return _proceed(args.model_copy(update={"date_from": start, "date_to": end}))


def _check_stock_date(args: AssistantArgs, context: RuleContext) -> PolicyResult:
    """Dates of a stock question: no date proceeds as it is; otherwise the range is ordered and both
    ends are filled. CLARIFY with STOCK_DATE_UNAVAILABLE for an unreadable range, a day before today,
    a day more than MAX_STOCK_DAYS_AHEAD ahead, or a range longer than MAX_RANGE_DAYS.
    """
    # unreadable dates
    if args.date_unclear:
        return _clarify(PolicyReason.STOCK_DATE_UNAVAILABLE, args)

    # both date is empty
    if not args.date_from and not args.date_to:
        return _proceed(args)
    
    # fill empty and sort the range
    start = args.date_from or args.date_to 
    end = args.date_to or args.date_from
    start, end = sorted((start, end))

    
    if start < context.today:
        return _clarify(PolicyReason.STOCK_DATE_UNAVAILABLE, args)
    if (end - context.today).days > MAX_STOCK_DAYS_AHEAD:
        return _clarify(PolicyReason.STOCK_DATE_UNAVAILABLE, args)
    if (end - start).days + 1 > MAX_RANGE_DAYS:
            return _clarify(PolicyReason.STOCK_DATE_UNAVAILABLE, args)
    return _proceed(args.model_copy(update={"date_from": start, "date_to": end}))
    


def _require_order_key(args: AssistantArgs, context: RuleContext) -> PolicyResult:
    """CLARIFY with NO_ORDER_KEY when order code, order status, and customer name are all empty."""
    if args.order_code or args.order_status or args.customer_name:
        return _proceed(args)
    return _clarify(PolicyReason.NO_ORDER_KEY, args)


def _check_order_code(args: AssistantArgs, context: RuleContext) -> PolicyResult:
    """Normalizes order_code when set; CLARIFY with BAD_ORDER_CODE when it does not match
    ORDER_CODE_PATTERN.
    """
    if not args.order_code:
        return _proceed(args)
    normalized = normalize_order_code(args.order_code)
    if not re.match(ORDER_CODE_PATTERN, normalized):
        return _clarify(PolicyReason.BAD_ORDER_CODE, args)
    return _proceed(args.model_copy(update={"order_code": normalized}))

RULES_BY_FUNCTION: dict[AssistantFunction, list[Rule]] = {
    AssistantFunction.CARI_STOK: [_require_items, _reject_unknown_items, _limit_items, _check_stock_date],
    AssistantFunction.INFO_ALAT: [_require_items, _reject_unknown_items, _limit_items],
    AssistantFunction.REKAP_HARIAN: [_ask_missing_date, _check_date_range],
    AssistantFunction.CARI_PESANAN: [_require_order_key, _check_order_code],
    AssistantFunction.DAFTAR_ANOMALI: [],
    AssistantFunction.BRIEFING: [],
    AssistantFunction.KONDISI_STOK: [_reject_unknown_items, _limit_items],
}
