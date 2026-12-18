"""The per-message decision (H3): `decide_context` extracts each part's arguments once, marks the
readiness cause of order parts and the mention kind of stock parts, and merges bare stock parts into
the first order part. `_stock_mentions` reads the kind labels of a stock part's item mentions.

The catalog is the small one of the API tests; today is 2 Des 2026.
"""

from datetime import date
from types import SimpleNamespace

import pytest

from app.matching.ranker import get_ranker
from app.schemas.assistant import AskRequest, AssistantFunction
from app.schemas.assistant_internal import ItemKind, ItemMatch
from app.services.assistant import (
    MessageContext,
    ReadinessCause,
    StockMention,
    _stock_mentions,
    decide_context,
)
from app.services.multi_request import Part
from tests.test_assistant_api import body

ORDER = AssistantFunction.CARI_PESANAN
STOCK = AssistantFunction.CARI_STOK
INFO = AssistantFunction.INFO_ALAT
TODAY = date(2026, 12, 2)


def mention(jenis: ItemKind) -> ItemMatch:
    ids = ["TND-03"] if jenis == ItemKind.KATALOG else []
    return ItemMatch(raw_name=jenis.value, jenis=jenis, item_ids=ids)


def decide(*parts: tuple[AssistantFunction, str]) -> MessageContext:
    request = AskRequest(**body(parts[0][1]))
    deps = SimpleNamespace(matcher=get_ranker())  # decide_context reads only deps.matcher
    return decide_context([Part(function, text) for function, text in parts], request, deps, TODAY)


class TestStockMentions:
    @pytest.mark.parametrize(
        ("kinds", "expected"),
        [
            ([ItemKind.KATALOG], StockMention.ITEMS),
            ([ItemKind.TIDAK_DIKENAL], StockMention.NOT_FOUND),
            ([ItemKind.UMUM], StockMention.BARE),
            ([], StockMention.BARE),
            # a catalog item wins over an unknown name ("tenda sama drone") and over generic words
            ([ItemKind.TIDAK_DIKENAL, ItemKind.KATALOG], StockMention.ITEMS),
            ([ItemKind.UMUM, ItemKind.KATALOG], StockMention.ITEMS),
            ([ItemKind.UMUM, ItemKind.TIDAK_DIKENAL], StockMention.NOT_FOUND),
        ],
    )
    def test_kind_priority(self, kinds, expected):
        assert _stock_mentions([mention(kind) for kind in kinds]) == expected


class TestDecideContext:
    def test_bare_stock_part_is_merged_into_the_order_part(self):
        context = decide((ORDER, "pesanan atas nama Rudi gimana"), (STOCK, "alatnya ready ga"))
        assert [d.function for d in context.parts] == [ORDER]
        assert context.parts[0].readiness == ReadinessCause.MERGED_STOCK
        assert context.parts[0].text == "pesanan atas nama Rudi gimana"  # no text appended any more

    def test_own_cue_is_kept_when_a_bare_stock_part_is_merged(self):
        context = decide((ORDER, "pesanan Rudi alatnya ready ga"), (STOCK, "barangnya ada ga"))
        assert [d.function for d in context.parts] == [ORDER]
        assert context.parts[0].readiness == ReadinessCause.OWN_CUE

    def test_order_part_without_a_cue_has_no_readiness(self):
        context = decide((ORDER, "pesanan atas nama Rudi gimana"))
        assert context.parts[0].readiness is None

    def test_order_part_with_its_own_cue(self):
        context = decide((ORDER, "pesanan atas nama Rudi alatnya ready semua?"))
        assert context.parts[0].readiness == ReadinessCause.OWN_CUE

    def test_stock_part_naming_an_item_is_not_merged(self):
        context = decide((ORDER, "pesanan atas nama Rudi gimana"), (STOCK, "tenda kapasitas 4 ready ga"))
        assert [d.function for d in context.parts] == [ORDER, STOCK]
        assert context.parts[0].readiness is None
        assert context.parts[1].stock == StockMention.ITEMS

    def test_stock_part_naming_an_unknown_item_is_not_merged(self):
        context = decide((ORDER, "pesanan atas nama Rudi gimana"), (STOCK, "drone ada ga"))
        assert [d.function for d in context.parts] == [ORDER, STOCK]
        assert context.parts[1].stock == StockMention.NOT_FOUND

    def test_bare_stock_part_without_an_order_part_stays(self):
        context = decide((STOCK, "alatnya ready semua ga"))
        assert [d.function for d in context.parts] == [STOCK]
        assert context.parts[0].stock == StockMention.BARE

    def test_only_the_first_order_part_gets_the_merged_readiness(self):
        context = decide(
            (ORDER, "pesanan atas nama Rudi gimana"),
            (ORDER, "pesanan atas nama Nanda gimana"),
            (STOCK, "alatnya ready ga"),
        )
        assert [d.readiness for d in context.parts] == [ReadinessCause.MERGED_STOCK, None]

    def test_other_parts_keep_their_order_and_arguments(self):
        context = decide(
            (INFO, "harga tenda kapasitas 4 berapa"),
            (ORDER, "pesanan atas nama Rudi gimana"),
            (STOCK, "alatnya ready ga"),
        )
        assert [d.function for d in context.parts] == [INFO, ORDER]
        assert context.parts[0].readiness is None and context.parts[0].stock is None
        assert [m.item_ids for m in context.parts[0].args.items] == [["TND-03"]]  # extracted once, here

    def test_group_stock_part_is_not_merged(self):
        # "tenda yang tersedia apa saja" is a group question: its mentions are cleared for the
        # scope, but it names catalog items, so it is not a bare part
        context = decide((ORDER, "pesanan atas nama Rudi gimana"), (STOCK, "tenda yang tersedia apa saja"))
        assert [d.function for d in context.parts] == [ORDER, STOCK]
        assert context.parts[0].readiness is None
        assert context.parts[1].stock == StockMention.ITEMS

    def test_all_items_stock_part_next_to_an_order_is_merged(self):
        # generic words next to an order part refer to that order's items (R1b)
        context = decide((ORDER, "pesanan atas nama Rudi gimana"), (STOCK, "barang yang habis apa aja"))
        assert [d.function for d in context.parts] == [ORDER]
        assert context.parts[0].readiness == ReadinessCause.MERGED_STOCK
