"""Multi-request detection and splitting (POST-20, approach 2b)."""

from datetime import UTC, datetime

import pytest

from app.schemas.assistant import (
    AnsweredBy,
    AskMeta,
    AskResponse,
    AssistantStatus,
    DataCard,
    DataRow,
    Option,
)
from app.schemas.assistant import AssistantFunction as F
from app.schemas.assistant_internal import LlmToolCall
from app.services.multi_request import (
    MAX_PARTS,
    SYSTEM_PROMPT,
    TOOL_DESCRIPTIONS,
    TOOLS,
    Part,
    Split,
    dropped_text,
    looks_multi,
    merge_answers,
    part_position,
    tools_for,
    valid_parts,
)


# ---------- looks_multi: trigger A (connector AND two different function cues) ----------
@pytest.mark.parametrize(
    "question",
    [
        "stok tenda 4 orang berapa yang telat siapa",  # no connector: two function cues are enough
        "rekap hari ini pesanan atas nama Dimas",
        "harga sleeping bag polar brp stoknya masih ada ga",
        "stok kompor mini sisa brp sekalian cek yg rusak",  # stock + condition
        "ada alat yang rusak ga, terus harga carrier berapa",  # condition + info
        "stok tenda 4 orang berapa, terus yang telat siapa aja",
        "yg telat siapa aja trus stok kompor brp",
        "yg telat siapa aja trs stok kompor brp",
        "rekap hari ini dong, lalu pesanan atas nama Sari gimana",
        "ORD-202612-0007 udah diambil belum? sekalian stok carrier 60L ada ga",
        "cek pesanan Rudi, habis itu harga hammock berapa",
        "cek pesanan Rudi, abis itu harga hammock berapa",
        "harga sewa tenda prisma berapa? stok sb masih ada?",
        "STOK TENDA BERAPA, TERUS YANG TELAT SIAPA",
    ],
)
def test_looks_multi_true(question):
    assert looks_multi(question) is True


@pytest.mark.parametrize(
    "question",
    [
        "stok tenda 4 orang berapa",  # one request
        "tenda sama flysheet ada ga",  # two items of one request; "sama" is not a connector
        "stok tenda dan carrier ada ga",  # "dan" is not a connector
        "stok sleeping bag lusa masih ada?",  # date words are not a recap cue
        "stok tenda besok ada ga",
        "harga carrier berapa",  # "berapa" is not a stock cue
        "ada alat yang rusak ga",  # condition only
        "alat yg sering rusak apa aja",  # statistics: no condition cue
        "stok tenda terus kosong ya?",  # connector but one function only
        "stok tenda? stok carrier?",  # two question marks but one function only
        "tenda terusan ada ga",  # "terusan" is not the connector "terus"
        "halo",
        "",
    ],
)
def test_looks_multi_false(question):
    assert looks_multi(question) is False


# ---------- tools and prompt ----------
READ_FUNCTIONS = ["cari_stok", "info_alat", "rekap_harian", "cari_pesanan", "kondisi_stok"]


def tool_names(tools):
    return [t["function"]["name"] for t in tools]


def test_five_tools_one_per_read_function():
    assert tool_names(TOOLS) == READ_FUNCTIONS


def test_every_tool_has_a_description_and_only_potongan():
    for name, description in TOOL_DESCRIPTIONS.items():
        assert description.strip() and description != "___", name
    for tool in TOOLS:
        parameters = tool["function"]["parameters"]
        assert list(parameters["properties"]) == ["potongan"]
        assert parameters["required"] == ["potongan"]


def test_system_prompt_is_written():
    assert SYSTEM_PROMPT.strip() and SYSTEM_PROMPT != "___"
    assert "potongan" in SYSTEM_PROMPT  # the prompt explains the only argument


def test_tools_for_multi_request_offers_every_tool():
    assert tool_names(tools_for(None)) == READ_FUNCTIONS


def test_tools_for_unsure_question_offers_only_top_intents_in_tools_order():
    assert tool_names(tools_for(["cari_pesanan", "cari_stok"])) == ["cari_stok", "cari_pesanan"]


def test_tools_for_skips_intents_without_a_tool():
    assert tool_names(tools_for(["tidak_dikenal", "rekap_harian"])) == ["rekap_harian"]
    assert tools_for(["tidak_dikenal"]) == []



# ---------- valid_parts: validator D3, order, limit D5 ----------
def call(name, potongan):
    return LlmToolCall(name=name, arguments={"potongan": potongan})


def test_valid_split_keeps_parts_and_maps_functions():
    message = "stok tenda 4 orang besok ada ga, kalau yang 6 orang?"
    split = valid_parts(message, [call("cari_stok", "stok tenda 4 orang besok ada ga"),
                                  call("cari_stok", "stok tenda 6 orang besok ada ga")], TOOLS)
    assert split == Split(parts=[Part(F.CARI_STOK, "stok tenda 4 orang besok ada ga"),
                                 Part(F.CARI_STOK, "stok tenda 6 orang besok ada ga")])


