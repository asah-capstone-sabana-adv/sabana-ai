"""Routing policy for the intent router: rule baseline (R0), the operational keyword rule and the
decision applied to model probabilities.
"""

import re

import numpy as np

from app.intent.features import (
    INFO,
    INTENTS,
    OFF_SCOPE,
    ORDER,
    ORDER_CODE,
    RECAP,
    STOCK,
    WRITE,
    _rx,
)
from app.schemas.assistant import AssistantFunction
from app.schemas.assistant_internal import StockCondition

# Phrases of the operational requests answered by keyword instead of by the model; matched by
# `match_operational_request`. Each tuple holds the phrases that select one function.
BRIEFING_PHRASES: tuple[str, ...] = ("briefing pagi", "briefing hari ini", "briefing")
ANOMALY_PHRASES: tuple[str, ...] = ("anomali", "janggal", "aneh", "masalah apa")

# Words that name the unit condition a `kondisi_stok` question asks about, per condition, and the
# phrases that ask about the condition in general (all four conditions).
CONDITION_WORDS: dict[StockCondition, tuple[str, ...]] = {
    StockCondition.KOTOR: ("kotor",),
    StockCondition.DICUCI: ("dicuci", "dicuciin", "cucian", "laundry", "cuci"),
    StockCondition.RUSAK: ("rusak",),
    StockCondition.DIPERBAIKI: ("diservis", "servis", "diperbaiki", "perbaikan", "dibenerin"),
}
CONDITION_PHRASES: tuple[str, ...] = ("kondisi alat", "kondisi barang", "kondisi stok")
# Words that mark a statistics question ("paling sering rusak") or a how-to ("cara mencuci tenda");
# a condition word beside one of them is not a question about the current condition of the stock.
CONDITION_EXCEPTIONS: tuple[str, ...] = (
    "sering", "paling", "sop", "cara", "caranya", "pake apa", "pakai apa", "harus", "gimana cara",
    "bagaimana cara",
)

BRIEFING_RE = _rx(BRIEFING_PHRASES)
ANOMALY_RE = _rx(ANOMALY_PHRASES)
CONDITION_RE = _rx([*(word for words in CONDITION_WORDS.values() for word in words), *CONDITION_PHRASES])
CONDITION_EXCEPTION_RE = _rx(CONDITION_EXCEPTIONS)
CONDITION_RES = {condition: _rx(words) for condition, words in CONDITION_WORDS.items()}
# Narrow recap phrases the router model misroutes: the orders created today (S35) and who picks
# up ("siapa yang akan mengambil", S33). Matched on the tidied text by `match_operational_request`.
RECAP_PHRASE_RES: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bpesanan\s+(?:yang\s+|yg\s+)?masuk\s+hari\s+ini\b"),
    re.compile(r"\bsiapa\s+(?:saja\s+|aja\s+)?(?:yang\s+|yg\s+)(?:akan\s+|mau\s+)?(?:mengambil|ambil|ngambil)\b"),
)

# All-items stock questions answered by keyword (S02-S05): a stock state with a stock noun
# ("barang habis stok?", "list barang dengan stok menipis"), or a list cue with a stock word
# ("tenda yang tersedia hari ini apa saja"). Never with an order cue ("pesanan Rafi barangnya apa
# saja" stays an order question). Matched on the tidied text by `asks_stock_list`.
STOCK_STATE_RE = _rx(["habis", "menipis", "tipis", "kosong"])
STOCK_NOUN_RE = _rx(["stok", "stock", "barang", "alat"])
STOCK_LIST_RE = _rx(["apa saja", "apa aja", "list", "daftar"])
STOCK_WORD_RE = _rx(["tersedia", "ready", "stok", "stock", "stoknya"])

# Words of the messages that ask nothing and are answered without the router: greetings, thanks
# and acknowledgements, and the words used to address the assistant. Matched by `is_greeting` and
# `is_thanks`.
GREETING_WORDS: tuple[str, ...] = (
    "selamat", "halo", "hallo", "hai", "hi", "pagi", "siang", "sore", "malam", "salam", "assalamualaikum",
    "wassalamualaikum", "wassalam", "assalamu", "wassalamu", "alaikum", "permisi",
)
THANKS_WORDS: tuple[str, ...] = (
    "makasih", "terima", "kasih", "thanks", "thank", "you", "thx", "tq", "oke", "ok", "sip", "siap",
    "noted", "mantap", "infonya",
)
ADDRESS_WORDS: tuple[str, ...] = (
    "asisten", "min", "kak", "mas", "mbak", "pak", "bu", "bang", "om", "tante", "ya",
)