def test_no_calls_is_an_empty_split():
    assert valid_parts("besok hujan ga", [], TOOLS) == Split(parts=[])


def test_tool_not_offered_is_rejected():
    offered = tools_for(["cari_stok", "cari_pesanan"])
    assert valid_parts("harga tenda berapa", [call("info_alat", "harga tenda berapa")], offered) is None


def test_unknown_tool_is_rejected():
    assert valid_parts("stok tenda", [call("hapus_pesanan", "stok tenda")], TOOLS) is None


@pytest.mark.parametrize("arguments", [{}, {"potongan": ""}, {"potongan": "   "}, {"potongan": None}, {"lain": "x"}])
def test_empty_or_missing_potongan_is_rejected(arguments):
    calls = [call("cari_stok", "stok tenda ada ga"), LlmToolCall(name="cari_stok", arguments=arguments)]
    assert valid_parts("stok tenda ada ga, sama carrier", calls, TOOLS) is None


@pytest.mark.parametrize(
    ("message", "potongan"),
    [
        ("sb buat lusa masih ada?", "stok sleeping bag lusa"),  # abbreviation translated
        ("stok tenda lusa ada ga", "stok tenda 15 desember"),  # date computed
        ("stok tenda ada ga", "stok tenda dan kompor ada ga"),  # item invented
    ],
)
def test_word_outside_message_is_rejected(message, potongan):
    assert valid_parts(message, [call("cari_stok", potongan)], TOOLS) is None


def test_borrowed_and_allowed_words_pass():
    message = "tenda prisma besok, terus yang 6 orang?"
    split = valid_parts(message, [call("cari_stok", "stok tenda prisma besok ada ga"),
                                  call("cari_stok", "stok tenda 6 orang besok ada ga")], TOOLS)
    assert split is not None and len(split.parts) == 2


def test_case_and_punctuation_do_not_matter():
    split = valid_parts("STOK Tenda, ada?", [call("cari_stok", "stok tenda ada")], TOOLS)
    assert split == Split(parts=[Part(F.CARI_STOK, "stok tenda ada")])


def test_parts_are_sorted_by_message_order():
    message = "ORD-202612-0007 udah diambil belum? sekalian yang telat siapa aja"
    split = valid_parts(message, [call("rekap_harian", "yang telat siapa aja"),
                                  call("cari_pesanan", "ORD-202612-0007 udah diambil belum")], TOOLS)
    assert [p.function for p in split.parts] == [F.CARI_PESANAN, F.REKAP_HARIAN]


def test_borrowed_words_do_not_decide_order():
    message = "stok tenda 4 orang ada ga, kalau yang 6 orang?"
    calls = [call("cari_stok", "stok tenda 6 orang ada ga"), call("cari_stok", "stok tenda 4 orang ada ga")]
    split = valid_parts(message, calls, TOOLS)
    assert [p.text for p in split.parts] == ["stok tenda 4 orang ada ga", "stok tenda 6 orang ada ga"]


def test_borrowed_item_name_keeps_message_order():
    message = "harga carrier 60L berapa trus stoknya ada ga"
    calls = [call("cari_stok", "stok carrier 60L ada ga"), call("info_alat", "harga carrier 60L berapa")]
    split = valid_parts(message, calls, TOOLS)
    assert [p.function for p in split.parts] == [F.INFO_ALAT, F.CARI_STOK]


def test_ties_keep_llm_order():
    message = "tenda tenda"
    calls = [call("cari_stok", "stok tenda"), call("info_alat", "harga tenda")]
    split = valid_parts(message, calls, TOOLS)
    assert [p.function for p in split.parts] == [F.CARI_STOK, F.INFO_ALAT]


def test_more_than_max_parts_is_cut_and_counted():
    message = "stok tenda brp, harga carrier brp, yg telat siapa, ORD-202612-0007 gimana, ada alat rusak ga"
    calls = [call("cari_stok", "stok tenda brp"), call("info_alat", "harga carrier brp"),
             call("rekap_harian", "yg telat siapa"), call("cari_pesanan", "ORD-202612-0007 gimana"),
             call("kondisi_stok", "ada alat rusak ga")]
    split = valid_parts(message, calls, TOOLS)
    assert MAX_PARTS == 3
    assert [p.function for p in split.parts] == [F.CARI_STOK, F.INFO_ALAT, F.REKAP_HARIAN]
    assert split.dropped == 2