def _words(text: str) -> list[str]:
    """The words of `text` in lower case, with punctuation and extra spaces dropped."""
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", text.lower())).split()


STRETCHED_END = re.compile(r"(\w)\1+$")


def _unstretched(words: list[str]) -> list[str]:
    """`words` with a stretched last letter undone when that gives a greeting, thanks or address
    word: "halooo" -> "halo", "haiii" -> "hai", "makasihhh" -> "makasih" (S39). Other words stay
    as typed, so a stretched word that is not one of those still makes the text a request.
    """
    known = (*GREETING_WORDS, *THANKS_WORDS, *ADDRESS_WORDS)
    result = []
    for word in words:
        single = STRETCHED_END.sub(r"\1", word)
        result.append(single if word not in known and single in known else word)
    return result


def is_greeting(text: str) -> bool:
    """True when `text` is only a greeting, with no request and no thanks in it.

    Examples that are greetings: "halo", "Halo kak!", "selamat malam", "pagi min", "permisi",
    "assalamu'alaikum". Examples that are not: "halo, stok tenda berapa", "selamat pagi, briefing
    dong", "rekap pagi ini", "malam ini ada yang kembali?", "makasih ya" (see `is_thanks`), a lone
    "kak" and empty text.

    Matching ignores case, extra spaces and punctuation. Every word of `text` must be one of
    `GREETING_WORDS` or `ADDRESS_WORDS`, with at least one from `GREETING_WORDS` and none from
    `THANKS_WORDS`; one other word makes it a request for the router. A stretched last letter is
    undone first (`_unstretched`: "halooo" is "halo"). Pure: no I/O, no model.
    """
    words = _unstretched(_words(text))
    return (
        any(word in GREETING_WORDS for word in words)
        and not any(word in THANKS_WORDS for word in words)
        and all(word in GREETING_WORDS or word in ADDRESS_WORDS for word in words)
    )


def is_thanks(text: str) -> bool:
    """True when `text` is only thanks or an acknowledgement, with no request in it.

    Examples that are thanks: "makasih ya", "terima kasih", "oke sip", "oke noted", "mantap thanks",
    "siap makasih infonya", "selamat malam, makasih kak". Examples that are not: "makasih, rekap
    hari ini", "oke stok tenda berapa", "halo", a lone "kak" and empty text.

    Matching ignores case, extra spaces and punctuation. Every word of `text` must be one of
    `GREETING_WORDS`, `THANKS_WORDS` or `ADDRESS_WORDS`, with at least one from `THANKS_WORDS`; a
    greeting next to the thanks is still thanks. A stretched last letter is undone first
    (`_unstretched`: "makasihhh" is "makasih"). Pure: no I/O, no model.
    """
    words = _unstretched(_words(text))
    known = GREETING_WORDS + THANKS_WORDS + ADDRESS_WORDS
    return any(word in THANKS_WORDS for word in words) and all(word in known for word in words)


def r0_predict(question):
    """Keyword rules with fixed priority: write, off-scope, order code, recap, order, info, stock."""
    if WRITE.search(question) or OFF_SCOPE.search(question):
        return "tidak_dikenal"
    if ORDER_CODE.search(question):
        return "cari_pesanan"
    if RECAP.search(question):
        return "rekap_harian"
    if ORDER.search(question):
        return "cari_pesanan"
    if INFO.search(question):
        return "info_alat"
    if STOCK.search(question):
        return "cari_stok"
    return "tidak_dikenal"


def decide(question, proba_row, t_clarify):
    """Routing policy for one question: ("ditolak", None), ("clarify", None) or ("dijawab", intent).

    Order: write-command guard, off-scope guard (checked before the order-code rule so that
    "alamat pelanggan ORD-..." is rejected), order-code rule, operational keyword rule
    (`match_operational_request`: "briefing pagi", "ada yang janggal hari ini?", "ada alat yang
    rusak?"), rejection of the out-of-scope class at any confidence, then the confidence threshold
    below which the assistant asks back.

    The operational rule runs after both guards, so a write command or an off-scope request that
    also contains a briefing, anomaly, or condition word is still rejected ("hapus alat yang
    rusak"), and after the order-code rule, because a concrete order code is the most specific
    signal. It runs before the model, whose labels do not include the anomaly list, the briefing,
    and the stock condition list.
    """
    if WRITE.search(question) or OFF_SCOPE.search(question):
        return "ditolak", None
    if ORDER_CODE.search(question):
        return "dijawab", "cari_pesanan"
    operational = match_operational_request(question)
    if operational is not None:
        return "dijawab", operational.value
    top = int(np.argmax(proba_row))
    if INTENTS[top] == "tidak_dikenal":
        return "ditolak", None
    if proba_row[top] < t_clarify:
        return "clarify", None
    return "dijawab", INTENTS[top]