def test_part_position_uses_content_words():
    message = "ada alat yang rusak ga, terus harga carrier berapa"
    assert part_position("harga carrier berapa", message) > part_position("ada alat yang rusak ga", message)
    assert part_position("ada apa", "ada apa") == 0  # only allowed words: first allowed word counts



# ---------- merge_answers: G3, D4 ----------
AS_OF = datetime(2026, 12, 14, 1, 0, tzinfo=UTC)


def card(function, label):
    return DataCard(function=function, as_of=AS_OF, rows=[DataRow(label=label, value="1")], total_rows=1,
                    truncated=False)


def resp(status, answer, function=None, data=None, options=(), args=None, by=AnsweredBy.TEMPLATE):
    meta = AskMeta(request_id="part", function=function, args=args or {}, answered_by=by, router_confidence=0.9)
    return AskResponse(status=status, answer=answer, data=data, options=list(options), meta=meta)


STOCK = resp(AssistantStatus.ANSWERED, "Tendaki 4 sisa 2.", F.CARI_STOK, card(F.CARI_STOK, "Tendaki 4"),
             args={"item_ids": ["TND-04"]})
LATE = resp(AssistantStatus.ANSWERED, "1 pesanan terlambat.", F.REKAP_HARIAN, card(F.REKAP_HARIAN, "ORD-1"),
            args={"recap_focuses": ["terlambat"]})
SARI = resp(AssistantStatus.CLARIFY, "Ada 2 pelanggan bernama Sari, maksudnya yang mana?", F.CARI_PESANAN,
            options=[Option(label="Sari W.", query="pesanan Sari W."), Option(label="Sari P.", query="pesanan Sari P.")])
OFF = resp(AssistantStatus.REJECTED, "Pertanyaan itu di luar kemampuan asisten.")


def test_two_answered_parts_one_paragraph_each_and_first_card():
    merged = merge_answers([STOCK, LATE], 0, "req-1", 0.55)
    assert merged.status == AssistantStatus.ANSWERED
    assert merged.answer == "Tendaki 4 sisa 2.\n\n1 pesanan terlambat."
    assert merged.data == STOCK.data
    assert (merged.meta.function, merged.meta.args) == (F.CARI_STOK, {"item_ids": ["TND-04"]})
    assert (merged.meta.request_id, merged.meta.router_confidence) == ("req-1", 0.55)


def test_answered_plus_clarify_stays_answered_with_the_options():
    merged = merge_answers([STOCK, SARI], 0, "req-1", None)
    assert merged.status == AssistantStatus.ANSWERED
    assert merged.answer == "Tendaki 4 sisa 2.\n\nAda 2 pelanggan bernama Sari, maksudnya yang mana?"
    assert [o.label for o in merged.options] == ["Sari W.", "Sari P."]
    assert merged.data == STOCK.data


def test_card_and_meta_come_from_the_first_part_with_a_card():
    merged = merge_answers([SARI, LATE], 0, "req-1", None)
    assert merged.data == LATE.data
    assert (merged.meta.function, merged.meta.args) == (F.REKAP_HARIAN, {"recap_focuses": ["terlambat"]})


def test_no_card_meta_from_first_part_and_status_of_first_part():
    merged = merge_answers([SARI, OFF], 0, "req-1", None)
    assert merged.status == AssistantStatus.CLARIFY
    assert merged.data is None
    assert merged.meta.function == F.CARI_PESANAN


def test_rejected_part_keeps_its_sentence():
    merged = merge_answers([STOCK, OFF], 0, "req-1", None)
    assert merged.status == AssistantStatus.ANSWERED
    assert merged.answer.endswith("Pertanyaan itu di luar kemampuan asisten.")


def test_dropped_requests_are_mentioned_last():
    merged = merge_answers([STOCK, LATE], 2, "req-1", None)
    assert merged.answer.endswith("\n\n" + dropped_text(2))


def test_options_are_not_repeated():
    merged = merge_answers([SARI, SARI], 0, "req-1", None)
    assert [o.label for o in merged.options] == ["Sari W.", "Sari P."]


def test_answered_by_llm_when_any_part_used_the_llm():
    phrased = resp(AssistantStatus.ANSWERED, "Rekap hari ini ...", F.REKAP_HARIAN, card(F.REKAP_HARIAN, "x"),
                   by=AnsweredBy.LLM)
    assert merge_answers([STOCK, phrased], 0, "r", None).meta.answered_by == AnsweredBy.LLM
    assert merge_answers([STOCK, LATE], 0, "r", None).meta.answered_by == AnsweredBy.TEMPLATE


def test_single_part_is_returned_as_is_apart_from_meta():
    merged = merge_answers([STOCK], 0, "req-1", 0.6)
    assert (merged.status, merged.answer, merged.data) == (STOCK.status, STOCK.answer, STOCK.data)