def match_operational_request(text: str) -> AssistantFunction | None:
    """The function an operational request asks for, or None when `text` is not one.

    Returns `AssistantFunction.BRIEFING` when `text` asks for the morning briefing ("briefing
    pagi", "Briefing hari ini", the app's quick button text) and
    `AssistantFunction.DAFTAR_ANOMALI` when it asks what is out of the ordinary ("anomali", "ada
    yang janggal hari ini?", "ada masalah apa hari ini"), and `AssistantFunction.KONDISI_STOK`
    when it asks which units are dirty, being washed, broken, or in repair ("ada alat yang rusak
    ga?", "tenda 4 orang ada yang diservis?", "kondisi alat gimana"), and
    `AssistantFunction.REKAP_HARIAN` for the narrow recap phrases of `RECAP_PHRASE_RES` ("ada
    berapa pesanan yang masuk hari ini?", "siapa yang akan mengambil sewaan?"), and
    `AssistantFunction.CARI_STOK` for an all-items stock question (`asks_stock_list`: "barang
    habis stok?", "tenda yang tersedia hari ini apa saja"). Any other text, including other recap
    and stock questions, returns None so that the router model decides.

    Matching ignores case, extra spaces and punctuation, and looks for whole words or phrases
    from `BRIEFING_PHRASES`, `ANOMALY_PHRASES`, and `CONDITION_WORDS` and `CONDITION_PHRASES`.
    The stock condition rule does not fire when the text also has a word of `CONDITION_EXCEPTIONS`
    ("alat yang sering rusak apa aja", "sop cuci sleeping bag gimana"): those are statistics or
    how-to questions, and go to the router.
    A text with phrases of several functions takes the first in the order briefing, anomaly list,
    stock condition, recap phrase, stock list: the briefing already contains the anomaly list, and
    an anomaly phrase is a more specific request than a condition word ("ada stok rusak yang
    janggal" is an anomaly question). Pure: no I/O, no model.
    """
    # tidy up the text to match the phrases
    tidy = re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", text.lower())).strip()
    if BRIEFING_RE.search(tidy):
        return AssistantFunction.BRIEFING
    if ANOMALY_RE.search(tidy):
        return AssistantFunction.DAFTAR_ANOMALI
    if CONDITION_RE.search(tidy) and not CONDITION_EXCEPTION_RE.search(tidy):
        return AssistantFunction.KONDISI_STOK
    if any(pattern.search(tidy) for pattern in RECAP_PHRASE_RES):
        return AssistantFunction.REKAP_HARIAN
    if asks_stock_list(tidy):
        return AssistantFunction.CARI_STOK
    return None


def asks_stock_list(tidy: str) -> bool:
    """True for an all-items stock question: a stock state ("habis", "menipis") with a stock noun,
    or a list cue ("apa saja", "list") with a stock word ("tersedia", "stok"). False when the text
    has an order cue or an order code, so an order question that lists its items stays one.
    `tidy` is the lower-cased text without punctuation, as in `match_operational_request`.
    """
    if ORDER.search(tidy) or ORDER_CODE.search(tidy):
        return False
    state = STOCK_STATE_RE.search(tidy) and STOCK_NOUN_RE.search(tidy)
    listing = STOCK_LIST_RE.search(tidy) and STOCK_WORD_RE.search(tidy)
    return bool(state or listing)


def stock_conditions(text: str) -> list[StockCondition]:
    """The unit conditions `text` names, without repeats and in `StockCondition` order.

    "ada alat yang rusak?" gives [RUSAK], "yang kotor atau dicuci" gives [KOTOR, DICUCI], and a text
    with no condition word ("kondisi alat gimana") gives []. Every word of `CONDITION_WORDS` of a
    condition counts for it ("diservis" and "diperbaiki" are both DIPERBAIKI). Matching ignores
    case, extra spaces and punctuation, and looks for whole words. Pure: no I/O, no model.
    """
    tidy = " ".join(_words(text))
    return [condition for condition, pattern in CONDITION_RES.items() if pattern.search(tidy)]


def decided_by_rule(question):
    """True when `decide` settles `question` by a rule alone, without the model's probabilities."""
    return bool(
        WRITE.search(question)
        or OFF_SCOPE.search(question)
        or ORDER_CODE.search(question)
        or match_operational_request(question) is not None
    )


def decide_r0(question):
    """R0 under the same outcome shape; R0 has no confidence, so it never asks to clarify."""
    predicted = r0_predict(question)
    return ("ditolak", None) if predicted == "tidak_dikenal" else ("dijawab", predicted)
